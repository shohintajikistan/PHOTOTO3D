import os
import shutil
import subprocess
import tempfile
import threading
import zipfile
from pathlib import Path

import gradio as gr
import requests

WORK = Path("/tmp/phototo3d-space")
ENGINE_ROOT = WORK / "meshroom"
MAX_FILES = 60
MAX_BYTES = 15 * 1024 * 1024
install_lock = threading.Lock()
engine_bin = None


def install_meshroom():
    global engine_bin
    if engine_bin and Path(engine_bin).exists():
        return engine_bin
    with install_lock:
        if engine_bin and Path(engine_bin).exists():
            return engine_bin
        WORK.mkdir(parents=True, exist_ok=True)
        api = "https://api.github.com/repos/alicevision/Meshroom/releases/latest"
        response = requests.get(api, timeout=30)
        response.raise_for_status()
        release = response.json()
        assets = release.get("assets", [])
        asset = next((a for a in assets if "linux-full.tar.gz" in a.get("name", "").lower()), None)
        if not asset:
            raise RuntimeError("The latest official Meshroom release has no Linux full archive.")
        archive = WORK / "meshroom-linux-full.tar.gz"
        with requests.get(asset["browser_download_url"], stream=True, timeout=(30, 180)) as download:
            download.raise_for_status()
            with archive.open("wb") as out:
                for chunk in download.iter_content(1024 * 1024):
                    if chunk:
                        out.write(chunk)
        ENGINE_ROOT.mkdir(parents=True, exist_ok=True)
        subprocess.run(["tar", "-xzf", str(archive), "-C", str(ENGINE_ROOT)], check=True)
        archive.unlink(missing_ok=True)
        candidates = list(ENGINE_ROOT.rglob("meshroom_batch"))
        if not candidates:
            raise RuntimeError("Meshroom archive downloaded, but meshroom_batch was not found.")
        engine = candidates[0]
        engine.chmod(engine.stat().st_mode | 0o111)
        roots = list(ENGINE_ROOT.rglob("aliceVision"))
        if roots:
            av = roots[0]
            os.environ["ALICEVISION_ROOT"] = str(av)
            os.environ["MESHROOM_NODES_PATH"] = str(av / "share" / "meshroom")
            os.environ["MESHROOM_PIPELINE_TEMPLATES_PATH"] = str(av / "share" / "meshroom")
            os.environ["PATH"] = str(av / "bin") + os.pathsep + os.environ.get("PATH", "")
            lib = av / "lib"
            if lib.exists():
                os.environ["LD_LIBRARY_PATH"] = str(lib) + os.pathsep + os.environ.get("LD_LIBRARY_PATH", "")
        engine_bin = str(engine)
        return engine_bin


def reconstruct(files, progress=gr.Progress()):
    if not files or len(files) < 8:
        raise gr.Error("Добавь минимум 8 фотографий. Лучше 20–60 снимков с перекрывающимися ракурсами.")
    if len(files) > MAX_FILES:
        raise gr.Error(f"Максимум {MAX_FILES} фотографий за один запуск.")
    progress(0.02, desc="Проверяем и подготавливаем фотографии")
    WORK.mkdir(parents=True, exist_ok=True)
    job = Path(tempfile.mkdtemp(prefix="job-", dir=str(WORK)))
    images = job / "images"
    output = job / "output"
    cache = job / "cache"
    images.mkdir()
    output.mkdir()
    cache.mkdir()
    total = 0
    valid = 0
    try:
        from PIL import Image, UnidentifiedImageError
        for index, item in enumerate(files):
            source = Path(item)
            if not source.exists():
                continue
            size = source.stat().st_size
            if size > MAX_BYTES:
                continue
            total += size
            if total > 250 * 1024 * 1024:
                raise gr.Error("Общий размер фотографий превышает 250 МБ.")
            try:
                with Image.open(source) as im:
                    im.verify()
            except (UnidentifiedImageError, OSError):
                continue
            suffix = source.suffix.lower()
            if suffix not in {".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff"}:
                suffix = ".jpg"
            shutil.copy2(source, images / f"photo_{index + 1:03d}{suffix}")
            valid += 1
        if valid < 8:
            raise gr.Error("Не удалось найти 8 корректных фотографий.")
        progress(0.08, desc="Запускаем Meshroom Photogrammetry Draft (CPU)")
        binary = install_meshroom()
        command = [binary, "-p", "photogrammetryDraft", "-i", str(images), "-o", str(output), "--cache", str(cache)]
        result = subprocess.run(command, cwd=str(job), capture_output=True, text=True, timeout=7200)
        (job / "meshroom.log").write_text((result.stdout or "") + "\n" + (result.stderr or ""), encoding="utf-8", errors="replace")
        if result.returncode != 0:
            raise gr.Error("Meshroom завершился с ошибкой. Проверь набор фото и повтори попытку.")
        produced = [p for p in output.rglob("*") if p.is_file()]
        if not produced:
            raise gr.Error("Meshroom не создал выходных файлов.")
        archive = job / "phototo3d-result.zip"
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
            for path in produced:
                zf.write(path, path.relative_to(output))
            zf.write(job / "meshroom.log", "meshroom.log")
        progress(1, desc="3D-модель готова")
        return str(archive), f"Готово: Meshroom обработал {valid} фотографий. Это CPU Draft — геометрия настоящая, но детализация ниже полного GPU-режима."
    except subprocess.TimeoutExpired:
        raise gr.Error("Обработка превысила лимит времени. Попробуй 15–25 фотографий меньшего разрешения.")
    finally:
        # Keep the result archive available to Gradio; source images and cache are removed after completion.
        shutil.rmtree(images, ignore_errors=True)
        shutil.rmtree(cache, ignore_errors=True)


with gr.Blocks(title="PHOTOTO3D — 3D Scanner") as demo:
    gr.Markdown("# PHOTOTO3D · 3D Scanner")
    gr.Markdown("Загрузи 8–60 фотографий одного предмета, снятого по кругу. Движок Meshroom / AliceVision построит 3D-сетку в CPU Draft режиме.")
    photos = gr.File(label="Фотографии предмета", file_count="multiple", file_types=["image"], type="filepath")
    run = gr.Button("Создать 3D-модель", variant="primary")
    result_file = gr.File(label="Архив результата (сетка и материалы)")
    status = gr.Textbox(label="Статус", interactive=False)
    gr.Markdown("**Съёмка:** сохраняй перекрытие соседних кадров 60–80%, не меняй освещение, не используй размытые снимки. Прозрачные, зеркальные и однотонные предметы сканируются хуже. CPU Draft создаёт более простую сетку, чем полный CUDA pipeline.")
    run.click(reconstruct, inputs=[photos], outputs=[result_file, status])

demo.queue(default_concurrency_limit=1).launch()
