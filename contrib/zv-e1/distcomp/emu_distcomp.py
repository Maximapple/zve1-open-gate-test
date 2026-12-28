# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# Copyright (C) 2026 Maximapple (contributor; see NOTICE)
"""Offline Unicorn emulation for distcomp_cp_zv_v1 (Thumb-2) and distcomp_ui_zv_v1 (ARM64 .so).

Usage:
  python emu_distcomp.py cpapp-b.bin appFw.so SRC_DIR HELPER_ZV_DIR
"""
import json
import struct
import sys
from pathlib import Path
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_INTR, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE
from unicorn import arm_const as A32
from unicorn import arm64_const as A64

CP_BASE = 0x108000
NVRAM_BYTE = 0x019967EF
SO_BASE = 0x40000000
APPFW_BASE = 0x50000000
STACK = 0x70000000
OBJ_ADDR = 0x60000000
O_OUT = 0x70100000
ok = [0, 0]


def check(cond, msg):
    ok[0 if cond else 1] += 1
    print(("PASS: " if cond else "FAIL: ") + msg, flush=True)


def test_cp_thumb2(cp_bytes, cp_design):
    # Verify design never touches NVRAM_BYTE
    for w in cp_design["words"]:
        a = int(w["address"], 16)
        assert not (a <= NVRAM_BYTE < a + 4)
    check(True, "cp: zero writes inside NVRAM-saved block 0x019967ef")

    patched = bytearray(cp_bytes)
    for w in cp_design["words"]:
        off = int(w["address"], 16) - CP_BASE
        assert bytes(patched[off:off + 4]) == bytes.fromhex(w["stock"])
        patched[off:off + 4] = bytes.fromhex(w["changed"])

    # Emulate all 3 instruction sites in Thumb-2, checking register value == 0x11 and zero read of 0x019967ef
    sites = [(0x4A16FE, A32.UC_ARM_REG_R1), (0x4A1C0C, A32.UC_ARM_REG_R0), (0x4A2AA6, A32.UC_ARM_REG_R1)]
    for site, reg in sites:
        for nv in (0x00, 0x01, 0x02, 0x10, 0x11):
            for mode in (False, True):
                mu = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
                mu.mem_map(0x4A0000, 0x4000)
                mu.mem_map(0x01996000, 0x1000)
                img = patched if mode else cp_bytes
                off = 0x4A0000 - CP_BASE
                mu.mem_write(0x4A0000, bytes(img[off:off + 0x4000]))
                mu.mem_write(NVRAM_BYTE, bytes([nv]))
                mu.reg_write(reg, 0x01996738)
                reads = []
                mu.hook_add(UC_HOOK_MEM_READ, lambda uc, acc, a, sz, v, _: reads.append(a))
                mu.emu_start(site | 1, site + 4, count=1)
                got = mu.reg_read(reg)
                if mode:
                    assert got == 0x11 and NVRAM_BYTE not in reads, (hex(site), nv, hex(got), reads)
                else:
                    assert got == nv and NVRAM_BYTE in reads, (hex(site), nv, hex(got), reads)
        check(True, "cp Thumb-2 site %#x: stock reads NVRAM (0x00..0x11), patched forces 0x11 with zero NVRAM reads" % site)


def parse_elf(b):
    e_shoff = struct.unpack_from("<Q", b, 0x28)[0]
    e_shentsize, e_shnum, e_shstrndx = struct.unpack_from("<HHH", b, 0x3a)
    secs = [struct.unpack_from("<IIQQQQIIQQ", b, e_shoff + i * e_shentsize) for i in range(e_shnum)]
    shstr = secs[e_shstrndx][4]
    def nm(o): return b[shstr + o:b.index(b"\0", shstr + o)].decode()
    return {nm(s[0]): {"type": s[1], "flags": s[2], "addr": s[3], "off": s[4], "size": s[5]} for s in secs}


def make_appfw_buf(ap, ui_design, state="stock", bad_guard=False, obj_valid=True):
    def fo(va): return va - 0x10000 if va >= 0x4B0A8F8 else va
    # Map sparse page dictionary: only pages needed for guards, code, relro, bss, obj_ptr
    pages = {}
    def put(va, data):
        p = va & ~0xFFF
        while data:
            pg = pages.setdefault(p, bytearray(0x1000))
            o = va - p
            take = min(0x1000 - o, len(data))
            pg[o:o + take] = data[:take]
            va += take; data = data[take:]; p += 0x1000
    for g in ui_design["guards"] + ui_design["code_guards"]:
        va = int(g["va"], 16)
        put(va, bytes.fromhex(g["bytes"]))
    if bad_guard:
        va = int(ui_design["guards"][0]["va"], 16)
        pages[va & ~0xFFF][va & 0xFFF] ^= 1
    kp_va = int(ui_design["kept_ptr"]["va"], 16)
    put(kp_va, struct.pack("<Q", APPFW_BASE + int(ui_design["kept_ptr"]["target"], 16)))
    for r in ui_design["relro_ptrs"]:
        va = int(r["va"], 16)
        off = int(r["new"] if state == "applied" else r["old"], 16)
        put(va, struct.pack("<Q", APPFW_BASE + off))
        if r["chk_next_zero"]:
            put(va + 8, struct.pack("<Q", 0))
    cva = int(ui_design["code_patch"]["va"], 16)
    cw = int(ui_design["code_patch"]["new"] if state == "applied" else ui_design["code_patch"]["old"], 16)
    put(cva, struct.pack("<I", cw))
    bss = ui_design["bss_writes"]
    put(int(bss["flag1"], 16), bytes(4))
    put(int(bss["flag2"], 16), bytes(4))
    put(int(bss["bytes"], 16), bytes([1, 1, 1]))
    put(int(bss["obj_ptr"], 16), struct.pack("<Q", OBJ_ADDR if obj_valid else 0))
    return pages


def run_ui_so(so_bytes, pages, fault_write_n=None, obj_valid=True, split_vma=False):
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
            if (info & 0xFFFFFFFF) == 1027:  # R_AARCH64_RELATIVE
                mu.mem_write(SO_BASE + off, struct.pack("<Q", SO_BASE + add))
    ia = secs[".init_array"]
    init_va = struct.unpack("<Q", bytes(mu.mem_read(SO_BASE + ia["addr"], 8)))[0]
    assert init_va != 0

    for p, pg in pages.items():
        mu.mem_map(APPFW_BASE + p, 0x1000)
        mu.mem_write(APPFW_BASE + p, bytes(pg))
    if obj_valid:
        mu.mem_map(OBJ_ADDR, 0x5000)
        mu.mem_write(OBJ_ADDR + 0x39DB, bytes([1]))
        mu.mem_write(OBJ_ADDR + 0x39F3, bytes([1]))
    mu.mem_map(STACK, 0x10000)
    mu.reg_write(A64.UC_ARM64_REG_SP, STACK + 0xF000)
    mu.reg_write(A64.UC_ARM64_REG_X30, O_OUT)
    mu.mem_map(O_OUT, 0x1000)

    if split_vma:
        maps = (
            f"{APPFW_BASE:x}-{APPFW_BASE+0x4afa000:x} r-xp 00000000 00:00 1 /usr/lib/appFw.so\n"
            f"{APPFW_BASE+0x4afa000:x}-{APPFW_BASE+0x9692000:x} rw-p 04afa000 00:00 1 /usr/lib/appFw.so\n"
        ).encode()
    else:
        maps = f"{APPFW_BASE:x}-{APPFW_BASE+0x9692000:x} r-xp 00000000 00:00 1 /usr/lib/appFw.so\n".encode()
    fds = {3: {"kind": "result", "buf": bytearray()}, 4: {"kind": "maps", "data": maps, "pos": 0}, 5: {"kind": "mem"}}
    writes = []
    wcount = [0]

    def on_intr(uc, intno, _):
        nr = uc.reg_read(A64.UC_ARM64_REG_X8)
        a0, a1, a2, a3 = [uc.reg_read(getattr(A64, f"UC_ARM64_REG_X{i}")) for i in range(4)]
        def cstr(p):
            b = bytearray()
            while True:
                c = bytes(uc.mem_read(p, 1))
                if c == b"\0": return b.decode()
                b += c; p += 1
        if nr == 56:  # openat
            path = cstr(a1)
            ret = 3 if "readcheck_result" in path else 4 if "/maps" in path else 5 if "/mem" in path else -2
        elif nr == 57:  # close
            ret = 0
        elif nr == 63:  # read
            f = fds[a0]
            chunk = f["data"][f["pos"]:f["pos"] + a2]
            uc.mem_write(a1, chunk); f["pos"] += len(chunk); ret = len(chunk)
        elif nr == 64:  # write
            fds[a0]["buf"] += bytes(uc.mem_read(a1, a2)); ret = a2
        elif nr == 67:  # pread64
            uc.mem_write(a1, bytes(uc.mem_read(a3, a2))); ret = a2
        elif nr == 68:  # pwrite64
            wcount[0] += 1
            if fault_write_n is not None and wcount[0] == fault_write_n:
                ret = -5  # -EIO
            else:
                data = bytes(uc.mem_read(a1, a2))
                uc.mem_write(a3, data)
                writes.append((a3, a2, data))
                ret = a2
        else:
            raise AssertionError(f"unexpected syscall {nr}")
        uc.reg_write(A64.UC_ARM64_REG_X0, ret & 0xFFFFFFFFFFFFFFFF)

    mu.hook_add(UC_HOOK_INTR, on_intr)
    mu.emu_start(init_va, O_OUT, count=200000)
    return fds[3]["buf"].decode(), writes, mu


def main():
    if len(sys.argv) != 5:
        raise SystemExit("usage: emu_distcomp.py cpapp-b.bin appFw.so SRC_DIR HELPER_ZV_DIR")
    cp = Path(sys.argv[1]).read_bytes()
    ap = Path(sys.argv[2]).read_bytes()
    src = Path(sys.argv[3])
    hz = Path(sys.argv[4])
    cp_d = json.loads((src / "distcomp_cp_zv_v1.json").read_text())
    ui_d = json.loads((src / "distcomp_ui_zv_v1.json").read_text())

    test_cp_thumb2(cp, cp_d)

    so36 = (hz / "libJit_zv_o36.so").read_bytes()
    so37 = (hz / "libJit_zv_o37.so").read_bytes()
    so38 = (hz / "libJit_zv_o38.so").read_bytes()

    # o36 check on stock (split VMA)
    txt, ws, _ = run_ui_so(so36, make_appfw_buf(ap, ui_d, "stock"), split_vma=True)
    check("verdict: READY:" in txt and len(ws) == 0, "o36 check on stock (split VMA) -> READY, 0 writes")

    # o37 apply on stock
    txt, ws, mu = run_ui_so(so37, make_appfw_buf(ap, ui_d, "stock"), split_vma=True)
    kp = struct.unpack("<Q", bytes(mu.mem_read(APPFW_BASE + 0x555E398, 8)))[0]
    o1 = bytes(mu.mem_read(OBJ_ADDR + 0x39DB, 1))[0]
    o2 = bytes(mu.mem_read(OBJ_ADDR + 0x39F3, 1))[0]
    check("DONE:" in txt and kp == APPFW_BASE + 0x1D31434 and o1 == 0 and o2 == 0,
          "o37 apply -> DONE, 0x555e398 kept untouched, obj inhibit bytes cleared")

    # o36 check on applied
    txt, ws, _ = run_ui_so(so36, make_appfw_buf(ap, ui_d, "applied"))
    check("verdict: APPLIED:" in txt and len(ws) == 0, "o36 check on applied -> APPLIED, 0 writes")

    # o37 re-apply -> NOTHING TO DO
    txt, ws, _ = run_ui_so(so37, make_appfw_buf(ap, ui_d, "applied"))
    check("NOTHING TO DO:" in txt and len(ws) == 0, "o37 re-apply -> NOTHING TO DO, 0 writes")

    # o37 apply with null obj_ptr
    txt, ws, _ = run_ui_so(so37, make_appfw_buf(ap, ui_d, "stock", obj_valid=False), obj_valid=False)
    check("DONE:" in txt, "o37 apply with null 0x563e698 -> DONE cleanly (no deref)")

    # o37 rollback on 4th pwrite64 fault
    txt, ws, mu = run_ui_so(so37, make_appfw_buf(ap, ui_d, "stock"), fault_write_n=4)
    r0 = struct.unpack("<Q", bytes(mu.mem_read(APPFW_BASE + 0x555E3C0, 8)))[0]
    check("NOT DONE: rolled back cleanly" in txt and r0 == APPFW_BASE + 0x1D152CC,
          "o37 pwrite64 fault #4 -> clean rollback to stock")

    # o37 guard mismatch refusal
    txt, ws, _ = run_ui_so(so37, make_appfw_buf(ap, ui_d, "stock", bad_guard=True))
    check("guard check failed" in txt and len(ws) == 0, "o37 guard mismatch -> refused, 0 writes")

    # o38 put back on applied
    txt, ws, mu = run_ui_so(so38, make_appfw_buf(ap, ui_d, "applied"))
    cw = struct.unpack("<I", bytes(mu.mem_read(APPFW_BASE + 0x329AB94, 4)))[0]
    r0 = struct.unpack("<Q", bytes(mu.mem_read(APPFW_BASE + 0x555E3C0, 8)))[0]
    check("DONE:" in txt and cw == 0xB9408A76 and r0 == APPFW_BASE + 0x1D152CC,
          "o38 put back -> DONE, code word & RELRO ptrs restored")

    # o38 re-putback -> NOTHING TO DO
    txt, ws, _ = run_ui_so(so38, make_appfw_buf(ap, ui_d, "stock"))
    check("NOTHING TO DO:" in txt and len(ws) == 0, "o38 re-putback -> NOTHING TO DO, 0 writes")

    print("%d passed, %d failed" % tuple(ok))
    sys.exit(1 if ok[1] else 0)


if __name__ == "__main__":
    main()
