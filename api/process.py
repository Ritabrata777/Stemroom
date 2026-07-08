from __future__ import annotations

import shutil
import urllib.parse
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from vercel.blob import BlobClient

import app as engine


MAX_HOSTED_BYTES = 100 * 1024 * 1024
app = FastAPI()


class ProcessRequest(BaseModel):
    url: str
    filename: str


def _download_source(url: str, destination: Path) -> None:
    parsed = urllib.parse.urlparse(url)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or not parsed.hostname.endswith(".public.blob.vercel-storage.com")
    ):
        raise HTTPException(400, detail="Invalid upload URL.")

    request = urllib.request.Request(url, headers={"User-Agent": "Stemroom/1.0"})
    total = 0
    with urllib.request.urlopen(request, timeout=60) as source:
        with destination.open("wb") as target:
            while chunk := source.read(1024 * 1024):
                total += len(chunk)
                if total > MAX_HOSTED_BYTES:
                    raise HTTPException(413, detail="Audio files must be 100 MB or smaller.")
                target.write(chunk)

    if total == 0:
        raise HTTPException(400, detail="The uploaded audio file is empty.")


def _put_file(client: BlobClient, pathname: str, source: Path, content_type: str) -> str:
    with source.open("rb") as handle:
        result = client.put(
            pathname,
            handle.read(),
            access="public",
            content_type=content_type,
            add_random_suffix=True,
            multipart=source.stat().st_size > 100 * 1024 * 1024,
        )
    return result.url


def _upload_stem(job_id: str, completed: dict, stem: dict) -> dict:
    stem_name = stem["name"]
    stem_path = Path(completed["stem_files"][stem_name])
    with BlobClient() as client:
        stem_url = _put_file(
            client,
            f"stems/{job_id}/{stem_name}.wav",
            stem_path,
            "audio/wav",
        )
    return {
        **stem,
        "audio_url": stem_url,
        "download_url": stem_url,
    }


@app.post("/")
@app.post("/api/process")
def process_track(payload: ProcessRequest) -> dict:
    filename = engine._safe_filename(payload.filename)
    extension = Path(filename).suffix.lower()
    if extension not in engine.ALLOWED_EXTENSIONS:
        raise HTTPException(415, detail="Unsupported audio type.")

    job_id = uuid.uuid4().hex
    upload_root = engine.UPLOAD_DIR / job_id
    output_root = engine.OUTPUT_DIR / job_id
    upload_root.mkdir(parents=True, exist_ok=True)
    output_root.mkdir(parents=True, exist_ok=True)
    source_path = upload_root / filename
    client = BlobClient()

    try:
        _download_source(payload.url, source_path)
        job = {
            "id": job_id,
            "filename": filename,
            "state": "running",
            "progress": 8,
            "detail": "Preparing the separation model",
            "error": None,
            "stems": [],
            "source_path": str(source_path),
            "output_root": str(output_root),
            "created_at": 0,
        }
        with engine.jobs_lock:
            engine.jobs[job_id] = job

        engine._run_separation(job_id)
        with engine.jobs_lock:
            completed = dict(engine.jobs[job_id])

        if completed["state"] != "done":
            raise HTTPException(
                500,
                detail=completed.get("error") or "The separation could not be completed.",
            )

        with ThreadPoolExecutor(max_workers=3) as uploader:
            public_stems = list(
                uploader.map(
                    lambda stem: _upload_stem(job_id, completed, stem),
                    completed["stems"],
                )
            )

        archive_url = _put_file(
            client,
            f"stems/{job_id}/{Path(filename).stem}-stems.zip",
            Path(completed["archive_path"]),
            "application/zip",
        )
        return {
            "id": job_id,
            "filename": filename,
            "state": "done",
            "progress": 100,
            "detail": "Your stems are ready",
            "error": None,
            "stems": public_stems,
            "download_url": archive_url,
        }
    finally:
        try:
            client.delete(payload.url)
        except Exception:
            pass
        with engine.jobs_lock:
            engine.jobs.pop(job_id, None)
        shutil.rmtree(upload_root, ignore_errors=True)
        shutil.rmtree(output_root, ignore_errors=True)
