import os
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "windows/tools/camera_tests/CT6_memory_read_check"))
sys.path.insert(0, str(ROOT / "contrib/zv-e1/awb_fx2"))
import zv_apply  # noqa: E402   (adds the CT1 folder to the path)
import ct1_common as c  # noqa: E402
import zv_run  # noqa: E402
import build_awb_fx2 as EMU  # noqa: E402


class Burst80Step(unittest.TestCase):
    def test_libraries_are_present_and_pinned(self):
        for step in ("T16", "T17"):
            name, sha, _ = zv_run.WRITE_STEPS[step]
            p = zv_run.S3 / name
            self.assertLessEqual(p.stat().st_size, 65520, step)
            self.assertEqual(c.sha256(p.read_bytes()), sha, step)
        self.assertEqual(zv_run.LEVELS["T16"], 2016)
        self.assertEqual(zv_run.LEVELS["T17"], 2017)

    def test_forms(self):
        self.assertEqual(zv_apply.STEPS["burst80"], ("T16",))
        self.assertEqual(zv_apply.STEPS["burst80-putback"], ("T17",))

    def test_header_changes_only_the_first_interval_of_each_category(self):
        text = (ROOT / "windows/tools/camera_tests/CT6_memory_read_check/helper/expected_words_burst80_zv_v1.h").read_text(encoding="ascii")
        block = text.split("ram_words[] = {")[1].split("};")[0]            # the three changed words, not the guards
        rows = [l for l in block.splitlines() if l.strip().startswith("{ 0x")]
        self.assertEqual(len(rows), 3)
        for r in rows:
            self.assertIn("0x64, 0x64", r)       # stock 100 ms
            self.assertIn("0x50, 0x50", r)       # new 80 ms
        self.assertIn("0x10e0ec4", text)
        self.assertIn("0x49d9b8", text)

    def test_launchers_exist_and_dry_run(self):
        for name in ("burst80_apply", "burst80_putback"):
            self.assertTrue((ROOT / "macos" / (name + ".command")).is_file())
            self.assertTrue((ROOT / "windows" / (name + ".cmd")).is_file())
        for form in ("burst80", "burst80-putback"):
            r = subprocess.run(
                [sys.executable, "-I", "-B", str(ROOT / "windows/tools/camera_tests/CT6_memory_read_check/zv_apply.py"), form, "--dry-run"],
                capture_output=True, text=True, encoding="utf8", errors="replace",
            )
            self.assertEqual(r.returncode, 0, (form, r.stdout, r.stderr))

    def test_elf_unicorn_lifecycle_and_static_cpapp_guards(self):
        hdr = (ROOT / "windows/tools/camera_tests/CT6_memory_read_check/helper/expected_words_burst80_zv_v1.h").read_text(encoding="ascii")
        words = []
        for m in re.finditer(r"\{\s*(0x[0-9a-f]+),\s*\{([^}]+)\},\s*\{([^}]+)\}\s*\}", hdr):
            va = int(m.group(1), 16)
            old = bytes(int(x, 16) for x in m.group(2).split(","))
            new = bytes(int(x, 16) for x in m.group(3).split(","))
            words.append((va, old, new))
        guards = []
        for m in re.finditer(r"\{\s*(0x[0-9a-f]+),\s*(\d+),\s*\{([^}]+)\}\s*\}", hdr):
            va, ln = int(m.group(1), 16), int(m.group(2))
            bs = bytes(int(x, 16) for x in m.group(3).split(","))[:ln]
            guards.append((va, bs))

        ram = bytearray(0x1B00000)
        fw_dev = os.environ.get("ZV_FW_DEV")
        if fw_dev:
            cp = (Path(fw_dev) / "nflasha8_unpacked/cpapp-b.bin").read_bytes()
            self.assertEqual(c.sha256(cp), EMU.CP_SHA256)
            ram[: len(cp)] = cp
        for va, bs in guards:
            if fw_dev and va < EMU.CP_BASE + len(cp):
                self.assertEqual(bytes(ram[va - EMU.CP_BASE : va - EMU.CP_BASE + len(bs)]), bs, hex(va))
            else:
                ram[va - EMU.CP_BASE : va - EMU.CP_BASE + len(bs)] = bs
        for va, old, _ in words:
            ram[va - EMU.CP_BASE : va - EMU.CP_BASE + 4] = old

        stock = bytes(ram)
        want_buf = bytearray(ram)
        for va, _, new in words:
            want_buf[va - EMU.CP_BASE : va - EMU.CP_BASE + 4] = new
        want = bytes(want_buf)

        e16 = EMU.audit_elf(zv_run.S3 / zv_run.WRITE_STEPS["T16"][0])
        e17 = EMU.audit_elf(zv_run.S3 / zv_run.WRITE_STEPS["T17"][0])

        work = bytearray(stock)
        rep, st = EMU.run_elf_on_cp_ram(e16, work)
        self.assertIn("DONE:", rep)
        self.assertEqual(st["dma_w"], 3)
        self.assertEqual(bytes(work), want)

        rep, st = EMU.run_elf_on_cp_ram(e16, work)
        self.assertIn("NOTHING TO DO", rep)
        self.assertEqual(st["dma_w"], 0)

        rep, st = EMU.run_elf_on_cp_ram(e17, work)
        self.assertIn("DONE:", rep)
        self.assertEqual(bytes(work), stock)

        # Static and runtime guard refusals (incl. 0x10e0ec4 and 0x49d9b8)
        for va, _ in guards:
            bad = bytearray(stock)
            bad[va - EMU.CP_BASE] ^= 1
            snap = bytes(bad)
            rep, st = EMU.run_elf_on_cp_ram(e16, bad)
            self.assertIn("nothing is written", rep)
            self.assertEqual(st["dma_w"], 0)
            self.assertEqual(bytes(bad), snap)

        # Rollback on every write failure
        for lib, start in ((e16, stock), (e17, want)):
            for n in (1, 2, 3):
                r = bytearray(start)
                rep, _ = EMU.run_elf_on_cp_ram(lib, r, fail_write_num=n)
                self.assertIn("NOT DONE: a step failed", rep)
                self.assertEqual(bytes(r), start)


if __name__ == "__main__":
    unittest.main()
