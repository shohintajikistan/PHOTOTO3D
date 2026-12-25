---
title: PHOTOTO3D 3D Scanner
emoji: 📷
colorFrom: cyan
colorTo: indigo
sdk: gradio
sdk_version: 5.49.1
app_file: app.py
pinned: false
---

# PHOTOTO3D — Meshroom CPU Draft

This Space runs the official Meshroom / AliceVision `photogrammetryDraft` pipeline. It reconstructs real mesh geometry from multiple overlapping photos without requiring an NVIDIA CUDA GPU. The output is a ZIP containing the original Meshroom outputs and, when conversion succeeds, a portable GLB preview.

## First test

- Use 8–12 clear photos of one textured, non-reflective object.
- Walk around the object; keep 60–80% overlap between adjacent photos.
- Keep lighting and focus consistent.
- Start with small JPG images. The current free-CPU guardrails are 24 photos, 12 MB per photo, and 150 MB total.

## Compute and limitations

- The app pins the official Meshroom `v2026.1.0` Linux full release (about 780 MB compressed); the first run downloads and extracts it.
- It uses CPU Draft, not the full CUDA depth-map pipeline. The mesh is real but generally less detailed.
- Hugging Face CPU Basic is listed as 2 vCPU / 16 GB RAM / 50 GB non-persistent disk. That is a constrained test environment; large or difficult scenes can time out or run out of memory.
- Free hosting availability, account eligibility, sleeping and runtime limits are controlled by Hugging Face and may change. A free GPU is not guaranteed.
- The app's temporary files are not durable storage. Download the ZIP after each successful job.
- Do not upload private or sensitive photos to a public Space.

## Important integration note

This Space is a standalone reconstruction interface. The GitHub Pages studio does not automatically connect to it yet. To use this Space, create a Gradio Space from these files and open its public URL. The main PHOTOTO3D page still needs a configured API endpoint before its in-page reconstruction button can submit jobs.

## Official engine

Meshroom / AliceVision: https://github.com/alicevision/Meshroom
