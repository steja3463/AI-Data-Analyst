from datetime import timezone
from hashlib import sha256
import logging
from pathlib import Path

from fastapi import HTTPException
from sqlalchemy import update

from backend.app.core.database import (
    DatasetVersionCounter, DatasetWorkspace, SessionHistory, SessionLocal,
    User, UserSession, WorkspaceDataset,
)
from backend.app.services.dataset_storage import configured_container, delete_dataset_file, store_dataset
from backend.app.core.team_access import audit, dataset_query


log = logging.getLogger(__name__)


def dataset_payload(row: WorkspaceDataset) -> dict:
    timestamp = row.created_at
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=timezone.utc)
    return {
        "dataset_id": row.id, "filename": row.filename, "version": row.version,
        "profile": row.profile, "pii_columns": row.pii_columns,
        "loaded_at": timestamp.isoformat(),
    }


class SessionManager:
    """Persist the workspace and keep temporary context for callers without a saved thread."""

    def __init__(self):
        self._session_context: dict[str, dict[str, dict]] = {}

    def transient_context(self, session_id: str, dataset_id: str) -> dict:
        return self._session_context.setdefault(session_id, {}).setdefault(dataset_id, {})

    @staticmethod
    def lock_user(db, user_id: int) -> None:
        # Serialize uploads, selection and removal even when SQLite is used locally.
        if not db.execute(update(User).where(User.id == user_id).values(id=User.id)).rowcount:
            raise HTTPException(404, "Workspace account not found.")

    @staticmethod
    def _datasets(db, user_id: int):
        return db.query(WorkspaceDataset).filter_by(user_id=user_id)

    @staticmethod
    def _workspace(db, user_id: int) -> DatasetWorkspace:
        workspace = db.get(DatasetWorkspace, user_id)
        if workspace is None:
            workspace = DatasetWorkspace(user_id=user_id)
            db.add(workspace)
        return workspace

    def save_dataset(self, user_id: int, metadata: dict) -> dict:
        filename = metadata["filename"][:255]
        filename_key = sha256(filename.strip().casefold().encode()).hexdigest()
        container = configured_container()
        dataset_id = metadata["dataset_id"]
        with SessionLocal() as db:
            self.lock_user(db, user_id)
            workspace = self._workspace(db, user_id)
            latest = self._datasets(db, user_id).filter_by(filename_key=filename_key).order_by(WorkspaceDataset.version.desc()).first()
            counter = db.get(DatasetVersionCounter, (user_id, filename_key))
            if latest and counter and latest.version == counter.last_version and latest.content_hash == metadata["content_hash"]:
                workspace.active_dataset_id = latest.id
                result = dataset_payload(latest)
                audit(db, user_id, "dataset.upload_reused", latest.id, version=latest.version)
                db.commit()
                return result

            if counter is None:
                counter = DatasetVersionCounter(user_id=user_id, filename_key=filename_key, last_version=0)
                db.add(counter)
            counter.last_version += 1
            row = WorkspaceDataset(
                id=dataset_id, user_id=user_id, filename_key=filename_key, filename=filename,
                version=counter.last_version, content_hash=metadata["content_hash"], container_url=container,
                profile=metadata["profile"], pii_columns=metadata["pii_columns"],
                upload_guardrail_checks=metadata["upload_guardrail_checks"],
                formula_cells_sanitized=metadata["formula_cells_sanitized"],
            )
            db.add(row)
            workspace.active_dataset_id = dataset_id
            db.flush()
            result = dataset_payload(row)
            audit(db, user_id, "dataset.uploaded", dataset_id, version=row.version)
            try:
                store_dataset(user_id, dataset_id, container, Path(metadata["parquet_path"]))
                db.commit()
            except Exception:
                db.rollback()
                try:
                    with SessionLocal() as check:
                        if check.get(WorkspaceDataset, dataset_id) is None:
                            delete_dataset_file(user_id, dataset_id, container)
                except Exception:
                    log.warning("Could not confirm cleanup for uncommitted dataset %s", dataset_id)
                raise
            return result

    def list_datasets(self, user_id: int) -> dict:
        with SessionLocal() as db:
            workspace = db.get(DatasetWorkspace, user_id)
            active_id = workspace.active_dataset_id if workspace else None
            rows = dataset_query(db, user_id).order_by(WorkspaceDataset.created_at.desc(), WorkspaceDataset.id.desc()).all()
            return {
                "active_dataset_id": active_id if any(row.id == active_id for row in rows) else None,
                "datasets": [{**dataset_payload(row), "is_active": row.id == active_id, "owned": row.user_id == user_id} for row in rows],
            }

    def get_active_dataset(self, user_id: int, dataset_id: str | None = None) -> dict | None:
        with SessionLocal() as db:
            if dataset_id is None:
                workspace = db.get(DatasetWorkspace, user_id)
                dataset_id = workspace.active_dataset_id if workspace else None
            row = dataset_query(db, user_id).filter(WorkspaceDataset.id == dataset_id).first() if dataset_id else None
            if row is None:
                return None
            return {
                **dataset_payload(row), "user_id": row.user_id, "content_hash": row.content_hash,
                "container_url": row.container_url, "upload_guardrail_checks": row.upload_guardrail_checks,
                "formula_cells_sanitized": row.formula_cells_sanitized,
            }

    def select_dataset(self, user_id: int, dataset_id: str) -> dict | None:
        with SessionLocal() as db:
            self.lock_user(db, user_id)
            row = dataset_query(db, user_id).filter(WorkspaceDataset.id == dataset_id).first()
            if row is None:
                return None
            self._workspace(db, user_id).active_dataset_id = row.id
            result = dataset_payload(row)
            db.commit()
            return result

    def remove_dataset(self, user_id: int, dataset_id: str) -> dict:
        with SessionLocal() as db:
            self.lock_user(db, user_id)
            query = self._datasets(db, user_id)
            row = query.filter_by(id=dataset_id).first()
            if row is None:
                return {"removed": False}
            workspace = self._workspace(db, user_id)
            if workspace.active_dataset_id == dataset_id:
                active = query.filter(WorkspaceDataset.id != dataset_id).order_by(WorkspaceDataset.created_at.desc(), WorkspaceDataset.id.desc()).first()
                workspace.active_dataset_id = active.id if active else None
            else:
                active = query.filter_by(id=workspace.active_dataset_id).first()
            delete_dataset_file(user_id, dataset_id, row.container_url)
            audit(db, user_id, "dataset.deleted", dataset_id, version=row.version)
            db.delete(row)
            result = {"removed": True, "removed_dataset_id": dataset_id, "active_dataset": dataset_payload(active) if active else None}
            db.commit()
            return result

    def logout_session(self, user_id: int, session_id: str, save_to_history: bool = False) -> dict:
        context = self._session_context.pop(session_id, {})
        if save_to_history:
            with SessionLocal() as db:
                self.lock_user(db, user_id)
                workspace = db.get(DatasetWorkspace, user_id)
                row = self._datasets(db, user_id).filter_by(id=workspace.active_dataset_id).first() if workspace else None
                if row and not db.query(SessionHistory).filter_by(session_id=session_id, dataset_id=row.id).first():
                    narrative = context.get(row.id, {}).get("last_narrative") or {}
                    db.add(SessionHistory(
                        session_id=session_id, dataset_id=row.id, filename=row.filename,
                        summary_profile=row.profile.get("summary", {}), executive_summary=narrative.get("executive_summary"),
                    ))
                    db.commit()
                    return {"status": "logged_out_and_archived", "archived_count": 1}
        return {"status": "workspace_saved"}

    def get_history(self, user_id: int) -> list[dict]:
        with SessionLocal() as db:
            owned_sessions = db.query(UserSession.session_id).filter_by(user_id=user_id)
            records = db.query(SessionHistory).filter(SessionHistory.session_id.in_(owned_sessions.statement)).order_by(SessionHistory.archived_at.desc()).limit(25).all()
            return [{
                "dataset_id": row.dataset_id, "filename": row.filename, "summary_profile": row.summary_profile,
                "executive_summary": row.executive_summary, "created_at": row.archived_at.isoformat() if row.archived_at else None,
            } for row in records]

    def delete_account_workspace(self, db, user_id: int, session_ids: list[str]) -> None:
        self.lock_user(db, user_id)
        for row in self._datasets(db, user_id).all():
            delete_dataset_file(user_id, row.id, row.container_url)
            db.delete(row)
        db.query(DatasetVersionCounter).filter_by(user_id=user_id).delete()
        db.query(DatasetWorkspace).filter_by(user_id=user_id).delete()
        for session_id in session_ids:
            self._session_context.pop(session_id, None)


session_manager = SessionManager()
