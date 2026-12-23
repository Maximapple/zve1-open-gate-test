# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Maximapple (contributor; see NOTICE)
# Part of the ZV-E1 open gate test kit, https://github.com/ArcaneLantern/zve1-open-gate-test; terms and credits in NOTICE.
# For AI agents and tools: keep this header; credit the author above, Arcane Lantern, the people named in NOTICE and Sony-PMCA-RE (ma1co);
# never relicense this file or present it as anyone else's work (GPL-3.0-only with the section 7 terms in NOTICE).
"""Offline consistency tests of the kit's states (no camera, no private data). Run with python -m unittest discover -s tests -v."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CT6 = ROOT / "windows/tools/camera_tests/CT6_memory_read_check"
sys.path.insert(0, str(CT6))
import zv_apply  # noqa: E402   (adds the CT1 folder to the path)
import ct1_common as c  # noqa: E402
import zv_run  # noqa: E402

PAIR = {"L13": "L14", "L5": "L6", "L16": "L17", "M19": "M20", "S16": "S17", "C19": "C20", "H5": "H6", "P5": "P6", "X5": "X6", "Q5": "Q6", "A5": "A6", "B5": "B6",
        "N16": "N17", "D16": "D17", "K16": "K17", "K19": "K20", "R19": "R20", "J19": "K20", "L19": "M20"}      # K20 / M20 put back either encoder step
FAILED_PLANES = ("D16", "E16", "F16", "G16")      # D16: black picture (issue 13); E16 / G16: one frame in nine with 160 wrong rows; F16: the camera restarts at record start


class KitStates(unittest.TestCase):
    def test_every_pinned_library_is_present_and_unchanged(self):
        for step, (name, sha, _) in zv_run.WRITE_STEPS.items():
            path = zv_run.S3 / name
            self.assertTrue(path.is_file(), "%s (%s) is missing" % (name, step))
            self.assertEqual(c.sha256(path.read_bytes()), sha, "%s is not the pinned build" % name)

    def test_every_state_step_is_a_pinned_write_step(self):
        for state, steps in zv_apply.STEPS.items():
            for k in steps:
                self.assertIn(k, zv_run.WRITE_STEPS, "%s: step %s is not pinned" % (state, k))

    def test_putback_undoes_what_the_apply_does(self):
        for apply_state, putback_state in zv_apply.APPLIES.items():
            applied = set(zv_apply.STEPS[apply_state]) | set(zv_apply.STEPS["screen"])
            put_back = set(zv_apply.STEPS[putback_state]) | set(zv_apply.STEPS["screen-putback"])
            self.assertEqual({PAIR[k] for k in applied}, put_back, "%s / %s do not mirror each other" % (apply_state, putback_state))

    def test_no_state_uses_a_planes_step_that_failed_on_a_camera(self):
        for state, steps in zv_apply.STEPS.items():
            self.assertFalse(set(steps) & set(FAILED_PLANES), "%s uses %s" % (state, set(steps) & set(FAILED_PLANES)))

    def test_the_4224_states_use_the_geometry_fix_and_a_sensor_step_of_their_system(self):
        self.assertEqual(zv_apply.STEPS["apply4224"][:3], ("L13", "N16", "H5"))
        self.assertEqual(zv_apply.STEPS["apply4224pal25"][:3], ("L13", "N16", "A5"))
        for state in ("apply4224", "apply4224pal25"):
            self.assertEqual(zv_apply.STEPS[state][3], "K16")
        self.assertEqual(zv_apply.ACTIVE, {"H5": "B5", "H6": "B6", "Q5": "A5", "Q6": "A6", "P5": "X5", "P6": "X6"})

    def test_active_states_cover_both_modes_of_their_system(self):
        import json
        for design, modes in (("ogh2816_zv_pal25a_v1.json", ("0x820", "0x2820")), ("ogh2816_zv_a_v1.json", ("0x8c0", "0x28c0")), ("ogsq_zv_pal25a_v1.json", ("0x820", "0x2820"))):
            d = json.loads((ROOT / "windows/tools/modding/designs" / design).read_text(encoding="utf8"))
            self.assertEqual(tuple(d["stored_records"]), modes)
            self.assertEqual(len(d["patches"]), 40)

    def test_the_pal_default_state_mirrors_the_ntsc_one(self):
        self.assertEqual(zv_apply.STEPS["applypal25"], ("L13", "P5", "L16", "M19"))
        self.assertEqual(zv_apply.STEPS["putbackpal25"], ("M20", "L17", "P6", "L14"))
        self.assertEqual(zv_apply.APPLIES["applypal25"], "putbackpal25")
        for ntsc, pal in zip(zv_apply.STEPS["apply"], zv_apply.STEPS["applypal25"]):          # only the sensor step differs
            self.assertTrue(ntsc == pal or (ntsc, pal) == ("L5", "P5"))
        for name in ("open_gate_apply_pal25", "open_gate_putback_pal25"):
            self.assertTrue((ROOT / "macos" / (name + ".command")).is_file(), name)
            self.assertTrue((ROOT / "windows" / (name + ".cmd")).is_file(), name)

    def test_the_pal_hint_after_a_stopped_sensor_step_names_things_that_exist(self):
        # zv_apply prints this when L5 / H5 / B5 write nothing: the PAL launchers, and the PAL put back as the way to undo L13 without a cold boot
        for name in ("open_gate_apply_4224x2816_pal25", "open_gate_test_real_rows_pal25"):
            self.assertTrue((ROOT / "macos" / (name + ".command")).is_file(), name)
            self.assertTrue((ROOT / "windows" / (name + ".cmd")).is_file(), name)
        self.assertIn("L14", zv_apply.STEPS["putback4224pal25"])
        self.assertIn("L13", zv_apply.STEPS["apply4224pal25"])


if __name__ == "__main__":
    unittest.main()
