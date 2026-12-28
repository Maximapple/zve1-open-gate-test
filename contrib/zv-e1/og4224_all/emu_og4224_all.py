# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# Copyright (C) 2026 Maximapple (contributor; see NOTICE)
"""Offline Unicorn ARM64 emulation for ogfile4224_all_zv_v1 (g18-g20) and pb42kblk_zv_v1 (g36-g38).

Usage:
  python emu_og4224_all.py av-cam.bin libmpr.so SRC_DIR HELPER_ZV_DIR
"""
import json
import struct
import sys
from pathlib import Path
from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_INTR
from unicorn import arm64_const as A64

AVCAM_PHYS = 0x401000000
SO_BASE = 0x40000000
LM_BASE = 0x50000000
MMAP_BASE = 0x60000000
STACK = 0x70000000
O_OUT = 0x70100000
ok = [0, 0]


def check(c, msg):
    ok[0 if c else 1] += 1
    print(("PASS: " if c else "FAIL: ") + msg, flush=True)


def parse_elf(b):
    e_shoff = struct.unpack_from("<Q", b, 0x28)[0]
    e_shentsize, e_shnum, e_shstrndx = struct.unpack_from("<HHH", b, 0x3a)
    secs = [struct.unpack_from("<IIQQQQIIQQ", b, e_shoff + i * e_shentsize) for i in range(e_shnum)]
    shstr = secs[e_shstrndx][4]
    def nm(o): return b[shstr + o:b.index(b"\0", shstr + o)].decode()
    return {nm(s[0]): {"addr": s[3], "off": s[4], "size": s[5]} for s in secs}


def load_so(mu, so_bytes):
    mu.mem_map(SO_BASE, 0x40000)
    secs = parse_elf(so_bytes)
    e_phoff = struct.unpack_from("<Q", so_bytes, 0x20)[0]
    e_phentsize, e_phnum = struct.unpack_from("<HH", so_bytes, 0x36)
    for i in range(e_phnum):
        pt, pf, po, pv, pp, pfs, pms, pa = struct.unpack_from("<IIQQQQQQ", so_bytes, e_phoff + i * e_phentsize)
        if pt == 1:
            mu.mem_write(SO_BASE + pv, so_bytes[po:po + pfs])
    if ".rela.dyn" in secs:
        rd = secs[".rela.dyn"]
        for k in range(0, rd["size"], 24):
            off, info, add = struct.unpack_from("<QQq", so_bytes, rd["off"] + k)
            if (info & 0xFFFFFFFF) == 1027:
                mu.mem_write(SO_BASE + off, struct.pack("<Q", SO_BASE + add))
    return struct.unpack("<Q", bytes(mu.mem_read(SO_BASE + secs[".init_array"]["addr"], 8)))[0]


def test_pb_cave(lm_bytes, pb_d):
    hook = int(pb_d["hook_va"], 16)
    cave = int(pb_d["cave_va"], 16)
    patched = bytearray(lm_bytes)
    patched[cave:cave + 32] = bytes.fromhex(pb_d["cave_new"])
    struct.pack_into("<I", patched, hook, int(pb_d["hook_new"], 16))
    for w, h, want_block in ((3840, 2160, False), (3840, 2560, False), (4096, 2160, False), (4224, 2816, True), (4097, 2160, True), (3840, 2561, True)):
        mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
        mu.mem_map(0, 0x100000)
        mu.mem_write(0x60000, bytes(patched[0x60000:0x70000]))
        mu.mem_write(0xF9000, bytes(patched[0xF9000:0xFA000]))
        mu.reg_write(A64.UC_ARM64_REG_X1, w)
        mu.reg_write(A64.UC_ARM64_REG_X2, h)
        mu.reg_write(A64.UC_ARM64_REG_X30, 0x1000)
        mu.reg_write(A64.UC_ARM64_REG_X0, 0x1234)
        mu.emu_start(hook, 0x1000, count=20) if want_block else mu.emu_start(hook, hook + 4, count=20)
        if want_block:
            assert mu.reg_read(A64.UC_ARM64_REG_X0) == 0
        else:
            assert mu.reg_read(A64.UC_ARM64_REG_PC) == hook + 4
        check(True, f"pb42kblk cave {w}x{h} -> {'BLOCK (ret 0)' if want_block else 'PASS (hook+4)'}")


def run_ogall_so(so_bytes, av_buf, lm_buf, av_first, av_bytes, fault_mwrite_n=None):
    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    init_va = load_so(mu, so_bytes)
    # Set CTR_EL0 to PIPT (L1Ip = 3 -> bits 15:14 = 11)
    try:
        mu.reg_write(A64.UC_ARM64_REG_CTR_EL0, 3 << 14)
    except Exception:
        pass
    mu.mem_map(LM_BASE, 0x400000)
    mu.mem_write(LM_BASE, bytes(lm_buf[:len(lm_buf)]))
    mu.mem_map(MMAP_BASE, av_bytes)
    mu.mem_write(MMAP_BASE, bytes(av_buf[av_first:av_first + av_bytes]))
    mu.mem_map(STACK, 0x10000)
    mu.reg_write(A64.UC_ARM64_REG_SP, STACK + 0xF000)
    mu.reg_write(A64.UC_ARM64_REG_X30, O_OUT)
    mu.mem_map(O_OUT, 0x1000)

    maps = (
        f"{LM_BASE:x}-{LM_BASE+0x200000:x} r-xp 00000000 00:00 1 /usr/lib/libmpr.so\n"
        f"{LM_BASE+0x200000:x}-{LM_BASE+0x350000:x} rw-p 00200000 00:00 1 /usr/lib/libmpr.so\n"
    ).encode()
    pos = [0]
    out = bytearray()
    mw = [0]
    mapped = [False]

    def on_intr(uc, intno, _):
        nr = uc.reg_read(A64.UC_ARM64_REG_X8)
        a0, a1, a2, a3 = [uc.reg_read(getattr(A64, f"UC_ARM64_REG_X{i}")) for i in range(4)]
        def cstr(p):
            b = bytearray()
            while True:
                c = bytes(uc.mem_read(p, 1))
                if c == b"\0": return b.decode()
                b += c; p += 1
        if nr == 56:
            p = cstr(a1)
            ret = 3 if "readcheck_result" in p else 4 if "/maps" in p else 6 if "/dev/mem" in p else 5 if "/mem" in p else -2
        elif nr == 57:
            ret = 0
        elif nr == 63:
            ch = maps[pos[0]:pos[0] + a2]
            uc.mem_write(a1, ch); pos[0] += len(ch); ret = len(ch)
        elif nr == 64:
            out.extend(bytes(uc.mem_read(a1, a2))); ret = a2
        elif nr == 222:
            mapped[0] = True; ret = MMAP_BASE
        elif nr == 215:
            if mapped[0]:
                av_buf[av_first:av_first + av_bytes] = bytes(uc.mem_read(MMAP_BASE, av_bytes))
            ret = 0
        elif nr == 67:
            if a0 == 5:
                uc.mem_write(a1, bytes(lm_buf[a3 - LM_BASE:a3 - LM_BASE + a2])); ret = a2
            else:
                off = a3 - AVCAM_PHYS
                if mapped[0] and av_first <= off and off + a2 <= av_first + av_bytes:
                    uc.mem_write(a1, bytes(uc.mem_read(MMAP_BASE + (off - av_first), a2)))
                else:
                    uc.mem_write(a1, bytes(av_buf[off:off + a2]))
                ret = a2
        elif nr == 68:
            mw[0] += 1
            if fault_mwrite_n is not None and mw[0] == fault_mwrite_n:
                ret = -5
            else:
                data = bytes(uc.mem_read(a1, a2))
                lm_buf[a3 - LM_BASE:a3 - LM_BASE + a2] = data
                ret = a2
        else:
            raise AssertionError(f"unexpected syscall {nr}")
        uc.reg_write(A64.UC_ARM64_REG_X0, ret & 0xFFFFFFFFFFFFFFFF)

    mu.hook_add(UC_HOOK_INTR, on_intr)
    mu.emu_start(init_va, O_OUT, count=2000000)
    return out.decode(), av_buf, lm_buf


def main():
    if len(sys.argv) != 5:
        raise SystemExit("usage: emu_og4224_all.py av-cam.bin libmpr.so SRC_DIR HELPER_ZV_DIR")
    av_stock = Path(sys.argv[1]).read_bytes()
    lm_stock = Path(sys.argv[2]).read_bytes()
    src = Path(sys.argv[3])
    hz = Path(sys.argv[4])
    og = json.loads((src / "ogfile4224_all_zv_v1.json").read_text())
    pb = json.loads((src / "pb42kblk_zv_v1.json").read_text())
    first, span = int(og["av_first"], 16), int(og["av_bytes"])

    test_pb_cave(lm_stock, pb)

    # Test g36-g38 (.so)
    so36 = (hz / "libJit_zv_g36.so").read_bytes()
    so37 = (hz / "libJit_zv_g37.so").read_bytes()
    so38 = (hz / "libJit_zv_g38.so").read_bytes()
    av_dummy = bytearray(av_stock)
    lm = bytearray(lm_stock)
    t, _, lm = run_ogall_so(so36, av_dummy, lm, first, span)
    check("verdict: READY:" in t, "g36 check stock -> READY")
    t, _, lm = run_ogall_so(so37, av_dummy, lm, first, span)
    check("DONE:" in t, "g37 apply -> DONE")
    t, _, lm = run_ogall_so(so36, av_dummy, lm, first, span)
    check("verdict: APPLIED:" in t, "g36 check applied -> APPLIED")
    t, _, lm = run_ogall_so(so37, av_dummy, lm, first, span)
    check("NOTHING TO DO:" in t, "g37 re-apply -> NOTHING TO DO")
    t, _, lm = run_ogall_so(so38, av_dummy, lm, first, span)
    check("DONE:" in t and bytes(lm) == lm_stock, "g38 putback -> DONE, bit-exact stock")

    # Test g18-g20 (.so)
    so18 = (hz / "libJit_zv_g18.so").read_bytes()
    so19 = (hz / "libJit_zv_g19.so").read_bytes()
    so20 = (hz / "libJit_zv_g20.so").read_bytes()
    av = bytearray(av_stock)
    lm = bytearray(lm_stock)
    t, av, lm = run_ogall_so(so18, av, lm, first, span)
    check("verdict: READY:" in t, "g18 check stock -> READY")
    t, av, lm = run_ogall_so(so19, av, lm, first, span)
    check("DONE:" in t, "g19 apply -> DONE")
    # Verify XAVC S-I +0x3c preserved as 7 or 8, Long-GOP promoted to (2, 6, 2)
    for p in og["profiles"]:
        do = int(p["desc_off"], 16)
        uc, f3c = struct.unpack_from("<II", av, do + 0x38)
        f70 = av[do + 0x70]
        if p["promote"]:
            assert (uc, f3c, f70) == (2, 6, 2), (p["key"], uc, f3c, f70)
        else:
            assert uc == 2 and f3c == p["orig_3c"] and f70 == 2, (p["key"], uc, f3c, f70)
    check(True, "g19: 84 Long-GOP promoted (2,6,2), 8 XAVC S-I preserved native (2,7/8,2)")
    t, av, lm = run_ogall_so(so18, av, lm, first, span)
    check("verdict: APPLIED:" in t, "g18 check applied -> APPLIED")
    t, av, lm = run_ogall_so(so19, av, lm, first, span)
    check("NOTHING TO DO:" in t, "g19 re-apply -> NOTHING TO DO")
    t, av, lm = run_ogall_so(so20, av, lm, first, span)
    check("DONE:" in t and bytes(av) == av_stock and bytes(lm) == lm_stock, "g20 putback -> DONE, av-cam + libmpr bit-exact stock")

    # Guard mismatch refusal
    av_bad = bytearray(av_stock)
    av_bad[int(og["av_guards"][0]["off"], 16)] ^= 1
    snap_bad = bytes(av_bad)
    lm_bad = bytearray(lm_stock)
    t, av_bad, lm_bad = run_ogall_so(so19, av_bad, lm_bad, first, span)
    check("guard mismatch" in t and bytes(av_bad) == snap_bad and bytes(lm_bad) == lm_stock, "g19 guard mismatch -> refused, 0 writes")

    # Rollback on libmpr pwrite64 fault
    av_f = bytearray(av_stock)
    lm_f = bytearray(lm_stock)
    t, av_f, lm_f = run_ogall_so(so19, av_f, lm_f, first, span, fault_mwrite_n=3)
    check("NOT DONE: rolled back cleanly" in t and bytes(av_f) == av_stock and bytes(lm_f) == lm_stock, "g19 pwrite64 fault #3 -> full rollback")

    print("%d passed, %d failed" % tuple(ok))
    sys.exit(1 if ok[1] else 0)


if __name__ == "__main__":
    main()
