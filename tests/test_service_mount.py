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

R = zv_run.R


class ServiceMount(unittest.TestCase):
    def run_known_answer(self, fault):
        lib = zv_run.use("L19")

        def body(session, cam, lib_):
            zv_run.known_answer(session, cam)
        return R.simulate(lib, body, fault=fault)

    def test_unit_with_the_folder_gets_no_extra_packet(self):
        session, sim, stopped = self.run_known_answer(None)
        self.assertIsNone(stopped)
        self.assertEqual(R.sent(session), ["SET_FILE_PATH", "GET_FILE2"])
        self.assertEqual(sim.mount_log, [])

    def test_unit_without_the_folder_is_mounted_once_and_unmounted(self):
        session, sim, stopped = self.run_known_answer("nomount")
        self.assertIsNone(stopped)
        self.assertEqual(R.sent(session), ["SET_FILE_PATH", "GET_FILE2", "JIRITSU_MOUNT", "SET_FILE_PATH", "GET_FILE2", "JIRITSU_MOUNT"])
        self.assertEqual(sim.mount_log, ["0000", "0001"])
        self.assertFalse(sim.mounted)
        self.assertEqual(sim.unexpected, [])

    def test_failed_mount_stops_and_sends_no_unmount(self):
        session, sim, stopped = self.run_known_answer("mountfail")
        self.assertIn("JIRITSU_MOUNT", stopped)
        self.assertEqual(sim.mount_log, ["0000"])
        self.assertEqual(R.sent(session), ["SET_FILE_PATH", "GET_FILE2", "JIRITSU_MOUNT"])

    def test_only_the_two_forms_are_on_the_list(self):
        rules = R.rules(b"x")
        for form, ok in ((b"\x00\x00", True), (b"\x00\x01", True), (b"\x01\x00", False), (b"\x00", False), (b"", False)):
            packet = b"\x01\x10\x02\x40" + form
            if ok:
                self.assertEqual(c.classify_service_packet(c.PFUNC_ADJUST, packet, rules), "JIRITSU_MOUNT")
            else:
                with self.assertRaises(c.GuardRefusal):
                    c.classify_service_packet(c.PFUNC_ADJUST, packet, rules)


if __name__ == "__main__":
    unittest.main()
