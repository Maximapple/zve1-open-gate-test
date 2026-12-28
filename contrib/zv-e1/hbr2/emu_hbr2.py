# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# Copyright (C) 2026 Maximapple (contributor; see NOTICE)
"""Offline Unicorn ARM64 emulation for og_highbitrate2_zv_v1 (e18/e19/e20).

Tests:
  (a) Stock 16:9 av-cam.bin: e18 READY -> e19 DONE -> e18 APPLIED -> e19 NOTHING TO DO -> e20 DONE (old_lvl) -> e18 READY
  (b) 3840x2560 Open Gate av-cam.bin (height=2560, lvl=og_lvl): e18 READY -> e19 DONE -> e20 DONE (restores og_lvl!)
  (c) 4224x2816 Open Gate av-cam.bin (height=2816, lvl=og_lvl): e18 READY -> e19 DONE -> e20 DONE (restores og_lvl!)
  (d) Guard mismatch refusal (0 writes)
  (e) Kernel-view readback mismatch rollback (cleanly restored)

Usage:
  python emu_hbr2.py av-cam.bin SRC_DIR HELPER_ZV_DIR
"""
import json
import struct
import sys
from pathlib import Path
from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_INTR
from unicorn import arm64_const as A64

AVCAM_PHYS = 0x401000000
SO_BASE = 0x40000000
MMAP_BASE = 0x50000000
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


def run_so(so_bytes, av_buf, av_first, av_bytes, fault_kread_after=None):
    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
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
    ia = secs[".init_array"]
    init_va = struct.unpack("<Q", bytes(mu.mem_read(SO_BASE + ia["addr"], 8)))[0]
    assert init_va != 0

    mu.mem_map(MMAP_BASE, av_bytes)
    mu.mem_write(MMAP_BASE, bytes(av_buf[av_first:av_first + av_bytes]))
    mu.mem_map(STACK, 0x10000)
    mu.reg_write(A64.UC_ARM64_REG_SP, STACK + 0xF000)
    mu.reg_write(A64.UC_ARM64_REG_X30, O_OUT)
    mu.mem_map(O_OUT, 0x1000)

    out_buf = bytearray()
    kreads = [0]
    mapped = [False]

    def on_intr(uc, intno, _):
        nr = uc.reg_read(A64.UC_ARM64_REG_X8)
        a0, a1, a2, a3, a4, a5 = [uc.reg_read(getattr(A64, f"UC_ARM64_REG_X{i}")) for i in range(6)]
        def cstr(p):
            b = bytearray()
            while True:
                c = bytes(uc.mem_read(p, 1))
                if c == b"\0": return b.decode()
                b += c; p += 1
        if nr == 56:  # openat
            p = cstr(a1)
            ret = 3 if "readcheck_result" in p else 4 if "/dev/mem" in p else -2
        elif nr == 57:
            ret = 0
        elif nr == 64:
            out_buf.extend(bytes(uc.mem_read(a1, a2))); ret = a2
        elif nr == 222:  # mmap
            mapped[0] = True; ret = MMAP_BASE
        elif nr == 215:  # munmap
            if mapped[0]:
                av_buf[av_first:av_first + av_bytes] = bytes(uc.mem_read(MMAP_BASE, av_bytes))
            ret = 0
        elif nr == 67:  # pread64 (kernel view)
            kreads[0] += 1
            off = a3 - AVCAM_PHYS
            # Read live mmap view as kernel shared RAM unless fault injected
            if fault_kread_after is not None and kreads[0] == fault_kread_after:
                uc.mem_write(a1, b"\xaa" * a2)
            else:
                if mapped[0] and av_first <= off and off + a2 <= av_first + av_bytes:
                    uc.mem_write(a1, bytes(uc.mem_read(MMAP_BASE + (off - av_first), a2)))
                else:
                    uc.mem_write(a1, bytes(av_buf[off:off + a2]))
            ret = a2
        else:
            raise AssertionError(f"unexpected syscall {nr}")
        uc.reg_write(A64.UC_ARM64_REG_X0, ret & 0xFFFFFFFFFFFFFFFF)

    mu.hook_add(UC_HOOK_INTR, on_intr)
    mu.emu_start(init_va, O_OUT, count=400000)
    return out_buf.decode(), av_buf


def main():
    if len(sys.argv) != 4:
        raise SystemExit("usage: emu_hbr2.py av-cam.bin SRC_DIR HELPER_ZV_DIR")
    av_stock = Path(sys.argv[1]).read_bytes()
    src = Path(sys.argv[2])
    hz = Path(sys.argv[3])
    d = json.loads((src / "og_highbitrate2_zv_v1.json").read_text())
    first, span = int(d["av_first"], 16), int(d["av_bytes"])
    so18 = (hz / "libJit_zv_e18.so").read_bytes()
    so19 = (hz / "libJit_zv_e19.so").read_bytes()
    so20 = (hz / "libJit_zv_e20.so").read_bytes()

    # (a) Stock 16:9 full cycle
    buf = bytearray(av_stock)
    t, buf = run_so(so18, buf, first, span)
    check("verdict: READY:" in t, "(a) stock 16:9 e18 -> READY")
    t, buf = run_so(so19, buf, first, span)
    check("DONE:" in t, "(a) stock 16:9 e19 -> DONE")
    for p in d["profiles"]:
        assert struct.unpack_from("<6I", buf, int(p["br_off"], 16)) == tuple(p["new_br"])
        assert buf[int(p["lvl_off"], 16)] == int(p["new_lvl"], 16)
    t, buf = run_so(so18, buf, first, span)
    check("verdict: APPLIED:" in t, "(a) applied e18 -> APPLIED")
    t, buf = run_so(so19, buf, first, span)
    check("NOTHING TO DO:" in t, "(a) applied e19 re-apply -> NOTHING TO DO")
    t, buf = run_so(so20, buf, first, span)
    check("DONE:" in t and bytes(buf) == av_stock, "(a) stock 16:9 e20 -> DONE, bit-exact stock restored")

    # (b) 3840x2560 OG & (c) 4224x2816 OG
    for label, w, h in (("(b) 3840x2560 OG", 3840, 2560), ("(c) 4224x2816 OG", 4224, 2816)):
        og = bytearray(av_stock)
        for p in d["profiles"]:
            po = int(p["prof_off"], 16)
            struct.pack_into("<II", og, po + 0x34, w, h)
            og[int(p["lvl_off"], 16)] = int(p["og_lvl"], 16)
        snap = bytes(og)
        t, og = run_so(so18, og, first, span)
        check("verdict: READY:" in t, f"{label} e18 -> READY (accepts og_lvl)")
        t, og = run_so(so19, og, first, span)
        check("DONE:" in t, f"{label} e19 -> DONE")
        t, og = run_so(so20, og, first, span)
        check("DONE:" in t and bytes(og) == snap, f"{label} e20 -> DONE, restores og_lvl bit-exact")

    # (d) guard mismatch
    bad = bytearray(av_stock)
    bad[int(d["guards"][0]["off"], 16)] ^= 1
    snap_bad = bytes(bad)
    t, bad = run_so(so19, bad, first, span)
    check("guard mismatch" in t and bytes(bad) == snap_bad, "(d) guard mismatch -> refused, 0 writes")

    # (e) fault injection during apply -> rollback (kread right after first write)
    fb = bytearray(av_stock)
    # guards = 36*2=72? actually 36 guards * 1 kread = 36, + 33 prof_state * 2 = 66 => 102, + pass2 first prof_state (2) + write_prof (2)
    # Inject fault on kread #106 (readback of first written profile!)
    t, fb = run_so(so19, fb, first, span, fault_kread_after=106)
    check("NOT DONE: rolled back cleanly" in t and bytes(fb) == av_stock, "(e) readback fault -> clean rollback to stock")

    print("%d passed, %d failed" % tuple(ok))
    sys.exit(1 if ok[1] else 0)


if __name__ == "__main__":
    main()
