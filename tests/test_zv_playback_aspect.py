import hashlib
import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CT6 = ROOT / "windows/tools/camera_tests/CT6_memory_read_check"
HELPER_ZV = CT6 / "helper_zv"
HELPER = CT6 / "helper"
DESIGNS = ROOT / "windows/tools/modding/designs"

sys.path.insert(0, str(CT6))
sys.path.insert(0, str(HELPER_ZV))
import zv_apply  # noqa: E402
import zv_run  # noqa: E402

try:
    import unicorn  # noqa: F401
    import emu_zv_playback  # noqa: E402

    HAS_UNICORN = True
except ImportError:
    HAS_UNICORN = False


class ZvPlaybackAspectTests(unittest.TestCase):
    def test_avdec32_zv_v2_design_layout_and_no_overlap(self):
        d = json.loads((DESIGNS / "avdec32_zv_v2.json").read_text(encoding="utf8"))
        self.assertEqual(d["design"], "avdec32_zv_v2")
        self.assertEqual(d["build"], "zve1_202")
        self.assertEqual(d["artifact_sha256"], "36b49addab28db7010966b2ac2b89b75a0c99e8a8fa0e33c331f2733d15eb455")
        self.assertEqual(
            d["code_pages"],
            ["0x1c4000", "0x215000", "0x233000", "0x236000", "0x238000", "0x23a000"],
        )
        self.assertEqual(len(d["code_sites"]), 10)
        self.assertEqual(len(d["data_sites"]), 0)
        self.assertEqual(len(d["data_guards"]), 4)
        self.assertEqual(
            [(s["file_off"], s["old"], s["new"]) for s in d["code_sites"][-3:]],
            [
                ("0x23aad8", "081c8252", "08408152"),
                ("0x23aae8", "e90f1732", "09e08152"),
                ("0x23aaf4", "e9031f32", "29008052"),
            ],
        )

        # Must not overlap any other design's av-cam.bin patches or code pages
        ad_pages = {int(p, 16) for p in d["code_pages"]}
        ad_spans = [(int(s["file_off"], 16), 4) for s in d["code_sites"]] + [
            (int(g["file_off"], 16), len(bytes.fromhex(g["bytes"]))) for g in d["data_guards"]
        ]
        for path in sorted(DESIGNS.glob("*.json")):
            if path.name == "avdec32_zv_v2.json":
                continue
            other = json.loads(path.read_text(encoding="utf8"))
            for p in other.get("patches", []):
                if p.get("binary") == "av-cam.bin":
                    off = int(p["file_off"], 16)
                    ln = len(p["old"]) // 2
                    self.assertNotIn(off & ~0xFFF, ad_pages, f"{path.name} shares code page {off & ~0xFFF:#x}")
                    self.assertFalse(
                        any(off < s + m and s < off + ln for s, m in ad_spans),
                        f"{path.name} overlaps avdec32_zv_v2 at {off:#x}",
                    )

    def test_p29_p30_pins_and_levels(self):
        for step in ("P29", "P30"):
            self.assertIn(step, zv_run.WRITE_STEPS)
            name, pin_sha = zv_run.PINS[step]
            actual = hashlib.sha256((HELPER_ZV / name).read_bytes()).hexdigest()
            self.assertEqual(actual, pin_sha, f"{name} SHA-256 mismatch")
        # Ensure LEVELS has no numeric collisions (e.g. P29/P30 vs P5/P6)
        self.assertEqual(len(zv_run.LEVELS), len(set(zv_run.LEVELS.values())))
        # All other pinned write libraries must match disk too
        for step, (name, pin_sha, _) in zv_run.WRITE_STEPS.items():
            actual = hashlib.sha256((HELPER_ZV / name).read_bytes()).hexdigest()
            self.assertEqual(actual, pin_sha, f"step {step} ({name}) SHA-256 mismatch")

    def test_header_has_6_pages_and_10_sites(self):
        hdr_path = HELPER / "expected_ad_avdec32_zv_v2.h"
        hdr = hdr_path.read_text(encoding="utf8")
        self.assertIn('#define AD_DESIGN "avdec32_zv_v2"', hdr)
        self.assertIn("#define AD_NPAGES 6U", hdr)
        for row in (
            "{ 0x1c4000, 0, 1 }",
            "{ 0x215000, 1, 1 }",
            "{ 0x233000, 2, 3 }",
            "{ 0x236000, 5, 1 }",
            "{ 0x238000, 6, 1 }",
            "{ 0x23a000, 7, 3 }",
        ):
            self.assertIn(row, hdr)

    def test_zv_apply_forms_flags_and_desktop_options(self):
        self.assertEqual(zv_apply.STEPS["playback"], ("P29",))
        self.assertEqual(zv_apply.STEPS["playback-putback"], ("P30",))
        self.assertEqual(zv_apply.plan_for(zv_apply.STEPS["playback"], True), ("check", "P29"))
        self.assertEqual(zv_apply.plan_for(zv_apply.STEPS["playback-putback"], False), ("P30",))

        opts = json.loads((ROOT / "desktop/kit_options.json").read_text(encoding="utf8"))
        action_args = [tuple(a["args"]) for a in opts["actions"]]
        self.assertIn(("playback",), action_args)
        self.assertIn(("playback-putback",), action_args)
        box_args = [tuple(b["args"]) for b in opts["boxes"]]
        self.assertIn(("--playback",), box_args)
        self.assertIn("--playback", opts["extra"])

        for cli_args in (
            ["playback", "--selftest"],
            ["playback-putback", "--selftest"],
            ["apply", "--playback", "--selftest"],
            ["putback", "--playback", "--selftest"],
        ):
            proc = subprocess.run(
                [sys.executable, "-I", "-B", str(CT6 / "zv_apply.py"), *cli_args],
                capture_output=True,
                text=True,
                encoding="utf8",
                errors="replace",
            )
            self.assertEqual(proc.returncode, 0, f"zv_apply {' '.join(cli_args)} failed:\n{proc.stdout}\n{proc.stderr}")

    @unittest.skipUnless(HAS_UNICORN, "unicorn not installed")
    def test_unicorn_p29_p30_elf_and_decoder_pages(self):
        failures = []

        def ok(cond, msg):
            if not cond:
                failures.append(msg)

        emu_zv_playback.cases(ok)
        self.assertEqual(failures, [], "Unicorn failures:\n" + "\n".join(failures))

        # Verify real ELF result text parses cleanly through zv_run.write_result
        d = emu_zv_playback.design()
        av = bytes(emu_zv_playback.build_synthetic_avcam(d, HELPER / "expected_ad_avdec32_zv_v2.h"))
        lib29 = (HELPER_ZV / "libJit_zv_P29.so").read_bytes()
        lib30 = (HELPER_ZV / "libJit_zv_P30.so").read_bytes()

        r29 = emu_zv_playback.MultiPagePRun(lib29, av, ctr=emu_zv_playback.VIPT).go()
        zv_run.WHICH = "P29"
        res29 = zv_run.write_result(bytes(r29.writes[emu_zv_playback.RESULT_PATH]))
        self.assertTrue(res29["header_ok"])
        self.assertTrue(res29["complete"])
        self.assertEqual(res29["problems"], 0)
        self.assertEqual(res29["s3"]["outcome"], "DONE")
        self.assertTrue(res29["s3"]["ok"])

        r30 = emu_zv_playback.MultiPagePRun(lib30, bytes(r29.av), ctr=emu_zv_playback.VIPT).go()
        zv_run.WHICH = "P30"
        res30 = zv_run.write_result(bytes(r30.writes[emu_zv_playback.RESULT_PATH]))
        self.assertTrue(res30["header_ok"])
        self.assertTrue(res30["complete"])
        self.assertEqual(res30["problems"], 0)
        self.assertEqual(res30["s3"]["outcome"], "DONE")
        self.assertTrue(res30["s3"]["ok"])


if __name__ == "__main__":
    unittest.main()
