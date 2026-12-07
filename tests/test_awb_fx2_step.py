import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "windows/tools/camera_tests/CT6_memory_read_check"))
sys.path.insert(0, str(ROOT / "contrib/zv-e1/awb_fx2"))
import zv_apply  # noqa: E402
import ct1_common as c  # noqa: E402
import zv_run  # noqa: E402
import build_awb_fx2 as AWB  # noqa: E402


class AwbFx2Step(unittest.TestCase):
    def test_libraries_are_present_and_pinned(self):
        for step in ("awb43", "awb16", "awb17"):
            name, sha, _ = zv_run.WRITE_STEPS[step]
            p = zv_run.S3 / name
            self.assertTrue(p.is_file(), step)
            self.assertLessEqual(p.stat().st_size, 65520, step)
            self.assertEqual(c.sha256(p.read_bytes()), sha, step)

    def test_levels_are_high_and_disjoint(self):
        levels = zv_run.LEVELS
        for step in ("awb43", "awb16", "awb17"):
            self.assertGreaterEqual(levels[step], 8000)
        vals = [levels[k] for k in zv_run.WRITE_STEPS]
        self.assertEqual(len(set(vals)), len(vals))

    def test_forms_launchers_and_desktop(self):
        self.assertEqual(zv_apply.STEPS["awb-check"], ("awb43",))
        self.assertEqual(zv_apply.STEPS["awb"], ("awb43", "awb16"))
        self.assertEqual(zv_apply.STEPS["awb-putback"], ("awb17",))
        self.assertEqual(zv_apply.plan_for(zv_apply.STEPS["awb"], True), ("awb43", "awb16"))
        for name in ("awb_check", "awb_apply", "awb_putback"):
            self.assertTrue((ROOT / "macos" / (name + ".command")).is_file(), name)
            self.assertTrue((ROOT / "windows" / (name + ".cmd")).is_file(), name)
        d = json.loads((ROOT / "desktop/kit_options.json").read_text(encoding="utf8"))
        args = [tuple(a["args"]) for a in d["actions"]]
        self.assertIn(("awb-check",), args)
        self.assertIn(("awb",), args)
        self.assertIn(("awb-putback",), args)

    def test_dry_run_and_selftest(self):
        for form in ("awb-check", "awb", "awb-putback"):
            for flag in ("--dry-run", "--selftest"):
                r = subprocess.run(
                    [sys.executable, "-I", "-B", str(ROOT / "windows/tools/camera_tests/CT6_memory_read_check/zv_apply.py"), form, flag],
                    capture_output=True, text=True, encoding="utf8", errors="replace",
                )
                self.assertEqual(r.returncode, 0, (form, flag, r.stdout[-300:], r.stderr[-300:]))

    def test_elf_unicorn_lifecycle_and_thumb2(self):
        fw_dev = os.environ.get("ZV_FW_DEV")
        if fw_dev:
            cp = (Path(fw_dev) / "nflasha8_unpacked/cpapp-b.bin").read_bytes()
            self.assertEqual(c.sha256(cp), AWB.CP_SHA256)
        else:
            # Synthesize minimal cpapp-b.bin RAM image from expected_words_awb_fx2_zv_v1.h for offline ELF verification
            cp = bytearray(0x200000)
            hdr = (ROOT / "windows/tools/camera_tests/CT6_memory_read_check/helper/expected_words_awb_fx2_zv_v1.h").read_text()
            import re
            for m in re.finditer(r"\{\s*(0x[0-9a-f]+),\s*\{([^}]+)\},\s*\{([^}]+)\}\s*\}", hdr):
                va = int(m.group(1), 16)
                old = bytes(int(x, 16) for x in m.group(2).split(","))
                cp[va - AWB.CP_BASE : va - AWB.CP_BASE + 4] = old
            for m in re.finditer(r"\{\s*(0x[0-9a-f]+),\s*(\d+),\s*\{([^}]+)\}\s*\}", hdr):
                va, ln = int(m.group(1), 16), int(m.group(2))
                bs = bytes(int(x, 16) for x in m.group(3).split(","))[:ln]
                cp[va - AWB.CP_BASE : va - AWB.CP_BASE + ln] = bs
            cp = bytes(cp)

        built = {k: zv_run.S3 / zv_run.WRITE_STEPS[k][0] for k in ("awb43", "awb16", "awb17")}
        e43, e16, e17 = (AWB.audit_elf(built[k]) for k in ("awb43", "awb16", "awb17"))
        stock = bytearray(cp)
        want = bytearray(cp)
        for va, _, new in AWB.PATCH_WORDS:
            want[va - AWB.CP_BASE : va - AWB.CP_BASE + 4] = new

        ram = bytearray(stock)
        rep, st = AWB.run_elf_on_cp_ram(e43, ram, readonly=True)
        self.assertIn("verdict: READY:", rep)
        self.assertEqual(st["dma_w"], 0)

        rep, st = AWB.run_elf_on_cp_ram(e16, ram)
        self.assertIn("DONE:", rep)
        self.assertEqual(ram, want)

        rep, st = AWB.run_elf_on_cp_ram(e17, ram)
        self.assertIn("DONE:", rep)
        self.assertEqual(ram, stock)

        if fw_dev:
            stats = AWB.verify_all(cp, built)
            self.assertEqual(stats["refusals"], 9)
            self.assertEqual(stats["rollbacks"], 6)
            self.assertEqual(stats["thumb2"], 9)


if __name__ == "__main__":
    unittest.main()
