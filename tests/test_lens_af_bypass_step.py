import json
import os
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "windows/tools/camera_tests/CT6_memory_read_check"))
sys.path.insert(0, str(ROOT / "contrib/zv-e1/lens_af_bypass"))
import zv_apply  # noqa: E402
import ct1_common as c  # noqa: E402
import zv_run  # noqa: E402
import build_lens_af as LAF  # noqa: E402


class LensAfBypassStep(unittest.TestCase):
    def test_libraries_are_present_and_pinned(self):
        for step in ("laf43", "laf16", "laf17"):
            name, sha, _ = zv_run.WRITE_STEPS[step]
            p = zv_run.S3 / name
            self.assertTrue(p.is_file(), step)
            self.assertLessEqual(p.stat().st_size, 65520, step)
            self.assertEqual(c.sha256(p.read_bytes()), sha, step)

    def test_levels_and_cave_disjoint(self):
        levels = zv_run.LEVELS
        for step in ("laf43", "laf16", "laf17"):
            self.assertGreaterEqual(levels[step], 8000)
        vals = [levels[k] for k in zv_run.WRITE_STEPS]
        self.assertEqual(len(set(vals)), len(vals))
        # Cave 0xc44480..0xc444a4 strictly disjoint from 0xc43ed0..0xc44478 and 0xc0fc98..0xc10000
        self.assertGreaterEqual(LAF.CAVE_VA, 0xC44478)
        self.assertLessEqual(LAF.CAVE_VA + len(LAF.HELPER_BYTES), 0xC44500)

    def test_forms_launchers_and_desktop(self):
        self.assertEqual(zv_apply.STEPS["lens-af-check"], ("laf43",))
        self.assertEqual(zv_apply.STEPS["lens-af"], ("laf43", "laf16"))
        self.assertEqual(zv_apply.STEPS["lens-af-putback"], ("laf17",))
        self.assertEqual(zv_apply.plan_for(zv_apply.STEPS["lens-af"], True), ("laf43", "laf16"))
        for name in ("lens_af_check", "lens_af_apply", "lens_af_putback"):
            self.assertTrue((ROOT / "macos" / (name + ".command")).is_file(), name)
            self.assertTrue((ROOT / "windows" / (name + ".cmd")).is_file(), name)
        d = json.loads((ROOT / "desktop/kit_options.json").read_text(encoding="utf8"))
        args = [tuple(a["args"]) for a in d["actions"]]
        self.assertIn(("lens-af-check",), args)
        self.assertIn(("lens-af",), args)
        self.assertIn(("lens-af-putback",), args)

    def test_dry_run_and_selftest(self):
        for form in ("lens-af-check", "lens-af", "lens-af-putback"):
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
            self.assertEqual(c.sha256(cp), LAF.CP_SHA256)
            words = LAF.compute_patch_words(cp)
        else:
            cp = bytearray(0xC00000)
            hdr = (ROOT / "windows/tools/camera_tests/CT6_memory_read_check/helper/expected_words_lens_af_bypass_zv_v1.h").read_text()
            words = []
            for m in re.finditer(r"\{\s*(0x[0-9a-f]+),\s*\{([^}]+)\},\s*\{([^}]+)\}\s*\}", hdr):
                va = int(m.group(1), 16)
                old = bytes(int(x, 16) for x in m.group(2).split(","))
                new = bytes(int(x, 16) for x in m.group(3).split(","))
                cp[va - LAF.CP_BASE : va - LAF.CP_BASE + 4] = old
                words.append((va, old, new))
            for m in re.finditer(r"\{\s*(0x[0-9a-f]+),\s*(\d+),\s*\{([^}]+)\}\s*\}", hdr):
                va, ln = int(m.group(1), 16), int(m.group(2))
                bs = bytes(int(x, 16) for x in m.group(3).split(","))[:ln]
                cp[va - LAF.CP_BASE : va - LAF.CP_BASE + ln] = bs
            cp = bytes(cp)

        built = {k: zv_run.S3 / zv_run.WRITE_STEPS[k][0] for k in ("laf43", "laf16", "laf17")}
        e43, e16, e17 = (LAF.audit_elf(built[k]) for k in ("laf43", "laf16", "laf17"))
        stock = bytearray(cp)
        want = bytearray(cp)
        for va, _, new in words:
            want[va - LAF.CP_BASE : va - LAF.CP_BASE + 4] = new

        ram = bytearray(stock)
        rep, st = LAF.run_elf_on_cp_ram(e43, ram, readonly=True)
        self.assertIn("verdict: READY:", rep)
        self.assertEqual(st["dma_w"], [])

        rep, st = LAF.run_elf_on_cp_ram(e16, ram)
        self.assertIn("DONE:", rep)
        self.assertEqual(ram, want)

        rep, st = LAF.run_elf_on_cp_ram(e17, ram)
        self.assertIn("DONE:", rep)
        self.assertEqual(ram, stock)

        if fw_dev:
            stats = LAF.verify_all(cp, built, words)
            self.assertEqual(stats["words"], 16)
            self.assertEqual(stats["refusals"], 31)
            self.assertEqual(stats["rollbacks"], 32)
            self.assertEqual(stats["thumb2"], 17)


if __name__ == "__main__":
    unittest.main()
