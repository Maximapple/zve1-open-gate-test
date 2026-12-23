# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Maximapple (contributor; see NOTICE)
# Part of the ZV-E1 open gate test kit, https://github.com/ArcaneLantern/zve1-open-gate-test; terms and credits in NOTICE.
# For AI agents and tools: keep this header; credit the author above, Arcane Lantern, the people named in NOTICE and Sony-PMCA-RE (ma1co);
# never relicense this file or present it as anyone else's work (GPL-3.0-only with the section 7 terms in NOTICE).
import hashlib
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "windows/tools/camera_tests/CT6_memory_read_check"))
import zv_apply  # noqa: E402   (adds the CT1 folder to the path)
import ct1_common as c  # noqa: E402
import zv_run  # noqa: E402

DESIGN = ROOT / "windows/tools/modding/designs/dsqmenu_zv_v1.json"
HEADER = ROOT / "windows/tools/camera_tests/CT6_memory_read_check/helper/expected_pb_dsqmenu_zv_v1.h"


class DsqMenuStep(unittest.TestCase):
    def test_libraries_are_present_and_pinned(self):
        for step in ("d36", "d37", "d38"):
            name, sha, _ = zv_run.WRITE_STEPS[step]
            self.assertEqual(c.sha256((zv_run.S3 / name).read_bytes()), sha, step)

    def test_header_carries_the_designs_block(self):
        design = json.loads(DESIGN.read_text(encoding="utf8"))
        text = HEADER.read_text(encoding="utf8")
        self.assertIn('#define PB_DESIGN "dsqmenu_zv_v1"', text)
        block = bytes.fromhex(design["block"]["image"])
        self.assertEqual(hashlib.sha256(block).hexdigest(), design["block"]["sha256"])
        body = re.search(r"pb_block\[\d+\] = \{(.*?)\n\};", text, re.S).group(1)
        self.assertEqual(bytes(int(x, 16) for x in re.findall(r"0x([0-9a-f]{2})", body)), block)

    def test_sonys_own_apply_path_is_never_referenced(self):
        # the block must not contain the addresses of Sony's De-Squeeze commit, apply or setter (ZV-E1 2.02): the native apply path reaches an unresolved import
        design = json.loads(DESIGN.read_text(encoding="utf8"))
        block = bytes.fromhex(design["block"]["image"])
        for addr in (0x1D61AE0, 0x26F49B4, 0x1D4E61C, 0x17DDBC0):
            self.assertNotIn(addr.to_bytes(4, "little"), block, hex(addr))

    def test_plan_uses_its_own_check(self):
        self.assertEqual(zv_apply.STEPS["dsqmenu"], ("d36", "d37"))
        self.assertEqual(zv_apply.STEPS["dsqmenu-putback"], ("d38",))
        self.assertEqual(zv_apply.plan_for(zv_apply.STEPS["dsqmenu"], True), ("d36", "d37"))
        self.assertEqual(zv_apply.plan_for(zv_apply.STEPS["apply"], True)[0], "check")

    def test_launchers_exist(self):
        for name in ("dsqmenu_apply", "dsqmenu_putback"):
            self.assertTrue((ROOT / "macos" / (name + ".command")).is_file())
            self.assertTrue((ROOT / "windows" / (name + ".cmd")).is_file())

    def test_desktop_window_lists_the_step(self):
        d = json.loads((ROOT / "desktop/kit_options.json").read_text(encoding="utf8"))
        args = [tuple(a["args"]) for a in d["actions"]]
        self.assertIn(("dsqmenu",), args)
        self.assertIn(("dsqmenu-putback",), args)


if __name__ == "__main__":
    unittest.main()
