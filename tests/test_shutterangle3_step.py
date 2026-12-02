import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "windows/tools/camera_tests/CT6_memory_read_check"))
import zv_apply  # noqa: E402   (adds the CT1 folder to the path)
import ct1_common as c  # noqa: E402
import zv_run  # noqa: E402

DESIGN = ROOT / "contrib/zv-e1/shutter3/shutterangle3_zv_v1.json"


class ShutterAngle3Step(unittest.TestCase):
    def test_libraries_are_present_and_pinned(self):
        for step in ("u36", "u37", "u38"):
            name, sha, _ = zv_run.WRITE_STEPS[step]
            self.assertEqual(c.sha256((zv_run.S3 / name).read_bytes()), sha, step)

    def test_forms_and_plan(self):
        self.assertEqual(zv_apply.STEPS["shutterangle3-check"], ("u36",))
        self.assertEqual(zv_apply.STEPS["shutterangle3"], ("u36", "u37"))
        self.assertEqual(zv_apply.STEPS["shutterangle3-putback"], ("u38",))
        self.assertEqual(zv_apply.plan_for(zv_apply.STEPS["shutterangle3"], True), ("u36", "u37"))
        self.assertEqual(zv_apply.plan_for(zv_apply.STEPS["shutterangle3-putback"], False), ("u38",))
        self.assertEqual(zv_apply.plan_for(zv_apply.STEPS["apply"], True)[0], "check")

    def test_design_has_14_hooks_and_disjoint_from_dsqmenu(self):
        d = json.loads(DESIGN.read_text(encoding="utf8"))
        hooks = [p for p in d["patches"] if p.get("kind") != "S-cave"]
        self.assertEqual(len(hooks), 14)
        dsq = json.loads((ROOT / "windows/tools/modding/designs/dsqmenu_zv_v1.json").read_text(encoding="utf8"))
        s_spans = [(int(p["file_off"], 16), len(p["old"]) // 2) for p in d["patches"]]
        for site in dsq.get("sites", []):
            a, n = int(site["off"], 16), len(site["old"]) // 2
            self.assertFalse(any(a < s + m and s < a + n for s, m in s_spans), "dsqmenu overlaps at %#x" % a)

    def test_launchers_exist(self):
        for name in ("shutterangle3_apply", "shutterangle3_putback"):
            self.assertTrue((ROOT / "macos" / (name + ".command")).is_file(), name)
            self.assertTrue((ROOT / "windows" / (name + ".cmd")).is_file(), name)

    def test_source_and_emulation_log_present(self):
        base = ROOT / "contrib/zv-e1/shutter3"
        for name in ("build_shutter3.py", "shutterangle3_zv_v1.json", "expected_pb_shutterangle3_zv_v1.h", "emulation_result_shutter3.txt", "README.md"):
            self.assertTrue((base / name).is_file(), name)


if __name__ == "__main__":
    unittest.main()
