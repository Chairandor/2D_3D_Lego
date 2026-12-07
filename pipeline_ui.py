"""Compatibility entry point; implementation lives in workbench.web.pipeline_ui."""
import sys
import workbench.web.pipeline_ui as _implementation

if __name__ == "__main__":
    _implementation.main()
else:
    sys.modules[__name__] = _implementation
