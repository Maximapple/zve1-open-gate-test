import hashlib
import struct
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CT6 = ROOT / "windows/tools/camera_tests/CT6_memory_read_check"
sys.path.insert(0, str(CT6))
import zv_run as R
import zv_apply as A

LEAK_TOKS = (b"/Us" + b"ers/", b".par" + b"adev", b"D08D60" + b"1F53D9")


def _dt_needed(so_bytes: bytes) -> int:
    e_phoff = struct.unpack_from("<Q", so_bytes, 0x20)[0]
    e_phentsize, e_phnum = struct.unpack_from("<HH", so_bytes, 0x36)
    n = 0
    for i in range(e_phnum):
        pt, _, po, _, _, fs, _, _ = struct.unpack_from("<IIQQQQQQ", so_bytes, e_phoff + i * e_phentsize)
        if pt == 2:
            for off in range(po, po + fs, 16):
                tag, _ = struct.unpack_from("<qQ", so_bytes, off)
                if tag == 0:
                    break
                if tag == 1:
                    n += 1
    return n


class Wave28FZvTests(unittest.TestCase):
    def test_wfm2_full_pinned_clean_and_wired(self):
        entries = [
            ("WA16", "libJit_zv_wfm2_apply.so", "8910daa1bd09aab0b9ab65f5d0d8b654efe19051cf1a295898d546b29ec652c2", 8916, 1),
            ("WA17", "libJit_zv_wfm2_putback.so", "9e63202192c87a71079a6a940779b8a1ae829bfe14e4c33bcca6b0f1dfb9846b", 8917, 1),
        ]
        for step, fn, want_sha, want_lvl, want_needed in entries:
            b = (CT6 / "helper_zv" / fn).read_bytes()
            self.assertLessEqual(len(b), 65520)
            self.assertEqual(hashlib.sha256(b).hexdigest(), want_sha)
            self.assertEqual(struct.unpack_from("<H", b, 18)[0], 183)
            self.assertEqual(_dt_needed(b), want_needed)
            for tok in LEAK_TOKS:
                self.assertNotIn(tok, b)
            self.assertEqual(R.WRITE_STEPS[step][:2], (fn, want_sha))
            self.assertEqual(R.PINS[step], (fn, want_sha))
            self.assertEqual(R.LEVELS[step], want_lvl)
        self.assertEqual(A.STEPS["waveform-v2"], ("WA16",))
        self.assertEqual(A.STEPS["waveform-v2-putback"], ("WA17",))
        # WC16/WC17 CP-only option remains intact alongside WA16/WA17
        self.assertEqual(A.STEPS["waveform-v2-cp"], ("WC16",))
        self.assertEqual(A.STEPS["waveform-v2-cp-putback"], ("WC17",))
        vals = list(R.LEVELS.values())
        self.assertEqual(len(vals), len(set(vals)))

    def test_cli_dry_run(self):
        for cmd, step in (("waveform-v2", "WA16"), ("waveform-v2-putback", "WA17")):
            r = subprocess.run(
                [sys.executable, "-I", "-B", str(CT6 / "zv_apply.py"), cmd, "--dry-run"],
                capture_output=True, text=True, check=True,
            )
            self.assertIn(step, r.stdout)
            self.assertIn("OFFLINE-EMULATED ONLY", r.stdout)


if __name__ == "__main__":
    unittest.main()
