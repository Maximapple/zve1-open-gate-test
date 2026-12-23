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


class SiStep(unittest.TestCase):
    def test_libraries_are_present_and_pinned(self):
        for step in ("I19", "I20"):
            name, sha, _ = zv_run.WRITE_STEPS[step]
            self.assertEqual(c.sha256((zv_run.S3 / name).read_bytes()), sha, step)

    def test_level_letters_do_not_collide(self):
        levels = zv_run.LEVELS
        self.assertEqual(len({v for k, v in levels.items() if k in zv_run.WRITE_STEPS}), len([k for k in levels if k in zv_run.WRITE_STEPS]))
        self.assertNotIn(levels["I19"], [v for k, v in levels.items() if k != "I19"])

    def test_sites_do_not_overlap_the_other_encoder_designs(self):
        design = json.loads((ROOT / "windows/tools/modding/designs/ogfilesi2560_zv_v1.json").read_text(encoding="utf8"))
        mine = {(p["binary"], int(p["file_off"], 16), len(p["old"]) // 2) for p in design["patches"]}
        for f in (ROOT / "windows/tools/modding/designs").glob("ogfile*_zv_*.json"):
            if f.name.startswith("ogfilesi"):
                continue
            other = json.loads(f.read_text(encoding="utf8"))
            for p in other.get("patches", []):
                a, n = int(p["file_off"], 16), len(p["old"]) // 2
                for b, o, m in mine:
                    if b == p.get("binary") and (o < a + n and a < o + m) and p["old"] != p.get("new") and f.name not in ("ogfile2560_hs_s_zv_v2.json",):
                        self.fail("%s overlaps at %#x" % (f.name, a))

    def test_dry_run_plans(self):
        import subprocess
        run = lambda *args: subprocess.run([sys.executable, "-I", "-B", str(ROOT / "windows/tools/camera_tests/CT6_memory_read_check/zv_apply.py"), *args, "--dry-run"],
                                           capture_output=True, text=True, encoding="utf8", errors="replace")
        for what in ("apply", "applypal25", "putback", "putbackpal25"):
            r = run(what, "--si")
            self.assertEqual(r.returncode, 0, (what, r.stdout[-300:], r.stderr[-300:]))
            order = [ln.split()[1] for ln in r.stdout.splitlines() if ln[:4].strip().rstrip(".").isdigit() and len(ln.split()) > 1]
            if what.startswith("apply"):
                self.assertEqual(order.index("I19"), order.index("M19") + 1, order)
            else:
                self.assertEqual(order.index("I20") + 1, order.index("M20"), order)
        for what in ("apply4224", "apply4224pal25"):
            self.assertNotEqual(run(what, "--si").returncode, 0, what)
        self.assertNotEqual(run("apply", "--si", "--no-meta").returncode, 0)


if __name__ == "__main__":
    unittest.main()
