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


class Hbr2Step(unittest.TestCase):
    def test_forms_and_plan(self):
        self.assertEqual(zv_apply.STEPS["hbr2-check"], ("e18",))
        self.assertEqual(zv_apply.STEPS["hbr2"], ("e18", "e19"))
        self.assertEqual(zv_apply.STEPS["hbr2-putback"], ("e20",))
        self.assertEqual(zv_apply.plan_for(zv_apply.STEPS["hbr2"], True), ("e18", "e19"))
        self.assertEqual(zv_apply.plan_for(zv_apply.STEPS["hbr2-putback"], False), ("e20",))

    def test_counts(self):
        d = json.loads((ROOT / "windows/tools/modding/designs/og_highbitrate2_zv_v1.json").read_text())
        self.assertEqual(d["counts"], {"hevc_380": 6, "hevc_240": 11, "avc_450": 6, "avc_300": 10})
        self.assertEqual(len(d["profiles"]), 33)

    def test_libraries_present_and_pinned(self):
        for k in ("e18", "e19", "e20"):
            name, sha, _ = zv_run.WRITE_STEPS[k]
            p = zv_run.S3 / name
            self.assertTrue(p.is_file(), name)
            b = p.read_bytes()
            self.assertLessEqual(len(b), 65520)
            self.assertEqual(hashlib.sha256(b).hexdigest(), sha)


if __name__ == "__main__":
    unittest.main()
