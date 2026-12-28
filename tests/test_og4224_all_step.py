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


class Og4224AllStep(unittest.TestCase):
    def test_forms_and_plan(self):
        self.assertEqual(zv_apply.STEPS["og4224-all-check"], ("g18",))
        self.assertEqual(zv_apply.STEPS["og4224-all"], ("g18", "g19"))
        self.assertEqual(zv_apply.STEPS["og4224-all-putback"], ("g20",))
        self.assertEqual(zv_apply.STEPS["pb42kblk-check"], ("g36",))
        self.assertEqual(zv_apply.STEPS["pb42kblk"], ("g36", "g37"))
        self.assertEqual(zv_apply.STEPS["pb42kblk-putback"], ("g38",))
        self.assertEqual(zv_apply.plan_for(zv_apply.STEPS["og4224-all"], True), ("g18", "g19"))
        self.assertEqual(zv_apply.plan_for(zv_apply.STEPS["pb42kblk"], True), ("g36", "g37"))

    def test_si_preserved_and_cave_disjoint(self):
        d = json.loads((ROOT / "contrib/zv-e1/og4224_all/ogfile4224_all_zv_v1.json").read_text())
        self.assertEqual(d["counts"]["total"], 92)
        self.assertEqual(d["counts"]["long_gop_promoted"], 84)
        self.assertEqual(d["counts"]["xavc_si_preserved"], 8)
        for p in d["profiles"]:
            if int(p["codec"]) == 0x18:
                self.assertEqual(p["promote"], 0)
                self.assertIn(p["orig_3c"], (7, 8))
        pb = json.loads((ROOT / "contrib/zv-e1/og4224_all/pb42kblk_zv_v1.json").read_text())
        cave = int(pb["cave_va"], 16)
        self.assertTrue(cave >= 0x6725C or cave + 32 <= 0x67208)

    def test_libraries_present_and_pinned(self):
        for k in ("g18", "g19", "g20", "g36", "g37", "g38"):
            name, sha, _ = zv_run.WRITE_STEPS[k]
            p = zv_run.S3 / name
            self.assertTrue(p.is_file(), name)
            b = p.read_bytes()
            self.assertLessEqual(len(b), 65520)
            self.assertEqual(hashlib.sha256(b).hexdigest(), sha)


if __name__ == "__main__":
    unittest.main()
