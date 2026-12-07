"""覆盖单仓库克隆、已有相邻核心以及显式路径配置。"""

import os
import json
from pathlib import Path
import tempfile
import subprocess
import sys
import unittest
from unittest.mock import patch

from workbench.common.project_config import load_project_config, resolve_core_root
from workbench.interaction.ui_aruco import ArucoService


class CorePathTests(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.parent = Path(self.directory.name)
        self.root = self.parent / "project"
        self.root.mkdir()
        environment = patch.dict(os.environ)
        environment.start()
        self.addCleanup(environment.stop)
        for key in ("LEGOLIZER_ROOT", "ARUCO_ROOT", "ARUCO_PYTHON"):
            os.environ.pop(key, None)

    def test_standalone_clone_uses_bundled_core_and_ar(self) -> None:
        (self.root / "src/legolizer").mkdir(parents=True)
        self.assertEqual(resolve_core_root(self.root), self.root.resolve())
        service = ArucoService(self.root)
        self.assertEqual(service.core, self.root.resolve())
        self.assertEqual(service.ar_root, (self.root / "aruco_lego").resolve())

    def test_existing_parent_layout_keeps_its_core(self) -> None:
        for directory in (self.parent, self.root):
            (directory / "src/legolizer").mkdir(parents=True)
        self.assertEqual(resolve_core_root(self.root), self.parent.resolve())

    def test_explicit_relative_root_overrides_parent(self) -> None:
        (self.parent / "src/legolizer").mkdir(parents=True)
        os.environ["LEGOLIZER_ROOT"] = "."
        self.assertEqual(resolve_core_root(self.root), self.root.resolve())
        self.assertEqual(ArucoService(self.root).core, self.root.resolve())

    def test_explicit_absolute_root_is_respected(self) -> None:
        external = self.parent / "configured-core"
        os.environ["LEGOLIZER_ROOT"] = str(external)
        self.assertEqual(resolve_core_root(self.root), external.resolve())

    def test_missing_core_retains_legacy_fallback(self) -> None:
        self.assertEqual(resolve_core_root(self.root), self.parent.resolve())

    def test_config_directory_takes_priority_and_environment_still_wins(self) -> None:
        (self.root / "config.local.json").write_text(json.dumps({"UNITEX_HOST": "legacy"}))
        (self.root / "configs").mkdir()
        (self.root / "configs/config.local.json").write_text(json.dumps({"UNITEX_HOST": "current"}))
        os.environ.pop("UNITEX_HOST", None)
        load_project_config(self.root)
        self.assertEqual(os.environ["UNITEX_HOST"], "current")
        os.environ["UNITEX_HOST"] = "explicit-environment"
        load_project_config(self.root)
        self.assertEqual(os.environ["UNITEX_HOST"], "explicit-environment")

    def test_legacy_configuration_remains_readable_after_upgrade(self) -> None:
        (self.root / "config.local.json").write_text(json.dumps({"UNITEX_HOST": "legacy"}))
        os.environ.pop("UNITEX_HOST", None)
        load_project_config(self.root)
        self.assertEqual(os.environ["UNITEX_HOST"], "legacy")

    def test_launchers_accept_help_from_outside_the_checkout(self) -> None:
        project = Path(__file__).resolve().parents[2]
        environment = {**os.environ, "PYTHONIOENCODING": "utf-8"}
        for name in ("pipeline_ui.py", "pipeline_2d_to_lego.py"):
            with self.subTest(launcher=name):
                # Windows otherwise decodes the child's UTF-8 help using its local code page.
                result = subprocess.run(
                    [sys.executable, str(project / "scripts/launchers" / name), "--help"],
                    cwd=self.parent, env=environment, capture_output=True, encoding="utf-8", timeout=20,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("--help", result.stdout)


if __name__ == "__main__":
    unittest.main()
