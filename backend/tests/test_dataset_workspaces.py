from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.api import analysis, conversations, datasets
from backend.app.core import database, observability, session_store, trust_assurance, team_access
from backend.app.core.security import get_current_user
from backend.app.services import dataset_storage


@pytest.fixture
def workspace_app(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{(tmp_path / 'workspace.db').as_posix()}")
    database.Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine)
    with sessions() as db:
        for email in ("owner@example.invalid", "other@example.invalid"):
            db.add(database.User(email=email, full_name="Test User", password_hash="unused"))
        db.commit()
    for module in (conversations, observability, session_store, trust_assurance, team_access):
        monkeypatch.setattr(module, "SessionLocal", sessions)
    monkeypatch.setattr(observability, "get_langfuse_client", lambda: None)
    monkeypatch.setattr(dataset_storage, "STORAGE_DIR", tmp_path / "objects")
    monkeypatch.delenv("DATASET_BLOB_CONTAINER_URL", raising=False)
    identity = {"user_id": 1, "session_id": "first-login"}
    app = FastAPI()
    for router in (analysis.router, conversations.router, datasets.router):
        app.include_router(router)
    app.dependency_overrides[get_current_user] = lambda: identity.copy()

    def restart():
        manager = session_store.SessionManager()
        monkeypatch.setattr(analysis, "session_manager", manager)
        monkeypatch.setattr(datasets, "session_manager", manager)

    restart()
    with TestClient(app) as client:
        yield client, identity, restart
    engine.dispose()


def test_workspace_survives_new_worker_and_evidence_stays_on_original_version(workspace_app):
    client, identity, restart = workspace_app

    def upload(sales):
        return client.post("/api/datasets/upload", headers={"x-session-id": identity["session_id"]},
                           files={"file": ("Sales.csv", f"Order Date,Sales\n2025-01-01,{sales}\n2025-02-01,50\n", "text/csv")})

    def ask(source: str, thread: str):
        return client.post("/api/analysis/ask", headers={"x-session-id": identity["session_id"]},
                           json={"question": "total sales", "thread_id": thread, "dataset_id": source})

    first = upload(100).json()
    assert first["version"] == 1
    assert upload(100).json()["dataset_id"] == first["dataset_id"]
    thread = str(uuid4())
    result = ask(first["dataset_id"], thread)
    assert result.status_code == 200, result.text
    evidence = result.json()["analysis_evidence"]
    assert evidence["source"]["version"] == 1
    assert evidence["source"]["date_coverage"]["start"] == "2025-01-01"
    assert evidence["queries"][0]["metrics"] == [{"label": "total_sales", "expression": 'SUM("Sales")'}]
    assert result.json()["verified_table"] == [{"total_sales": 150}]
    second = upload(900).json()
    assert second["version"] == 2

    restart()
    identity["session_id"] = "second-login"
    headers = {"x-session-id": "second-login"}
    catalog = client.get("/api/datasets/list", headers=headers).json()
    assert catalog["active_dataset_id"] == second["dataset_id"]
    assert {row["version"] for row in catalog["datasets"]} == {1, 2}
    assert ask(first["dataset_id"], thread).json()["verified_table"] == [{"total_sales": 150}]
    assert client.get("/api/conversations").json()["conversations"][0]["response"]["analysis_evidence"] == evidence

    identity.update(user_id=2, session_id="other-login")
    other_headers = {"x-session-id": "other-login"}
    assert client.get("/api/datasets/list", headers=other_headers).json()["datasets"] == []
    assert ask(first["dataset_id"], thread).status_code == 404
    assert client.delete(f"/api/datasets/{first['dataset_id']}", headers=other_headers).status_code == 404
    identity.update(user_id=1, session_id="second-login")
    removed = client.delete(f"/api/datasets/{second['dataset_id']}", headers=headers).json()
    assert removed["active_dataset"]["dataset_id"] == first["dataset_id"]
    assert upload(900).json()["version"] == 3
    assert client.post("/api/datasets/logout", headers=headers).json()["status"] == "workspace_saved"
    assert len(client.get("/api/datasets/list", headers=headers).json()["datasets"]) == 2


def test_blob_adapter_uses_private_object_and_temporary_download(tmp_path, monkeypatch):
    objects = {}

    class Container:
        def upload_blob(self, name, source, *, overwrite):
            assert overwrite is False
            objects[name] = source.read()

        def download_blob(self, name):
            return type("Download", (), {"readinto": lambda _, file: file.write(objects[name])})()

        def delete_blob(self, name, *, delete_snapshots):
            assert delete_snapshots == "include"
            del objects[name]

    container = Container()
    monkeypatch.setattr(dataset_storage, "_container", lambda _: container)
    url = "https://test.blob.core.windows.net/datasets"
    raw = tmp_path / "test.parquet"
    raw.write_bytes(b"example parquet data")
    dataset_storage.store_dataset(7, "ds_example", url, raw)
    assert set(objects) == {"workspace/7/ds_example.parquet"}
    with dataset_storage.dataset_snapshot({"user_id": 7, "dataset_id": "ds_example", "container_url": url}) as path:
        snapshot = Path(path)
        assert snapshot.read_bytes() == raw.read_bytes()
    assert not snapshot.exists()
    dataset_storage.delete_dataset_file(7, "ds_example", url)
    assert not objects


def test_failed_storage_upload_keeps_the_active_version_and_version_sequence(workspace_app, monkeypatch):
    client, _, _ = workspace_app
    headers = {"x-session-id": "first-login"}

    def upload(sales):
        return client.post("/api/datasets/upload", headers=headers,
                           files={"file": ("Sales.csv", f"Sales\n{sales}\n", "text/csv")})

    initial = upload(100).json()
    with monkeypatch.context() as changes:
        def fail_write(*args):
            raise HTTPException(503, "Storage unavailable.")
        changes.setattr(session_store, "store_dataset", fail_write)
        assert upload(200).status_code == 503
    catalog = client.get("/api/datasets/list", headers=headers).json()
    assert catalog["active_dataset_id"] == initial["dataset_id"]
    assert [row["version"] for row in catalog["datasets"]] == [1]
    assert upload(200).json()["version"] == 2
