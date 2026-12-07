"""Run the qyx pipeline UI with the parametric architecture workflow mounted in it."""
from __future__ import annotations

import argparse
import importlib
import json
import logging
import os
import re
import shutil
import sys
from contextlib import contextmanager
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .config import read_env
from .qyx_frontend import augment_html

PACKAGE = Path(__file__).resolve().parent
DEFAULT_DEMO = PACKAGE.parent
PREFIX = "/api/architecture"
RESOURCE = re.compile(PREFIX + r"/jobs/([0-9a-f]{32})(?:/files/([a-zA-Z0-9._-]+))?")
RETRY = re.compile(PREFIX + r"/jobs/([0-9a-f]{32})/retry")
TYPES = {".png": "image/png", ".mpd": "application/octet-stream", ".glb": "model/gltf-binary",
         ".json": "application/json", ".csv": "text/csv; charset=utf-8", ".txt": "text/plain; charset=utf-8"}


def load_env(path):
    """Keep vision settings on disk so subsequent uploads see configuration edits."""
    os.environ["PARAMETRIC_ENV_FILE"] = str(path.resolve())
    for key, value in read_env(path).items():
        if not key.startswith("PARAMETRIC_VISION_"):
            os.environ.setdefault(key, value)


def handler_class(base, jobs, *, jobs_dir=None, env_file=None, unavailable=""):
    jobs_dir = Path(jobs_dir or jobs.root).resolve()
    env_file = Path(env_file or os.getenv("PARAMETRIC_ENV_FILE") or PACKAGE / ".env").resolve()
    if jobs is not None:
        from .jobs import DIAGNOSTIC_FILES, FILES, MAX_REQUEST, PHOTO_FILES, RequestError
        from .vision import is_configured

    class ArchitectureHandler(base):
        def do_GET(self):
            parsed = urlsplit(self.path)
            path = parsed.path
            if path == "/file":
                # The normal qyx file route must also respect private architecture jobs.
                value = parse_qs(parsed.query).get("path", [""])[0]
                target = Path(value).resolve()
                if target == env_file or target.is_relative_to(jobs_dir):
                    return self.send_error(404)
            if not path.startswith(PREFIX + "/"):
                return super().do_GET()
            if unavailable:
                return self.send_json({"error": unavailable}, status=503)
            try:
                if path == PREFIX + "/config":
                    return self.send_json({"configured": is_configured()})
                match = RESOURCE.fullmatch(path)
                if not match:
                    raise RequestError(404, "接口不存在。")
                job_id, filename = match.groups()
                state = jobs.state(job_id)
                if filename is None:
                    return self.send_json(state)
                allowed = set()
                if state["status"] == "done":
                    allowed = {*FILES.values(), *PHOTO_FILES.values()}
                elif state["status"] == "failed":
                    allowed = DIAGNOSTIC_FILES.values()
                if filename not in allowed or path not in state.get("files", {}).values():
                    raise RequestError(404, "文件不可用。")
                artifact = jobs.root / job_id / "output" / filename
                if not artifact.is_file():
                    raise RequestError(404, "文件已移除。")
                with artifact.open("rb") as stream:
                    self.send_response(200)
                    self.send_header("Content-Type", TYPES[artifact.suffix])
                    self.send_header("Content-Length", str(artifact.stat().st_size))
                    disposition = "inline" if artifact.suffix == ".png" else "attachment"
                    self.send_header("Content-Disposition", f'{disposition}; filename="{filename}"')
                    self.send_header("X-Content-Type-Options", "nosniff")
                    self.end_headers()
                    shutil.copyfileobj(stream, self.wfile)
            except RequestError as exc:
                self.send_json({"error": str(exc)}, status=exc.status)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def do_POST(self):
            path = urlsplit(self.path).path
            if not path.startswith(PREFIX + "/"):
                return super().do_POST()
            if unavailable:
                return self.send_json({"error": unavailable}, status=503)
            try:
                retry = RETRY.fullmatch(path)
                if not retry and path != PREFIX + "/jobs":
                    raise RequestError(404, "接口不存在。")
                origin = self.headers.get("Origin")
                if retry:
                    host = self.headers.get("Host")
                    site = self.headers.get("Sec-Fetch-Site")
                    # Browsers supply fetch metadata. Direct local API clients can
                    # explicitly attest the HTTP origin of this loopback service.
                    valid_origins = {f"http://{host}"}
                    if site == "same-origin":
                        valid_origins.add(f"https://{host}")
                    if site not in (None, "same-origin") or origin not in valid_origins:
                        raise RequestError(403, "请从当前任务的网页发起重试。")
                if origin and urlsplit(origin).netloc != self.headers.get("Host"):
                    raise RequestError(403, "请从当前 demo 页面提交。")
                if self.headers.get_content_type() != "application/json":
                    raise RequestError(415, "请发送 application/json。")
                length = int(self.headers.get("Content-Length", "0"))
                if length <= 0 or length > MAX_REQUEST:
                    raise RequestError(413, "请求为空或超出图片大小限制。")
                payload = json.loads(self.rfile.read(length))
                if retry:
                    if payload != {}:
                        raise RequestError(400, "重试使用该任务原有的照片和记录。")
                    state = jobs.retry(retry[1])
                else:
                    state = jobs.submit(payload)
                self.send_json(state, status=202)
            except RequestError as exc:
                self.send_json({"error": str(exc)}, status=exc.status)
            except (ValueError, UnicodeError, RecursionError):
                self.send_json({"error": "请求格式无效。"}, status=400)
    return ArchitectureHandler


@contextmanager
def mount(demo, *, env_file=None, jobs_dir=None):
    """Add architecture to the existing UI while preserving its other workflows."""
    env_file = Path(env_file or os.getenv("PARAMETRIC_ENV_FILE") or PACKAGE / ".env").resolve()
    jobs = None
    unavailable = ""
    original_html = demo.HTML
    try:
        try:
            load_env(env_file)
        except (OSError, ValueError) as exc:
            unavailable = f"建筑视觉配置无法加载。{exc}"
        jobs_dir = Path(jobs_dir or os.getenv("PARAMETRIC_JOBS_DIR") or
                        DEFAULT_DEMO / ".runtime" / "architecture-jobs").resolve()
        try:
            from .jobs import Jobs
            if not unavailable:
                jobs = Jobs(jobs_dir)
        except ModuleNotFoundError as exc:
            if (exc.name or "").startswith("parametric_web"):
                raise
            unavailable = f"建筑功能需要安装依赖 {exc.name}。请使用启动网页的 Python 运行 -m pip install -r parametric_web/requirements.txt。"
        except (OSError, RuntimeError) as exc:
            unavailable = f"建筑任务目录不可用。{exc}"
        if unavailable:
            logging.warning("%s", unavailable)
        demo.HTML = augment_html(original_html)
        yield handler_class(demo.Handler, jobs, jobs_dir=jobs_dir, env_file=env_file, unavailable=unavailable)
    finally:
        demo.HTML = original_html
        if jobs is not None:
            jobs.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path)
    parser.add_argument("--demo-root", type=Path)
    parser.add_argument("--jobs-dir", type=Path)
    parser.add_argument("--port", type=int, default=7876)
    args = parser.parse_args()
    root = (args.demo_root or Path(os.getenv("QYX_DEMO_ROOT", DEFAULT_DEMO))).resolve()
    if (root / "workbench/web/pipeline_ui.py").is_file():
        module = "workbench.web.pipeline_ui"
    elif (root / "pipeline_ui.py").is_file():
        module = "pipeline_ui"
    else:
        parser.error("qyx 工作台源码不存在，请用 --demo-root 指向包含 workbench/web/pipeline_ui.py 的仓库目录。")
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(root))
    demo = importlib.import_module(module)
    with mount(demo, env_file=args.env_file, jobs_dir=args.jobs_dir) as handler:
        with ThreadingHTTPServer(("127.0.0.1", args.port), handler) as server:
            print(f"qyx + 建筑乐高  http://127.0.0.1:{server.server_port}/", flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
            finally:
                for name in ("THREE_D", "ARUCO"):
                    controller = getattr(demo, name, None)
                    if controller is not None:
                        controller.stop()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    main()
