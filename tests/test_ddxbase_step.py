import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "windows/tools/camera_tests/CT6_memory_read_check"))
import zv_apply  # noqa: E402   (adds the CT1 folder to the path)
import ct1_common as c  # noqa: E402
import zv_run  # noqa: E402


class DdxBaseStep(unittest.TestCase):
    def test_libraries_are_present_and_pinned(self):
        for step in ("b15", "a16", "a17", "b16", "b17"):
            name, sha, _ = zv_run.WRITE_STEPS[step]
            self.assertEqual(c.sha256((zv_run.S3 / name).read_bytes()), sha, step)

    def test_forms_and_plan(self):
        self.assertEqual(zv_apply.STEPS["ddxbase-check"], ("b15",))
        self.assertEqual(zv_apply.STEPS["ddxbase"], ("b15", "a16", "b16"))
        self.assertEqual(zv_apply.STEPS["ddxbase-putback"], ("b17", "a17"))
        self.assertEqual(zv_apply.plan_for(zv_apply.STEPS["ddxbase"], True), ("b15", "a16", "b16"))
        self.assertEqual(zv_apply.plan_for(zv_apply.STEPS["ddxbase-putback"], False), ("b17", "a17"))
        self.assertEqual(zv_apply.plan_for(zv_apply.STEPS["apply"], True)[0], "check")

    def test_launchers_exist(self):
        for name in ("ddxbase_apply", "ddxbase_putback"):
            self.assertTrue((ROOT / "macos" / (name + ".command")).is_file(), name)
            self.assertTrue((ROOT / "windows" / (name + ".cmd")).is_file(), name)

    def test_source_and_emulation_log_present(self):
        base = ROOT / "contrib/zv-e1/ddxbase"
        for name in ("build_ddxbase.py", "ddxbase_check.c", "emu_ddxbase.py", "emulation_result_ddxbase.txt", "README.md"):
            self.assertTrue((base / name).is_file(), name)


if __name__ == "__main__":
    unittest.main()
