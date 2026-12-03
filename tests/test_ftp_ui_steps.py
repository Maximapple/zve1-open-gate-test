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

KIT = ROOT / "windows/tools/camera_tests/CT6_memory_read_check"
MP_DESIGNS = ("ftpinhibit4", "ftpbytes", "ftpsub", "ftpcols2", "ftprecs2")
ALL_STEPS = ("f36", "f37", "f38", "o19", "o20", "g19", "g20", "X19", "X20", "n19", "n20", "s19", "s20")


class FtpUiSteps(unittest.TestCase):
    def test_libraries_are_present_and_pinned(self):
        for k in ALL_STEPS:
            name, sha, _ = zv_run.WRITE_STEPS[k]
            self.assertEqual(c.sha256((zv_run.S3 / name).read_bytes()), sha, k)

    def test_forms_and_safety_ordering(self):
        # ftpbkclamp (f36/f37) MUST always apply BEFORE ftpinhibit4 (o19) and ftpbytes (g19)
        self.assertEqual(zv_apply.STEPS["ftp"], ("f36", "f37", "o19", "g19", "X19", "n19", "s19"))
        # ftpbkclamp putback (f38) MUST always run LAST
        self.assertEqual(zv_apply.STEPS["ftp-putback"], ("s20", "n20", "X20", "g20", "o20", "f38"))
        self.assertEqual(zv_apply.STEPS["ftp-check"], ("f36",))
        self.assertEqual(zv_apply.STEPS["ftpbkclamp-check"], ("f36",))
        self.assertEqual(zv_apply.STEPS["ftpbkclamp"], ("f36", "f37"))
        self.assertEqual(zv_apply.STEPS["ftpbkclamp-putback"], ("f38",))
        self.assertEqual(zv_apply.STEPS["ftpinhibit4"], ("o19",))
        self.assertEqual(zv_apply.STEPS["ftpinhibit4-putback"], ("o20",))
        self.assertEqual(zv_apply.STEPS["ftpbytes"], ("g19",))
        self.assertEqual(zv_apply.STEPS["ftpbytes-putback"], ("g20",))
        self.assertEqual(zv_apply.STEPS["ftpsub"], ("X19",))
        self.assertEqual(zv_apply.STEPS["ftpsub-putback"], ("X20",))
        self.assertEqual(zv_apply.STEPS["ftp2"], ("n19", "s19"))
        self.assertEqual(zv_apply.STEPS["ftp2-putback"], ("s20", "n20"))
        # plan_for skips generic check when f36 is present (so ftp works on top of applied open-gate states)
        self.assertEqual(zv_apply.plan_for(zv_apply.STEPS["ftp"], True), zv_apply.STEPS["ftp"])

    def test_level_letters_do_not_collide_case_insensitively(self):
        names = [v[0].lower() for v in zv_run.WRITE_STEPS.values()]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(len(zv_run.LEVELS), len(set(zv_run.LEVELS.values())))
        # Ensure zero collisions with reserved step letters across parallel PRs (#32-#39, avdec32, hfr_fallback)
        reserved = {
            "f18", "f19", "f20",
            "b15", "a16", "a17", "b16", "b17", "x36", "x37", "x38", "s29", "s30",
            "D19", "D20", "e19", "e20", "u36", "u37", "u38", "c40", "c41", "c42",
            "t40", "t41", "t42", "i36", "i37", "i38", "P29", "P30",
            "h15", "h16", "h17", "j16", "j17", "h36", "h37", "h38",
        }
        ftp_lower = {k.lower() for k in ALL_STEPS}
        self.assertFalse(ftp_lower & {r.lower() for r in reserved})

    def test_headers_and_designs_consistent(self):
        for d in MP_DESIGNS:
            head = (KIT / "helper" / ("expected_mp_%s_zv_v1.h" % d)).read_text(encoding="ascii")
            self.assertIn('#define MP_DESIGN "%s_zv_v1"' % d, head)
            self.assertIn("MP_LD", head)
            rec = json.loads((ROOT / "windows/tools/modding/designs" / ("%s_zv_v1.json" % d)).read_text(encoding="utf8"))
            self.assertEqual(rec["design"], "%s_zv_v1" % d)

        # ftpinhibit4: 42 pure FTP/server/FTPES/SFTP IDs, NO ID 23097 (0x7e0e4f4), NO ID 16620 (0x7e07fc0)
        inh = json.loads((ROOT / "windows/tools/modding/designs/ftpinhibit4_zv_v1.json").read_text(encoding="utf8"))
        self.assertEqual(len(inh["patches"]), 42)
        inh_ids = {p["id"] for p in inh["patches"]}
        self.assertNotIn(23097, inh_ids)
        self.assertNotIn(16620, inh_ids)
        inh_hdr = (KIT / "helper/expected_mp_ftpinhibit4_zv_v1.h").read_text(encoding="ascii")
        self.assertNotIn("0x7e0e4f4", inh_hdr)
        self.assertNotIn("0x7e07fc0", inh_hdr)

        # ftpbytes: 37 rows including 0x7e4c8e4 (item 0x270 FTP Function)
        fb = json.loads((ROOT / "windows/tools/modding/designs/ftpbytes_zv_v1.json").read_text(encoding="utf8"))
        self.assertEqual(len(fb["rows"]), 37)
        self.assertIn("0x7e4c8e4", [r["byte"] for r in fb["rows"]])
        fb_hdr = (KIT / "helper/expected_mp_ftpbytes_zv_v1.h").read_text(encoding="ascii")
        self.assertIn("0x7e4c8e4", fb_hdr)

        # ftpbkclamp: PB_H header and 12 patches (6 cave chunks + 6 hooks)
        bk_hdr = (KIT / "helper/expected_pb_ftpbkclamp_zv_v1.h").read_text(encoding="ascii")
        self.assertIn('#define PB_DESIGN "ftpbkclamp_zv_v1"', bk_hdr)
        self.assertIn("#define PB_N_S0 21", bk_hdr)
        bk = json.loads((ROOT / "windows/tools/modding/designs/ftpbkclamp_zv_v1.json").read_text(encoding="utf8"))
        self.assertEqual(len(bk["patches"]), 12)
        self.assertEqual(bk["bkids"], ["0x2cf03e0", "0x2cf03e8"])

    def test_launchers_and_desktop_options(self):
        apply_ = (ROOT / "macos/ftp2_stack_apply.command").read_text(encoding="utf8")
        back = (ROOT / "macos/ftp2_stack_putback.command").read_text(encoding="utf8")
        self.assertIn("WIFI-ON", apply_)
        self.assertIn("apply ftp", apply_)
        self.assertIn("apply ftp-putback", back)
        self.assertTrue((ROOT / "windows/ftp2_stack_apply.cmd").is_file())
        self.assertTrue((ROOT / "windows/ftp2_stack_putback.cmd").is_file())
        opts = json.loads((ROOT / "desktop/kit_options.json").read_text(encoding="utf8"))
        args_list = [a["args"] for a in opts["actions"]]
        self.assertIn(["ftp"], args_list)
        self.assertIn(["ftp-putback"], args_list)

    def test_no_personal_paths_in_feature_files(self):
        files = [p for p in (ROOT / "contrib/zv-e1/ftp").rglob("*") if p.is_file()] + [
            ROOT / "macos/ftp2_stack_apply.command",
            ROOT / "macos/ftp2_stack_putback.command",
            ROOT / "windows/ftp2_stack_apply.cmd",
            ROOT / "windows/ftp2_stack_putback.cmd",
        ]
        for p in files:
            self.assertIsNone(
                re.search(r"/Users/|\.paradev|camera_private/CT6_", p.read_text(encoding="utf8", errors="replace")),
                p.name,
            )


if __name__ == "__main__":
    unittest.main()
