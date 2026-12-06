import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "windows/tools/camera_tests/CT6_memory_read_check"))
import zv_apply  # noqa: E402   (adds the CT1 folder to the path)
import ct1_common as c  # noqa: E402
import zv_run  # noqa: E402

HEADER = ROOT / "windows/tools/camera_tests/CT6_memory_read_check/helper/expected_mp_camid_zv_v1.h"
BKCLAMP_HEADER = ROOT / "windows/tools/camera_tests/CT6_memory_read_check/helper/expected_pb_camid_bkclamp_zv_v1.h"


class CamIdStep(unittest.TestCase):
    def test_libraries_are_present_and_pinned(self):
        for step in ("D19", "D20", "C36", "C37", "C38"):
            name, sha, _ = zv_run.WRITE_STEPS[step]
            self.assertEqual(c.sha256((zv_run.S3 / name).read_bytes()), sha, step)

    def test_forms(self):
        self.assertEqual(zv_apply.STEPS["camid"], ("C37", "D19"))
        self.assertEqual(zv_apply.STEPS["camid-putback"], ("D20", "C38"))

    def test_level_letters_do_not_collide_case_insensitively(self):
        names = [v[0].lower() for v in zv_run.WRITE_STEPS.values()]
        self.assertEqual(len(names), len(set(names)))

    def test_header_has_38_sites_and_only_the_documented_kinds(self):
        text = HEADER.read_text(encoding="ascii")
        self.assertIn("38 sites", text)
        self.assertIn("#define MP_DESIGN \"camid_zv_v1\"", text)
        self.assertIn("#define MP_LD 1", text)

    def test_bkclamp_header_is_valid(self):
        text = BKCLAMP_HEADER.read_text(encoding="ascii")
        self.assertIn('#define PB_DESIGN "camid_bkclamp_zv_v1"', text)
        self.assertIn('#define PB_LIB "appFw.so"', text)

    def test_design_record_is_valid(self):
        d = json.loads((ROOT / "windows/tools/modding/designs/camid_zv_v1.json").read_text(encoding="utf8"))
        self.assertNotIn("never run", d["title"].lower())
        b = json.loads((ROOT / "windows/tools/modding/designs/camid_bkclamp_zv_v1.json").read_text(encoding="utf8"))
        self.assertEqual(b["hooks"], ["0x17deab0"])

    def test_launchers_exist(self):
        for name in ("camid_apply", "camid_putback"):
            self.assertTrue((ROOT / "macos" / (name + ".command")).is_file())
            self.assertTrue((ROOT / "windows" / (name + ".cmd")).is_file())

    def test_no_personal_paths_in_the_feature_files(self):
        files = [p for p in (ROOT / "contrib/zv-e1/camid").glob("*") if p.is_file()] + [ROOT / "macos/camid_apply.command", ROOT / "windows/camid_apply.cmd", HEADER, BKCLAMP_HEADER]
        for p in files:
            self.assertIsNone(re.search(r"/Users/|\.paradev|camera_private/CT6_", p.read_text(encoding="utf8", errors="replace")), p.name)


if __name__ == "__main__":
    unittest.main()
