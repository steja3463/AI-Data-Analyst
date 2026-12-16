from contextlib import contextmanager
from functools import lru_cache
import os
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory
from uuid import uuid4

from fastapi import HTTPException

from backend.app.services.ingestion import STORAGE_DIR


def configured_container() -> str | None:
    url = os.getenv("DATASET_BLOB_CONTAINER_URL", "").strip().rstrip("/")
    if url and not re.fullmatch(r"https://[a-z0-9]{3,24}\.blob\.core\.windows\.net/[a-z0-9][a-z0-9-]{1,61}[a-z0-9]", url):
        raise HTTPException(503, "Dataset Blob Storage needs an Azure HTTPS container URL.")
    return url or None


@lru_cache(maxsize=8)
def _container(url: str):
    from azure.identity import ManagedIdentityCredential
    from azure.storage.blob import ContainerClient

    return ContainerClient.from_container_url(url, credential=ManagedIdentityCredential(),
                                              connection_timeout=5, read_timeout=30, retry_total=2)


def store_dataset(user_id: int, dataset_id: str, container_url: str | None, path: Path) -> None:
    name = f"workspace/{user_id}/{dataset_id}.parquet"
    try:
        if container_url:
            with path.open("rb") as source:
                _container(container_url).upload_blob(name, source, overwrite=False)
        else:
            final = STORAGE_DIR / name
            final.parent.mkdir(parents=True, exist_ok=True)
            staging = final.with_suffix(f".{uuid4().hex}.tmp")
            try:
                shutil.copyfile(path, staging)
                staging.replace(final)
            finally:
                staging.unlink(missing_ok=True)
    except Exception as exc:
        raise HTTPException(503, "Dataset storage could not save this upload. Try again.") from exc


@contextmanager
def dataset_snapshot(active: dict):
    """Open a temporary analysis copy so deleting a version cannot change a query mid-run."""
    name = f"workspace/{active['user_id']}/{active['dataset_id']}.parquet"
    with TemporaryDirectory(prefix="analyst-dataset-") as directory:
        path = Path(directory) / "dataset.parquet"
        try:
            if active.get("container_url"):
                with path.open("wb") as target:
                    _container(active["container_url"]).download_blob(name).readinto(target)
            else:
                shutil.copyfile(STORAGE_DIR / name, path)
        except Exception as exc:
            raise HTTPException(503, "The saved dataset could not be opened. Check storage availability and retry.") from exc
        yield str(path)


def delete_dataset_file(user_id: int, dataset_id: str, container_url: str | None) -> None:
    name = f"workspace/{user_id}/{dataset_id}.parquet"
    try:
        if container_url:
            from azure.core.exceptions import ResourceNotFoundError
            try:
                _container(container_url).delete_blob(name, delete_snapshots="include")
            except ResourceNotFoundError:
                pass
        else:
            (STORAGE_DIR / name).unlink(missing_ok=True)
    except Exception as exc:
        raise HTTPException(503, "Dataset storage could not remove this version. Try again.") from exc
