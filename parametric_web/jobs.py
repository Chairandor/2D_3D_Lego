"""Image-to-spec jobs for the local qyx web demo."""
from __future__ import annotations

import base64
import binascii
import errno
import hashlib
import io
import json
import logging
import os
import re
import subprocess
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image, UnidentifiedImageError

from .vision import VisionError, generate_parameters, is_configured

if os.name == "nt":
    import msvcrt
else:
    import fcntl

PACKAGE = Path(__file__).resolve().parent
FILES = {"mpd": "model.mpd", "glb": "model.glb", "bom": "bom.csv", "attribution": "ldraw-attribution.txt", "preview": "front.png", "parameters": "parameters.json"}
PHOTO_FILES = {"observations": "observations.json", "design": "photo-design.json", "review": "visual-review.json"}
DIAGNOSTIC_FILES = {**PHOTO_FILES, "validation": "validation-feedback.json"}
MAX_IMAGE = 8 * 1024**2
MAX_REQUEST = 4 * ((MAX_IMAGE + 2) // 3) + 4096
JOB_ID = re.compile(r"[a-f0-9]{32}")
LOG = logging.getLogger(__name__)


class RequestError(ValueError):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def decode_upload(payload: dict) -> tuple[str, bytes]:
    data = payload.get("data")
    if not isinstance(data, str) or not data or len(data) > MAX_REQUEST:
        raise RequestError(400, "请选择 JPG、PNG 或 WebP 建筑照片。")
    try:
        raw = base64.b64decode(data, validate=True)
    except (ValueError, binascii.Error):
        raise RequestError(400, "图片编码无效。") from None
    if len(raw) > MAX_IMAGE:
        raise RequestError(413, "照片不能超过 8 MiB。")
    try:
        with Image.open(io.BytesIO(raw)) as image:
            ext = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp"}.get(image.format)
            if ext is None or getattr(image, "n_frames", 1) != 1:
                raise RequestError(415, "请上传单帧 JPG、PNG 或 WebP 照片。")
            if image.width * image.height > 24_000_000:
                raise RequestError(413, "照片分辨率不能超过 2400 万像素。")
            image.verify()
        with Image.open(io.BytesIO(raw)) as image:
            image.load()
    except (UnidentifiedImageError, OSError, SyntaxError, Image.DecompressionBombError):
        raise RequestError(400, "图片损坏或格式无法读取。") from None
    return ext, raw


def write_json(path: Path, data: dict) -> None:
    temporary = path.with_name(f"{path.stem}.{uuid.uuid4().hex}.tmp")
    try:
        temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        for attempt in range(8):
            try:
                temporary.replace(path)
                return
            except PermissionError:
                if os.name != "nt" or attempt == 7:
                    raise
                time.sleep(0.05 * (attempt + 1))
    finally:
        temporary.unlink(missing_ok=True)


def publish_files(folder, *, built):
    output = folder / "output"
    output.mkdir(exist_ok=True)
    published = dict(FILES) if built else {}
    notes = PHOTO_FILES if built else DIAGNOSTIC_FILES
    for key, filename in notes.items():
        source = folder / filename
        if source.is_file():
            source.replace(output / filename)
            published[key] = filename
    return {key: f"/api/architecture/jobs/{folder.name}/files/{name}" for key, name in published.items()}


class Jobs:
    def __init__(self, root: Path):
        self.root = root.resolve()
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.lockfile = (self.root / ".server.lock").open("a+b")
        try:
            if os.name == "nt":
                # All processes lock the same byte, even for an empty or existing lockfile.
                self.lockfile.seek(0)
                msvcrt.locking(self.lockfile.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                fcntl.flock(self.lockfile, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            self.lockfile.close()
            if exc.errno in {errno.EACCES, errno.EAGAIN, errno.EDEADLK}:
                raise RuntimeError("该任务目录已被另一个建筑建模服务使用。") from None
            raise
        try:
            for path in self.root.glob("*/status.json"):
                if JOB_ID.fullmatch(path.parent.name):
                    previous = json.loads(path.read_text(encoding="utf-8"))
                    if previous["status"] not in {"done", "failed"}:
                        self.update(path.parent, "failed", error="服务已重启，请重新提交任务。")
            self.slots = threading.BoundedSemaphore(4)
            self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="architecture")
        except BaseException:
            self.lockfile.close()
            raise

    def close(self):
        try:
            self.pool.shutdown(wait=True)
        finally:
            self.lockfile.close()

    @staticmethod
    def update(folder, status, **fields):
        state = {"id": folder.name, "status": status, **fields}
        source = folder / "source-info.json"
        if source.is_file():
            state["source"] = json.loads(source.read_text(encoding="utf-8"))
            if "parent_job" in state["source"]:
                state["parent_job"] = state["source"]["parent_job"]
        write_json(folder / "status.json", state)
        return state

    def state(self, job_id):
        if JOB_ID.fullmatch(job_id):
            path = self.root / job_id / "status.json"
            if path.is_file():
                state = json.loads(path.read_text(encoding="utf-8"))
                if "source" not in state:
                    if any(path.parent.glob("source.*")):
                        state["source"] = {"kind": "photo", "name": "此前上传的建筑图"}
                    elif state.get("status") == "done" and state.get("family") in {"blocks", "louver_atrium"}:
                        example = "library" if state["family"] == "louver_atrium" else "house"
                        state["source"] = {"kind": "example", "name": example}
                return state
        raise RequestError(404, "任务不存在。")

    def submit(self, payload):
        if not isinstance(payload, dict):
            raise RequestError(400, "请求必须是 JSON 对象。")
        example = payload.get("example")
        if example is not None and (example not in ("house", "library") or "data" in payload):
            raise RequestError(400, "请选择住宅或图书馆示例，或单独上传照片。")
        return self._enqueue(payload.get("name"), upload=payload if example is None else None, example=example)

    def retry(self, job_id):
        state = self.state(job_id)
        source = state.get("source", {})
        if state["status"] != "failed" or source.get("kind") != "photo":
            raise RequestError(409, "只能重试已失败的照片任务。")
        parent = self.root / job_id
        photos = [p for p in parent.glob("source.*") if p.suffix in {".jpg", ".png", ".webp"} and p.is_file()]
        if len(photos) != 1 or photos[0].stat().st_size > MAX_IMAGE:
            raise RequestError(409, "原任务的照片不可用，请重新选择照片上传。")
        photo = photos[0]
        raw = photo.read_bytes()
        if hashlib.sha256(raw).hexdigest() != source.get("sha256"):
            raise RequestError(409, "原照片与任务指纹不一致，请重新选择照片上传。")
        # A retry can reuse only the evidence published by this exact failed job.
        priors = {}
        for key in ("observations", "design"):
            filename = PHOTO_FILES[key]
            path = parent / "output" / filename
            expected = f"/api/architecture/jobs/{job_id}/files/{filename}"
            if state.get("files", {}).get(key) != expected or not path.is_file():
                priors = {}
                break
            try:
                priors["prior_" + key] = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                priors = {}
                break
        return self._enqueue(source["name"], saved_photo=(photo.suffix, raw), parent_job=job_id, priors=priors)

    def _enqueue(self, name, *, upload=None, saved_photo=None, example=None, parent_job=None, priors=None):
        if not self.slots.acquire(blocking=False):
            raise RequestError(429, "任务队列已满，请稍后重试。")
        try:
            if example is None:
                ext, raw = decode_upload(upload) if saved_photo is None else saved_photo
                if not is_configured():
                    raise RequestError(503, "请先在服务器配置建筑视觉 API 后刷新页面。")
            folder = self.root / uuid.uuid4().hex
            folder.mkdir(mode=0o700)
            photo = None
            if example is None:
                photo = folder / ("source" + ext)
                photo.write_bytes(raw)
                # The display name is never used as a filesystem path.
                name = Path(name.replace(chr(92), "/")).name if isinstance(name, str) else ""
                name = "".join(c for c in name if c.isprintable())[:160]
                source = {"kind": "photo", "name": name or "上传的建筑图", "sha256": hashlib.sha256(raw).hexdigest()}
                if parent_job is not None:
                    source["parent_job"] = parent_job
            else:
                source = {"kind": "example", "name": example}
            write_json(folder / "source-info.json", source)
            state = self.update(folder, "queued")
            self.pool.submit(self.run, folder, photo, example, priors)
            return state
        except BaseException:
            self.slots.release()
            raise

    def run(self, folder, photo, example, priors=None):
        rejections = []
        try:
            if photo:
                self.update(folder, "analyzing")
                def record_rejection(attempt, reason, reply):
                    write_json(folder / f"vision-validation-{attempt}.json",
                               {"attempt": attempt, "reason": reason, "model_output": reply})
                    # Publish validator feedback only. Object dumps sometimes appear in schema errors.
                    issues = []
                    for line in reason.splitlines()[:6]:
                        if "{" in line or (reply.strip() and reply.strip() in line):
                            field = re.match(r"^([\w.\[\]-]{1,80}): ", line)
                            line = (field[1] + " · " if field else "") + "数据结构不符合参数格式。"
                        issues.append(line[:360])
                    rejections.append({"attempt": attempt, "issues": issues})
                    self.update(folder, "planning")

                def record_observations(observations):
                    write_json(folder / PHOTO_FILES["observations"], observations)
                    self.update(folder, "planning")

                def record_design(design):
                    write_json(folder / PHOTO_FILES["design"], design)
                    self.update(folder, "reviewing")

                def record_review(review):
                    write_json(folder / PHOTO_FILES["review"], review)

                spec = generate_parameters(photo, on_invalid=record_rejection, on_observations=record_observations,
                                           on_design=record_design, on_review=record_review, **(priors or {}))
            else:
                spec = json.loads((PACKAGE / "examples" / (example + ".json")).read_text())
            spec_file = folder / "input.json"
            write_json(spec_file, spec)
            self.update(folder, "building")
            output = folder / "output"
            env = os.environ.copy()
            env.pop("PARAMETRIC_VISION_API_KEY", None)
            with (folder / "build.log").open("w") as log:
                subprocess.run(
                    [sys.executable, "-m", "parametric_web.builder", "--spec", str(spec_file), "--out", str(output)],
                    cwd=PACKAGE.parent, env=env, stdout=log, stderr=subprocess.STDOUT, check=True, timeout=600,
                )
            summary = json.loads((output / "summary.json").read_text())
            if not all((output / name).is_file() for name in FILES.values()):
                raise RuntimeError("Incomplete builder output")
            files = publish_files(folder, built=True)
            self.update(folder, "done", part_count=summary["part_count"], family=summary["family"], files=files)
        except VisionError as exc:
            fields = {"error": str(exc)}
            if exc.code == "vision_invalid_parameters":
                if rejections:
                    write_json(folder / DIAGNOSTIC_FILES["validation"], {"attempts": rejections})
                fields["files"] = publish_files(folder, built=False)
            self.update(folder, "failed", **fields)
        except subprocess.TimeoutExpired:
            self.update(folder, "failed", error="模型生成超时，请调整参数后重试。")
        except Exception:
            LOG.exception("Architecture build failed for %s", folder.name)
            self.update(folder, "failed", error=f"模型生成失败。可用任务编号 {folder.name} 在服务端查看记录。")
        finally:
            self.slots.release()
