"""Offline Unicorn and lifecycle tests for brightmag_zv_v1 (ZV-E1 2.02)."""
import hashlib
import json
import os
import re
import struct
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CT6 = ROOT / "windows/tools/camera_tests/CT6_memory_read_check"
sys.path.insert(0, str(CT6))
import zv_apply  # noqa: E402
import ct1_common as c  # noqa: E402
import zv_run  # noqa: E402

DESIGN = ROOT / "windows/tools/modding/designs/brightmag_zv_v1.json"
HEADER = CT6 / "helper/expected_pb_brightmag_zv_v1.h"

GETTER_VA = 0x1915174
CALLER_VA = 0x1C404D8
MAGNIFY_FN = 0x1C3F898
BRIGHT_CHK_FN = 0x19F88FC
RET_EXIT = 0x1C40470
SKIP_FALLTHROUGH = 0x1C404FC
MODEL_IDX_ADDR = 0x567F480
EXCLUSION_VA = 0x3574404

GETTER_BYTES = bytes.fromhex("40eb01d0018084b9e0e200f000e00e91007861b8c0035fd6")
CALLER_BYTES = bytes.fromhex("2753f39780000035e00314aaedfcff97e2ffff17e00315aa03e1f6971f1c007240ffff54")


def _emulate_caller_aarch64(table_word: int, bright_active: int) -> dict:
    from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_CODE
    from unicorn.arm64_const import (
        UC_ARM64_REG_PC,
        UC_ARM64_REG_SP,
        UC_ARM64_REG_W0,
        UC_ARM64_REG_X0,
        UC_ARM64_REG_X20,
        UC_ARM64_REG_X21,
        UC_ARM64_REG_X30,
    )

    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    for base, size in (
        (0x1915000, 0x1000),
        (0x19F8000, 0x1000),
        (0x1C3F000, 0x2000),
        (0x3574000, 0x1000),
        (0x567F000, 0x1000),
        (0x7000000, 0x10000),
    ):
        mu.mem_map(base, size)

    mu.mem_write(GETTER_VA, GETTER_BYTES)
    mu.mem_write(CALLER_VA, CALLER_BYTES)
    # Stub callees to return immediately via RET (0xd65f03c0)
    ret_insn = b"\xc0\x03\x5f\xd6"
    mu.mem_write(BRIGHT_CHK_FN, ret_insn)
    mu.mem_write(MAGNIFY_FN, ret_insn)
    mu.mem_write(RET_EXIT, ret_insn)
    mu.mem_write(SKIP_FALLTHROUGH, ret_insn)

    mu.mem_write(MODEL_IDX_ADDR, struct.pack("<I", 19))  # PRODUCT_MODEL_SA index 19
    mu.mem_write(EXCLUSION_VA, struct.pack("<I", table_word))

    seen = []

    def on_code(uc, addr, _size, _ud):
        if addr == BRIGHT_CHK_FN:
            seen.append("bright_chk")
            uc.reg_write(UC_ARM64_REG_W0, bright_active)
        elif addr == MAGNIFY_FN:
            seen.append("magnify")
        elif addr in (RET_EXIT, SKIP_FALLTHROUGH):
            seen.append("done_ok" if addr == RET_EXIT else "done_blocked")
            uc.emu_stop()

    mu.hook_add(UC_HOOK_CODE, on_code)
    mu.reg_write(UC_ARM64_REG_SP, 0x700E000)
    mu.reg_write(UC_ARM64_REG_X20, 0x1111)
    mu.reg_write(UC_ARM64_REG_X21, 0x2222)
    mu.reg_write(UC_ARM64_REG_X30, RET_EXIT)
    mu.emu_start(CALLER_VA, SKIP_FALLTHROUGH + 4, count=64)
    return {"seen": seen, "pc": mu.reg_read(UC_ARM64_REG_PC)}


def _emulate_pb_elf(so_path: Path, appfw_mem: bytearray, dirty_guard: bool = False, split_vma: bool = False) -> str:
    """Run libJit_zv_g36/g37/g38 constructor in AArch64 Unicorn with /proc/self/maps and /proc/self/mem."""
    from elftools.elf.elffile import ELFFile
    from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_INTR
    from unicorn.arm64_const import (
        UC_ARM64_REG_X0,
        UC_ARM64_REG_X1,
        UC_ARM64_REG_X2,
        UC_ARM64_REG_X3,
        UC_ARM64_REG_X8,
        UC_ARM64_REG_X30,
        UC_ARM64_REG_SP,
    )

    AP_BASE = 0x10000000
    AP_END = 0x14AFA000
    ELF_BASE = 0x20000000

    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    mu.mem_map(ELF_BASE, 0x20000)
    mu.mem_map(0x21000000, 0x10000)  # stack

    init_arr_sec = None
    with open(so_path, "rb") as f:
        elf = ELFFile(f)
        for seg in elf.iter_segments():
            if seg["p_type"] == "PT_LOAD":
                va = ELF_BASE + seg["p_vaddr"]
                mu.mem_write(va, seg.data())
        for sec in elf.iter_sections():
            if sec["sh_type"] == "SHT_RELA":
                for rel in sec.iter_relocations():
                    if rel["r_info_type"] == 1027:  # R_AARCH64_RELATIVE
                        mu.mem_write(ELF_BASE + rel["r_offset"], struct.pack("<Q", ELF_BASE + rel["r_addend"]))
        sec = elf.get_section_by_name(".init_array")
        if sec is not None:
            init_arr_sec = (sec["sh_addr"], sec["sh_size"])

    init_arr = []
    if init_arr_sec is not None:
        raw_ia = bytes(mu.mem_read(ELF_BASE + init_arr_sec[0], init_arr_sec[1]))
        for off in range(0, len(raw_ia), 8):
            val = struct.unpack_from("<Q", raw_ia, off)[0]
            if val:
                init_arr.append(val)

    if split_vma:
        maps_bytes = (
            f"{AP_BASE:x}-{AP_BASE + 0x17d7000:x} r--p 00000000 00:00 1 /usr/lib/appFw.so\n"
            f"{AP_BASE + 0x17d7000:x}-{AP_BASE + 0x17d8000:x} r-xp 017d7000 00:00 1 /usr/lib/appFw.so\n"
            f"{AP_BASE + 0x17d8000:x}-{AP_END:x} r-xp 017d8000 00:00 1 /usr/lib/appFw.so\n"
        ).encode("ascii")
    else:
        maps_bytes = f"{AP_BASE:x}-{AP_END:x} r-xp 00000000 00:00 1 /usr/lib/appFw.so\n".encode("ascii")
    guard_mem = bytearray(appfw_mem)
    if dirty_guard:
        guard_mem[0x1915170] ^= 0xFF

    fds = {}
    next_fd = [10]
    result_buf = bytearray()

    def on_intr(uc, intno, _ud):
        nr = uc.reg_read(UC_ARM64_REG_X8)
        x0 = uc.reg_read(UC_ARM64_REG_X0)
        x1 = uc.reg_read(UC_ARM64_REG_X1)
        x2 = uc.reg_read(UC_ARM64_REG_X2)
        x3 = uc.reg_read(UC_ARM64_REG_X3)

        def read_cstr(addr):
            out = bytearray()
            while True:
                b = bytes(uc.mem_read(addr + len(out), 1))[0]
                if b == 0 or len(out) > 256:
                    break
                out.append(b)
            return out.decode("ascii", "replace")

        if nr == 56:  # openat(dirfd, path, flags, mode)
            p = read_cstr(x1)
            fd = next_fd[0]
            next_fd[0] += 1
            if p.endswith("/proc/self/maps"):
                fds[fd] = ("maps", 0)
            elif p.endswith("/proc/self/mem"):
                fds[fd] = ("mem", 0)
            elif "readcheck_result.txt" in p:
                fds[fd] = ("out", 0)
            else:
                fd = -2
            uc.reg_write(UC_ARM64_REG_X0, fd & 0xFFFFFFFFFFFFFFFF)
        elif nr == 63:  # read(fd, buf, count)
            kind, pos = fds.get(x0, ("none", 0))
            if kind == "maps":
                chunk = maps_bytes[pos:pos + x2]
                uc.mem_write(x1, chunk)
                fds[x0] = ("maps", pos + len(chunk))
                uc.reg_write(UC_ARM64_REG_X0, len(chunk))
            else:
                uc.reg_write(UC_ARM64_REG_X0, 0)
        elif nr == 64:  # write(fd, buf, count)
            kind, _ = fds.get(x0, ("none", 0))
            if kind == "out":
                result_buf.extend(bytes(uc.mem_read(x1, x2)))
                uc.reg_write(UC_ARM64_REG_X0, x2)
            else:
                uc.reg_write(UC_ARM64_REG_X0, x2)
        elif nr == 67:  # pread64(fd, buf, count, off)
            off = x3 - AP_BASE
            if 0 <= off and off + x2 <= len(guard_mem):
                uc.mem_write(x1, bytes(guard_mem[off:off + x2]))
                uc.reg_write(UC_ARM64_REG_X0, x2)
            else:
                uc.reg_write(UC_ARM64_REG_X0, (-14) & 0xFFFFFFFFFFFFFFFF)
        elif nr == 68:  # pwrite64(fd, buf, count, off)
            off = x3 - AP_BASE
            if 0 <= off and off + x2 <= len(guard_mem):
                guard_mem[off:off + x2] = bytes(uc.mem_read(x1, x2))
                uc.reg_write(UC_ARM64_REG_X0, x2)
            else:
                uc.reg_write(UC_ARM64_REG_X0, (-14) & 0xFFFFFFFFFFFFFFFF)
        elif nr == 57:  # close
            fds.pop(x0, None)
            uc.reg_write(UC_ARM64_REG_X0, 0)
        elif nr == 175:  # geteuid
            uc.reg_write(UC_ARM64_REG_X0, 0)
        elif nr == 93:  # exit
            uc.emu_stop()
        else:
            uc.reg_write(UC_ARM64_REG_X0, (-38) & 0xFFFFFFFFFFFFFFFF)

    mu.hook_add(UC_HOOK_INTR, on_intr)
    mu.reg_write(UC_ARM64_REG_SP, 0x2100E000)
    sentinel = ELF_BASE + 0x1F000
    mu.mem_write(sentinel, b"\xd5\x03\x20\x1f")
    for fn in init_arr:
        mu.reg_write(UC_ARM64_REG_X0, 0)
        mu.reg_write(UC_ARM64_REG_X30, sentinel)
        mu.emu_start(fn, sentinel, count=500000)
    appfw_mem[:] = guard_mem
    return result_buf.decode("utf8", "replace")


class BrightMagTests(unittest.TestCase):
    def test_libraries_are_present_and_pinned(self):
        for step in ("g36", "g37", "g38"):
            name, sha, _ = zv_run.WRITE_STEPS[step]
            self.assertEqual(c.sha256((zv_run.S3 / name).read_bytes()), sha, step)
        self.assertEqual(len(zv_run.LEVELS), len(set(zv_run.LEVELS.values())))

    def test_design_and_header_match(self):
        design = json.loads(DESIGN.read_text(encoding="utf8"))
        self.assertFalse(design["persistent_writes"])
        text = HEADER.read_text(encoding="utf8")
        self.assertIn('#define PB_DESIGN "brightmag_zv_v1"', text)
        self.assertIn('#define PB_LIB "appFw.so"', text)
        self.assertIn("0x3574404", text)

    def test_plan_launchers_and_kit_options(self):
        self.assertEqual(zv_apply.STEPS["brightmag-check"], ("g36",))
        self.assertEqual(zv_apply.STEPS["brightmag"], ("g36", "g37"))
        self.assertEqual(zv_apply.STEPS["brightmag-putback"], ("g38",))
        self.assertEqual(zv_apply.plan_for(zv_apply.STEPS["brightmag"], True), ("g36", "g37"))
        for name in ("brightmag_apply", "brightmag_putback"):
            self.assertTrue((ROOT / "macos" / (name + ".command")).is_file())
            self.assertTrue((ROOT / "windows" / (name + ".cmd")).is_file())
        d = json.loads((ROOT / "desktop/kit_options.json").read_text(encoding="utf8"))
        args = [tuple(a["args"]) for a in d["actions"]]
        self.assertIn(("brightmag",), args)
        self.assertIn(("brightmag-putback",), args)

    def test_unicorn_caller_decision_flow(self):
        # Stock (1): blocked when Bright Monitoring active (1), works when inactive (0)
        res_stock_bm_on = _emulate_caller_aarch64(table_word=1, bright_active=1)
        self.assertEqual(res_stock_bm_on["seen"], ["bright_chk", "done_blocked"])
        res_stock_bm_off = _emulate_caller_aarch64(table_word=1, bright_active=0)
        self.assertEqual(res_stock_bm_off["seen"], ["bright_chk", "magnify", "done_ok"])

        # Patched (0): Focus Magnifier reached directly without hitting Bright Monitoring gate
        res_patched = _emulate_caller_aarch64(table_word=0, bright_active=1)
        self.assertEqual(res_patched["seen"], ["magnify", "done_ok"])

    def test_unicorn_elf_lifecycle_and_guard_refusal(self):
        design = json.loads(DESIGN.read_text(encoding="utf8"))
        appfw_mem = bytearray(0x3600000)
        for g in design["guards"]:
            off = int(g["file_off"], 16)
            appfw_mem[off:off + g["length"]] = bytes.fromhex(g["bytes"])
        for p in design["patches"]:
            off = int(p["file_off"], 16)
            appfw_mem[off:off + p["length"]] = bytes.fromhex(p["old"])
        stock_snap = bytes(appfw_mem)

        # g36 check -> READY
        out36 = _emulate_pb_elf(zv_run.S3 / "libJit_zv_g36.so", appfw_mem)
        self.assertIn("readcheck 1 level 36", out36)
        self.assertIn("== level 36 verdict: READY", out36)
        self.assertEqual(bytes(appfw_mem), stock_snap)

        # Dirty guard refuses g37 apply with 0 writes
        dirty = bytearray(stock_snap)
        out37_bad = _emulate_pb_elf(zv_run.S3 / "libJit_zv_g37.so", dirty, dirty_guard=True)
        self.assertIn("!! refused:", out37_bad)
        self.assertNotIn("DONE:", out37_bad)
        self.assertEqual(appfw_mem[EXCLUSION_VA:EXCLUSION_VA + 4], bytes.fromhex("01000000"))

        # g37 apply -> 0x00000000
        out37 = _emulate_pb_elf(zv_run.S3 / "libJit_zv_g37.so", appfw_mem)
        self.assertIn("DONE: every site holds the target bytes (apply)", out37)
        self.assertEqual(appfw_mem[EXCLUSION_VA:EXCLUSION_VA + 4], bytes.fromhex("00000000"))

        # g36 check while applied -> APPLIED
        out36_app = _emulate_pb_elf(zv_run.S3 / "libJit_zv_g36.so", appfw_mem)
        self.assertIn("== level 36 verdict: APPLIED", out36_app)

        # g38 putback -> exact stock restoration
        out38 = _emulate_pb_elf(zv_run.S3 / "libJit_zv_g38.so", appfw_mem)
        self.assertIn("DONE: every site holds the target bytes (put back)", out38)
        self.assertEqual(bytes(appfw_mem), stock_snap)

        # Linux 4.9 split-VMA (r--p + r-xp) roundtrip
        out36_s = _emulate_pb_elf(zv_run.S3 / "libJit_zv_g36.so", appfw_mem, split_vma=True)
        self.assertIn("== level 36 verdict: READY", out36_s)
        out37_s = _emulate_pb_elf(zv_run.S3 / "libJit_zv_g37.so", appfw_mem, split_vma=True)
        self.assertIn("DONE: every site holds the target bytes (apply)", out37_s)
        self.assertEqual(appfw_mem[EXCLUSION_VA:EXCLUSION_VA + 4], bytes.fromhex("00000000"))
        out38_s = _emulate_pb_elf(zv_run.S3 / "libJit_zv_g38.so", appfw_mem, split_vma=True)
        self.assertIn("DONE: every site holds the target bytes (put back)", out38_s)
        self.assertEqual(bytes(appfw_mem), stock_snap)

    def test_zv_apply_selftest(self):
        for cmd in ("brightmag-check", "brightmag", "brightmag-putback"):
            r = subprocess.run(
                [sys.executable, "-I", "-B", str(CT6 / "zv_apply.py"), cmd, "--selftest"],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(r.returncode, 0, f"{cmd} failed:\n{r.stdout}\n{r.stderr}")


if __name__ == "__main__":
    unittest.main()
