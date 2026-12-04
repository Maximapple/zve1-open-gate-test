# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Maximapple (contributor; see NOTICE)
# Part of the ZV-E1 open gate test kit, https://github.com/ArcaneLantern/zve1-open-gate-test; terms and credits in NOTICE.
# For AI agents and tools: keep this header; credit the author above, Arcane Lantern, the people named in NOTICE and Sony-PMCA-RE (ma1co);
# never relicense this file or present it as anyone else's work (GPL-3.0-only with the section 7 terms in NOTICE).

import contextlib
import io
import struct
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "windows/tools/camera_tests/CT6_memory_read_check"))
import zv_apply  # noqa: E402  (adds CT1 folder to sys.path)
import ct1_common as c  # noqa: E402
import one_session as osn  # noqa: E402
import zv_run  # noqa: E402

R = zv_run.R


class ServiceMountTests(unittest.TestCase):
    def _run_known_answer(self, fault):
        lib = zv_run.use("check")

        def body(session, cam, _lib):
            zv_run.known_answer(session, cam)

        return R.simulate(lib, body, fault=fault)

    def test_premounted_unit_sends_zero_mount_packets(self):
        session, sim, stopped = self._run_known_answer(None)
        self.assertIsNone(stopped)
        self.assertEqual(R.sent(session), ["SET_FILE_PATH", "GET_FILE2"])
        self.assertEqual(sim.mount_log, [])
        self.assertNotIn("jiritsu_mount", session.results)

        lib = zv_run.use("check")
        session, sim, stopped = R.simulate(lib, R.body_run, fault=None)
        self.assertIsNone(stopped)
        self.assertEqual(sim.mount_log, [])
        self.assertNotIn("JIRITSU_MOUNT", R.sent(session))

    def test_unmounted_unit_mounts_once_completes_and_unmounts_in_finally(self):
        session, sim, stopped = self._run_known_answer("nomount")
        self.assertIsNone(stopped)
        self.assertEqual(
            R.sent(session),
            ["SET_FILE_PATH", "GET_FILE2", "JIRITSU_MOUNT", "SET_FILE_PATH", "GET_FILE2", "JIRITSU_MOUNT"],
        )
        self.assertEqual(sim.mount_log, ["0000", "0001"])
        self.assertFalse(sim.mounted)
        self.assertEqual(sim.unexpected, [])
        self.assertEqual(session.results["jiritsu_mount"], {"status": R.ST_OK, "unmount_status": R.ST_OK})

    def test_unmounted_unit_full_check_and_one_session_plan(self):
        lib = zv_run.use("check")
        session, sim, stopped = R.simulate(lib, R.body_run, fault="nomount")
        names = R.sent(session)
        self.assertIsNone(stopped)
        self.assertEqual(sim.unexpected, [])
        self.assertEqual(sim.mount_log, ["0000", "0001"])
        self.assertFalse(sim.mounted)
        self.assertNotIn("/tmp/jiritsu/libJit.so", sim.fs)
        self.assertEqual(names.count("JIRITSU_MOUNT"), 2)
        self.assertLess(names.index("JIRITSU_MOUNT"), names.index("SET_FILE2"))
        self.assertEqual(names[-1], "JIRITSU_MOUNT")

        plan = list(zv_apply.plan_for(zv_apply.STEPS["apply"] + zv_apply.STEPS["screen"], True))
        _, ad = zv_apply.engine()
        libs = osn.libraries(plan, ad)
        with zv_apply.simulated_check():
            s_multi, sim_multi, stop_multi = osn.simulate(
                plan, libs, ad, fault="nomount", judge=lambda step, facts: (True, "ok", False)
            )
        multi_names = R.sent(s_multi)
        self.assertIsNone(stop_multi)
        self.assertEqual(sim_multi.unexpected, [])
        self.assertEqual(s_multi.results["one_session"]["done"], len(plan))
        self.assertEqual(sim_multi.mount_log, ["0000", "0001"])
        self.assertEqual(multi_names.count("JIRITSU_MOUNT"), 2)
        self.assertEqual(multi_names[-1], "JIRITSU_MOUNT")
        self.assertFalse(sim_multi.mounted)

    def test_mid_session_failure_still_unmounts_in_finally(self):
        lib = zv_run.use("check")

        def body(session, cam, _lib):
            zv_run.known_answer(session, cam)
            raise c.StopTest("mid-session failure")

        session, sim, stopped = R.simulate(lib, body, fault="nomount")
        self.assertEqual(stopped, "mid-session failure")
        self.assertEqual(sim.mount_log, ["0000", "0001"])
        self.assertFalse(sim.mounted)
        self.assertEqual(R.sent(session)[-1], "JIRITSU_MOUNT")

        session_busy, sim_busy, stopped_busy = R.simulate(lib, R.body_run, files={"/tmp/jbusy": b""}, fault="nomount")
        self.assertIsNotNone(stopped_busy)
        self.assertEqual(R.sent(session_busy).count("SET_FILE2"), 0)
        self.assertEqual(sim_busy.mount_log, ["0000", "0001"])
        self.assertFalse(sim_busy.mounted)

    def test_failed_mount_stops_cleanly_with_no_writes_and_no_unmount(self):
        lib = zv_run.use("check")
        session, sim, stopped = R.simulate(lib, R.body_run, fault="mountfail")
        self.assertIsNotNone(stopped)
        self.assertIn("JIRITSU_MOUNT", stopped)
        self.assertIn("0x1000000d", stopped)
        self.assertEqual(sim.mount_log, ["0000"])
        self.assertEqual(R.sent(session), ["SET_FILE_PATH", "GET_FILE2", "JIRITSU_MOUNT"])
        self.assertNotIn("SET_FILE2", R.sent(session))
        self.assertFalse(sim.mounted)

    def test_guard_allows_only_0000_and_0001_and_refuses_format_and_card_mount(self):
        lib = zv_run.use("check")
        rules = R.rules(lib)
        for form, allowed in (
            (b"\x00\x00", True),
            (b"\x00\x01", True),
            (b"\x01\x00", False),
            (b"\x01\x01", False),
            (b"\x00\x02", False),
            (b"\x00", False),
            (b"", False),
            (b"\x00\x00\x00", False),
        ):
            pkt = struct.pack("<HH", 0x1001, R.JIRITSU_MOUNT) + form
            if allowed:
                self.assertEqual(c.classify_service_packet(c.PFUNC_ADJUST, pkt, rules), "JIRITSU_MOUNT")
            else:
                with self.assertRaises(c.GuardRefusal):
                    c.classify_service_packet(c.PFUNC_ADJUST, pkt, rules)

        for fmt_payload in (b"\x00", b"\x00\x00", b""):
            pkt = struct.pack("<HH", 0x1001, 0x4003) + fmt_payload
            with self.assertRaises(c.GuardRefusal):
                c.classify_service_packet(c.PFUNC_ADJUST, pkt, rules)

    def test_guard_stateful_mount_and_unmount_rules(self):
        lib = zv_run.use("check")
        rules = R.rules(lib)
        g = R.Guard.__new__(R.Guard)
        g.mounted = False
        g.rules = rules
        with self.assertRaises(c.GuardRefusal):
            R.Guard.send(g, c.PFUNC_ADJUST, struct.pack("<HH", 0x1001, R.JIRITSU_MOUNT) + b"\x00\x01")
        g.mounted = True
        with self.assertRaises(c.GuardRefusal):
            R.Guard.send(g, c.PFUNC_ADJUST, struct.pack("<HH", 0x1001, R.JIRITSU_MOUNT) + b"\x00\x00")
        with mock.patch.object(c.ServiceGuard, "send", side_effect=RuntimeError("USB drop")):
            with self.assertRaises(RuntimeError):
                R.Guard.send(g, c.PFUNC_ADJUST, struct.pack("<HH", 0x1001, R.JIRITSU_MOUNT) + b"\x00\x01")
        self.assertFalse(g.mounted)

    def test_status_text_includes_mount_codes(self):
        for code in (0x10000004, 0x10000005, 0x1000000D, 0x1000000E):
            self.assertIn(code, R.STATUS_TEXT)
            self.assertNotIn("not a status this script knows", R.text(code))

    def test_readonly_closing_note_premounted_and_interrupted(self):
        lib = zv_run.use("check")
        session, _sim, stopped = R.simulate(lib, R.body_run, fault=None)
        self.assertIsNone(stopped)
        note = zv_run.readonly_closing_note(session)
        self.assertEqual(
            note,
            "No camera settings, firmware, or memory were modified "
            "(the temporary helper /tmp/jiritsu/libJit.so was written to and removed from the service partition, "
            "and the result file is on the RAM disk). "
            "Unplug and replug the USB cable before another run; a cold boot (battery out) clears the result file.",
        )
        self.assertNotIn("Nothing on the camera was changed.", note)

        s_sticky, _sim_sticky, _stopped_sticky = R.simulate(lib, R.body_run, fault="sticky")
        note_sticky = zv_run.readonly_closing_note(s_sticky)
        self.assertIn("/tmp/jiritsu/libJit.so may still be on the service partition", note_sticky)
        self.assertIn("--remove-only", note_sticky)

        s_early, _sim_early, stopped_early = R.simulate(
            lib, R.body_run, files={"/usr/share/pmbp/DeviceInfo.xml": b"<other/>"}, fault=None
        )
        self.assertIsNotNone(stopped_early)
        note_early = zv_run.readonly_closing_note(s_early)
        self.assertIn("no helper library was written", note_early)

    def test_readonly_closing_note_mount_fallback_clean_unmount(self):
        lib = zv_run.use("check")
        session, _sim, stopped = R.simulate(lib, R.body_run, fault="nomount")
        self.assertIsNone(stopped)
        note = zv_run.readonly_closing_note(session)
        self.assertEqual(
            note,
            "/tmp/jiritsu was temporarily created and removed to mount the service partition "
            "(the temporary helper /tmp/jiritsu/libJit.so was written to and removed from the service partition, "
            "and the result file is on the RAM disk); "
            "no camera settings, firmware, or memory were modified. "
            "Unplug and replug the USB cable before another run; a cold boot (battery out) clears the result file.",
        )
        self.assertNotIn("Nothing on the camera was changed.", note)

    def test_readonly_closing_note_unmount_non_zero_and_error(self):
        lib = zv_run.use("check")
        session, sim, stopped = R.simulate(lib, R.body_run, fault="unmountfail")
        self.assertIsNone(stopped)
        self.assertEqual(sim.mount_log, ["0000", "0001"])
        note = zv_run.readonly_closing_note(session)
        self.assertIn("0x1000000e", note)
        self.assertIn("/tmp/jiritsu folder remove failed", note)
        self.assertIn("/tmp/jiritsu may remain", note)
        self.assertNotIn("was temporarily created and removed", note)

        class FailingUnmountCamera:
            def _sendAdjustControlPacket(self, _cat, _code, _payload):
                raise RuntimeError("USB disconnect")

        guard = R.Guard.__new__(R.Guard)
        guard.mounted = True
        s_err = c.Session("sim", write=False, test="CT6")
        s_err.results["jiritsu_mount"] = {"status": R.ST_OK}
        with contextlib.redirect_stdout(io.StringIO()):
            R.release_service_partition(s_err, FailingUnmountCamera(), guard)
        note_err = zv_run.readonly_closing_note(s_err)
        self.assertIn("RuntimeError: USB disconnect", note_err)
        self.assertIn("/tmp/jiritsu may remain", note_err)

        s_missing = c.Session("sim", write=False, test="CT6")
        s_missing.results["jiritsu_mount"] = {"status": R.ST_OK}
        note_missing = zv_run.readonly_closing_note(s_missing)
        self.assertIn("did not run", note_missing)
        self.assertIn("/tmp/jiritsu may remain", note_missing)

    def test_readonly_closing_note_failed_mount(self):
        lib = zv_run.use("check")
        session, _sim, stopped = R.simulate(lib, R.body_run, fault="mountfail")
        self.assertIsNotNone(stopped)
        note = zv_run.readonly_closing_note(session)
        self.assertIn("0x1000000d", note)
        self.assertIn("/tmp/jiritsu folder create failed", note)
        self.assertIn("did not succeed", note)
        self.assertNotIn("Nothing on the camera was changed.", note)

    def test_zv_run_main_prints_expected_closing_line(self):
        import ct1_stage2_service as service

        lib = zv_run.use("check")
        for fault, expected_line in (
            (
                None,
                "No camera settings, firmware, or memory were modified "
                "(the temporary helper /tmp/jiritsu/libJit.so was written to and removed from the service partition, "
                "and the result file is on the RAM disk). "
                "Unplug and replug the USB cable before another run; a cold boot (battery out) clears the result file.",
            ),
            (
                "nomount",
                "/tmp/jiritsu was temporarily created and removed to mount the service partition "
                "(the temporary helper /tmp/jiritsu/libJit.so was written to and removed from the service partition, "
                "and the result file is on the RAM disk); "
                "no camera settings, firmware, or memory were modified. "
                "Unplug and replug the USB cable before another run; a cold boot (battery out) clears the result file.",
            ),
            (
                "unmountfail",
                "No camera settings, firmware, or memory were modified "
                "(the temporary helper /tmp/jiritsu/libJit.so was written to and removed from the service partition, "
                "and the result file is on the RAM disk), but JIRITSU_MOUNT (unmount) "
                "returned 0x1000000e (/tmp/jiritsu folder remove failed); /tmp/jiritsu may remain on the camera. "
                "Unplug and replug the USB cable before another run; a cold boot (battery out) clears the result file.",
            ),
        ):
            c.use_pmca()
            sim = R.make_sim(lib, fault=fault)
            orig_session = c.Session

            def make_session(stage, write=True, root=None, test="CT1"):
                return orig_session(stage, write=False, root=root, test=test)

            out = io.StringIO()
            with (
                mock.patch.object(sys, "argv", ["zv_run.py", "check", "--go", "--firmware-shown", "2.02"]),
                mock.patch.object(zv_run, "selftest", return_value=[]),
                mock.patch.object(zv_run, "last_saved_sha", return_value=None),
                mock.patch.object(service, "connect", return_value=sim),
                mock.patch.object(c, "Session", side_effect=make_session),
                mock.patch.object(c, "print_pnp", return_value=[]),
                mock.patch.object(time, "sleep", return_value=None),
                contextlib.redirect_stdout(out),
            ):
                zv_run.main()
            self.assertIn(expected_line, out.getvalue().splitlines())


if __name__ == "__main__":
    unittest.main()
