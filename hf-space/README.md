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

This Space downloads the latest official Linux full release of Meshroom/AliceVision on startup and runs the real `photogrammetryDraft` pipeline on CPU. It creates a lower-detail mesh from multiple photos without requiring an NVIDIA CUDA GPU.

## Use
Upload 8–60 photos of one object, captured all around it with 60–80% overlap. Click **Create 3D model** and download the result ZIP.

## Limits
- CPU Draft has lower detail than the full GPU pipeline.
- The free ZeroGPU Space tier is resource-constrained; long or large jobs may time out or run out of memory.
- The Space downloads the Meshroom release at startup; its filesystem is not persistent on free hosting.
- Do not upload private or sensitive photos to a public Space.
- This is a prototype, not yet connected to the PHOTOTO3D web page.
