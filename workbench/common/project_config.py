"""Read ignored local configuration; explicit environment variables take priority."""

from __future__ import annotations

import json
import os
from contextlib import ExitStack
from importlib import import_module, util
from pathlib import Path


def load_pymeshlab():
    """Expose the installed package's native libraries during Windows plugin loading."""
    with ExitStack() as dll_paths:
        if os.name == "nt":
            spec = util.find_spec("pymeshlab")
            if spec and spec.origin:
                package = Path(spec.origin).parent
                for directory in (package, package / "lib"):
                    if directory.is_dir():
                        dll_paths.enter_context(os.add_dll_directory(str(directory)))
        return import_module("pymeshlab")


def resolve_core_root(root: Path) -> Path:
    """定位显式配置、已有相邻核心或仓库内附带的三维源码。"""
    if value := os.environ.get("LEGOLIZER_ROOT"):
        path = Path(value)
        return (path if path.is_absolute() else root / path).resolve()
    for candidate in (root.parent, root):
        if (candidate / "src/legolizer").is_dir():
            return candidate.resolve()
    return root.parent.resolve()


def venv_executable(env_dir: Path, name: str) -> Path:
    return env_dir / ("Scripts" if os.name == "nt" else "bin") / (name + ".exe" if os.name == "nt" else name)


def terminate_process_tree(process: object) -> None:
    """Stop only a job launched in its own session, including its GPU children."""
    import signal
    import subprocess

    if process.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    else:
        try:
            if os.getpgid(process.pid) == process.pid:
                os.killpg(process.pid, signal.SIGTERM)
            else:
                process.terminate()
        except ProcessLookupError:
            pass


def read_project_config(root: Path) -> dict | None:
    path = root / "configs" / "config.local.json"
    if not path.is_file():
        path = root / "config.local.json"
    if not path.is_file():
        return None
    values = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(values, dict):
        raise ValueError("config.local.json must be a JSON object")
    return values


def load_project_config(root: Path) -> None:
    values = read_project_config(root)
    if values is None:
        return
    allowed = {
        "UNITEX_HOST",
        "UNITEX_SSH_KEY",
        "UNITEX_REMOTE_ROOT",
        "UNITEX_GPU",
        "HUNYUAN_PYTHON",
        "LEGACY_IMAGE_PYTHON",
        "PROXE_ROOT",
        "PROXE_ENV_SCRIPT",
        "PROXE_RELAY_CONFIG",
        "PROXE_GPU",
        "MODEL_EDIT_BRIDGE_URL",
        "MODEL_EDIT_BRIDGE_TOKEN",
        "LDRAW_DATA_HOME",
        "LDRAW_CACHE_HOME",
        "EXAMPLE_RUNS_ROOT",
        "DASHSCOPE_API_KEY",
        "ASSISTANT_RELAY_BASE_URL",
        "ASSISTANT_RELAY_API_KEY",
        "ASSISTANT_RELAY_MODEL",
        "ASSISTANT_IMAGE_RELAY_API_KEY",
        "ASSISTANT_IMAGE_RELAY_MODEL",
        "INSTRUCTIONS_PYTHON",
        "INSTRUCTIONS_LEOCAD_BIN",
        "INSTRUCTIONS_XVFB_BIN",
        "UNITEX_EXECUTION",
        "LEGO_PYTHON",
        "LEGO_CLI",
        "ARUCO_ROOT",
        "ARUCO_PYTHON",
        "ARUCO_STUDIO_COLORS",
        "ARUCO_CALIBRATION",
        "ORBBEC_SDK_DIR",
        "GEMINI_LAB2_ROOT",
        "LEGOLIZER_ROOT",
        "PROCESSING3D_PYTHON",
        "OPENMASK3D_ROOT",
        "OPENMASK3D_PYTHON",
        "OPENMASK3D_CHECKPOINT",
        "OPENMASK3D_GPU",
        "OPENMASK3D_SSH",
        "OPENMASK3D_SSH_KEY",
        "OPENMASK3D_JOB_ROOT",
        "OPENMASK3D_SCENE_CATALOG",
        "OPENMASK3D_VIEWER_URL",
        "LDRAW_LIBRARY",
    }
    for key, value in values.items():
        if key not in allowed:
            raise ValueError(f"Unknown configuration option: {key}")
        if key == "UNITEX_EXECUTION" and value not in {"local", "ssh"}:
            raise ValueError("UNITEX_EXECUTION must be local or ssh")
        # The assistant reads its model on demand and honors explicit environment overrides.
        if value is not None and key != "ASSISTANT_RELAY_MODEL":
            os.environ.setdefault(key, str(value))

    # pyldraw3 follows the XDG directory convention rather than an app-specific
    # environment variable. Keep the friendly project config names above and
    # translate them once for this process and every child process it starts.
    if value := os.environ.get("LDRAW_DATA_HOME"):
        os.environ.setdefault("XDG_DATA_HOME", value)
    if value := os.environ.get("LDRAW_CACHE_HOME"):
        os.environ.setdefault("XDG_CACHE_HOME", value)
