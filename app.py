from __future__ import annotations

import importlib.util
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
import numpy as np
import soundfile as sf


BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
RUNTIME_DIR = Path(
    os.environ.get(
        "STEMROOM_RUNTIME_DIR",
        "/tmp/stemroom" if os.environ.get("VERCEL") else BASE_DIR / "runtime",
    )
)
UPLOAD_DIR = RUNTIME_DIR / "uploads"
OUTPUT_DIR = RUNTIME_DIR / "outputs"

BUNDLED_TORCH_HOME = BASE_DIR / "model-cache"
if BUNDLED_TORCH_HOME.exists():
    os.environ.setdefault("TORCH_HOME", str(BUNDLED_TORCH_HOME))

ALLOWED_EXTENSIONS = {
    ".aac",
    ".aiff",
    ".flac",
    ".m4a",
    ".mp3",
    ".ogg",
    ".opus",
    ".wav",
    ".wma",
}
MAX_UPLOAD_BYTES = 500 * 1024 * 1024
JOB_TTL_SECONDS = 24 * 60 * 60
STEM_ORDER = ("vocals", "drums", "bass", "guitar", "piano", "other")
CORE_STEMS = ("vocals", "drums", "bass")
DETAIL_STEMS = ("guitar", "piano", "other")


def _configure_ffmpeg_path() -> None:
    if shutil.which("ffmpeg") and shutil.which("ffprobe"):
        return
    bundled_bin = BASE_DIR / "bin" / "linux"
    if os.name != "nt" and (bundled_bin / "ffmpeg").exists():
        runtime_bin = RUNTIME_DIR / "bin"
        runtime_bin.mkdir(parents=True, exist_ok=True)
        for tool in ("ffmpeg", "ffprobe"):
            source = bundled_bin / tool
            target = runtime_bin / tool
            shutil.copy2(source, target)
            target.chmod(0o755)
        os.environ["PATH"] = f"{runtime_bin}{os.pathsep}{os.environ.get('PATH', '')}"
        return
    if os.name != "nt":
        return

    local_app_data = os.environ.get("LOCALAPPDATA")
    if not local_app_data:
        return

    winget_root = Path(local_app_data) / "Microsoft" / "WinGet"
    candidates = [winget_root / "Links"]
    packages_root = winget_root / "Packages"
    if packages_root.exists():
        candidates.extend(packages_root.glob("Gyan.FFmpeg_*/*/bin"))

    for candidate in candidates:
        if (candidate / "ffmpeg.exe").exists() and (candidate / "ffprobe.exe").exists():
            os.environ["PATH"] = f"{candidate}{os.pathsep}{os.environ.get('PATH', '')}"
            return


_configure_ffmpeg_path()

for directory in (UPLOAD_DIR, OUTPUT_DIR):
    directory.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="Stemroom", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"https://(?:[a-z0-9-]+\.)*vercel\.app",
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)
jobs: dict[str, dict[str, Any]] = {}
jobs_lock = threading.Lock()
executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="demucs")


def _safe_filename(filename: str | None) -> str:
    raw_name = Path(filename or "track.wav").name
    stem = re.sub(r"[^A-Za-z0-9._ -]+", "_", Path(raw_name).stem).strip(" ._")
    suffix = Path(raw_name).suffix.lower()
    return f"{stem or 'track'}{suffix}"


def _public_job(job: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": job["id"],
        "filename": job["filename"],
        "state": job["state"],
        "progress": job["progress"],
        "detail": job["detail"],
        "error": job.get("error"),
        "stems": job.get("stems", []),
        "download_url": (
            f"/api/jobs/{job['id']}/download" if job["state"] == "done" else None
        ),
    }


def _update_job(job_id: str, **changes: Any) -> None:
    with jobs_lock:
        if job_id in jobs:
            jobs[job_id].update(changes)


def _cleanup_old_jobs() -> None:
    cutoff = time.time() - JOB_TTL_SECONDS
    expired: list[str] = []

    with jobs_lock:
        for job_id, job in jobs.items():
            if job["created_at"] < cutoff and job["state"] != "running":
                expired.append(job_id)
        for job_id in expired:
            jobs.pop(job_id, None)

    for job_id in expired:
        shutil.rmtree(UPLOAD_DIR / job_id, ignore_errors=True)
        shutil.rmtree(OUTPUT_DIR / job_id, ignore_errors=True)


def _check_runtime() -> None:
    if importlib.util.find_spec("demucs") is None:
        raise RuntimeError(
            "Demucs is not installed. Run: python -m pip install -r requirements.txt"
        )

    missing = [tool for tool in ("ffmpeg", "ffprobe") if shutil.which(tool) is None]
    if missing:
        raise RuntimeError(
            "FFmpeg is missing. Install FFmpeg and restart the server. "
            "On Windows, run: winget install --id Gyan.FFmpeg"
        )


def _run_model(
    job_id: str,
    source_path: Path,
    output_root: Path,
    model_name: str,
    progress_start: int,
    progress_end: int,
    detail: str,
) -> None:
    command = [
        sys.executable,
        str(BASE_DIR / "demucs_worker.py"),
        "--name",
        model_name,
        "--out",
        str(output_root),
        str(source_path),
    ]
    environment = os.environ.copy()
    environment["PYTHONUNBUFFERED"] = "1"

    process = subprocess.Popen(
        command,
        cwd=BASE_DIR,
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
    )

    log_lines: list[str] = []
    assert process.stdout is not None
    for raw_line in process.stdout:
        line = raw_line.strip()
        if not line:
            continue
        log_lines.append(line)
        log_lines = log_lines[-30:]

        progress = progress_start
        match = re.search(r"(\d{1,3})%", line)
        if match:
            model_progress = min(100, int(match.group(1)))
            progress = progress_start + (
                (progress_end - progress_start) * model_progress // 100
            )

        _update_job(
            job_id,
            progress=progress,
            detail=detail,
            log="\n".join(log_lines),
        )

    return_code = process.wait()
    if return_code != 0:
        tail = "\n".join(log_lines[-8:]).strip()
        raise RuntimeError(tail or f"Demucs exited with code {return_code}.")


def _model_stems(output_root: Path, model_name: str) -> dict[str, Path]:
    stems: dict[str, Path] = {}
    for audio_file in (output_root / model_name).rglob("*.wav"):
        stem_name = audio_file.stem.lower()
        if stem_name in STEM_ORDER:
            stems[stem_name] = audio_file
    return stems


def _stem_activity(path: Path) -> tuple[bool, float]:
    sum_squares = 0.0
    sample_count = 0
    for block in sf.blocks(path, blocksize=262144, dtype="float32", always_2d=True):
        sum_squares += float(np.sum(np.square(block, dtype=np.float64)))
        sample_count += block.size

    rms = (sum_squares / max(sample_count, 1)) ** 0.5
    level_db = 20 * np.log10(max(rms, 1e-12))
    return bool(level_db >= -50.0), round(float(level_db), 1)


def _run_separation(job_id: str) -> None:
    with jobs_lock:
        job = jobs[job_id]
        source_path = Path(job["source_path"])
        output_root = Path(job["output_root"])

    try:
        is_hosted = bool(os.environ.get("VERCEL"))
        _update_job(
            job_id,
            state="running",
            progress=8,
            detail="Preparing the separation model",
        )
        _check_runtime()

        if is_hosted:
            _run_model(
                job_id,
                source_path,
                output_root,
                "htdemucs_6s",
                10,
                90,
                "Separating vocals and instruments",
            )
        else:
            _run_model(
                job_id,
                source_path,
                output_root,
                "htdemucs",
                10,
                50,
                "Separating vocals, drums, and bass",
            )
            _run_model(
                job_id,
                source_path,
                output_root,
                "htdemucs_6s",
                52,
                90,
                "Separating guitar, piano, and other instruments",
            )

        _update_job(job_id, progress=92, detail="Packaging the separated stems")

        detail_outputs = _model_stems(output_root, "htdemucs_6s")
        if is_hosted:
            stem_files = {
                name: detail_outputs[name] for name in STEM_ORDER if name in detail_outputs
            }
        else:
            core_outputs = _model_stems(output_root, "htdemucs")
            stem_files = {
                name: core_outputs[name] for name in CORE_STEMS if name in core_outputs
            }
            stem_files.update(
                {
                    name: detail_outputs[name]
                    for name in DETAIL_STEMS
                    if name in detail_outputs
                }
            )

        if not stem_files:
            raise RuntimeError("The model finished, but no separated audio files were found.")

        ordered_stems: list[dict[str, Any]] = []
        for stem_name in STEM_ORDER:
            stem_path = stem_files.get(stem_name)
            if stem_path is None:
                continue
            detected, level_db = _stem_activity(stem_path)
            ordered_stems.append(
                {
                    "name": stem_name,
                    "audio_url": f"/api/jobs/{job_id}/stems/{stem_name}",
                    "download_url": f"/api/jobs/{job_id}/stems/{stem_name}?download=1",
                    "detected": detected,
                    "level_db": level_db,
                }
            )

        archive_path = output_root / "stems.zip"
        track_label = Path(job["filename"]).stem
        with zipfile.ZipFile(
            archive_path,
            "w",
            compression=zipfile.ZIP_DEFLATED,
            compresslevel=1 if is_hosted else 6,
        ) as archive:
            for stem_name in STEM_ORDER:
                stem_path = stem_files.get(stem_name)
                if stem_path is not None:
                    archive.write(stem_path, arcname=f"{track_label} - {stem_name}.wav")

        _update_job(
            job_id,
            state="done",
            progress=100,
            detail="Your stems are ready",
            stems=ordered_stems,
            stem_files={name: str(path) for name, path in stem_files.items()},
            archive_path=str(archive_path),
        )
    except Exception as exc:
        _update_job(
            job_id,
            state="error",
            progress=0,
            detail="The separation could not be completed",
            error=str(exc),
        )


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "demucs_installed": importlib.util.find_spec("demucs") is not None,
        "ffmpeg_installed": shutil.which("ffmpeg") is not None,
        "ffprobe_installed": shutil.which("ffprobe") is not None,
    }


@app.post("/api/jobs", status_code=202)
async def create_job(file: UploadFile = File(...)) -> dict[str, Any]:
    _cleanup_old_jobs()

    filename = _safe_filename(file.filename)
    extension = Path(filename).suffix.lower()
    if extension not in ALLOWED_EXTENSIONS:
        allowed = ", ".join(sorted(ALLOWED_EXTENSIONS))
        raise HTTPException(415, detail=f"Unsupported audio type. Use one of: {allowed}")

    job_id = uuid.uuid4().hex
    upload_root = UPLOAD_DIR / job_id
    output_root = OUTPUT_DIR / job_id
    upload_root.mkdir(parents=True)
    output_root.mkdir(parents=True)
    source_path = upload_root / filename

    total_bytes = 0
    try:
        with source_path.open("wb") as target:
            while chunk := await file.read(1024 * 1024):
                total_bytes += len(chunk)
                if total_bytes > MAX_UPLOAD_BYTES:
                    raise HTTPException(413, detail="Audio files must be 500 MB or smaller.")
                target.write(chunk)
    except Exception:
        shutil.rmtree(upload_root, ignore_errors=True)
        shutil.rmtree(output_root, ignore_errors=True)
        raise
    finally:
        await file.close()

    if total_bytes == 0:
        shutil.rmtree(upload_root, ignore_errors=True)
        shutil.rmtree(output_root, ignore_errors=True)
        raise HTTPException(400, detail="The selected audio file is empty.")

    job = {
        "id": job_id,
        "filename": filename,
        "state": "queued",
        "progress": 2,
        "detail": "Track uploaded and queued",
        "error": None,
        "stems": [],
        "source_path": str(source_path),
        "output_root": str(output_root),
        "created_at": time.time(),
    }
    with jobs_lock:
        jobs[job_id] = job

    executor.submit(_run_separation, job_id)
    return _public_job(job)


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str) -> dict[str, Any]:
    with jobs_lock:
        job = jobs.get(job_id)
        if job is None:
            raise HTTPException(404, detail="Job not found.")
        return _public_job(job)


@app.get("/api/jobs/{job_id}/stems/{stem_name}")
def get_stem(job_id: str, stem_name: str, download: bool = False) -> FileResponse:
    with jobs_lock:
        job = jobs.get(job_id)
        if job is None or job["state"] != "done":
            raise HTTPException(404, detail="Stem not found.")
        stem_path_text = job.get("stem_files", {}).get(stem_name.lower())
        if stem_path_text is None:
            raise HTTPException(404, detail="Stem not found.")
        stem_path = Path(stem_path_text)
        filename = f"{Path(job['filename']).stem} - {stem_name}.wav"

    return FileResponse(
        stem_path,
        media_type="audio/wav",
        filename=filename if download else None,
        content_disposition_type="attachment" if download else "inline",
    )


@app.get("/api/jobs/{job_id}/download")
def download_all(job_id: str) -> FileResponse:
    with jobs_lock:
        job = jobs.get(job_id)
        if job is None or job["state"] != "done":
            raise HTTPException(404, detail="Download not found.")
        archive_path = Path(job["archive_path"])
        filename = f"{Path(job['filename']).stem} - stems.zip"

    return FileResponse(
        archive_path,
        media_type="application/zip",
        filename=filename,
    )


app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
