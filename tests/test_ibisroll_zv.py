"""Offline verification and ARM32 Thumb-2 Unicorn tests for 4-Axis Anamorphic IBIS Roll Lock (`ibisroll_zv_v1`, r16 / r17).

Offline-emulated only, not yet tested on physical hardware.
"""
import hashlib
import json
import os
import re
import struct
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from unicorn import UC_ARCH_ARM, UC_MODE_THUMB, Uc
from unicorn.arm_const import (
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_R1,
    UC_ARM_REG_R2,
    UC_ARM_REG_R3,
    UC_ARM_REG_R12,
    UC_ARM_REG_SP,
)

ROOT = Path(__file__).resolve().parents[1]
CT1 = ROOT / "windows/tools/camera_tests/CT1_usb_first_contact"
CT6 = ROOT / "windows/tools/camera_tests/CT6_memory_read_check"
sys.path.insert(0, str(CT1))
sys.path.insert(0, str(CT6))
import ct1_common as c  # noqa: E402
import zv_apply  # noqa: E402
import zv_run  # noqa: E402

DESIGN_PATH = ROOT / "windows/tools/modding/designs/ibisroll_zv_v1.json"
HEADER_PATH = CT6 / "helper/expected_words_ibisroll_zv_v1.h"


def parse_header():
    text = HEADER_PATH.read_text(encoding="utf8")
    words_block = text.split("ram_words[] = {")[1].split("};")[0]
    words = []
    for m in re.finditer(r"\{\s*(0x[0-9a-fA-F]+),\s*\{([^}]+)\},\s*\{([^}]+)\}\s*\}", words_block):
        addr = int(m.group(1), 16)
        stock = bytes(int(x, 16) for x in m.group(2).split(","))
        changed = bytes(int(x, 16) for x in m.group(3).split(","))
        words.append((addr, stock, changed))
    guards_block = text.split("ram_guards[] = {")[1].split("};")[0]
    guards = []
    for m in re.finditer(r"\{\s*(0x[0-9a-fA-F]+),\s*(\d+),\s*\{([^}]+)\}\s*\}", guards_block):
        addr = int(m.group(1), 16)
        length = int(m.group(2))
        raw = bytes(int(x, 16) for x in m.group(3).split(","))[:length]
        guards.append((addr, length, raw))
    return words, guards


def encode_thumb_movw(rd, imm16):
    imm4 = (imm16 >> 12) & 0xF
    i = (imm16 >> 11) & 1
    imm3 = (imm16 >> 8) & 0x7
    imm8 = imm16 & 0xFF
    return struct.pack("<HH", 0xF240 | (i << 10) | imm4, (imm3 << 12) | (rd << 8) | imm8)


def encode_thumb_bw(from_addr, to_addr):
    offset = to_addr - (from_addr + 4)
    imm24 = offset >> 1
    s = (imm24 >> 23) & 1
    i1 = (~((imm24 >> 22) & 1) ^ s) & 1
    i2 = (~((imm24 >> 21) & 1) ^ s) & 1
    imm10 = (imm24 >> 11) & 0x3FF
    imm11 = imm24 & 0x7FF
    hw1 = 0xF000 | (s << 10) | imm10
    hw2 = 0x9000 | (i1 << 13) | (1 << 12) | (i2 << 11) | imm11
    return struct.pack("<HH", hw1, hw2)


def simulate_level16_checks(mem, words, guards, applying=True):
    """Mirror readcheck.c level16 guard + site check logic: returns (ok, reason)."""
    for addr, length, expected in guards:
        got = bytes(mem.get(addr + i, 0xEE) for i in range(length))
        if got != expected:
            return False, f"guard mismatch at {addr:#x}"
    todo = 0
    for addr, stock, changed in words:
        want_from = stock if applying else changed
        want_to = changed if applying else stock
        got = bytes(mem.get(addr + i, 0xEE) for i in range(4))
        if got == want_from:
            todo += 1
        elif got != want_to:
            return False, f"unexpected site bytes at {addr:#x}: {got.hex()}"
    if todo == 0:
        return True, "NOTHING TO DO"
    for addr, stock, changed in words:
        want_to = changed if applying else stock
        for i, b in enumerate(want_to):
            mem[addr + i] = b
    return True, "DONE"


class IbisRollZvTest(unittest.TestCase):
    def test_libraries_are_present_and_pinned(self):
        for step in ("r16", "r17"):
            name, sha, _ = zv_run.WRITE_STEPS[step]
            path = zv_run.S3 / name
            self.assertTrue(path.is_file(), f"missing {path}")
            self.assertEqual(c.sha256(path.read_bytes()), sha, step)
            # Compiled AArch64 ELF must embed the WORDS_DESIGN string and ram_words/ram_guards tables.
            blob = path.read_bytes()
            self.assertIn(b"ibisroll_zv_v1", blob)

    def test_level_numbers_and_step_ids_do_not_collide(self):
        self.assertEqual(zv_run.LEVELS["r16"], 4216)
        self.assertEqual(zv_run.LEVELS["r17"], 4217)
        vals = [zv_run.LEVELS[k] for k in zv_run.WRITE_STEPS]
        self.assertEqual(len(set(vals)), len(vals))
        lower_keys = [k.lower() for k in zv_run.WRITE_STEPS]
        self.assertEqual(len(set(lower_keys)), len(lower_keys))

    def test_design_header_alignment_and_no_overlap(self):
        design = json.loads(DESIGN_PATH.read_text(encoding="utf8"))
        words, guards = parse_header()
        self.assertEqual(len(words), 5)
        self.assertEqual(len(design["sites"]), 5)
        self.assertEqual(len(guards), 7)
        self.assertEqual(len(design["guards"]), 7)
        for s, (wa, ws, wc) in zip(design["sites"], words):
            sa = int(s["ram_address"], 16)
            self.assertEqual(sa, wa)
            self.assertEqual(sa % 4, 0)
            self.assertLessEqual(sa & 63, 60)
            self.assertEqual(bytes.fromhex(s["old"]), ws)
            self.assertEqual(bytes.fromhex(s["new"]), wc)
            self.assertNotEqual(ws, wc)
        for g, (ga, gl, gb) in zip(design["guards"], guards):
            self.assertEqual(int(g["ram_address"], 16), ga)
            self.assertTrue(0 < gl <= 16)
            self.assertEqual(bytes.fromhex(g["bytes"]), gb)
            for wa, _, _ in words:
                self.assertFalse(ga < wa + 4 and wa < ga + gl)
        # Ensure zero overlap with any other cpapp-b.bin ram_words design.
        my_spans = [(wa, wa + 4) for wa, _, _ in words]
        for other_path in sorted((ROOT / "windows/tools/modding/designs").glob("*.json")):
            if other_path == DESIGN_PATH:
                continue
            other = json.loads(other_path.read_text(encoding="utf8"))
            for item in other.get("sites", []):
                if "ram_address" in item:
                    oa = int(item["ram_address"], 16)
                    on = len(item.get("old", "")) // 2
                    for a0, a1 in my_spans:
                        self.assertFalse(oa < a1 and a0 < oa + on, f"overlap with {other_path.name} at {oa:#x}")

    def test_forms_flags_launchers_and_desktop_options(self):
        self.assertEqual(zv_apply.STEPS["ibisroll"], ("r16",))
        self.assertEqual(zv_apply.STEPS["ibisroll-putback"], ("r17",))
        for name in ("ibisroll_apply", "ibisroll_putback"):
            self.assertTrue((ROOT / "macos" / f"{name}.command").is_file(), name)
            self.assertTrue((ROOT / "windows" / f"{name}.cmd").is_file(), name)
        opts = json.loads((ROOT / "desktop/kit_options.json").read_text(encoding="utf8"))
        actions = [tuple(a["args"]) for a in opts["actions"]]
        self.assertIn(("ibisroll",), actions)
        self.assertIn(("ibisroll-putback",), actions)
        self.assertIn("--ibis-roll-lock", opts["extra"])
        box_args = [tuple(b["args"]) for b in opts["boxes"]]
        self.assertIn(("--ibis-roll-lock",), box_args)

        run = lambda *args: subprocess.run(
            [sys.executable, "-I", "-B", str(CT6 / "zv_apply.py"), *args, "--dry-run"],
            capture_output=True, text=True, encoding="utf8", errors="replace",
        )
        for what, step in (("apply", "r16"), ("putback", "r17"), ("apply4224", "r16"), ("putback4224", "r17"), ("dsqmenu", "r16"), ("dsqmenu-putback", "r17")):
            r = run(what, "--ibis-roll-lock")
            self.assertEqual(r.returncode, 0, (what, r.stdout[-300:], r.stderr[-300:]))
            order = [ln.split()[1] for ln in r.stdout.splitlines() if ln[:4].strip().rstrip(".").isdigit() and len(ln.split()) > 1]
            if step == "r16":
                self.assertEqual(order[-1], "r16", order)
            else:
                self.assertEqual(order[0], "r17", order)
        self.assertNotEqual(run("dsqmenu-check", "--ibis-roll-lock").returncode, 0)

    def test_selftest_and_header_ok(self):
        for what in ("ibisroll", "ibisroll-putback"):
            r = subprocess.run(
                [sys.executable, "-I", "-B", str(CT6 / "zv_apply.py"), what, "--selftest"],
                capture_output=True, text=True, encoding="utf8", errors="replace",
            )
            self.assertEqual(r.returncode, 0, (what, r.stdout[-400:], r.stderr[-400:]))
            self.assertIn("every check passed", r.stdout)

        with patch.object(zv_run, "WHICH", "r16"):
            res16 = zv_run.write_result(b"readcheck 1 level 16\neuid 0\n== level 16: apply the words of ibisroll_zv_v1\nDONE: every site holds the target bytes\n== done, bytes written before this line: 90\n")
            self.assertTrue(res16["header_ok"])
            self.assertTrue(res16["s3"]["ok"])
        with patch.object(zv_run, "WHICH", "r17"):
            res17 = zv_run.write_result(b"readcheck 1 level 17\neuid 0\n== level 17: put back the words of ibisroll_zv_v1\nDONE: every site holds the target bytes (put back)\n== done, bytes written before this line: 100\n")
            self.assertTrue(res17["header_ok"])
            self.assertTrue(res17["s3"]["ok"])

    def test_guard_refusal_and_putback_logic(self):
        words, guards = parse_header()
        stock_mem = {}
        for addr, stock, _ in words:
            for i, b in enumerate(stock):
                stock_mem[addr + i] = b
        for addr, _, raw in guards:
            for i, b in enumerate(raw):
                stock_mem[addr + i] = b

        # Guard mismatch refuses to write anything.
        bad_guard = dict(stock_mem)
        bad_guard[guards[0][0]] ^= 0x01
        ok, reason = simulate_level16_checks(bad_guard, words, guards, applying=True)
        self.assertFalse(ok)
        self.assertIn("guard mismatch", reason)
        for addr, stock, _ in words:
            self.assertEqual(bytes(bad_guard[addr + i] for i in range(4)), stock)

        # Unexpected word at a site refuses to write anything.
        bad_site = dict(stock_mem)
        bad_site[words[2][0]] ^= 0xFF
        ok, reason = simulate_level16_checks(bad_site, words, guards, applying=True)
        self.assertFalse(ok)
        self.assertIn("unexpected site bytes", reason)
        self.assertEqual(bytes(bad_site[words[0][0] + i] for i in range(4)), words[0][1])

        # Clean apply -> idempotent re-apply -> clean putback.
        mem = dict(stock_mem)
        ok, reason = simulate_level16_checks(mem, words, guards, applying=True)
        self.assertTrue(ok)
        self.assertEqual(reason, "DONE")
        ok2, reason2 = simulate_level16_checks(mem, words, guards, applying=True)
        self.assertTrue(ok2)
        self.assertEqual(reason2, "NOTHING TO DO")
        ok3, reason3 = simulate_level16_checks(mem, words, guards, applying=False)
        self.assertTrue(ok3)
        self.assertEqual(reason3, "DONE")
        for addr, stock, _ in words:
            self.assertEqual(bytes(mem[addr + i] for i in range(4)), stock)

    def test_unicorn_thumb2_roll_lock_and_putback_from_design(self):
        """ARM32 Thumb-2 Unicorn emulation proving Roll lock disables Roll IBIS & getters while preserving Pitch/Yaw, and putback restores 5-axis stock."""
        words, guards = parse_header()
        uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        # Map code region (0x00a9b000..0x00aa4000), RAM globals (0x01677000..0x01678000, 0x0194b000..0x0194c000, 0x01a06000..0x01a07000), stack (0x02000000..0x02002000)
        for base, size in ((0x00A9B000, 0x9000), (0x01677000, 0x1000), (0x0194B000, 0x2000), (0x01A06000, 0x1000), (0x02000000, 0x2000)):
            uc.mem_map(base, size)

        # Populate exact code bytes from design sites & guards.
        for addr, stock, _ in words:
            uc.mem_write(addr, stock)
        for addr, _, raw in guards:
            uc.mem_write(addr, raw)
        # Function prologues/stubs around the guarded spans:
        uc.mem_write(0x00A9C22C, bytes.fromhex("f0b503af"))          # push {r4..r7, lr}; add r7, sp, #0xc
        uc.mem_write(0x00A9C254, bytes.fromhex("0880") + encode_thumb_bw(0x00A9C256, 0x00A9CB60))  # strh r0,[r1]; b.w 0xa9cb60
        uc.mem_write(0x00A9CB60, bytes.fromhex("09b0bde8000ff0bd"))  # add sp,#0x24; pop.w {r8..fp}; pop {r4..r7,pc}
        uc.mem_write(0x00AA2830, bytes.fromhex("00207047"))          # movs r0, #0 (roll enabled); bx lr
        # Integration branch target 0x00a9c300: mark r12 = 0x5A15 ("5-axis roll integrated"), then return via 0x00a9cb60.
        uc.mem_write(0x00A9C300, encode_thumb_movw(0, 0x5A15) + bytes.fromhex("8446") + encode_thumb_bw(0x00A9C306, 0x00A9CB60))
        # Ensure 0x00a9cd60..0x00a9cd68 has its movw/movt (already in guard 0x00a9cd58..0x00a9cd68!).
        # Sentinel return address.
        RET = 0x00AA3F00
        uc.mem_write(RET, bytes.fromhex("00be"))  # bkpt #0

        def run_func(pc_addr, r0=0, r1=0):
            uc.reg_write(UC_ARM_REG_SP, 0x02001800)
            uc.reg_write(UC_ARM_REG_LR, RET | 1)
            uc.reg_write(UC_ARM_REG_R0, r0)
            uc.reg_write(UC_ARM_REG_R1, r1)
            uc.reg_write(UC_ARM_REG_R12, 0)
            uc.emu_start(pc_addr | 1, RET)
            return uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R12)

        def seed_state():
            # Live roll values: X=0x1234, Y=0x5678, angle=-450 (0xfe3e)
            uc.mem_write(0x01A06670, struct.pack("<HHh", 0x1234, 0x5678, -450))
            # Live Pitch/Yaw output values in 0x01677328 + 0x0c/0x0e (must stay untouched!)
            uc.mem_write(0x01677328 + 0x0C, struct.pack("<HH", 0x0ABC, 0x0DEF))

        # 1. Stock (5-axis): Roll filter branches to 0x00a9c300 and getters return live roll values.
        seed_state()
        _, r12 = run_func(0x00A9C22C)
        self.assertEqual(r12, 0x5A15)
        run_func(0x00A9CD60, r0=0x01677328 + 0x1C, r1=0x01677328 + 0x1E)
        rx, ry = struct.unpack("<HH", uc.mem_read(0x01677328 + 0x1C, 4))
        self.assertEqual((rx, ry), (0x1234, 0x5678))
        r_ang1, _ = run_func(0x00A9CD7A)
        r_ang2, _ = run_func(0x00A9CD88)
        self.assertEqual(struct.unpack("<h", struct.pack("<H", r_ang1 & 0xFFFF))[0], -450)
        self.assertEqual(struct.unpack("<h", struct.pack("<H", r_ang2 & 0xFFFF))[0], -450)

        # 2. Apply r16: Roll filter falls through to reset (r12 != 0x5A15, 0x01a06670 cleared), getters return 0 even with residual 0x01a06672.
        for addr, _, changed in words:
            uc.mem_write(addr, changed)
        uc.ctl_remove_cache(0x00A9B000, 0x00AA4000)
        seed_state()
        _, r12 = run_func(0x00A9C22C)
        self.assertEqual(r12, 0)
        self.assertEqual(struct.unpack("<H", uc.mem_read(0x01A06670, 2))[0], 0)
        run_func(0x00A9CD60, r0=0x01677328 + 0x1C, r1=0x01677328 + 0x1E)
        rx, ry = struct.unpack("<HH", uc.mem_read(0x01677328 + 0x1C, 4))
        self.assertEqual((rx, ry), (0, 0))
        r_ang1, _ = run_func(0x00A9CD7A)
        r_ang2, _ = run_func(0x00A9CD88)
        self.assertEqual((r_ang1, r_ang2), (0, 0))
        # Pitch/Yaw 4-axis outputs untouched!
        px, py = struct.unpack("<HH", uc.mem_read(0x01677328 + 0x0C, 4))
        self.assertEqual((px, py), (0x0ABC, 0x0DEF))

        # 3. Putback r17: restores 5-axis stock behavior.
        for addr, stock, _ in words:
            uc.mem_write(addr, stock)
        uc.ctl_remove_cache(0x00A9B000, 0x00AA4000)
        seed_state()
        _, r12 = run_func(0x00A9C22C)
        self.assertEqual(r12, 0x5A15)
        run_fn_res = run_func(0x00A9CD60, r0=0x01677328 + 0x1C, r1=0x01677328 + 0x1E)
        rx, ry = struct.unpack("<HH", uc.mem_read(0x01677328 + 0x1C, 4))
        self.assertEqual((rx, ry), (0x1234, 0x5678))
        r_ang1, _ = run_func(0x00A9CD7A)
        r_ang2, _ = run_func(0x00A9CD88)
        self.assertEqual(struct.unpack("<h", struct.pack("<H", r_ang1 & 0xFFFF))[0], -450)
        self.assertEqual(struct.unpack("<h", struct.pack("<H", r_ang2 & 0xFFFF))[0], -450)

    def test_unicorn_full_cpapp_when_present(self):
        """When local cpapp-b.bin is available, run the real firmware reset block 0x00a9c22c..0x00a9c300 and getters in Unicorn."""
        cpapp_env = os.environ.get("ZVE1_CPAPP")
        if not cpapp_env:
            self.skipTest("ZVE1_CPAPP not set on this machine")
        cpapp_path = Path(cpapp_env)
        if not cpapp_path.is_file():
            self.skipTest("local cpapp-b.bin not present on this machine")
        cp = cpapp_path.read_bytes()
        BASE = 0x108000
        self.assertEqual(hashlib.sha256(cp).hexdigest(), json.loads(DESIGN_PATH.read_text(encoding="utf8"))["artifact_sha256"])

        words, _ = parse_header()
        uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        for base, size in ((0x00A9B000, 0x9000), (0x01677000, 0x1000), (0x0194B000, 0x2000), (0x01A06000, 0x1000), (0x01A5A000, 0x1000), (0x02000000, 0x2000)):
            uc.mem_map(base, size)
        uc.mem_write(0x00A9B000, cp[0x00A9B000 - BASE:0x00AA4000 - BASE])

        # Populate pointer at 0x0194bca0 used by reset block (reads halfword at [ptr + 2]) and 0x016771d0+0x24 = 0 (roll enabled).
        uc.mem_write(0x0194BC00, struct.pack("<HH", 0, 0x0042))
        uc.mem_write(0x0194BCA0, struct.pack("<I", 0x0194BC00))
        uc.mem_write(0x016771D0 + 0x24, struct.pack("<I", 0))
        RET = 0x00AA3F00
        uc.mem_write(RET, bytes.fromhex("00be"))

        # Patch 0x00a9c300..0x00a9c308 with a sentinel return so stock 5-axis integration path can be detected cleanly.
        uc.mem_write(0x00A9C300, encode_thumb_movw(0, 0x5A15) + bytes.fromhex("8446") + encode_thumb_bw(0x00A9C306, 0x00A9CB60))

        def run_fn(addr, r0=0, r1=0):
            uc.reg_write(UC_ARM_REG_SP, 0x02001800)
            uc.reg_write(UC_ARM_REG_LR, RET | 1)
            uc.reg_write(UC_ARM_REG_R0, r0)
            uc.reg_write(UC_ARM_REG_R1, r1)
            uc.reg_write(UC_ARM_REG_R12, 0)
            uc.emu_start(addr | 1, RET)
            return uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R12)

        def seed():
            uc.mem_write(0x01A0666E, struct.pack("<HHHH", 0x1111, 0x1234, 0x5678, 0xFE3E))
            uc.mem_write(0x0194B868, struct.pack("<4I", 10, 20, 30, 40))
            uc.mem_write(0x0194B880, struct.pack("<5I", 50, 60, 70, 80, 90))
            uc.mem_write(0x01A5A7FE, bytes([0, 7, 8]))

        # Stock: takes 0x00a9c300 integration path, getters return live roll values.
        seed()
        _, r12 = run_fn(0x00A9C22C)
        self.assertEqual(r12, 0x5A15)
        run_fn(0x00A9BB6C)  # calls 0x00a9cd60 -> 0x00aa29f8 storing into 0x01677328 + 0x1c/0x1e
        self.assertEqual(struct.unpack("<HH", uc.mem_read(0x01677328 + 0x1C, 4)), (0x1234, 0x5678))

        # Apply r16: runs real reset block 0x00a9c242..0x00a9c2fc, clears all Roll filter states & locks getters to 0.
        for addr, _, changed in words:
            uc.mem_write(addr, changed)
        uc.ctl_remove_cache(0x00A9B000, 0x00AA4000)
        seed()
        _, r12 = run_fn(0x00A9C22C)
        self.assertEqual(r12, 0)
        self.assertEqual(struct.unpack("<H", uc.mem_read(0x01A06670, 2))[0], 0)
        self.assertEqual(struct.unpack("<H", uc.mem_read(0x01A06674, 2))[0], 0)
        self.assertEqual(struct.unpack("<H", uc.mem_read(0x01A0666E, 2))[0], 0)
        self.assertEqual(struct.unpack("<4I", uc.mem_read(0x0194B868, 16)), (0, 0, 0, 0))
        self.assertEqual(struct.unpack("<5I", uc.mem_read(0x0194B880, 20)), (0, 0, 0, 0, 0))
        self.assertEqual(list(uc.mem_read(0x01A5A7FE, 3)), [1, 0, 0])
        run_fn(0x00A9BB6C)
        self.assertEqual(struct.unpack("<HH", uc.mem_read(0x01677328 + 0x1C, 4)), (0, 0))
        self.assertEqual(run_fn(0x00A9CD7A)[0], 0)
        self.assertEqual(run_fn(0x00A9CD88)[0], 0)

        # Putback r17: restores 5-axis stock behavior.
        for addr, stock, _ in words:
            uc.mem_write(addr, stock)
        uc.ctl_remove_cache(0x00A9B000, 0x00AA4000)
        seed()
        _, r12 = run_fn(0x00A9C22C)
        self.assertEqual(r12, 0x5A15)
        run_fn(0x00A9BB6C)
        self.assertEqual(struct.unpack("<HH", uc.mem_read(0x01677328 + 0x1C, 4)), (0x1234, 0x5678))


if __name__ == "__main__":
    unittest.main()
