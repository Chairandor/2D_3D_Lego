"""Connection settings shared by the stage assistant's relay requests."""

import os
import urllib.parse
import urllib.request
from pathlib import Path

from workbench.common.project_config import read_project_config


USER_AGENT = "codex_cli_rs/0.77.0 (Windows 10.0.26100; x86_64) WindowsTerminal"
DEFAULT_CHAT_MODEL = "gpt-5.6-sol"
ROOT = Path(__file__).resolve().parents[2]
_last_file_model = DEFAULT_CHAT_MODEL


def chat_model() -> str:
    global _last_file_model
    override = os.environ.get("ASSISTANT_RELAY_MODEL")
    if override is not None:
        return override.strip()
    try:
        model = (read_project_config(ROOT) or {}).get("ASSISTANT_RELAY_MODEL")
    except (OSError, ValueError):
        return _last_file_model
    current_model = DEFAULT_CHAT_MODEL if model is None else str(model).strip()
    _last_file_model = current_model
    return current_model


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Do not send the relay credential to a redirected address.
        return None


def base_url() -> str:
    value = os.environ.get("ASSISTANT_RELAY_BASE_URL", "").strip().rstrip("/")
    url = urllib.parse.urlsplit(value)
    if url.scheme != "https" or not url.hostname or url.username or url.password or url.query or url.fragment:
        raise RuntimeError("阶段助手的中转站地址必须是 HTTPS API 地址")
    return value
