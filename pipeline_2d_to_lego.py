"""Compatibility entry point; implementation lives in workbench.pipeline.pipeline_2d_to_lego."""
import sys
import workbench.pipeline.pipeline_2d_to_lego as _implementation

if __name__ == "__main__":
    _implementation.main()
else:
    sys.modules[__name__] = _implementation
