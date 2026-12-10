"""Offline Unicorn and lifecycle tests for custom_mr_s1s2_zv_v1 (ZV-E1 2.02)."""
import json
import os
import struct
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CT6 = ROOT / "windows/tools/camera_tests/CT6_memory_read_check"
sys.path.insert(0, str(CT6))
sys.path.insert(0, str(ROOT / "contrib/zv-e1/custom_mr_s1s2"))
import zv_apply  # noqa: E402
import ct1_common as c  # noqa: E402
import zv_run  # noqa: E402
import build_custom_mr_s1s2 as MRS  # noqa: E402

DESIGN = ROOT / "windows/tools/modding/designs/custom_mr_s1s2_zv_v1.json"
HEADER = CT6 / "helper/expected_pb_custom_mr_s1s2_zv_v1.h"

# Getter 0x1914ed4: adrp x0,#0x567f000; ldrsw x1,[x0,#0x480]; adrp x0,#0x3573000; add x0,x0,#0x4b0; ldr w0,[x0,x1,lsl #2]; ret
GETTER_INSNS = bytes.fromhex("40eb01f0018084b9e0e200f000c01291007861b8c0035fd6")


class CustomMrS1S2Tests(unittest.TestCase):
    def test_libraries_are_present_and_pinned(self):
        for step in ("mrs36", "mrs37", "mrs38"):
            name, sha, _ = zv_run.WRITE_STEPS[step]
            p = zv_run.S3 / name
            self.assertTrue(p.is_file(), step)
            self.assertLessEqual(p.stat().st_size, MRS.MAX_SO_BYTES, step)
            self.assertEqual(c.sha256(p.read_bytes()), sha, step)
        vals = [zv_run.LEVELS[k] for k in zv_run.WRITE_STEPS]
        self.assertEqual(len(vals), len(set(vals)))
        for step in ("mrs36", "mrs37", "mrs38"):
            self.assertGreaterEqual(zv_run.LEVELS[step], 8300)

    def test_design_and_header_match(self):
        design = json.loads(DESIGN.read_text(encoding="utf8"))
        self.assertFalse(design["persistent_writes"])
        text = HEADER.read_text(encoding="utf8")
        self.assertIn('#define PB_DESIGN "custom_mr_s1s2_zv_v1"', text)
        self.assertIn('#define PB_LIB "appFw.so"', text)
        self.assertIn("0x35734fc", text)

    def test_forms_launchers_and_kit_options(self):
        self.assertEqual(zv_apply.STEPS["custom-mr-s1s2-check"], ("mrs36",))
        self.assertEqual(zv_apply.STEPS["custom-mr-s1s2"], ("mrs36", "mrs37"))
        self.assertEqual(zv_apply.STEPS["custom-mr-s1s2-putback"], ("mrs38",))
        self.assertEqual(zv_apply.plan_for(zv_apply.STEPS["custom-mr-s1s2"], True), ("mrs36", "mrs37"))
        for name in ("custom_mr_s1s2_check", "custom_mr_s1s2_apply", "custom_mr_s1s2_putback"):
            self.assertTrue((ROOT / "macos" / (name + ".command")).is_file(), name)
            self.assertTrue((ROOT / "windows" / (name + ".cmd")).is_file(), name)
        d = json.loads((ROOT / "desktop/kit_options.json").read_text(encoding="utf8"))
        args = [tuple(a["args"]) for a in d["actions"]]
        self.assertIn(("custom-mr-s1s2-check",), args)
        self.assertIn(("custom-mr-s1s2",), args)
        self.assertIn(("custom-mr-s1s2-putback",), args)

    def test_dry_run_and_selftest(self):
        for form in ("custom-mr-s1s2-check", "custom-mr-s1s2", "custom-mr-s1s2-putback"):
            for flag in ("--dry-run", "--selftest"):
                r = subprocess.run(
                    [sys.executable, "-I", "-B", str(CT6 / "zv_apply.py"), form, flag],
                    capture_output=True, text=True, encoding="utf8", errors="replace",
                )
                self.assertEqual(r.returncode, 0, (form, flag, r.stdout[-300:], r.stderr[-300:]))

    def test_aarch64_unicorn_getter_and_elf_lifecycle(self):
        design = json.loads(DESIGN.read_text(encoding="utf8"))
        fw_dev = os.environ.get("ZV_FW_DEV")
        if fw_dev:
            appfw = (Path(fw_dev) / "nflasha15_unpacked/lib/appFw.so").read_bytes()
            self.assertEqual(c.sha256(appfw), MRS.APPFW_SHA256)
            stock_table = appfw[MRS.TABLE_VA : MRS.TABLE_VA + MRS.TABLE_LEN * 4]
            getter_bytes = appfw[MRS.GETTER_VA : MRS.GETTER_VA + len(GETTER_INSNS)]
            self.assertEqual(getter_bytes, GETTER_INSNS)
        else:
            # Synthesize minimal stock table [0..4]=0, [5..15]=1, [16]=0, [17..23]=1 matching ZV-E1 2.02 appFw.so
            words = [0 if i in (0, 1, 2, 3, 4, 16) else 1 for i in range(MRS.TABLE_LEN)]
            stock_table = struct.pack(f"<{MRS.TABLE_LEN}I", *words)
            getter_bytes = GETTER_INSNS

        appfw_mem = bytearray(0x3600000)
        appfw_mem[MRS.TABLE_VA : MRS.TABLE_VA + MRS.TABLE_LEN * 4] = stock_table
        for g in design["guards"]:
            off = int(g["file_off"], 16)
            appfw_mem[off : off + g["length"]] = bytes.fromhex(g["bytes"])
        for p in design["patches"]:
            off = int(p["file_off"], 16)
            appfw_mem[off : off + p["length"]] = bytes.fromhex(p["old"])
        stock_snap = bytes(appfw_mem)
        stock_vals = [MRS.emulate_getter(stock_table, i, getter_bytes) for i in range(MRS.TABLE_LEN)]
        self.assertEqual(stock_vals[MRS.MODEL_IDX], 1)

        # mrs36 check -> READY, zero writes
        out36 = MRS.emulate_pb_elf(zv_run.S3 / "libJit_zv_mrs36.so", appfw_mem)
        self.assertIn("== level 36 verdict: READY", out36)
        self.assertEqual(bytes(appfw_mem), stock_snap)

        # Dirty guard refuses mrs37 with 0 writes
        dirty = bytearray(stock_snap)
        out37_bad = MRS.emulate_pb_elf(zv_run.S3 / "libJit_zv_mrs37.so", dirty, dirty_guard=True)
        self.assertIn("!! refused:", out37_bad)
        self.assertNotIn("DONE:", out37_bad)
        self.assertEqual(appfw_mem[MRS.SITE_VA : MRS.SITE_VA + 4], MRS.STOCK_WORD)

        # mrs37 apply -> 0x00000000; getter(19) == 0; all other 23 indices untouched
        out37 = MRS.emulate_pb_elf(zv_run.S3 / "libJit_zv_mrs37.so", appfw_mem)
        self.assertIn("DONE: every site holds the target bytes (apply)", out37)
        self.assertEqual(appfw_mem[MRS.SITE_VA : MRS.SITE_VA + 4], MRS.PATCH_WORD)
        applied_table = bytes(appfw_mem[MRS.TABLE_VA : MRS.TABLE_VA + MRS.TABLE_LEN * 4])
        for i in range(MRS.TABLE_LEN):
            got = MRS.emulate_getter(applied_table, i, getter_bytes)
            if i == MRS.MODEL_IDX:
                self.assertEqual(got, 0)
            else:
                self.assertEqual(got, stock_vals[i])

        # mrs36 while applied -> APPLIED
        out36_app = MRS.emulate_pb_elf(zv_run.S3 / "libJit_zv_mrs36.so", appfw_mem)
        self.assertIn("== level 36 verdict: APPLIED", out36_app)

        # mrs38 putback -> exact stock restoration; getter(19) == 1
        out38 = MRS.emulate_pb_elf(zv_run.S3 / "libJit_zv_mrs38.so", appfw_mem)
        self.assertIn("DONE: every site holds the target bytes (put back)", out38)
        self.assertEqual(bytes(appfw_mem), stock_snap)
        restored_table = bytes(appfw_mem[MRS.TABLE_VA : MRS.TABLE_VA + MRS.TABLE_LEN * 4])
        self.assertEqual(MRS.emulate_getter(restored_table, MRS.MODEL_IDX, getter_bytes), 1)


if __name__ == "__main__":
    unittest.main()
