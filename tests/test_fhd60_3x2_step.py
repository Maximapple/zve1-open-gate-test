import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "windows/tools/camera_tests/CT6_memory_read_check"))
sys.path.insert(0, str(ROOT / "contrib/zv-e1/fhd60_3x2"))
import zv_apply  # noqa: E402
import ct1_common as c  # noqa: E402
import zv_run  # noqa: E402
import build_fhd60_3x2 as FHD  # noqa: E402


class Fhd603x2Step(unittest.TestCase):
    def test_libraries_are_present_pinned_and_dt_needed(self):
        for step in ("fhd49", "fhd5", "fhd6", "fhd18", "fhd19", "fhd20"):
            name, sha, _ = zv_run.WRITE_STEPS[step]
            p = zv_run.S3 / name
            self.assertTrue(p.is_file(), step)
            self.assertLessEqual(p.stat().st_size, 65520, step)
            self.assertEqual(c.sha256(p.read_bytes()), sha, step)
            FHD.audit_elf(p, need_sencore=step in ("fhd49", "fhd5", "fhd6"))

    def test_levels_caves_and_mutual_exclusion_guards(self):
        levels = zv_run.LEVELS
        for step in ("fhd49", "fhd5", "fhd6", "fhd18", "fhd19", "fhd20"):
            self.assertGreaterEqual(levels[step], 8000)
        vals = [levels[k] for k in zv_run.WRITE_STEPS]
        self.assertEqual(len(set(vals)), len(vals))

        d = json.loads(FHD.DESIGN_JSON.read_text(encoding="utf8"))
        cp_cave = next(p for p in d["patches"] if p["id"] == "CP-cave")
        cp_lo = int(cp_cave["ram_address"], 16)
        cp_hi = cp_lo + cp_cave["length"]
        self.assertEqual((cp_lo, cp_hi), (0xC44500, 0xC445E0))
        # Disjoint from lens_af_bypass (0xc44480..0xc444a4), hdmi32_pro (0xc44390..0xc44478), desqueeze_osd (0xc43ed0..0xc44380)
        self.assertGreaterEqual(cp_lo, 0xC444B0)

        lm_cave = next(p for p in d["patches"] if p["id"] == "MPR-cave")
        lm_lo = int(lm_cave["file_off"], 16)
        lm_hi = lm_lo + lm_cave["length"]
        self.assertEqual((lm_lo, lm_hi), (0x675E0, 0x67700))
        # Disjoint from hevc25 (0x67000..0x6706c), xml3x2 (0x67208..0x67268), hfr-fallback (0x673f0..0x67598)
        self.assertGreaterEqual(lm_lo, 0x67598)

        # Mutual-exclusion guard covering 0x1f5ed0..0x1f5eda (hdmi32_zv_v1)
        g_addrs = {int(g["ram_address"], 16): len(bytes.fromhex(g["bytes"])) for g in d["guards"] if g["binary"] == "cpapp-b.bin"}
        self.assertEqual(g_addrs.get(0x1F5ED0), 10)
        self.assertEqual(g_addrs.get(0x108000), 16)

    def test_forms_launchers_and_desktop(self):
        self.assertEqual(zv_apply.STEPS["fhd60-3x2-check"], ("fhd49", "fhd18"))
        self.assertEqual(zv_apply.STEPS["fhd60-3x2"], ("fhd49", "fhd18", "fhd5", "fhd19"))
        self.assertEqual(zv_apply.STEPS["fhd60-3x2-putback"], ("fhd20", "fhd6"))
        self.assertEqual(zv_apply.plan_for(zv_apply.STEPS["fhd60-3x2"], True), ("fhd49", "fhd18", "fhd5", "fhd19"))
        for name in ("fhd60_3x2_check", "fhd60_3x2_apply", "fhd60_3x2_putback"):
            self.assertTrue((ROOT / "macos" / (name + ".command")).is_file(), name)
            self.assertTrue((ROOT / "windows" / (name + ".cmd")).is_file(), name)
        d = json.loads((ROOT / "desktop/kit_options.json").read_text(encoding="utf8"))
        args = [tuple(a["args"]) for a in d["actions"]]
        for form in ("fhd60-3x2-check", "fhd60-3x2", "fhd60-3x2-putback"):
            self.assertIn((form,), args)

    def test_dry_run_selftest_and_readonly_nr_refusal(self):
        script = str(ROOT / "windows/tools/camera_tests/CT6_memory_read_check/zv_apply.py")
        for form in ("fhd60-3x2-check", "fhd60-3x2", "fhd60-3x2-putback"):
            for flag in ("--dry-run", "--selftest"):
                r = subprocess.run(
                    [sys.executable, "-I", "-B", script, form, flag],
                    capture_output=True, text=True, encoding="utf8", errors="replace",
                )
                self.assertEqual(r.returncode, 0, (form, flag, r.stdout[-300:], r.stderr[-300:]))
        bad = subprocess.run(
            [sys.executable, "-I", "-B", script, "fhd60-3x2-check", "--nrv-off"],
            capture_output=True, text=True, encoding="utf8", errors="replace",
        )
        self.assertNotEqual(bad.returncode, 0)

    def test_elf_unicorn_lifecycle_and_refusals(self):
        d = json.loads(FHD.DESIGN_JSON.read_text(encoding="utf8"))
        fw_dev = os.environ.get("ZV_FW_DEV")
        if fw_dev:
            fw = FHD.load_fw(Path(fw_dev))
            cp = fw["cpapp-b.bin"]
            lm = bytearray(fw["libmpr.so"])
            av = bytearray(fw["av-cam.bin"])
            self.assertGreaterEqual(FHD.verify_thumb2_hooks(cp, d), 12)
            self.assertGreaterEqual(FHD.verify_arm64_caves(bytes(lm), d), 18)
        else:
            cp_arr = bytearray(0x1000000)
            lm = bytearray(FHD.LOAD0_LIBMPR)
            av = bytearray(0x400000)
            bins = {"cpapp-b.bin": cp_arr, "libmpr.so": lm, "av-cam.bin": av}
            for g in d["guards"]:
                gb = bytes.fromhex(g["bytes"])
                off = int(g["file_off"], 16)
                bins[g["binary"]][off : off + len(gb)] = gb
            for p in d["patches"]:
                ob = bytes.fromhex(p["old"])
                off = int(p["file_off"], 16)
                bins[p["binary"]][off : off + len(ob)] = ob
            cp = bytes(cp_arr)

        elfs = {
            k: FHD.audit_elf(zv_run.S3 / zv_run.WRITE_STEPS[k][0], need_sencore=k in ("fhd49", "fhd5", "fhd6"))
            for k in ("fhd49", "fhd5", "fhd6", "fhd18", "fhd19", "fhd20")
        }

        ram, _ = FHD.make_cp_ram(cp, d, "ntsc", applied=False)
        out, w, _ = FHD.run_cp_elf(elfs["fhd49"], ram, readonly=True)
        self.assertIn("READY:", out)
        self.assertEqual(w, [])

        out, w, _ = FHD.run_cp_elf(elfs["fhd5"], ram)
        self.assertIn("DONE:", out)
        self.assertEqual(w[0], FHD.CP_CAVE_LO)
        self.assertEqual(len(w), 17)

        out, w, _ = FHD.run_cp_elf(elfs["fhd49"], ram, readonly=True)
        self.assertIn("APPLIED:", out)
        self.assertEqual(w, [])

        out, w, _ = FHD.run_cp_elf(elfs["fhd6"], ram)
        self.assertIn("DONE:", out)
        self.assertEqual(w[-1], FHD.CP_CAVE_LO)

        # Mutual-exclusion guard against hdmi32_zv_v1 (0x1f5ed0 -> file_off 0xeded0)
        ram_hdmi, _ = FHD.make_cp_ram(cp, d, "ntsc", applied=False)
        ram_hdmi[0xEDED0] ^= 0xFF
        snap = bytes(ram_hdmi)
        out, w, _ = FHD.run_cp_elf(elfs["fhd5"], ram_hdmi)
        self.assertIn("nothing is written", out)
        self.assertEqual(w, [])
        self.assertEqual(bytes(ram_hdmi), snap)

        # Main processor lifecycle
        lm0, av0 = bytes(lm), bytes(av)
        out, lw, _ = FHD.run_mp_elf(elfs["fhd18"], lm, av, readonly=True)
        self.assertIn("READY:", out)
        self.assertEqual(lw, [])

        out, lw, _ = FHD.run_mp_elf(elfs["fhd19"], lm, av)
        self.assertIn("DONE:", out)
        self.assertEqual(lw[:18], [FHD.MPR_CAVE_LO + 16 * i for i in range(18)])

        out, lw, _ = FHD.run_mp_elf(elfs["fhd18"], lm, av, readonly=True)
        self.assertIn("APPLIED:", out)
        self.assertEqual(lw, [])

        out, lw, _ = FHD.run_mp_elf(elfs["fhd20"], lm, av)
        self.assertIn("DONE:", out)
        self.assertEqual(lw[-1], FHD.MPR_CAVE_LO)
        self.assertEqual(bytes(lm), lm0)
        self.assertEqual(bytes(av), av0)


if __name__ == "__main__":
    unittest.main()
