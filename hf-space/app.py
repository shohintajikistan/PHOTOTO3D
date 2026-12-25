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
WORK.mkdir(parents=True, exist_ok=True)
ENGINE_ROOT = WORK / "meshroom"
MESHROOM_TAG = os.getenv("MESHROOM_RELEASE_TAG", "v2026.1.0")
MAX_FILES = 24
MAX_BYTES = 12 * 1024 * 1024
MAX_TOTAL_BYTES = 150 * 1024 * 1024
install_lock = threading.Lock()
engine_bin = None


def install_meshroom():
    """Download one pinned, official, self-contained Linux release."""
    global engine_bin
    if engine_bin and Path(engine_bin).exists():
        return engine_bin
    with install_lock:
        if engine_bin and Path(engine_bin).exists():
            return engine_bin

        WORK.mkdir(parents=True, exist_ok=True)
        api = f"https://api.github.com/repos/alicevision/Meshroom/releases/tags/{MESHROOM_TAG}"
        response = requests.get(api, timeout=30)
        response.raise_for_status()
        release = response.json()
        asset = next(
            (a for a in release.get("assets", [])
             if a.get("name", "").endswith("linux-full.tar.gz")),
            None,
        )
        if not asset:
            raise RuntimeError(f"Official Meshroom release {MESHROOM_TAG} has no Linux full archive.")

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
        if not roots:
            raise RuntimeError("AliceVision runtime folder was not found in the Meshroom archive.")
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


def make_glb(output: Path):
    """Convert Meshroom's textured OBJ to GLB when trimesh can preserve its materials."""
    obj_files = sorted(
        output.rglob("*.obj"),
        key=lambda p: ("textured" not in p.name.lower(), len(p.parts)),
    )
    if not obj_files:
        return None

    try:
        import trimesh
        scene = trimesh.load(str(obj_files[0]), force="scene", process=False)
        if scene is None or not len(scene.geometry):
            raise RuntimeError("OBJ file contains no mesh geometry.")
        glb_path = output / "phototo3d-model.glb"
        glb_path.write_bytes(scene.export(file_type="glb"))
        return glb_path
    except Exception as exc:
        (output / "glb-conversion.log").write_text(str(exc), encoding="utf-8")
        return None


def reconstruct(files, progress=gr.Progress()):
    if not files or len(files) < 8:
        raise gr.Error("Добавь минимум 8 фотографий. Для первого теста лучше 8–12 чётких снимков.")
    if len(files) > MAX_FILES:
        raise gr.Error(f"На бесплатном CPU-узле максимум {MAX_FILES} фотографий за один запуск.")

    progress(0.02, desc="Проверяем фотографии")
    WORK.mkdir(parents=True, exist_ok=True)
    job = Path(tempfile.mkdtemp(prefix="job-", dir=str(WORK)))
    images, output, cache = job / "images", job / "output", job / "cache"
    images.mkdir()
    output.mkdir()
    cache.mkdir()
    total = valid = 0

    try:
        from PIL import Image, UnidentifiedImageError

        for index, item in enumerate(files):
            source = Path(item)
            if not source.exists():
                continue
            size = source.stat().st_size
            if size > MAX_BYTES:
                raise gr.Error(f"{source.name}: файл больше 12 МБ. Уменьши размер фотографии.")
            total += size
            if total > MAX_TOTAL_BYTES:
                raise gr.Error("Общий размер набора превышает 150 МБ.")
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

        progress(0.08, desc="Загружаем Meshroom / AliceVision (первый запуск может быть долгим)")
        binary = install_meshroom()

        progress(0.15, desc="Meshroom строит 3D-реконструкцию на CPU")
        command = [
            binary, "-p", "photogrammetryDraft",
            "-i", str(images), "-o", str(output), "--cache", str(cache),
        ]
        result = subprocess.run(
            command, cwd=str(job), capture_output=True, text=True,
            timeout=7200, check=False,
        )
        log_text = (result.stdout or "") + "\n" + (result.stderr or "")
        (job / "meshroom.log").write_text(log_text[-300000:], encoding="utf-8", errors="replace")
        if result.returncode != 0:
            raise gr.Error("Meshroom завершился с ошибкой. Скачай журнал из архива и попробуй меньший набор фото.")

        produced = [p for p in output.rglob("*") if p.is_file()]
        if not produced:
            raise gr.Error("Meshroom завершился, но не создал выходных файлов.")

        progress(0.88, desc="Готовим GLB и архив")
        glb_path = make_glb(output)
        archive = job / "phototo3d-result.zip"
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
            for path in output.rglob("*"):
                if path.is_file():
                    zf.write(path, path.relative_to(output))
            zf.write(job / "meshroom.log", "meshroom.log")

        progress(1, desc="Реконструкция завершена")
        message = (
            f"Готово: Meshroom обработал {valid} фотографий. "
            "Создана настоящая геометрия CPU Draft; детализация ниже полного GPU pipeline."
        )
        if glb_path:
            message += " GLB подготовлен для просмотра и скачивания."
        else:
            message += " OBJ сохранён в ZIP; автоматическая конвертация GLB не удалась."
        return str(glb_path) if glb_path else None, str(archive), message

    except subprocess.TimeoutExpired:
        raise gr.Error("Обработка превысила лимит времени. Попробуй 8–12 фотографий меньшего размера.")
    finally:
        shutil.rmtree(images, ignore_errors=True)
        shutil.rmtree(cache, ignore_errors=True)


with gr.Blocks(title="PHOTOTO3D — 3D Scanner") as demo:
    gr.Markdown("# PHOTOTO3D · Настоящий 3D-сканер")
    gr.Markdown(
        "Загрузи 8–24 фотографии одного предмета, снятого по кругу. "
        "Meshroom / AliceVision строит реальную 3D-сетку в CPU Draft режиме. "
        "**Для первого бесплатного теста используй 8–12 фото.**"
    )
    photos = gr.File(
        label="Фотографии предмета", file_count="multiple",
        file_types=["image"], type="filepath",
    )
    run = gr.Button("Создать 3D-модель", variant="primary")
    preview = gr.Model3D(label="Предпросмотр реконструкции (если GLB создан)")
    result_file = gr.File(label="Скачать ZIP: GLB / OBJ / текстуры / журнал")
    status = gr.Textbox(label="Статус", interactive=False)
    gr.Markdown(
        "**Съёмка:** перекрытие соседних кадров 60–80%, одинаковое освещение, "
        "без смаза. Прозрачные, зеркальные и однотонные предметы сканируются хуже. "
        "Бесплатный CPU-режим ограничен двумя ядрами и может обрабатывать набор долго."
    )
    run.click(reconstruct, inputs=[photos], outputs=[preview, result_file, status])

if __name__ == "__main__":
    demo.queue(default_concurrency_limit=1).launch(allowed_paths=[str(WORK)])
