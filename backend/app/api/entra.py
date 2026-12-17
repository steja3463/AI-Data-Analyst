from datetime import datetime, timedelta, timezone
from hashlib import sha256
import os
import secrets
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import delete

from backend.app.api.auth import _issue_session_response
from backend.app.core.database import EntraIdentity, SessionLocal, SignInFlow, User
from backend.app.core.security import hash_secret
from backend.app.core.team_access import audit


router = APIRouter(prefix="/api/auth/entra", tags=["Microsoft Entra sign-in"])
COOKIE = "analyst_entra_flow"


def configuration():
    values = {key: os.getenv(key, "").strip() for key in ("ENTRA_TENANT_ID", "ENTRA_CLIENT_ID", "ENTRA_CLIENT_SECRET", "ENTRA_REDIRECT_URI")}
    if not all(values.values()):
        raise HTTPException(503, "Microsoft sign-in is awaiting administrator configuration.")
    try:
        values["ENTRA_TENANT_ID"] = str(UUID(values["ENTRA_TENANT_ID"]))
        values["ENTRA_CLIENT_ID"] = str(UUID(values["ENTRA_CLIENT_ID"]))
    except ValueError:
        raise HTTPException(503, "Microsoft sign-in configuration is invalid.")
    if not values["ENTRA_REDIRECT_URI"].startswith("https://") or not values["ENTRA_REDIRECT_URI"].endswith("/api/auth/entra/callback"):
        raise HTTPException(503, "Microsoft sign-in requires its registered HTTPS callback.")
    return values


def msal_client(config):
    import msal
    return msal.ConfidentialClientApplication(config["ENTRA_CLIENT_ID"], client_credential=config["ENTRA_CLIENT_SECRET"],
                                              authority=f"https://login.microsoftonline.com/{config['ENTRA_TENANT_ID']}")


def consume(db, code: str):
    digest = sha256(code.encode()).hexdigest()
    record = db.get(SignInFlow, digest)
    if record is None or record.expires_at.replace(tzinfo=timezone.utc) <= datetime.now(timezone.utc):
        raise HTTPException(400, "Microsoft sign-in expired. Start again.")
    payload = record.payload
    if db.execute(delete(SignInFlow).where(SignInFlow.digest == digest)).rowcount != 1:
        raise HTTPException(400, "Microsoft sign-in has already been used.")
    db.commit()
    return payload


@router.get("/config")
def status():
    try:
        configuration()
    except HTTPException:
        return {"enabled": False}
    return {"enabled": True}


@router.get("/start")
def start():
    config = configuration()
    browser = secrets.token_urlsafe(32)
    flow = msal_client(config).initiate_auth_code_flow(scopes=[], redirect_uri=config["ENTRA_REDIRECT_URI"])
    if not flow.get("auth_uri"):
        raise HTTPException(503, "Microsoft sign-in could not start.")
    with SessionLocal() as db:
        db.execute(delete(SignInFlow).where(SignInFlow.expires_at < datetime.now(timezone.utc)))
        db.add(SignInFlow(digest=sha256(flow["state"].encode()).hexdigest(),
                          payload={"flow": flow, "browser": sha256(browser.encode()).hexdigest()},
                          expires_at=datetime.now(timezone.utc) + timedelta(minutes=10)))
        db.commit()
    response = RedirectResponse(flow["auth_uri"], status_code=303)
    response.set_cookie(COOKIE, browser, max_age=600, httponly=True, secure=True, samesite="lax", path="/api/auth/entra")
    response.headers["Cache-Control"] = "no-store"
    return response


@router.get("/callback")
def callback(request: Request):
    config = configuration()
    with SessionLocal() as db:
        state = request.query_params.get("state", "")
        record = db.get(SignInFlow, sha256(state.encode()).hexdigest())
        browser = request.cookies.get(COOKIE, "")
        if record is None or not browser or not secrets.compare_digest(record.payload["browser"], sha256(browser.encode()).hexdigest()):
            raise HTTPException(400, "Microsoft sign-in browser verification failed.")
        payload = consume(db, state)
        try:
            result = msal_client(config).acquire_token_by_auth_code_flow(payload["flow"], dict(request.query_params))
        except ValueError:
            raise HTTPException(400, "Microsoft sign-in verification failed.")
        claims = result.get("id_token_claims") or {}
        if claims.get("tid") != config["ENTRA_TENANT_ID"] or not claims.get("oid"):
            raise HTTPException(401, "Microsoft sign-in was unsuccessful for the configured tenant.")
        try:
            object_id = str(UUID(claims["oid"]))
        except (ValueError, TypeError):
            raise HTTPException(401, "Microsoft identity is invalid.")
        identity = db.get(EntraIdentity, (claims["tid"], object_id))
        if identity is None:
            # The tenant/object pair is the identifier. Email cannot link an existing account.
            user = User(email=f"{object_id}@{claims['tid']}.entra.invalid",
                        full_name=str(claims.get("name") or "Microsoft user")[:100],
                        password_hash=hash_secret(secrets.token_urlsafe(64)), role="user", mfa_enabled=False)
            db.add(user)
            db.flush()
            identity = EntraIdentity(tenant_id=claims["tid"], object_id=object_id, user_id=user.id)
            db.add(identity)
        code = secrets.token_urlsafe(32)
        db.add(SignInFlow(digest=sha256(code.encode()).hexdigest(),
                          payload={"user_id": identity.user_id, "browser": payload["browser"]},
                          expires_at=datetime.now(timezone.utc) + timedelta(minutes=1)))
        audit(db, identity.user_id, "auth.microsoft_signed_in")
        db.commit()
    origin = config["ENTRA_REDIRECT_URI"].removesuffix("/api/auth/entra/callback")
    response = RedirectResponse(f"{origin}/#entra_code={code}", status_code=303)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@router.post("/exchange")
def exchange(request: Request, payload: dict):
    code = payload.get("code")
    if not isinstance(code, str) or not 20 <= len(code) <= 100:
        raise HTTPException(400, "Invalid sign-in code.")
    with SessionLocal() as db:
        record = db.get(SignInFlow, sha256(code.encode()).hexdigest())
        browser = request.cookies.get(COOKIE, "")
        if record is None or not browser or not secrets.compare_digest(record.payload["browser"], sha256(browser.encode()).hexdigest()):
            raise HTTPException(400, "Microsoft sign-in browser verification failed.")
        context = consume(db, code)
        user = db.get(User, context.get("user_id"))
        if user is None:
            raise HTTPException(401, "Account unavailable.")
        return _issue_session_response(db, user)
