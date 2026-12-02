import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "windows/tools/camera_tests/CT6_memory_read_check"))
import zv_apply  # noqa: E402   (adds the CT1 folder to the path)
import ct1_common as c  # noqa: E402
import zv_run  # noqa: E402

DESIGN = ROOT / "windows/tools/modding/designs/ogfilesih2560_zv_v1.json"


class SiHevcStep(unittest.TestCase):
    def test_libraries_are_present_and_pinned(self):
        for step in ("s29", "s30"):
            name, sha, _ = zv_run.WRITE_STEPS[step]
            self.assertEqual(c.sha256((zv_run.S3 / name).read_bytes()), sha, step)

    def test_forms_and_plan(self):
        self.assertEqual(zv_apply.STEPS["sihevc"], ("s29",))
        self.assertEqual(zv_apply.STEPS["sihevc-putback"], ("s30",))
        self.assertEqual(zv_apply.plan_for(zv_apply.STEPS["sihevc"], True), ("s29",))
        self.assertEqual(zv_apply.plan_for(zv_apply.STEPS["sihevc-putback"], False), ("s30",))
        self.assertEqual(zv_apply.plan_for(zv_apply.STEPS["applypal25"] + ("s29",), True)[0], "check")

    def test_design_is_data_only_and_disjoint_from_ogfile2560_and_hevc25(self):
        d = json.loads(DESIGN.read_text(encoding="utf8"))
        self.assertEqual(len(d["patches"]), 30)
        self.assertTrue(all(not p.get("code") for p in d["patches"]))
        by_bin = {}
        for p in d["patches"]:
            by_bin.setdefault(p["binary"], []).append((int(p["file_off"], 16), len(p["old"]) // 2))
        designs_dir = ROOT / "windows/tools/modding/designs"
        for fname in ("ogfile2560_hs_s_zv_v1.json", "ogfile2560_hs_s_zv_v2.json"):
            for p in json.loads((designs_dir / fname).read_text(encoding="utf8")).get("patches", []):
                spans = by_bin.get(p.get("binary"), ())
                a, n = int(p["file_off"], 16), len(p["old"]) // 2
                self.assertFalse(any(a < s + m and s < a + n for s, m in spans), "%s overlaps %s at %#x" % (fname, p["binary"], a))
        hevc = json.loads((designs_dir / "hevc25_zv_v1.json").read_text(encoding="utf8"))
        lm_spans = by_bin.get("libmpr.so", ())
        for item in hevc["sites"] + hevc["guards"]:
            a = int(item["off"], 16)
            n = len(item.get("old") or item["bytes"]) // 2
            self.assertFalse(any(a < s + m and s < a + n for s, m in lm_spans), "hevc25_zv_v1 overlaps at %#x" % a)

    def test_launchers_exist(self):
        for name in ("sihevc_apply", "sihevc_putback"):
            self.assertTrue((ROOT / "macos" / (name + ".command")).is_file(), name)
            self.assertTrue((ROOT / "windows" / (name + ".cmd")).is_file(), name)

    def test_source_and_emulation_log_present(self):
        base = ROOT / "contrib/zv-e1/sihevc"
        for name in ("build_sihevc.py", "ogfilesih2560_zv_v1.json", "expected_mp_ogfilesih2560_zv_v1.h", "emulation_result_sihevc.txt", "README.md"):
            self.assertTrue((base / name).is_file(), name)


if __name__ == "__main__":
    unittest.main()
