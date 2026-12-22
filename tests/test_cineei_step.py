import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "windows/tools/camera_tests/CT6_memory_read_check"))
import zv_apply  # noqa: E402   (adds the CT1 folder to the path)
import ct1_common as c  # noqa: E402
import zv_run  # noqa: E402


class CineEiStep(unittest.TestCase):
    def test_libraries_are_present_and_pinned(self):
        for step in ("c40", "c41", "c42", "t40", "t41", "t42", "i36", "i37", "i38", "h40", "h41", "h42"):
            name, sha, _ = zv_run.WRITE_STEPS[step]
            self.assertEqual(c.sha256((zv_run.S3 / name).read_bytes()), sha, step)

    def test_forms_and_plan(self):
        self.assertEqual(zv_apply.STEPS["cineei-check"], ("c40", "t40", "i36"))
        self.assertEqual(zv_apply.STEPS["cineei"], ("c40", "t40", "i36", "c41", "t41", "i37"))
        self.assertEqual(zv_apply.STEPS["cineei-putback"], ("i38", "t42", "c42"))
        self.assertEqual(zv_apply.STEPS["cineei-hud-check"], ("h40",))
        self.assertEqual(zv_apply.STEPS["cineei-hud"], ("h40", "h41"))
        self.assertEqual(zv_apply.STEPS["cineei-hud-putback"], ("h42",))
        self.assertEqual(zv_apply.plan_for(zv_apply.STEPS["cineei"], True), ("c40", "t40", "i36", "c41", "t41", "i37"))
        self.assertEqual(zv_apply.plan_for(zv_apply.STEPS["cineei-putback"], False), ("i38", "t42", "c42"))
        self.assertEqual(zv_apply.plan_for(zv_apply.STEPS["cineei-hud"], True), ("h40", "h41"))
        self.assertEqual(zv_apply.plan_for(zv_apply.STEPS["cineei-hud-putback"], False), ("h42",))
        self.assertEqual(zv_apply.plan_for(zv_apply.STEPS["apply"], True)[0], "check")

    def test_launchers_exist(self):
        for name in ("cineei_apply", "cineei_putback"):
            self.assertTrue((ROOT / "macos" / (name + ".command")).is_file(), name)
            self.assertTrue((ROOT / "windows" / (name + ".cmd")).is_file(), name)

    def test_source_and_emulation_logs_present(self):
        base = ROOT / "contrib/zv-e1/cineei"
        for rel in (
            "README.md",
            "cineei2/build_cineei2.py",
            "cineei2/emulation_result_cineei2.txt",
            "ceiiso/build_ceiiso.py",
            "ceiiso/emu_ceiiso_result.txt",
            "bkclamp3/build_bkw3.py",
            "bkclamp3/emulation_result_bkclamp3.txt",
            "cineei_hud/gen_cineei_hud_zv.py",
            "cineei_hud/build_cineei_hud.py",
            "cineei_hud/emu_cineei_hud_result.txt",
            "cineei_hud/cineei_hud_zv_v1.json",
            "cineei_hud/expected_ch_cineei_hud_zv_v1.h",
        ):
            self.assertTrue((base / rel).is_file(), rel)


if __name__ == "__main__":
    unittest.main()
