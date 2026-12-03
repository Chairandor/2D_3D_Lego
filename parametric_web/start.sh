#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
python_bin=${PARAMETRIC_PYTHON:-${UI_PYTHON:-}}
if [[ -z "$python_bin" ]]; then
    if [[ -x .venv-hunyuan/bin/python ]]; then python_bin=.venv-hunyuan/bin/python; else python_bin=python3; fi
fi
exec "$python_bin" -m parametric_web.server "$@"
