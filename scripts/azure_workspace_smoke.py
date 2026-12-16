"""Run a disposable workflow through the running app without logging tokens or data."""

import glob
import json
import os
from pathlib import Path
import re
import secrets
import sys
from uuid import uuid4


def error_summary(exc):
    details = {"type": type(exc).__name__}
    status = getattr(exc, "status_code", None) or getattr(getattr(exc, "response", None), "status_code", None)
    if isinstance(status, int):
        details["status"] = status
    code = getattr(exc, "error_code", None)
    if isinstance(code, str) and re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,64}", code):
        details["code"] = code
    return details


def main():
    report = {"success": False, "verified": []}
    headers = None
    client = None
    checks = []
    user_id = None
    trace_id = None
    stage = "Locate running app"
    try:
        available = [os.getenv("APP_PATH", ""), "/home/site/wwwroot", *glob.glob("/tmp/*")]
        root = next(root for root in available if root and (Path(root) / "backend/app/services/dataset_storage.py").is_file())
        sys.path[:0] = [root, *glob.glob(f"{root}/antenv/lib/python*/site-packages")]
        import httpx
        import pyotp
        from backend.app.services.dataset_storage import _container, configured_container

        stage = "Authenticate Web App identity to private container"
        url = configured_container()
        if not url:
            raise RuntimeError("Blob configuration missing")
        container = _container(url)
        container.get_container_properties()
        report["verified"].append("Web App managed identity reached the configured container")

        stage = "Register disposable account"
        client = httpx.Client(base_url="http://127.0.0.1:8000", timeout=35)
        password = secrets.token_urlsafe(24)
        signup = client.post("/api/auth/register", json={
            "email": f"workspace-smoke-{uuid4().hex}@example.invalid",
            "full_name": "Workspace Deployment Smoke Test",
            "password": password,
        }).raise_for_status().json()
        stage = "Complete disposable account MFA"
        auth = client.post("/api/auth/mfa/verify-setup", json={
            "mfa_token": signup["mfa_token"],
            "code": pyotp.TOTP(signup["manual_secret"]).now(),
        }).raise_for_status().json()
        headers = {"Authorization": f"Bearer {auth['access_token']}", "x-session-id": auth["session_id"]}
        user_id = auth["user"]["id"]

        stage = "Upload and verify two Blob-backed versions"
        versions = []
        for sales in (100, 200):
            uploaded = client.post("/api/datasets/upload", headers=headers, files={
                "file": ("workspace-smoke.csv", f"Order Date,Sales\n2026-01-01,{sales}\n2026-02-01,50\n", "text/csv"),
            }).raise_for_status().json()
            versions.append(uploaded)
            blob = container.get_blob_client(f"workspace/{user_id}/{uploaded['dataset_id']}.parquet")
            checks.append(blob)
            assert blob.download_blob(offset=0, length=4).readall() == b"PAR1"
        assert [version["version"] for version in versions] == [1, 2]
        active = client.get("/api/datasets/active", headers=headers).raise_for_status().json()
        assert active["dataset_id"] == versions[1]["dataset_id"]
        report["verified"].append("Both uploaded versions were readable in Blob Storage")

        stage = "Analyze the original version and verify saved evidence"
        answer = client.post("/api/analysis/ask", headers=headers, json={
            "question": "total sales", "thread_id": str(uuid4()), "dataset_id": versions[0]["dataset_id"],
        }).raise_for_status().json()
        trace_id = answer.get("trace_id")
        assert answer["verified_table"] == [{"total_sales": 150}]
        assert answer["analysis_evidence"]["source"]["version"] == 1
        saved = client.get("/api/conversations", headers=headers).raise_for_status().json()["conversations"]
        assert saved[0]["response"]["analysis_evidence"] == answer["analysis_evidence"]
        report["verified"].append("DuckDB read version 1 and the conversation saved its evidence")
        report["success"] = True
    except Exception as exc:
        report["failure"] = {"stage": stage, **error_summary(exc)}
    finally:
        if headers and client:
            try:
                client.request("DELETE", "/api/auth/me", headers=headers, json={"password": password}).raise_for_status()
                assert not any(blob.exists() for blob in checks)
                if trace_id:
                    from backend.app.core.database import AssuranceRecord, SessionLocal
                    with SessionLocal() as db:
                        db.query(AssuranceRecord).filter_by(user_id=user_id, trace_id=trace_id).delete()
                        db.commit()
                report["verified"].append("Disposable account and sample blobs were removed")
            except Exception as exc:
                report["success"] = False
                report["cleanup_failure"] = error_summary(exc)
        if client:
            client.close()
    print(json.dumps(report))


if __name__ == "__main__":
    main()
