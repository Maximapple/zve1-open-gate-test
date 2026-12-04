"""Verify one-click combined presets in kit_options.json and launchers."""
import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CT6 = ROOT / "windows/tools/camera_tests/CT6_memory_read_check"


class OneClickPresetsTests(unittest.TestCase):
    def test_preset_actions_and_launchers(self):
        d = json.loads((ROOT / "desktop/kit_options.json").read_text(encoding="utf8"))
        presets = [a for a in d["actions"] if a["name"].startswith(("Preset:", "Put back Preset:"))]
        self.assertGreaterEqual(len(presets), 10)
        for p in presets:
            r = subprocess.run(
                [sys.executable, "-I", "-B", str(CT6 / "zv_apply.py"), *p["args"], "--dry-run"],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(r.returncode, 0, f"{p['args']} failed:\n{r.stdout}\n{r.stderr}")

        for stem in (
            "preset_ntsc_3840_nr_off",
            "preset_pal_3840_hevc_nr_off",
            "preset_pal_4224_300m_nr_off",
        ):
            self.assertTrue((ROOT / "macos" / f"{stem}.command").is_file())
            self.assertTrue((ROOT / "windows" / f"{stem}.cmd").is_file())


if __name__ == "__main__":
    unittest.main()
