# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# Copyright (C) 2026 Maximapple (contributor; see NOTICE)
"""Offline Unicorn ARM64 emulation for read-only libJit_zv_m36.so (mymenu_ram_zv_v1)."""
import struct
import sys
from pathlib import Path
from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_INTR
from unicorn import arm64_const as A64

SO_BASE = 0x40000000
APPFW_BASE = 0x50000000
STACK = 0x70000000
O_OUT = 0x70100000
G_NOTIFY = bytes.fromhex("fd7bbca9fd030091f51300f9b5030191")
G_LOCK = bytes.fromhex("fd7bb9a9a1c3029021e03691fd030091")
ok = [0, 0]


def check(c, m):
    ok[0 if c else 1] += 1
    print(("PASS: " if c else "FAIL: ") + m, flush=True)


def run(so_bytes, bad_guard=False):
    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    mu.mem_map(SO_BASE, 0x20000)
    e_shoff = struct.unpack_from("<Q", so_bytes, 0x28)[0]
    e_shentsize, e_shnum, e_shstrndx = struct.unpack_from("<HHH", so_bytes, 0x3a)
    secs = [struct.unpack_from("<IIQQQQIIQQ", so_bytes, e_shoff + i * e_shentsize) for i in range(e_shnum)]
    shstr = secs[e_shstrndx][4]
    def nm(o): return so_bytes[shstr + o:so_bytes.index(b"\0", shstr + o)].decode()
    by = {nm(s[0]): {"addr": s[3], "off": s[4], "size": s[5]} for s in secs}
    e_phoff = struct.unpack_from("<Q", so_bytes, 0x20)[0]
    e_phentsize, e_phnum = struct.unpack_from("<HH", so_bytes, 0x36)
    for i in range(e_phnum):
        pt, pf, po, pv, pp, pfs, pms, pa = struct.unpack_from("<IIQQQQQQ", so_bytes, e_phoff + i * e_phentsize)
        if pt == 1:
            mu.mem_write(SO_BASE + pv, so_bytes[po:po + pfs])
    if ".rela.dyn" in by:
        rd = by[".rela.dyn"]
        for k in range(0, rd["size"], 24):
            off, info, add = struct.unpack_from("<QQq", so_bytes, rd["off"] + k)
            if (info & 0xFFFFFFFF) == 1027:
                mu.mem_write(SO_BASE + off, struct.pack("<Q", SO_BASE + add))
    init_va = struct.unpack("<Q", bytes(mu.mem_read(SO_BASE + by[".init_array"]["addr"], 8)))[0]

    mu.mem_map(APPFW_BASE + 0x259F000, 0x1000)
    mu.mem_map(APPFW_BASE + 0x2DBA000, 0x1000)
    mu.mem_map(APPFW_BASE + 0x7E84000, 0x1000)
    mu.mem_write(APPFW_BASE + 0x259FA14, (bytes([0xFF]) + G_NOTIFY[1:]) if bad_guard else G_NOTIFY)
    mu.mem_write(APPFW_BASE + 0x2DBA38C, G_LOCK)
    for pg in range(6):
        row = [0x3F4 + pg, 0x3F6, 0x3F7, 0x3FA, 0x9B8, 0, 0]
        mu.mem_write(APPFW_BASE + 0x7E842B0 + pg * 0x90, struct.pack("<7I", *row))

    mu.mem_map(STACK, 0x10000)
    mu.reg_write(A64.UC_ARM64_REG_SP, STACK + 0xF000)
    mu.reg_write(A64.UC_ARM64_REG_X30, O_OUT)
    mu.mem_map(O_OUT, 0x1000)
    maps = (
        f"{APPFW_BASE:x}-{APPFW_BASE+0x4afa000:x} r-xp 00000000 00:00 1 /usr/lib/appFw.so\n"
        f"{APPFW_BASE+0x4afa000:x}-{APPFW_BASE+0x9692000:x} rw-p 04afa000 00:00 1 /usr/lib/appFw.so\n"
    ).encode()
    pos = [0]
    out = bytearray()

    def on_intr(uc, intno, _):
        nr = uc.reg_read(A64.UC_ARM64_REG_X8)
        a0, a1, a2, a3 = [uc.reg_read(getattr(A64, f"UC_ARM64_REG_X{i}")) for i in range(4)]
        assert nr != 68, "pwrite64 must never be called by read-only m36"
        def cstr(p):
            b = bytearray()
            while True:
                c = bytes(uc.mem_read(p, 1))
                if c == b"\0": return b.decode()
                b += c; p += 1
        if nr == 56:
            p = cstr(a1)
            ret = 3 if "readcheck_result" in p else 4 if "/maps" in p else 5 if "/mem" in p else -2
        elif nr == 57:
            ret = 0
        elif nr == 63:
            ch = maps[pos[0]:pos[0] + a2]
            uc.mem_write(a1, ch); pos[0] += len(ch); ret = len(ch)
        elif nr == 64:
            out.extend(bytes(uc.mem_read(a1, a2))); ret = a2
        elif nr == 67:
            uc.mem_write(a1, bytes(uc.mem_read(a3, a2))); ret = a2
        else:
            raise AssertionError(f"unexpected syscall {nr}")
        uc.reg_write(A64.UC_ARM64_REG_X0, ret & 0xFFFFFFFFFFFFFFFF)

    mu.hook_add(UC_HOOK_INTR, on_intr)
    mu.emu_start(init_va, O_OUT, count=100000)
    return out.decode()


def main():
    so = Path(sys.argv[1]).read_bytes()
    t = run(so, False)
    check("verdict: READY:" in t and "page 0: 0x000003f4 0x000003f6 0x000003f7 0x000003fa 0x000009b8 0x00000000 0x00000000" in t and "page 5: 0x000003f9" in t,
          "m36 guard pass (split VMA) -> dumps 6x7 My Menu table, 0 writes")
    t2 = run(so, True)
    check("NOT READY: guard mismatch" in t2 and "page 0:" not in t2,
          "m36 guard fail -> NOT READY, 0 writes")
    print("%d passed, %d failed" % tuple(ok))
    sys.exit(1 if ok[1] else 0)


if __name__ == "__main__":
    main()
