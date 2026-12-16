from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi import APIRouter, Depends, File, Header, HTTPException, UploadFile
from starlette.concurrency import run_in_threadpool

from backend.app.core.guardrails import validate_upload_file
from backend.app.core.session_store import session_manager
from backend.app.services.ingestion import ingest_dataset
from backend.app.core.security import get_current_user

router = APIRouter(prefix="/api/datasets", tags=["Datasets"])


def _require_own_session(x_session_id: str, current_user: dict) -> None:
    if x_session_id != current_user["session_id"]:
        raise HTTPException(status_code=403, detail="This dataset session does not belong to the authenticated user session.")


@router.post("/upload")
async def upload_dataset(
    file: UploadFile = File(...),
    x_session_id: str = Header(default="default_user"),
    current_user: dict = Depends(get_current_user),
):
    _require_own_session(x_session_id, current_user)
    content = await file.read()
    is_safe, reason = validate_upload_file(file.filename or "", len(content))
    if not is_safe:
        raise HTTPException(status_code=400, detail=reason)
    await file.seek(0)

    with TemporaryDirectory(prefix="analyst-upload-") as directory:
        dataset_meta = await ingest_dataset(file, directory=Path(directory))
        saved = await run_in_threadpool(session_manager.save_dataset, current_user["user_id"], dataset_meta)

    return {
        "message": "Dataset saved to your workspace.",
        **saved,
        "pii_columns_detected": saved["pii_columns"],
    }


@router.get("/list")
def list_session_datasets(x_session_id: str = Header(default="default_user"), current_user: dict = Depends(get_current_user)):
    _require_own_session(x_session_id, current_user)
    return session_manager.list_datasets(current_user["user_id"])


@router.get("/active")
def get_active_dataset(x_session_id: str = Header(default="default_user"), current_user: dict = Depends(get_current_user)):
    _require_own_session(x_session_id, current_user)
    active = session_manager.get_active_dataset(current_user["user_id"])
    if not active:
        raise HTTPException(status_code=404, detail="No active dataset in your workspace.")
    return {key: active[key] for key in ("dataset_id", "filename", "version", "loaded_at", "pii_columns", "profile")}


@router.post("/select/{dataset_id}")
def select_active_dataset(
    dataset_id: str,
    x_session_id: str = Header(default="default_user"),
    current_user: dict = Depends(get_current_user),
):
    _require_own_session(x_session_id, current_user)
    selected = session_manager.select_dataset(current_user["user_id"], dataset_id)
    if not selected:
        raise HTTPException(status_code=404, detail="Dataset version not found in your workspace.")
    return selected


@router.delete("/{dataset_id}")
def delete_dataset(
    dataset_id: str,
    x_session_id: str = Header(default="default_user"),
    current_user: dict = Depends(get_current_user),
):
    _require_own_session(x_session_id, current_user)
    result = session_manager.remove_dataset(current_user["user_id"], dataset_id)
    if not result["removed"]:
        raise HTTPException(status_code=404, detail="Dataset version not found in your workspace.")
    return result


@router.post("/logout")
def logout_and_clear(
    save_to_history: bool = False,
    x_session_id: str = Header(default="default_user"),
    current_user: dict = Depends(get_current_user),
):
    _require_own_session(x_session_id, current_user)
    return session_manager.logout_session(current_user["user_id"], x_session_id, save_to_history=save_to_history)


@router.get("/history")
def get_session_history(x_session_id: str = Header(default="default_user"), current_user: dict = Depends(get_current_user)):
    _require_own_session(x_session_id, current_user)
    return {"history": session_manager.get_history(current_user["user_id"])}
