# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
CT6 = ROOT / "windows/tools/camera_tests/CT6_memory_read_check"

sys.path.insert(0, str(CT6.parent / "CT1_usb_first_contact"))
sys.path.insert(0, str(CT6))
import ct1_common as c  # noqa: E402
import ct6_level1_run as R  # noqa: E402
import zv_run  # noqa: E402


class KnownAnswerVersionTests(unittest.TestCase):
    def test_ct6_known_answer_uses_expected_firmware_and_separates_unreadable(self):
        orig_fw = c.EXPECTED_FIRMWARE
        orig_extracted = c.EXTRACTED
        try:
            with tempfile.TemporaryDirectory() as tmp:
                tmp_path = Path(tmp)
                kf = tmp_path / R.KNOWN_FILE
                kf.parent.mkdir(parents=True)
                kf.write_bytes(b"<DeviceInfo/>")
                c.EXTRACTED = tmp_path
                c.EXPECTED_FIRMWARE = "2.02"

                s_ok = c.Session("ka_ok", write=False)
                with mock.patch.object(R, "read_known", return_value=(True, b"<DeviceInfo/>")):
                    R.known_answer(s_ok, object())
                notes = [e.get("text", "") for e in s_ok.events if e.get("kind") == "note"]
                self.assertIn("Known-answer read: DeviceInfo.xml equals the 2.02 file", notes)
                self.assertFalse(any("6.02" in n for n in notes), notes)

                with mock.patch.object(R, "read_known", return_value=(True, b"<other/>")):
                    with self.assertRaises(c.StopTest) as ctx:
                        R.known_answer(c.Session("ka_mismatch", write=False), object())
                self.assertIn("does not match the 2.02 file", str(ctx.exception))
                self.assertNotIn("6.02", str(ctx.exception))

                with mock.patch.object(R, "read_known", return_value=(False, b"")):
                    with self.assertRaises(c.StopTest) as ctx:
                        R.known_answer(c.Session("ka_missing", write=False), object())
                self.assertIn("could not be read", str(ctx.exception))
                self.assertNotIn("does not match", str(ctx.exception))
                self.assertNotIn("6.02", str(ctx.exception))

                c.EXPECTED_FIRMWARE = "6.02"
                s6 = c.Session("ka_602", write=False)
                with mock.patch.object(R, "read_known", return_value=(True, b"<DeviceInfo/>")):
                    R.known_answer(s6, object())
                notes6 = [e.get("text", "") for e in s6.events if e.get("kind") == "note"]
                self.assertIn("Known-answer read: DeviceInfo.xml equals the 6.02 file", notes6)
        finally:
            c.EXPECTED_FIRMWARE = orig_fw
            c.EXTRACTED = orig_extracted

    def test_zv_known_answer_distinguishes_unreadable_0x10000004_vs_mismatch(self):
        lib = zv_run.use("L19")

        # 1. Matching DeviceInfo.xml uses c.EXPECTED_FIRMWARE
        s_ok, _, stopped_ok = R.simulate(lib, lambda s, cam, _lib: zv_run.known_answer(s, cam))
        self.assertIsNone(stopped_ok)
        notes = [e.get("text", "") for e in s_ok.events if e.get("kind") == "note"]
        self.assertTrue(any("DeviceInfo.xml equals the 2.02 file" in n for n in notes), notes)

        # 2. Content mismatch reports EXPECTED_FIRMWARE mismatch
        _, _, stopped_bad = R.simulate(
            lib,
            lambda s, cam, _lib: zv_run.known_answer(s, cam),
            {"/usr/share/pmbp/DeviceInfo.xml": b"<other/>"},
        )
        self.assertIn("is not the file of the 2.02 update", stopped_bad)

        # 3. Missing file reports unreadable, not mismatch
        with mock.patch.object(R, "read_known", return_value=(False, b"")):
            _, _, stopped_missing = R.simulate(
                lib,
                lambda s, cam, _lib: zv_run.known_answer(s, cam),
            )
        self.assertIn("could not be read", stopped_missing)
        self.assertNotIn("is not the file", stopped_missing)

        # 4. Persistent 0x10000004 after mount reports 0x10000004 status, not mismatch
        with mock.patch.object(R, "read", return_value=None) as read_mock:
            read_mock.side_effect = c.StopTest(
                "reading ../../usr/share/pmbp/DeviceInfo.xml: status 0x10000004 (service partition did not mount)"
            )
            _, _, stopped_mount = R.simulate(
                lib,
                lambda s, cam, _lib: zv_run.known_answer(s, cam),
                fault="nomount",
            )
        self.assertIn("0x10000004", stopped_mount)
        self.assertIn("service partition did not mount", stopped_mount)
        self.assertNotIn("is not the file", stopped_mount)


if __name__ == "__main__":
    unittest.main()
