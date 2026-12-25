import os
import shutil
import subprocess
import threading
import time
import uuid
import zipfile
from pathlib import Path
from typing import List

from fastapi import FastAPI, File, Header, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from PIL import Image, UnidentifiedImageError

APP_ROOT = Path(os.getenv("PHOTOTO3D_WORKDIR", "/tmp/phototo3d"))
APP_ROOT.mkdir(parents=True, exist_ok=True)
ENGINE = os.getenv("MESHROOM_BATCH_BIN", "meshroom_batch")
PIPELINE = os.getenv("MESHROOM_PIPELINE", "photogrammetryDraft")
API_KEY = os.getenv("PHOTOTO3D_API_KEY", "")
MAX_FILES = int(os.getenv("MAX_IMAGES", "60"))
MAX_FILE_BYTES = int(os.getenv("MAX_IMAGE_BYTES", str(15 * 1024 * 1024)))
MAX_TOTAL_BYTES = int(os.getenv("MAX_TOTAL_BYTES", str(250 * 1024 * 1024)))
JOB_TIMEOUT = int(os.getenv("JOB_TIMEOUT_SECONDS", "7200"))

app = FastAPI(title="PHOTOTO3D Reconstruction API", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv("CORS_ORIGINS", "http://localhost:8000,https://shohintajikistan.github.io,https://appassets.androidplatform.net").split(","),
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "X-API-Key"],
)
jobs = {}
jobs_lock = threading.Lock()


def check_key(value: str | None):
    if API_KEY and value != API_KEY:
        raise HTTPException(status_code=401, detail="Invalid API key")


def run_job(job_id: str, folder: Path):
    output = folder / "output"
    cache = folder / "cache"
    output.mkdir()
    cache.mkdir()
    command = [
        ENGINE, "-p", PIPELINE, "-i", str(folder / "images"),
        "-o", str(output), "--cache", str(cache)
    ]
    with jobs_lock:
        jobs[job_id]["status"] = "running"
        jobs[job_id]["message"] = "Meshroom is reconstructing the object on CPU Draft mode."
        jobs[job_id]["started_at"] = time.time()
    try:
        proc = subprocess.run(
            command, cwd=str(folder), capture_output=True, text=True,
            timeout=JOB_TIMEOUT, check=False
        )
        log = (proc.stdout or "") + "\n" + (proc.stderr or "")
        (folder / "engine.log").write_text(log[-200000:], encoding="utf-8", errors="replace")
        if proc.returncode != 0:
            raise RuntimeError(f"Meshroom exited with code {proc.returncode}. See engine.log in job output.")
        files = [p for p in output.rglob("*") if p.is_file()]
        if not files:
            raise RuntimeError("Meshroom finished but did not publish any output files.")

        # Convert Meshroom's textured OBJ output to a portable GLB when possible.
        # Keep the original OBJ/MTL/textures in the archive as a fallback.
        obj_files = sorted(output.rglob("*.obj"), key=lambda p: ("textured" not in p.name.lower(), len(p.parts)))
        if obj_files:
            try:
                import trimesh
                reconstructed = trimesh.load(str(obj_files[0]), force="scene", process=False)
                if reconstructed is not None and len(reconstructed.geometry) > 0:
                    glb_bytes = reconstructed.export(file_type="glb")
                    (output / "phototo3d-model.glb").write_bytes(glb_bytes)
                    files = [p for p in output.rglob("*") if p.is_file()]
            except Exception as conversion_error:
                (folder / "conversion.log").write_text(str(conversion_error), encoding="utf-8")

        archive = folder / "result.zip"
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
            for path in files:
                zf.write(path, path.relative_to(output))
            log_path = folder / "engine.log"
            if log_path.exists():
                zf.write(log_path, "engine.log")
        with jobs_lock:
            jobs[job_id]["status"] = "completed"
            jobs[job_id]["message"] = "Reconstruction completed. Download the result archive."
            jobs[job_id]["result"] = str(archive)
    except subprocess.TimeoutExpired:
        with jobs_lock:
            jobs[job_id]["status"] = "failed"
            jobs[job_id]["message"] = "Reconstruction timed out. Try fewer or smaller photos."
    except Exception as exc:
        with jobs_lock:
            jobs[job_id]["status"] = "failed"
            jobs[job_id]["message"] = str(exc)[:500]


@app.get("/api/health")
def health():
    engine_path = shutil.which(ENGINE) if os.path.sep not in ENGINE else ENGINE
    return {
        "service": "PHOTOTO3D",
        "engine": "Meshroom / AliceVision",
        "pipeline": PIPELINE,
        "engine_available": bool(engine_path and Path(engine_path).exists()),
        "mode": "CPU Draft (lower detail, no CUDA required)",
        "max_images": MAX_FILES,
    }


@app.post("/api/jobs")
async def create_job(files: List[UploadFile] = File(...), x_api_key: str | None = Header(default=None)):
    check_key(x_api_key)
    if not shutil.which(ENGINE) and not (os.path.sep in ENGINE and Path(ENGINE).exists()):
        raise HTTPException(status_code=503, detail="Meshroom engine is not installed on this server.")
    if len(files) < 8:
        raise HTTPException(status_code=400, detail="Add at least 8 photos. 20–60 overlapping views are recommended.")
    if len(files) > MAX_FILES:
        raise HTTPException(status_code=400, detail=f"Maximum {MAX_FILES} photos per job.")

    job_id = uuid.uuid4().hex
    folder = APP_ROOT / job_id
    images = folder / "images"
    images.mkdir(parents=True)
    total = 0
    saved = 0
    try:
        for index, upload in enumerate(files):
            raw = await upload.read(MAX_FILE_BYTES + 1)
            if len(raw) > MAX_FILE_BYTES:
                raise HTTPException(status_code=413, detail=f"{upload.filename}: image exceeds size limit.")
            total += len(raw)
            if total > MAX_TOTAL_BYTES:
                raise HTTPException(status_code=413, detail="Total upload exceeds the job size limit.")
            suffix = Path(upload.filename or "").suffix.lower()
            if suffix not in {".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff"}:
                suffix = ".jpg"
            target = images / f"photo_{index + 1:03d}{suffix}"
            target.write_bytes(raw)
            try:
                with Image.open(target) as im:
                    im.verify()
            except (UnidentifiedImageError, OSError):
                target.unlink(missing_ok=True)
                continue
            saved += 1
        if saved < 8:
            raise HTTPException(status_code=400, detail="At least 8 valid image files are required.")
    except Exception:
        shutil.rmtree(folder, ignore_errors=True)
        raise

    with jobs_lock:
        jobs[job_id] = {
            "id": job_id, "status": "queued", "message": f"{saved} photos accepted.",
            "created_at": time.time(), "result": None
        }
    threading.Thread(target=run_job, args=(job_id, folder), daemon=True).start()
    return {"job_id": job_id, "accepted_images": saved, "status": "queued"}


@app.get("/api/jobs/{job_id}")
def job_status(job_id: str, x_api_key: str | None = Header(default=None)):
    check_key(x_api_key)
    with jobs_lock:
        item = jobs.get(job_id)
        if not item:
            raise HTTPException(status_code=404, detail="Job not found or server restarted.")
        return {k: v for k, v in item.items() if k != "result"}


@app.get("/api/jobs/{job_id}/download")
def download_result(job_id: str, x_api_key: str | None = Header(default=None)):
    check_key(x_api_key)
    with jobs_lock:
        item = jobs.get(job_id)
        if not item or item["status"] != "completed" or not item.get("result"):
            raise HTTPException(status_code=409, detail="The result is not ready.")
        result = Path(item["result"])
    if not result.exists():
        raise HTTPException(status_code=404, detail="Result archive has expired.")
    return FileResponse(result, filename=f"phototo3d-{job_id[:8]}.zip", media_type="application/zip")
