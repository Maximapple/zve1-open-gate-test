import importlib.util
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "windows/tools/camera_tests/CT6_memory_read_check"))
import zv_apply  # noqa: E402
import ct1_common as c  # noqa: E402
import zv_run  # noqa: E402

DESIGN = ROOT / "windows/tools/modding/designs/cardspeed400_zv_v1.json"
CONTRIB_DESIGN = ROOT / "contrib/zv-e1/cardspeed400/cardspeed400_zv_v1.json"
HAS_UNICORN = importlib.util.find_spec("unicorn") is not None


class CardSpeed400Step(unittest.TestCase):
    def test_libraries_are_present_and_pinned(self):
        for step in ("w36", "w37", "w38"):
            name, sha, _ = zv_run.WRITE_STEPS[step]
            self.assertEqual(c.sha256((zv_run.S3 / name).read_bytes()), sha, step)

    def test_level_letters_and_numbers_do_not_collide(self):
        levels = zv_run.LEVELS
        write_keys = [k for k in levels if k in zv_run.WRITE_STEPS]
        self.assertEqual(len({levels[k] for k in write_keys}), len(write_keys))
        for step in ("w36", "w37", "w38"):
            self.assertNotIn(levels[step], [levels[k] for k in write_keys if k != step])
        # Neither w nor W exists elsewhere in WRITE_STEPS
        other_letters = {k[0].lower() for k in zv_run.WRITE_STEPS if k not in ("w36", "w37", "w38")}
        self.assertNotIn("w", other_letters)

    def test_design_sites_inside_guards_and_disjoint_from_full_bypass(self):
        self.assertEqual(DESIGN.read_text(encoding="utf8"), CONTRIB_DESIGN.read_text(encoding="utf8"))
        d = json.loads(DESIGN.read_text(encoding="utf8"))
        g = int(d["guard"]["va"], 16)
        stock = bytes.fromhex(d["guard"]["stock"])
        self.assertEqual(len(stock), d["guard"]["len"])
        self.assertEqual(len(d["sites"]), 2)
        for s in d["sites"]:
            va = int(s["va"], 16)
            self.assertTrue(g <= va and va + 4 <= g + len(stock))
            self.assertEqual(stock[va - g:va - g + 4].hex(), s["stock"])
            # Disjoint from PR #32 cardspeed sites (0xf20d8, 0xf2178)
            self.assertNotIn(va, (0xF20D8, 0xF2178))
        # PR #32 sites are inside our guarded code range and hold stock str w0, [x19]
        for pr32_va in (0xF20D8, 0xF2178):
            self.assertTrue(g <= pr32_va and pr32_va + 4 <= g + len(stock))
            self.assertEqual(stock[pr32_va - g:pr32_va - g + 4].hex(), "600200b9")

        dguards = [(int(dg["va"], 16), bytes.fromhex(dg["stock"])) for dg in d["data_guards"]]
        self.assertEqual(len(d["data_sites"]), 8)
        for s in d["data_sites"]:
            va = int(s["va"], 16)
            self.assertEqual(s["stock"], "04")
            self.assertEqual(s["new"], "03")
            matched = [dg for dg in dguards if dg[0] <= va < dg[0] + len(dg[1])]
            self.assertEqual(len(matched), 1)
            gva, gbytes = matched[0]
            self.assertEqual(gbytes[va - gva:va - gva + 1].hex(), s["stock"])
        # 500M (0x2ed1b1) and 600M (0x2ed199) in Normal_AVC_Intra_4K remain untouched at rateClass 4 inside guard
        g4k_va, g4k_bytes = dguards[0]
        self.assertEqual(g4k_bytes[0x2ED199 - g4k_va], 4)
        self.assertEqual(g4k_bytes[0x2ED1B1 - g4k_va], 4)

    def test_plan_uses_its_own_check(self):
        self.assertEqual(zv_apply.STEPS["cardspeed400-check"], ("w36",))
        self.assertEqual(zv_apply.STEPS["cardspeed400"], ("w36", "w37"))
        self.assertEqual(zv_apply.STEPS["cardspeed400-putback"], ("w38",))
        self.assertEqual(zv_apply.plan_for(zv_apply.STEPS["cardspeed400"], True), ("w36", "w37"))
        self.assertEqual(zv_apply.plan_for(zv_apply.STEPS["apply"], True)[0], "check")

    def test_launchers_and_desktop_window(self):
        for name in ("cardspeed400_apply", "cardspeed400_putback"):
            mac = ROOT / "macos" / (name + ".command")
            win = ROOT / "windows" / (name + ".cmd")
            self.assertTrue(mac.is_file(), mac)
            self.assertTrue(win.is_file(), win)
        d = json.loads((ROOT / "desktop/kit_options.json").read_text(encoding="utf8"))
        args = [tuple(a["args"]) for a in d["actions"]]
        self.assertIn(("cardspeed400",), args)
        self.assertIn(("cardspeed400-putback",), args)

    def test_cli_selftest_and_dry_run(self):
        for form in ("cardspeed400-check", "cardspeed400", "cardspeed400-putback"):
            for flag in ("--selftest", "--dry-run"):
                r = subprocess.run(
                    [sys.executable, "-I", "-B", str(ROOT / "windows/tools/camera_tests/CT6_memory_read_check/zv_apply.py"), form, flag],
                    capture_output=True, text=True, encoding="utf8", errors="replace",
                )
                self.assertEqual(r.returncode, 0, (form, flag, r.stdout[-400:], r.stderr[-400:]))

    @unittest.skipUnless(HAS_UNICORN, "unicorn not installed")
    def test_unicorn_elf_emulation_guards_rollbacks_and_pr32_refusal(self):
        sys.path.insert(0, str(ROOT / "contrib/zv-e1/cardspeed400"))
        import emu_cs400_zv  # noqa: E402

        design = json.loads(DESIGN.read_text(encoding="utf8"))
        libs = {
            36: str(zv_run.S3 / zv_run.WRITE_STEPS["w36"][0]),
            37: str(zv_run.S3 / zv_run.WRITE_STEPS["w37"][0]),
            38: str(zv_run.S3 / zv_run.WRITE_STEPS["w38"][0]),
        }
        libmpr_env = os.environ.get("ZV_LIBMPR")
        if libmpr_env and Path(libmpr_env).is_file():
            mpr_bytes = Path(libmpr_env).read_bytes()
        else:
            mpr_bytes = emu_cs400_zv.sparse_libmpr_from_design(design)
        n_checks, fails, _ = emu_cs400_zv.run_elf_suite(design, libs, mpr_bytes)
        self.assertEqual(fails, [], fails)
        self.assertEqual(n_checks, 32)
        if libmpr_env and Path(libmpr_env).is_file():
            emu_cs400_zv.verify_applied_process_in_unicorn(Path(libmpr_env), libs)


if __name__ == "__main__":
    unittest.main()
