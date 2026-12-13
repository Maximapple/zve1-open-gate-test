import io
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "windows/tools/camera_tests/CT6_memory_read_check"))
import zv_apply  # noqa: E402


class ZvApplyFlagsTests(unittest.TestCase):
    def test_firmware_shown_flag_and_interactive(self):
        buf = io.StringIO()
        with mock.patch("builtins.input", side_effect=AssertionError("unexpected input")), redirect_stdout(buf):
            self.assertEqual(zv_apply.firmware_shown(zv_apply.FIRMWARE), zv_apply.FIRMWARE)
        self.assertIn("--firmware", buf.getvalue())

        with mock.patch("builtins.input", side_effect=AssertionError("unexpected input")), redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit) as cm:
                zv_apply.firmware_shown("9.99")
        self.assertIn("Nothing was sent", str(cm.exception))

        with mock.patch("builtins.input", return_value=f" {zv_apply.FIRMWARE} "):
            self.assertEqual(zv_apply.firmware_shown(None), zv_apply.FIRMWARE)

    def test_confirmed_flag_and_interactive(self):
        with mock.patch("builtins.input", side_effect=AssertionError("unexpected input")), redirect_stdout(io.StringIO()):
            self.assertTrue(zv_apply.confirmed(True))

        with mock.patch("builtins.input", return_value="YES"):
            self.assertTrue(zv_apply.confirmed(False))
        with mock.patch("builtins.input", return_value="no"):
            self.assertFalse(zv_apply.confirmed(False))

    def test_main_accepts_firmware_and_yes_without_prompting(self):
        called = []
        with mock.patch.object(sys, "argv", ["zv_apply.py", "apply", "--firmware", zv_apply.FIRMWARE, "-y"]), \
                mock.patch("builtins.input", side_effect=AssertionError("unexpected input")), \
                mock.patch.object(zv_apply, "one_session_apply", side_effect=lambda *a: called.append(a)), \
                redirect_stdout(io.StringIO()):
            zv_apply.main()
        self.assertEqual(len(called), 1)
        self.assertEqual(called[0][0], "apply")


if __name__ == "__main__":
    unittest.main()
