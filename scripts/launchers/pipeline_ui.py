"""Compatibility entry point; implementation lives in workbench.web.pipeline_ui."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import workbench.web.pipeline_ui as _implementation

if __name__ == "__main__":
    _implementation.main()
else:
    sys.modules[__name__] = _implementation
