# PHOTOTO3D reconstruction backend

This API runs the **Meshroom / AliceVision Photogrammetry Draft** pipeline. Draft is a real multi-view photogrammetry pipeline that reconstructs a lower-detail mesh from the sparse point cloud and runs without an NVIDIA CUDA GPU. The standard full photogrammetry pipeline uses GPU depth maps and needs stronger hardware.

## API
- `GET /api/health` — engine availability and mode.
- `POST /api/jobs` — multipart upload under field name `files`; accepts 8–60 JPG/PNG/WEBP/TIFF photos.
- `GET /api/jobs/{job_id}` — queued/running/completed/failed status.
- `GET /api/jobs/{job_id}/download` — ZIP of published reconstruction files.

## Run
1. Install a Linux x86_64 Meshroom release that includes AliceVision and the `meshroom_batch` executable.
2. Make sure `meshroom_batch` is on PATH. The required pipeline is `photogrammetryDraft`.
3. Install Python dependencies: `python -m pip install -r requirements.txt`.
4. Start: `uvicorn app:app --host 0.0.0.0 --port 7860`.

Environment:
- `MESHROOM_BATCH_BIN` (default `meshroom_batch`)
- `MESHROOM_PIPELINE` (default `photogrammetryDraft`)
- `PHOTOTO3D_API_KEY` (optional locally; strongly recommended on any internet-accessible deployment)
- `CORS_ORIGINS` (comma-separated allowed web origins)
- `MAX_IMAGES` (default 60)
- `MAX_IMAGE_BYTES` (default 15 MiB)
- `MAX_TOTAL_BYTES` (default 250 MiB)
- `JOB_TIMEOUT_SECONDS` (default 7200)

## Important
- This service is a compute backend, not a GitHub Pages feature. It must run on a Linux x86_64 host with the Meshroom/AliceVision binaries installed.
- The current CPU Draft mode creates a genuine but less detailed mesh. It is not equivalent to the full CUDA photogrammetry pipeline.
- Jobs and result files are temporary and kept in process memory / `/tmp`; restarting the service clears job status. Do not expose this endpoint publicly without setting `PHOTOTO3D_API_KEY`, HTTPS, and sensible rate limits.
- The Android phone only uploads photos and previews/downloads results; it does not run Meshroom itself.
