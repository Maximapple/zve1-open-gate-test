import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "windows/tools/camera_tests/CT6_memory_read_check"))
import zv_apply  # noqa: E402   (adds the CT1 folder to the path)
import ct1_common as c  # noqa: E402
import zv_run  # noqa: E402

DESIGN = ROOT / "windows/tools/modding/designs/og_highbitrate_zv_v1.json"


class HbrStep(unittest.TestCase):
    def test_libraries_are_present_and_pinned(self):
        for step in ("e19", "e20"):
            name, sha, _ = zv_run.WRITE_STEPS[step]
            self.assertEqual(c.sha256((zv_run.S3 / name).read_bytes()), sha, step)

    def test_forms_and_plan(self):
        self.assertEqual(zv_apply.STEPS["hbr"], ("e19",))
        self.assertEqual(zv_apply.STEPS["hbr-putback"], ("e20",))
        self.assertEqual(zv_apply.plan_for(zv_apply.STEPS["hbr"], True), ("e19",))
        self.assertEqual(zv_apply.plan_for(zv_apply.STEPS["hbr-putback"], False), ("e20",))

    def test_design_is_avcam_data_only_and_disjoint_from_ogfile2560(self):
        d = json.loads(DESIGN.read_text(encoding="utf8"))
        patches = d["patches"]
        self.assertEqual(len(patches), 108)
        self.assertTrue(all(p["binary"] == "av-cam.bin" and not p.get("code") for p in patches))
        spans = [(int(p["file_off"], 16), len(p["old"]) // 2) for p in patches]
        designs_dir = ROOT / "windows/tools/modding/designs"
        for fname in ("ogfile2560_hs_s_zv_v1.json", "ogfile2560_hs_s_zv_v2.json"):
            for p in json.loads((designs_dir / fname).read_text(encoding="utf8")).get("patches", []):
                if p.get("binary") == "av-cam.bin":
                    a, n = int(p["file_off"], 16), len(p["old"]) // 2
                    self.assertFalse(any(a < s + m and s < a + n for s, m in spans), "%s overlaps at %#x" % (fname, a))

    def test_launchers_exist(self):
        for name in ("hbr_apply", "hbr_putback"):
            self.assertTrue((ROOT / "macos" / (name + ".command")).is_file(), name)
            self.assertTrue((ROOT / "windows" / (name + ".cmd")).is_file(), name)


if __name__ == "__main__":
    unittest.main()
