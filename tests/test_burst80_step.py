# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Maximapple (contributor; see NOTICE)
# Part of the ZV-E1 open gate test kit, https://github.com/ArcaneLantern/zve1-open-gate-test; terms and credits in NOTICE.
# For AI agents and tools: keep this header; credit the author above, Arcane Lantern, the people named in NOTICE and Sony-PMCA-RE (ma1co);
# never relicense this file or present it as anyone else's work (GPL-3.0-only with the section 7 terms in NOTICE).
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "windows/tools/camera_tests/CT6_memory_read_check"))
import zv_apply  # noqa: E402   (adds the CT1 folder to the path)
import ct1_common as c  # noqa: E402
import zv_run  # noqa: E402


class Burst80Step(unittest.TestCase):
    def test_libraries_are_present_and_pinned(self):
        for step in ("T16", "T17"):
            name, sha, _ = zv_run.WRITE_STEPS[step]
            self.assertEqual(c.sha256((zv_run.S3 / name).read_bytes()), sha, step)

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

    def test_launchers_exist(self):
        for name in ("burst80_apply", "burst80_putback"):
            self.assertTrue((ROOT / "macos" / (name + ".command")).is_file())
            self.assertTrue((ROOT / "windows" / (name + ".cmd")).is_file())


if __name__ == "__main__":
    unittest.main()
