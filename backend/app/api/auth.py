import uuid
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field

from backend.app.core.database import AgentTrace, Conversation, EntraIdentity, OrganizationMember, OrganizationShare, LLMCallLog, SessionHistory, SessionLocal, User, UserSession
from backend.app.core.security import (
    build_qr_data_uri,
    create_access_token,
    create_mfa_challenge_token,
    decode_token,
    generate_backup_codes,
    generate_totp_secret,
    get_current_user,
    hash_secret,
    verify_secret,
    verify_totp_code,
)

router = APIRouter(prefix="/api/auth", tags=["Auth & MFA"])


class RegisterRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    full_name: str = Field(..., min_length=2, max_length=100)
    email: str = Field(..., min_length=5, max_length=255)
    password: str = Field(..., min_length=8, max_length=128)


class LoginRequest(BaseModel):
    email: str
    password: str


class VerifyMfaRequest(BaseModel):
    mfa_token: str
    code: str


class ProfileUpdateRequest(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=100)


class PasswordChangeRequest(BaseModel):
    current_password: str = Field(..., min_length=1, max_length=128)
    new_password: str = Field(..., min_length=8, max_length=128)


class PasswordConfirmRequest(BaseModel):
    password: str = Field(..., min_length=1, max_length=128)


def _issue_session_response(db, user: User) -> dict:
    session_id = f"sess_{user.id}_{uuid.uuid4().hex[:12]}"
    db.add(UserSession(session_id=session_id, user_id=user.id, is_active=True))
    db.commit()
    token = create_access_token(user, session_id)
    return {
        "access_token": token,
        "token_type": "bearer",
        "session_id": session_id,
        "user": {
            "id": user.id,
            "full_name": user.full_name,
            "email": user.email,
            "role": user.role,
            "mfa_enabled": user.mfa_enabled,
        },
    }


@router.post("/register")
def register_user(payload: RegisterRequest):
    db = SessionLocal()
    try:
        email = payload.email.strip().lower()
        if email.endswith(".entra.invalid"):
            raise HTTPException(400, detail="Use Microsoft sign-in for Microsoft identities.")
        if db.query(User).filter(User.email == email).first():
            raise HTTPException(status_code=400, detail="An account with this email already exists.")

        secret = generate_totp_secret()
        plain_backup_codes, hashed_backup_codes = generate_backup_codes(5)

        user = User(
            email=email,
            full_name=payload.full_name.strip(),
            password_hash=hash_secret(payload.password),
            role="user",
            totp_secret=secret,
            mfa_enabled=False,
            backup_codes_hashes=hashed_backup_codes,
        )
        db.add(user)
        db.commit()
        db.refresh(user)

        return {
            "message": "Account created. Scan the QR code in Microsoft Authenticator and enter the 6-digit code.",
            "mfa_token": create_mfa_challenge_token(user.id),
            "qr_code_data_uri": build_qr_data_uri(user.email, secret),
            "manual_secret": secret,
            "backup_codes": plain_backup_codes,
            "role": user.role,
        }
    finally:
        db.close()


@router.post("/mfa/verify-setup")
def verify_mfa_setup(payload: VerifyMfaRequest):
    decoded = decode_token(payload.mfa_token)
    if decoded.get("type") != "mfa_challenge":
        raise HTTPException(status_code=401, detail="Invalid MFA setup token.")

    db = SessionLocal()
    try:
        user = db.query(User).filter(User.id == int(decoded["sub"])).first()
        if not user or not user.totp_secret:
            raise HTTPException(status_code=404, detail="User not found.")

        if not verify_totp_code(user.totp_secret, payload.code):
            raise HTTPException(status_code=400, detail="Invalid 6-digit Microsoft Authenticator code.")

        user.mfa_enabled = True
        db.commit()
        return _issue_session_response(db, user)
    finally:
        db.close()


@router.post("/login")
def login_user(payload: LoginRequest):
    db = SessionLocal()
    try:
        email = payload.email.strip().lower()
        user = db.query(User).filter(User.email == email).first()
        if not user or not verify_secret(payload.password, user.password_hash):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password.")

        if not user.mfa_enabled:
            # Force completing Microsoft Authenticator enrollment
            if not user.totp_secret:
                user.totp_secret = generate_totp_secret()
                db.commit()
            return {
                "mfa_setup_required": True,
                "mfa_token": create_mfa_challenge_token(user.id),
                "qr_code_data_uri": build_qr_data_uri(user.email, user.totp_secret),
                "manual_secret": user.totp_secret,
            }

        return {
            "mfa_required": True,
            "mfa_token": create_mfa_challenge_token(user.id),
            "message": "Enter the 6-digit code from Microsoft Authenticator.",
        }
    finally:
        db.close()


@router.post("/mfa/login")
def complete_mfa_login(payload: VerifyMfaRequest):
    decoded = decode_token(payload.mfa_token)
    if decoded.get("type") != "mfa_challenge":
        raise HTTPException(status_code=401, detail="Invalid MFA challenge token.")

    db = SessionLocal()
    try:
        user = db.query(User).filter(User.id == int(decoded["sub"])).first()
        if not user or not user.totp_secret:
            raise HTTPException(status_code=404, detail="User not found.")

        # 1. Try 6-digit Microsoft Authenticator TOTP code
        if verify_totp_code(user.totp_secret, payload.code):
            return _issue_session_response(db, user)

        # 2. Fallback: check one-time backup recovery codes
        remaining_hashes = list(user.backup_codes_hashes or [])
        for idx, h in enumerate(remaining_hashes):
            if verify_secret(payload.code.strip().upper(), h):
                remaining_hashes.pop(idx)
                user.backup_codes_hashes = remaining_hashes
                db.commit()
                return _issue_session_response(db, user)

        raise HTTPException(status_code=401, detail="Invalid authenticator or backup code.")
    finally:
        db.close()


@router.get("/me")
def get_me(current_user: dict = Depends(get_current_user)):
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.id == current_user["user_id"]).first()
        if not user:
            raise HTTPException(status_code=404, detail="User not found.")
        return {"id": user.id, "full_name": user.full_name, "email": user.email,
                "role": user.role, "mfa_enabled": user.mfa_enabled,
                "recovery_codes_remaining": len(user.backup_codes_hashes or [])}
    finally:
        db.close()


@router.patch("/me")
def update_profile(payload: ProfileUpdateRequest, current_user: dict = Depends(get_current_user)):
    full_name = payload.full_name.strip()
    if len(full_name) < 2:
        raise HTTPException(status_code=422, detail="Name must contain at least 2 non-space characters.")
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.id == current_user["user_id"]).first()
        if not user:
            raise HTTPException(status_code=404, detail="User not found.")
        user.full_name = full_name
        db.commit()
        return {"id": user.id, "full_name": user.full_name, "email": user.email,
                "role": user.role, "mfa_enabled": user.mfa_enabled,
                "recovery_codes_remaining": len(user.backup_codes_hashes or [])}
    finally:
        db.close()


@router.post("/me/change-password")
def change_password(payload: PasswordChangeRequest, current_user: dict = Depends(get_current_user)):
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.id == current_user["user_id"]).first()
        if not user or not verify_secret(payload.current_password, user.password_hash):
            raise HTTPException(status_code=400, detail="Current password is incorrect.")
        if payload.current_password == payload.new_password:
            raise HTTPException(status_code=400, detail="Choose a different password.")
        user.password_hash = hash_secret(payload.new_password)
        db.query(UserSession).filter(UserSession.user_id == user.id,
            UserSession.session_id != current_user["session_id"]).update({"is_active": False}, synchronize_session=False)
        db.commit()
        return {"status": "password_changed"}
    finally:
        db.close()


@router.delete("/me")
def delete_account(payload: PasswordConfirmRequest, current_user: dict = Depends(get_current_user)):
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.id == current_user["user_id"]).first()
        if not user or not verify_secret(payload.password, user.password_hash):
            raise HTTPException(status_code=400, detail="Password confirmation failed.")
        session_ids = [s.session_id for s in db.query(UserSession).filter(UserSession.user_id == user.id).all()]
        memberships = db.query(OrganizationMember).filter_by(user_id=user.id).all()
        from backend.app.api.teams import lock_team
        for team_id in sorted(entry.organization_id for entry in memberships):
            lock_team(db, team_id)
        for entry in memberships:
            if entry.role == "admin" and db.query(OrganizationMember).filter_by(organization_id=entry.organization_id, role="admin").count() <= 1:
                raise HTTPException(409, "Transfer organization administration before deleting your account.")
        from backend.app.core.session_store import session_manager
        session_manager.delete_account_workspace(db, user.id, session_ids)
        traces = db.query(AgentTrace).filter(AgentTrace.session_id.in_(session_ids)).all() if session_ids else []
        trace_ids = [t.trace_id for t in traces]
        if trace_ids:
            db.query(LLMCallLog).filter(LLMCallLog.trace_id.in_(trace_ids)).delete(synchronize_session=False)
            db.query(AgentTrace).filter(AgentTrace.session_id.in_(session_ids)).delete(synchronize_session=False)
        if session_ids:
            db.query(SessionHistory).filter(SessionHistory.session_id.in_(session_ids)).delete(synchronize_session=False)
        db.query(UserSession).filter(UserSession.user_id == user.id).delete(synchronize_session=False)
        db.query(Conversation).filter(Conversation.user_id == user.id).delete(synchronize_session=False)
        db.query(OrganizationMember).filter_by(user_id=user.id).delete()
        db.query(OrganizationShare).filter_by(shared_by=user.id).delete()
        db.query(EntraIdentity).filter_by(user_id=user.id).delete()
        db.delete(user)
        db.commit()
        return {"status": "account_deleted"}
    finally:
        db.close()


@router.post("/logout-all")
def logout_all_devices(current_user: dict = Depends(get_current_user)):
    db = SessionLocal()
    try:
        db.query(UserSession).filter(UserSession.user_id == current_user["user_id"]).update({"is_active": False})
        db.commit()
        return {"status": "all_sessions_revoked"}
    finally:
        db.close()


@router.post("/logout")
def logout_current_session(current_user: dict = Depends(get_current_user)):
    db = SessionLocal()
    try:
        updated = db.query(UserSession).filter(
            UserSession.user_id == current_user["user_id"],
            UserSession.session_id == current_user["session_id"],
            UserSession.is_active == True,
        ).update({"is_active": False}, synchronize_session=False)
        db.commit()
        if not updated:
            raise HTTPException(status_code=401, detail="Session is already revoked.")
        return {"status": "session_revoked"}
    finally:
        db.close()


@router.get("/sessions")
def list_active_sessions(current_user: dict = Depends(get_current_user)):
    db = SessionLocal()
    try:
        rows = db.query(UserSession).filter(
            UserSession.user_id == current_user["user_id"],
            UserSession.is_active == True,
        ).order_by(UserSession.created_at.desc()).all()
        return {"sessions": [{
            "session_id": row.session_id,
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "current": row.session_id == current_user["session_id"],
        } for row in rows]}
    finally:
        db.close()


@router.delete("/sessions/{session_id}")
def revoke_session(session_id: str, current_user: dict = Depends(get_current_user)):
    if session_id == current_user["session_id"]:
        raise HTTPException(status_code=400, detail="Use sign out to revoke the current session.")
    db = SessionLocal()
    try:
        row = db.query(UserSession).filter(
            UserSession.session_id == session_id,
            UserSession.user_id == current_user["user_id"],
            UserSession.is_active == True,
        ).first()
        if not row:
            raise HTTPException(status_code=404, detail="Active session not found.")
        row.is_active = False
        db.commit()
        return {"status": "session_revoked"}
    finally:
        db.close()
