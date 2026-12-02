import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "windows/tools/camera_tests/CT6_memory_read_check"))
import zv_apply  # noqa: E402   (adds the CT1 folder to the path)
import ct1_common as c  # noqa: E402
import zv_run  # noqa: E402

DESIGN = ROOT / "contrib/zv-e1/xml3x2/xml3x2_zv_v1.json"


class Xml3x2Step(unittest.TestCase):
    def test_libraries_are_present_and_pinned(self):
        for step in ("x36", "x37", "x38"):
            name, sha, _ = zv_run.WRITE_STEPS[step]
            self.assertEqual(c.sha256((zv_run.S3 / name).read_bytes()), sha, step)

    def test_forms_and_plan(self):
        self.assertEqual(zv_apply.STEPS["xml3x2-check"], ("x36",))
        self.assertEqual(zv_apply.STEPS["xml3x2"], ("x36", "x37"))
        self.assertEqual(zv_apply.STEPS["xml3x2-putback"], ("x38",))
        self.assertEqual(zv_apply.plan_for(zv_apply.STEPS["xml3x2"], True), ("x36", "x37"))
        self.assertEqual(zv_apply.plan_for(zv_apply.STEPS["xml3x2-putback"], False), ("x38",))
        self.assertEqual(zv_apply.plan_for(zv_apply.STEPS["apply"], True)[0], "check")

    def test_design_does_not_overlap_ogfile_or_hevc25_in_libmpr(self):
        d = json.loads(DESIGN.read_text(encoding="utf8"))
        spans = [(int(p["file_off"], 16), len(p["old"]) // 2) for p in d["patches"]]
        designs_dir = ROOT / "windows/tools/modding/designs"
        for f in sorted(designs_dir.glob("ogfile*.json")):
            for p in json.loads(f.read_text(encoding="utf8")).get("patches", []):
                if p.get("binary") == "libmpr.so":
                    a, n = int(p["file_off"], 16), len(p["old"]) // 2
                    self.assertFalse(any(a < s + m and s < a + n for s, m in spans), "%s overlaps at %#x" % (f.name, a))
        hevc = json.loads((designs_dir / "hevc25_zv_v1.json").read_text(encoding="utf8"))
        for item in hevc["sites"] + hevc["guards"]:
            a = int(item["off"], 16)
            n = len(item.get("old") or item["bytes"]) // 2
            self.assertFalse(any(a < s + m and s < a + n for s, m in spans), "hevc25_zv_v1 overlaps at %#x" % a)

    def test_launchers_exist(self):
        for name in ("xml3x2_apply", "xml3x2_putback"):
            self.assertTrue((ROOT / "macos" / (name + ".command")).is_file(), name)
            self.assertTrue((ROOT / "windows" / (name + ".cmd")).is_file(), name)

    def test_source_and_emulation_log_present(self):
        base = ROOT / "contrib/zv-e1/xml3x2"
        for name in ("build_xml3x2.py", "xml3x2_zv_v1.json", "emulation_result_xml3x2.txt", "README.md"):
            self.assertTrue((base / name).is_file(), name)


if __name__ == "__main__":
    unittest.main()
