# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# Copyright (C) 2026 Maximapple (contributor; see NOTICE)
import hashlib
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CT6 = ROOT / "windows/tools/camera_tests/CT6_memory_read_check"
sys.path.insert(0, str(CT6))
import zv_apply  # noqa: E402
import zv_run  # noqa: E402


class DistcompStep(unittest.TestCase):
    def test_forms_and_plan(self):
        self.assertEqual(zv_apply.STEPS["distcomp-check"], ("o15", "o36"))
        self.assertEqual(zv_apply.STEPS["distcomp"], ("o15", "o36", "o16", "o37"))
        self.assertEqual(zv_apply.STEPS["distcomp-putback"], ("o38", "o17"))
        self.assertEqual(zv_apply.STEPS["distcomp-cp"], ("o15", "o16"))
        self.assertEqual(zv_apply.STEPS["distcomp-ui"], ("o36", "o37"))
        self.assertEqual(zv_apply.plan_for(zv_apply.STEPS["distcomp"], True), ("o15", "o36", "o16", "o37"))
        self.assertEqual(zv_apply.plan_for(zv_apply.STEPS["distcomp-putback"], False), ("o38", "o17"))

    def test_no_nvram_write(self):
        d = json.loads((ROOT / "contrib/zv-e1/distcomp/distcomp_cp_zv_v1.json").read_text())
        for w in d["words"]:
            a = int(w["address"], 16)
            self.assertFalse(a <= 0x019967EF < a + 4)

    def test_libraries_present_and_pinned(self):
        for k in ("o15", "o16", "o17", "o36", "o37", "o38"):
            name, sha, _ = zv_run.WRITE_STEPS[k]
            p = zv_run.S3 / name
            self.assertTrue(p.is_file(), name)
            b = p.read_bytes()
            self.assertLessEqual(len(b), 65520)
            self.assertEqual(hashlib.sha256(b).hexdigest(), sha)

    def test_launchers_and_logs(self):
        for rel in (
            "macos/distcomp_apply.command",
            "macos/distcomp_putback.command",
            "windows/distcomp_apply.cmd",
            "windows/distcomp_putback.cmd",
            "contrib/zv-e1/distcomp/README.md",
            "contrib/zv-e1/distcomp/emulation_result_distcomp.txt",
        ):
            self.assertTrue((ROOT / rel).is_file(), rel)


if __name__ == "__main__":
    unittest.main()
