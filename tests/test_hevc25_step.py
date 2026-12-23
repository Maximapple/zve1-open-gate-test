# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Maximapple (contributor; see NOTICE)
# Part of the ZV-E1 open gate test kit, https://github.com/ArcaneLantern/zve1-open-gate-test; terms and credits in NOTICE.
# For AI agents and tools: keep this header; credit the author above, Arcane Lantern, the people named in NOTICE and Sony-PMCA-RE (ma1co);
# never relicense this file or present it as anyone else's work (GPL-3.0-only with the section 7 terms in NOTICE).
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "windows/tools/camera_tests/CT6_memory_read_check"))
import zv_apply  # noqa: E402   (adds the CT1 folder to the path)
import ct1_common as c  # noqa: E402
import zv_run  # noqa: E402


class Hevc25Step(unittest.TestCase):
    def test_libraries_are_present_and_pinned(self):
        for step in ("H19", "H20"):
            name, sha, _ = zv_run.WRITE_STEPS[step]
            self.assertEqual(c.sha256((zv_run.S3 / name).read_bytes()), sha, step)

    def test_forms_and_flag(self):
        self.assertEqual(zv_apply.STEPS["hevc25"], ("H19",))
        self.assertEqual(zv_apply.STEPS["hevc25-putback"], ("H20",))

    def test_design_does_not_overlap_any_encoder_side_design(self):
        d = json.loads((ROOT / "windows/tools/modding/designs/hevc25_zv_v1.json").read_text(encoding="utf8"))
        spans = [(int(s["off"], 16), len(s["old"]) // 2) for s in d["sites"]] + [(int(g["off"], 16), len(g["bytes"]) // 2) for g in d["guards"]]
        for f in sorted((ROOT / "windows/tools/modding/designs").glob("ogfile*.json")):
            for p in json.loads(f.read_text(encoding="utf8")).get("patches", []):
                if p.get("binary") == "libmpr.so":
                    a, n = int(p["file_off"], 16), len(p["old"]) // 2
                    self.assertFalse(any(a < s + m and s < a + n for s, m in spans), "%s overlaps at %#x" % (f.name, a))

    def test_launchers_exist(self):
        for name in ("hevc25_apply", "hevc25_putback"):
            self.assertTrue((ROOT / "macos" / (name + ".command")).is_file())
            self.assertTrue((ROOT / "windows" / (name + ".cmd")).is_file())


if __name__ == "__main__":
    unittest.main()
