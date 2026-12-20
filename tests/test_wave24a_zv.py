import hashlib, json, struct, subprocess, sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CT6 = ROOT / "windows/tools/camera_tests/CT6_memory_read_check"
sys.path.insert(0, str(CT6))
import zv_run as R
import zv_apply as A


class Wave24AZvTests(unittest.TestCase):
    def test_libs_pinned_size_arch_dt_needed_and_clean(self):
        entries = [('HL16', 'libJit_zv_histlvl_apply.so', '2020fe97869af0eeb34e7b36b7756718d2b52422b4541da9083ec8e8090bb43c', 'histlvl_zv_v1', 0), ('HL17', 'libJit_zv_histlvl_putback.so', '49d58a6ee526eff033788970aed386f3909a72218881f101862aa2f5ed1a2558', 'histlvl_zv_v1', 0), ('DC16', 'libJit_zv_dcal_apply.so', 'a6392f615b3eb33b355e569d61c63cd3f3169687f071d9b99131a4a73385ec48', 'dcal_warm_zv_v1', 1), ('DC17', 'libJit_zv_dcal_putback.so', '75e93706ff17a7f5f59613809095e14ed58cf86202f80271362d9db9fc341c4d', 'dcal_warm_zv_v1', 1), ('DP16', 'libJit_zv_dsqpp_apply.so', '89ea4f840e65a4811043f86aa91ef240cd284503f5d6153f10be732ba0d0a091', 'dsqpp_zv_v1', 1), ('DP17', 'libJit_zv_dsqpp_putback.so', 'fe761ab2fd93ea1f106b47f072e9b823cc4afb6403f2f016ca5e0b7a7fafaca6', 'dsqpp_zv_v1', 1)]
        for step, fn, want_sha, design, want_needed in entries:
            b = (CT6 / "helper_zv" / fn).read_bytes()
            self.assertLessEqual(len(b), 65520)
            self.assertEqual(hashlib.sha256(b).hexdigest(), want_sha)
            self.assertEqual(struct.unpack_from("<H", b, 18)[0], 183)
            e_phoff = struct.unpack_from("<Q", b, 0x20)[0]
            e_phentsize, e_phnum = struct.unpack_from("<HH", b, 0x36)
            needed = 0
            for i in range(e_phnum):
                pt, _, po, _, _, fs, _, _ = struct.unpack_from("<IIQQQQQQ", b, e_phoff + i * e_phentsize)
                if pt == 2:
                    for off in range(po, po + fs, 16):
                        tag, _ = struct.unpack_from("<qQ", b, off)
                        if tag == 0:
                            break
                        if tag == 1:
                            needed += 1
            self.assertEqual(needed, want_needed, fn)
            for tok in (b"/Users/", b".paradev", b"D08D601F53D9"):
                self.assertNotIn(tok, b, fn)
            self.assertEqual(R.PINS[step], (fn, want_sha))
            self.assertIn(step, R.LEVELS)
            self.assertIn(step, R.WRITE_STEPS)
            d = json.loads((ROOT / "windows/tools/modding/designs" / f"{design}.json").read_text())
            self.assertTrue(d["ram_only"])
            self.assertIn("OFFLINE-EMULATED ONLY", d["status"])
        vals = list(R.LEVELS.values())
        self.assertEqual(len(vals), len(set(vals)))
        keys = [k.lower() for k in R.WRITE_STEPS]
        self.assertEqual(len(keys), len(set(keys)))

    def test_cli_opt_in_dry_run(self):
        for cmd, step in (
            ("histogram-level-overlay", "HL16"),
            ("histogram-level-overlay-putback", "HL17"),
            ("lcd-display-cal", "DC16"),
            ("lcd-display-cal-putback", "DC17"),
            ("desqueeze-photo-protect", "DP16"),
            ("desqueeze-photo-protect-putback", "DP17"),
        ):
            self.assertEqual(A.STEPS[cmd], (step,))
            r = subprocess.run(
                [sys.executable, "-I", "-B", str(CT6 / "zv_apply.py"), cmd, "--dry-run"],
                capture_output=True, text=True, check=True,
            )
            self.assertIn(step, r.stdout)
            self.assertIn("OFFLINE-EMULATED ONLY", r.stdout)


if __name__ == "__main__":
    unittest.main()
