# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# Copyright (C) 2026 Maximapple (contributor; see NOTICE)
import hashlib
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CT6 = ROOT / "windows/tools/camera_tests/CT6_memory_read_check"
sys.path.insert(0, str(CT6))
import zv_apply  # noqa: E402
import zv_run  # noqa: E402


class MymenuRamStep(unittest.TestCase):
    def test_forms_and_plan(self):
        self.assertEqual(zv_apply.STEPS["mymenu-inspect"], ("m36",))
        self.assertEqual(zv_apply.plan_for(zv_apply.STEPS["mymenu-inspect"], False), ("m36",))

    def test_library_present_and_pinned(self):
        name, sha, _ = zv_run.WRITE_STEPS["m36"]
        p = zv_run.S3 / name
        self.assertTrue(p.is_file(), name)
        b = p.read_bytes()
        self.assertLessEqual(len(b), 65520)
        self.assertEqual(hashlib.sha256(b).hexdigest(), sha)

    def test_readonly_source(self):
        src = (ROOT / "contrib/zv-e1/mymenu_ram/zv_mymenu_inspect.c").read_text()
        self.assertNotIn("NR_pwrite64", src)
        self.assertNotIn("O_RDWR", src)


if __name__ == "__main__":
    unittest.main()
