import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "windows/tools/camera_tests/CT6_memory_read_check"))
import zv_apply  # noqa: E402
import ct1_common as c  # noqa: E402
import zv_run  # noqa: E402


class HfrFallbackStep(unittest.TestCase):
    def test_libraries_are_present_and_pinned(self):
        for step in ("h15", "h16", "h17", "j16", "j17", "h36", "h37", "h38"):
            name, sha, _ = zv_run.WRITE_STEPS[step]
            self.assertEqual(c.sha256((zv_run.S3 / name).read_bytes()), sha, step)

    def test_forms_and_plan(self):
        self.assertEqual(zv_apply.STEPS["hfr-probe"], ("h15",))
        self.assertEqual(zv_apply.STEPS["hfr-check"], ("h15", "h36"))
        self.assertEqual(zv_apply.STEPS["hfr-fallback"], ("h15", "h36", "h16", "j16", "h37"))
        self.assertEqual(zv_apply.STEPS["hfr-fallback-putback"], ("h38", "j17", "h17"))
        self.assertEqual(zv_apply.plan_for(zv_apply.STEPS["hfr-probe"], False), ("h15",))
        self.assertEqual(zv_apply.plan_for(zv_apply.STEPS["hfr-fallback"], True), ("h15", "h36", "h16", "j16", "h37"))
        self.assertEqual(zv_apply.plan_for(zv_apply.STEPS["hfr-fallback-putback"], False), ("h38", "j17", "h17"))
        self.assertEqual(zv_apply.plan_for(zv_apply.STEPS["apply"], True)[0], "check")

    def test_kit_options_entries(self):
        opts = json.loads((ROOT / "desktop/kit_options.json").read_text(encoding="utf-8"))
        args = [tuple(a["args"]) for a in opts["actions"]]
        self.assertIn(("hfr-probe",), args)
        self.assertIn(("hfr-fallback",), args)
        self.assertIn(("hfr-fallback-putback",), args)

    def test_launchers_exist(self):
        for name in ("hfr_probe", "hfr_fallback_apply", "hfr_fallback_putback"):
            self.assertTrue((ROOT / "macos" / (name + ".command")).is_file(), name)
            self.assertTrue((ROOT / "windows" / (name + ".cmd")).is_file(), name)

    def test_sources_and_emulation_log_present(self):
        base = ROOT / "contrib/zv-e1/hfr_fallback"
        for name in ("build_hfr_fallback.py", "hfr_probe_check.c", "hfr_fallback_zv_v2.json", "emulation_result_hfr_fallback.txt", "README.md"):
            self.assertTrue((base / name).is_file(), name)
        hdrs = ROOT / "windows/tools/camera_tests/CT6_memory_read_check/helper"
        for name in ("expected_hfr_probe_check.h", "expected_words_hfr_cp_cave.h", "expected_words_hfr_cp_main.h", "expected_pb_hfr_fallback_zv_v2.h"):
            self.assertTrue((hdrs / name).is_file(), name)


if __name__ == "__main__":
    unittest.main()
