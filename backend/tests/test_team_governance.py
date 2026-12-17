from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.app.api import entra, export, teams
from backend.app.core import database, session_store
from backend.tests.test_dataset_workspaces import workspace_app


def test_team_sharing_revocation_and_audits_enforce_current_membership(workspace_app, monkeypatch):
    client, identity, _ = workspace_app
    client.app.include_router(teams.router)
    client.app.include_router(export.router)
    monkeypatch.setattr(teams, "SessionLocal", session_store.SessionLocal)
    monkeypatch.setattr(export, "SessionLocal", session_store.SessionLocal)
    with session_store.SessionLocal() as db:
        db.add(database.User(email="third@example.invalid", full_name="Outsider", password_hash="unused"))
        db.commit()
    headers = {"x-session-id": "first-login"}
    team = client.post("/api/teams", json={"name": "Finance"}).json()["id"]
    assert client.delete(f"/api/teams/{team}/members/1").status_code == 409
    invitation = client.post(f"/api/teams/{team}/invites", json={"role": "viewer"}).json()["code"]
    source = client.post("/api/datasets/upload", headers=headers, files={
        "file": ("private.csv", "Sales\n100\n50\n", "text/csv"),
    }).json()["dataset_id"]
    answer = client.post("/api/analysis/ask", headers=headers, json={
        "question": "total sales", "dataset_id": source, "thread_id": str(uuid4()),
    }).json()
    trace_id = answer["trace_id"]
    assert client.post(f"/api/teams/{team}/shares", json={"kind": "dataset", "resource_id": source}).status_code == 200
    assert client.post(f"/api/teams/{team}/shares", json={"kind": "report", "resource_id": trace_id}).status_code == 200

    identity.update(user_id=2, session_id="second-login")
    viewer_headers = {"x-session-id": "second-login"}
    assert client.get("/api/datasets/list", headers=viewer_headers).json()["datasets"] == []
    assert client.post("/api/teams/join", json={"code": invitation}).status_code == 200
    assert client.post("/api/teams/join", json={"code": invitation}).status_code == 400
    assert len(client.get("/api/datasets/list", headers=viewer_headers).json()["datasets"]) == 1
    assert client.post("/api/analysis/ask", headers=viewer_headers, json={"question": "total sales", "dataset_id": source}).status_code == 403
    assert client.get(f"/api/teams/{team}/audit").status_code == 403
    assert client.post(f"/api/teams/{team}/invites", json={"role": "admin"}).status_code == 403
    assert client.delete(f"/api/datasets/{source}", headers=viewer_headers).status_code == 404
    report = client.post("/api/export/json", json={"trace_id": trace_id})
    assert report.status_code == 200
    assert "150" in report.text

    identity.update(user_id=3, session_id="outsider")
    assert client.get(f"/api/teams/{team}").status_code == 404
    assert client.post("/api/export/json", json={"trace_id": trace_id}).status_code == 404
    identity.update(user_id=1, session_id="first-login")
    assert client.patch(f"/api/teams/{team}/members/2", json={"role": "analyst"}).status_code == 200
    identity.update(user_id=2, session_id="second-login")
    assert client.post("/api/analysis/ask", headers=viewer_headers, json={
        "question": "total sales", "dataset_id": source,
    }).json()["verified_table"] == [{"total_sales": 150}]
    identity.update(user_id=1, session_id="first-login")
    assert client.delete(f"/api/teams/{team}/members/2").status_code == 200
    identity.update(user_id=2, session_id="second-login")
    assert client.get("/api/datasets/list", headers=viewer_headers).json()["datasets"] == []
    assert client.post("/api/export/json", json={"trace_id": trace_id}).status_code == 404
    identity.update(user_id=1, session_id="first-login")
    actions = {row["action"] for row in client.get(f"/api/teams/{team}/audit").json()}
    assert {"resource.shared", "report.export_requested", "membership.changed", "membership.removed", "dataset.analyzed"} <= actions
    activity = client.get("/api/teams/activity").json()
    assert any(row["action"] == "dataset.uploaded" for row in activity)


def test_microsoft_sign_in_binds_browser_and_consumes_each_code_once(workspace_app, monkeypatch):
    _, _, _ = workspace_app
    monkeypatch.setattr(entra, "SessionLocal", session_store.SessionLocal)
    tenant, object_id = str(uuid4()), str(uuid4())
    for key, value in {
        "ENTRA_TENANT_ID": tenant, "ENTRA_CLIENT_ID": str(uuid4()), "ENTRA_CLIENT_SECRET": "test-secret",
        "ENTRA_REDIRECT_URI": "https://analyst.example/api/auth/entra/callback",
    }.items():
        monkeypatch.setenv(key, value)

    class Microsoft:
        def initiate_auth_code_flow(self, **kwargs):
            return {"state": "one-time-state", "auth_uri": "https://login.microsoftonline.com/test", "nonce": "nonce"}

        def acquire_token_by_auth_code_flow(self, flow, response):
            assert flow["nonce"] == "nonce"
            return {"id_token_claims": {"tid": tenant, "oid": object_id, "name": "Microsoft User",
                                       "email": "owner@example.invalid"}}

    monkeypatch.setattr(entra, "msal_client", lambda _: Microsoft())
    app = FastAPI()
    app.include_router(entra.router)
    with TestClient(app, base_url="https://analyst.example") as browser:
        assert browser.get("/api/auth/entra/start", follow_redirects=False).status_code == 303
        with TestClient(app, base_url="https://analyst.example") as wrong_browser:
            assert wrong_browser.get("/api/auth/entra/callback?state=one-time-state&code=test").status_code == 400
        response = browser.get("/api/auth/entra/callback?state=one-time-state&code=test", follow_redirects=False)
        assert response.status_code == 303
        code = response.headers["location"].split("entra_code=")[1]
        assert browser.get("/api/auth/entra/callback?state=one-time-state&code=test", follow_redirects=False).status_code == 400
        login = browser.post("/api/auth/entra/exchange", json={"code": code})
        assert login.status_code == 200
        assert login.json()["user"]["id"] != 1
        assert browser.post("/api/auth/entra/exchange", json={"code": code}).status_code == 400
    with session_store.SessionLocal() as db:
        identity = db.get(database.EntraIdentity, (tenant, object_id))
        assert identity is not None
        assert identity.user_id != 1
