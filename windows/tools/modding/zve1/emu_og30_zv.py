#!/usr/bin/env python3
"""Full offline Unicorn emulation suite for ZV-E1 2.02 29.97p (30p) Open Gate.

Covers:
  1. cpapp-b.bin (ARM32 Thumb-2) run_calc verification of ogsq_zv_30_v1 (O5) and ogh2816_zv_30_v1 (W5)
  2. AArch64 ELF execution & audit of all 16 new write helpers:
     - Sensor: O5/O6, W5/W6 (apply, idempotency, putback, PAL refusal, 1-byte guard/site refusal, rollback)
     - Encoder: O19/O20, ON19/ON20, OI19/OI20, W19/W20, WN19/WN20, WR19/WR20
       (apply, idempotency, putback, 1-byte guard/kview refusal, O19+OI19 combo + reverse putback)
  3. av-cam.bin (AArch64) MATCH / UNITFN / CLIPFN & libmpr.so (AArch64) config / stsd / prof
     for 3840x2560 (Long-GOP + XAVC S-I) and 4224x2816 (Long-GOP + r300) at 23.98p, 25p, 29.97p
  4. vcd_firmware_imola2.bin (MIPS32LE 0x800659d8) ChMem verification against DmmCfg.bin pools.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import struct
import sys
from pathlib import Path
from unicorn import (
    UC_ARCH_ARM64, UC_ARCH_MIPS, UC_MODE_ARM, UC_MODE_LITTLE_ENDIAN,
    UC_MODE_MIPS32, UC_PROT_ALL, UC_PROT_READ, UC_PROT_WRITE, UC_PROT_EXEC,
    UC_HOOK_CODE, UC_HOOK_INTR, Uc,
)
from unicorn.arm64_const import (
    UC_ARM64_REG_CPACR_EL1, UC_ARM64_REG_SP, UC_ARM64_REG_LR,
    UC_ARM64_REG_X0, UC_ARM64_REG_X1, UC_ARM64_REG_X2, UC_ARM64_REG_X3,
    UC_ARM64_REG_X4, UC_ARM64_REG_X5, UC_ARM64_REG_X8, UC_ARM64_REG_PC,
    UC_ARM64_REG_W0, UC_ARM64_REG_W2, UC_ARM64_REG_W6, UC_ARM64_REG_W7,
)
from unicorn.mips_const import (
    UC_CPU_MIPS32_74KF, UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_A2, UC_MIPS_REG_A3,
    UC_MIPS_REG_SP, UC_MIPS_REG_RA, UC_MIPS_REG_V0,
)

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
DES = HERE.parent / "designs"
HELPER_ZV = ROOT / "windows/tools/camera_tests/CT6_memory_read_check/helper_zv"
PAL25_DIR = ROOT / "contrib/zv-e1/pal25"
sys.path.insert(0, str(PAL25_DIR))

import build_og_pal25_zv as bp  # noqa: E402
import verify_pal25_emu as vpe  # noqa: E402

AVB = 0xFFFFFFC001000000
COMB = 0x2B2CF8
DESC = 0x38F8E8
NDESC = 647
DSIZE = 0x88
AVCAM_PHYS = 0x401000000

DMM_POOL_SIZES = {0x486: 100794368, 0x474: 50790400, 0x477: 14221312, 0x47A: 138714112}


def find_fw(explicit_dev: str | None) -> Path:
    roots = []
    if explicit_dev:
        roots.append(Path(explicit_dev))
    if os.environ.get("ZVE1_FW_DEV"):
        roots.append(Path(os.environ["ZVE1_FW_DEV"]))
    roots.append(ROOT / "work/extracted/zve1_202/0700_part_image/dev")
    for r in roots:
        if (r / "nflasha8_unpacked/cpapp-b.bin").is_file() or (r / "nflasha8/cpapp-b.bin").is_file():
            return r
    raise FileNotFoundError("ZV-E1 firmware dev dir not found; pass --fw-dev PATH or set ZVE1_FW_DEV")


def fw_file(dev: Path, *rels: str) -> Path:
    for r in rels:
        p = dev / r
        if p.is_file():
            return p
    raise FileNotFoundError(f"None of {rels} found under {dev}")


# ------------------------------------------------------------ 1. Sensor ELF + cpapp-b.bin

def _audit_encoder_elf(path: Path) -> dict:
    b = path.read_bytes()
    assert len(b) <= 65520, f"{path.name}: {len(b)} > 65520"
    assert b[:4] == b"\x7fELF" and b[4] == 2 and struct.unpack_from("<H", b, 18)[0] == 183
    e_phoff, e_shoff = struct.unpack_from("<QQ", b, 0x20)
    e_phentsize, e_phnum, e_shentsize, e_shnum = struct.unpack_from("<HHHH", b, 0x36)
    loads, dyn = [], None
    for i in range(e_phnum):
        p = struct.unpack_from("<IIQQQQQQ", b, e_phoff + i * e_phentsize)
        if p[0] == 1:
            loads.append(p)
        elif p[0] == 2:
            dyn = p
    needed = []
    init_array = []
    dynsym = b""
    dynstr = b""
    relas = []
    for i in range(e_shnum):
        s = struct.unpack_from("<IIQQQQIIQQ", b, e_shoff + i * e_shentsize)
        sh_type, sh_addr, sh_off, sh_size, sh_entsize = s[1], s[3], s[4], s[5], s[9]
        if sh_type == 11:
            dynsym = b[sh_off : sh_off + sh_size]
        elif sh_type == 3 and not dynstr:
            pass
        elif sh_type == 14:
            init_array = list(struct.unpack_from(f"<{sh_size // 8}Q", b, sh_off))
        elif sh_type == 4:
            for j in range(sh_size // 24):
                relas.append(struct.unpack_from("<QQq", b, sh_off + j * 24))
    # Parse PT_DYNAMIC directly for DT_NEEDED / DT_STRTAB
    dt = {}
    if dyn:
        doff, dsz = dyn[2], dyn[5]
        for k in range(0, dsz, 16):
            tag, val = struct.unpack_from("<qQ", b, doff + k)
            if tag == 0:
                break
            dt.setdefault(tag, []).append(val)
    if 5 in dt:
        str_va = dt[5][0]
        str_off = next(l[2] + (str_va - l[3]) for l in loads if l[3] <= str_va < l[3] + l[5])
        dynstr = b[str_off:]
        for noff in dt.get(1, []):
            end = dynstr.find(b"\0", noff)
            needed.append(dynstr[noff:end].decode())
    syms = {}
    for k in range(0, len(dynsym), 24):
        st_name, st_info, st_other, st_shndx, st_value, st_size = struct.unpack_from("<IBBHQQ", dynsym, k)
        if dynstr and st_name and st_value:
            end = dynstr.find(b"\0", st_name)
            syms[dynstr[st_name:end].decode()] = st_value
    assert needed == [], f"{path.name}: unexpected DT_NEEDED={needed}"
    assert all(x == 0 for x in init_array), f"{path.name}: unexpected init_array={init_array}"
    # Resolve .init_array constructor VAs after applying R_AARCH64_RELATIVE relocations
    init_va = dt[25][0]
    init_sz = dt[27][0]
    rel_map = {r_off: r_add for r_off, r_info, r_add in relas if (r_info & 0xFFFFFFFF) == 1027}
    init_vas = [rel_map[init_va + off] for off in range(0, init_sz, 8) if (init_va + off) in rel_map]
    assert init_vas, f"{path.name}: no constructor in .init_array"
    return {"bytes": b, "loads": loads, "syms": syms, "relas": relas, "needed": needed, "init_vas": init_vas}


def _sensor_ram(cp: bytes, stock_by_mode: dict) -> bytearray:
    return vpe.make_pal_stock_ram(cp, stock_by_mode, set())


def test_sensor(cp: bytes) -> dict:
    stock0, _ = bp.run_calc(cp, 0)
    stock1, _ = bp.run_calc(cp, 1)
    pal_ram = _sensor_ram(cp, stock1)
    results = {}

    for apply_step, put_step, design_name, ratio in (
        ("O5", "O6", "ogsq_zv_30_v1", (16, 19)),
        ("W5", "W6", "ogh2816_zv_30_v1", (27, 32)),
    ):
        d = json.loads((DES / f"{design_name}.json").read_text(encoding="utf8"))
        patches = [(int(p["addr"], 16), bytes.fromhex(p["new"])) for p in d["patches"]]
        des0, _ = bp.run_calc(cp, 0, patches)

        # Verify cpapp-b calc invariants
        changed = [m for m in stock0 if stock0[m][1] != des0[m][1]]
        assert set(changed) == {0x8C0, 0x28C0, 0x820, 0x2820}, changed
        timings = {}
        for m in changed:
            sr = des0[m][1]
            hm = struct.unpack_from("<I", sr, 0x28)[0]
            vm = struct.unpack_from("<I", sr, 0x2C)[0]
            pe = struct.unpack_from("<I", sr, 0x30)[0]
            p_val, e_val = (pe >> 8) & 0xFF, (pe >> 16) & 0xFF
            timings[hex(m)] = {"hmax": hm, "vmax": vm, "P": p_val, "E": e_val}
        assert (timings["0x8c0"]["hmax"], timings["0x8c0"]["vmax"], timings["0x8c0"]["P"], timings["0x8c0"]["E"]) == (313, 4788, 57, 34)
        assert (timings["0x28c0"]["hmax"], timings["0x28c0"]["vmax"], timings["0x28c0"]["P"], timings["0x28c0"]["E"]) == (313, 4788, 57, 34)
        assert (timings["0x820"]["hmax"], timings["0x820"]["vmax"], timings["0x820"]["P"], timings["0x820"]["E"]) == (313, 3836, 137, 19)
        assert (timings["0x2820"]["hmax"], timings["0x2820"]["vmax"], timings["0x2820"]["P"], timings["0x2820"]["E"]) == (313, 3836, 137, 19)

        app_info = vpe.parse_and_audit_elf(HELPER_ZV / f"libJit_zv_{apply_step}.so")
        put_info = vpe.parse_and_audit_elf(HELPER_ZV / f"libJit_zv_{put_step}.so")

        ntsc_stock = _sensor_ram(cp, stock0)
        ram = bytearray(ntsc_stock)

        # Apply
        txt, _ = vpe.run_elf_on_ram(app_info, ram)
        assert "DONE: " in txt and "!! " not in txt, txt[-300:]
        for p in d["patches"]:
            a = int(p["addr"], 16) - 0x100000
            nw = bytes.fromhex(p["new"])
            assert ram[a : a + len(nw)] == nw
        for m in (0x8C0, 0x28C0, 0x820, 0x2820):
            idx, rec = des0[m]
            want = bytearray(rec)
            want[6], want[7] = ratio[0], ratio[1]
            off = 0x25D9FA4 + idx * 0x170 - 0x100000
            assert ram[off : off + 0x170] == bytes(want)

        # Idempotent re-apply
        snap = bytes(ram)
        txt_re, _ = vpe.run_elf_on_ram(app_info, ram)
        assert "NOTHING TO DO" in txt_re and bytes(ram) == snap

        # Putback -> exact stock
        txt_put, _ = vpe.run_elf_on_ram(put_info, ram)
        assert "DONE: " in txt_put and "!! " not in txt_put
        assert ram == ntsc_stock

        # Putback idempotent
        txt_put2, _ = vpe.run_elf_on_ram(put_info, ram)
        assert "NOTHING TO DO" in txt_put2 and ram == ntsc_stock

        # PAL 50Hz refusal
        pal_copy = bytearray(pal_ram)
        txt_pal, _ = vpe.run_elf_on_ram(app_info, pal_copy)
        assert "nothing is written" in txt_pal and pal_copy == pal_ram

        # 1-byte corruption refusal
        bad = bytearray(ntsc_stock)
        bad[0xD35F14 - 0x100000] ^= 0xFF
        bad_snap = bytes(bad)
        txt_bad, _ = vpe.run_elf_on_ram(app_info, bad)
        assert "nothing is written" in txt_bad and bytes(bad) == bad_snap

        # Write-fault rollback
        rb = bytearray(ntsc_stock)
        txt_rb, _ = vpe.run_elf_on_ram(app_info, rb, fail_on_write_num=5)
        assert "NOT DONE:" in txt_rb and rb == ntsc_stock

        results[apply_step] = {"sites": len(d["patches"]), "timings": timings}
    return results


# ------------------------------------------------------------ 2. Encoder ELF Unicorn runner

def run_encoder_elf(elf_info: dict, av_map: bytearray, av_kview: bytearray, lm: bytearray) -> str:
    """Execute a level 19/20 encoder .so in Unicorn AArch64 with /dev/mem, /proc/self/maps, /proc/self/mem."""
    uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    uc.reg_write(UC_ARM64_REG_CPACR_EL1, 3 << 20)

    ELF_BASE = 0x10000000
    LM_BASE = 0x20000000
    AV_MAP_BASE = 0x30000000
    STACK_TOP = 0x40000000
    JNI_STUB = 0x50000000
    HALT = 0x50001000
    RESULTS_ADDR = 0x51000000
    HEAP_BASE = 0x60000000

    b = elf_info["bytes"]
    lo_va = min(l[3] & ~0xFFF for l in elf_info["loads"])
    hi_va = max((l[3] + l[6] + 0xFFF) & ~0xFFF for l in elf_info["loads"])
    uc.mem_map(ELF_BASE + lo_va, hi_va - lo_va, UC_PROT_ALL)
    for l in elf_info["loads"]:
        uc.mem_write(ELF_BASE + l[3], b[l[2] : l[2] + l[5]])
    for r_off, r_info, r_add in elf_info["relas"]:
        if (r_info & 0xFFFFFFFF) == 1027:  # R_AARCH64_RELATIVE
            uc.mem_write(ELF_BASE + r_off, struct.pack("<Q", ELF_BASE + r_add))

    # Map libmpr.so RWX/R-X (whole file)
    lm_sz = (len(lm) + 0xFFF) & ~0xFFF
    uc.mem_map(LM_BASE, lm_sz, UC_PROT_READ | UC_PROT_EXEC)
    uc.mem_write(LM_BASE, bytes(lm))

    uc.mem_map(STACK_TOP - 0x40000, 0x40000, UC_PROT_READ | UC_PROT_WRITE)
    uc.mem_map(JNI_STUB, 0x2000, UC_PROT_ALL)
    uc.mem_map(RESULTS_ADDR, 0x1000, UC_PROT_ALL)
    uc.mem_map(HEAP_BASE, 0x200000, UC_PROT_READ | UC_PROT_WRITE)
    uc.mem_write(JNI_STUB, b"\x00\x00\x00\xd4" * 256)  # svc #0; ret stubs at 0..0x200
    # Wait: make JNI GetStringUTFChars/Release/etc. return via hook on JNI_STUB range!
    for i in range(64):
        # svc #0x100+i; ret
        uc.mem_write(JNI_STUB + i * 8, struct.pack("<II", 0xD4002001 | (i << 5), 0xD65F03C0))
    # JNIEnv table of 240 pointers pointing to JNI_STUB + idx*8
    env_ptr = RESULTS_ADDR
    vtable = RESULTS_ADDR + 0x100
    uc.mem_write(env_ptr, struct.pack("<Q", vtable))
    for i in range(240):
        slot = i if i < 64 else 63
        uc.mem_write(vtable + i * 8, struct.pack("<Q", JNI_STUB + slot * 8))

    uc.mem_write(HALT, struct.pack("<I", 0xD4000000))  # brk #0

    maps_str = f"{LM_BASE:08x}-{LM_BASE + len(lm):08x} r-xp 00000000 00:00 1 /vendor/lib64/libmpr.so\n".encode()
    fds: dict[int, dict] = {}
    next_fd = 10
    result_bytes = bytearray()
    mmap_ptr = AV_MAP_BASE

    def read_cstr(addr):
        out = bytearray()
        while True:
            ch = uc.mem_read(addr, 1)[0]
            if ch == 0:
                return out.decode("utf8", "replace")
            out.append(ch)
            addr += 1

    def hook_intr(uc_, intno, _):
        nonlocal next_fd, mmap_ptr
        pc = uc_.reg_read(UC_ARM64_REG_PC)
        if pc == HALT or (JNI_STUB <= pc < JNI_STUB + 0x1000):
            if pc == HALT:
                uc_.emu_stop()
                return
            # Handle JNI call (GetStringUTFChars = slot 169? No, level19 doesn't use JNI strings much; readcheck uses NewStringUTF = 167!)
            uc_.reg_write(UC_ARM64_REG_X0, 0)
            return

        nr = uc_.reg_read(UC_ARM64_REG_X8)
        x0 = uc_.reg_read(UC_ARM64_REG_X0)
        x1 = uc_.reg_read(UC_ARM64_REG_X1)
        x2 = uc_.reg_read(UC_ARM64_REG_X2)
        x3 = uc_.reg_read(UC_ARM64_REG_X3)
        x4 = uc_.reg_read(UC_ARM64_REG_X4)

        if nr == 56:  # openat(dfd, path, flags, mode)
            p = read_cstr(x1)
            fd = next_fd
            next_fd += 1
            if p == "/dev/mem":
                fds[fd] = {"kind": "devmem", "off": 0}
            elif p == "/proc/self/mem":
                fds[fd] = {"kind": "selfmem", "off": 0}
            elif p == "/proc/self/maps":
                fds[fd] = {"kind": "buf", "data": maps_str, "off": 0}
            elif (x2 & 3) != 0:
                fds[fd] = {"kind": "out", "off": 0}
            else:
                fds[fd] = {"kind": "buf", "data": b"", "off": 0}
            uc_.reg_write(UC_ARM64_REG_X0, fd)
        elif nr == 57:  # close(fd)
            fds.pop(x0 & 0xFFFFFFFF, None)
            uc_.reg_write(UC_ARM64_REG_X0, 0)
        elif nr == 63:  # read(fd, buf, count)
            f = fds.get(x0 & 0xFFFFFFFF)
            if not f or f["kind"] != "buf":
                uc_.reg_write(UC_ARM64_REG_X0, 0)
                return
            chunk = f["data"][f["off"] : f["off"] + x2]
            f["off"] += len(chunk)
            if chunk:
                uc_.mem_write(x1, chunk)
            uc_.reg_write(UC_ARM64_REG_X0, len(chunk))
        elif nr == 64:  # write(fd, buf, count)
            fd = x0 & 0xFFFFFFFF
            data = bytes(uc_.mem_read(x1, x2))
            if fd in (1, 2) or (fd in fds and fds[fd]["kind"] == "out"):
                result_bytes.extend(data)
            uc_.reg_write(UC_ARM64_REG_X0, x2)
        elif nr == 67:  # pread64(fd, buf, count, offset)
            f = fds.get(x0 & 0xFFFFFFFF)
            if not f or f["kind"] != "devmem":
                uc_.reg_write(UC_ARM64_REG_X0, -9 & 0xFFFFFFFFFFFFFFFF)
                return
            foff = x3 - AVCAM_PHYS
            if av_kview is av_map and "mapped" in f:
                maddr, moff, mlen = f["mapped"]
                if moff <= foff and foff + x2 <= moff + mlen:
                    chunk = bytes(uc_.mem_read(maddr + (foff - moff), x2))
                else:
                    chunk = bytes(av_kview[foff : foff + x2])
            else:
                chunk = bytes(av_kview[foff : foff + x2])
            uc_.mem_write(x1, chunk)
            uc_.reg_write(UC_ARM64_REG_X0, len(chunk))
        elif nr == 68:  # pwrite64(fd, buf, count, offset)
            f = fds.get(x0 & 0xFFFFFFFF)
            if not f or f["kind"] != "selfmem":
                uc_.reg_write(UC_ARM64_REG_X0, -9 & 0xFFFFFFFFFFFFFFFF)
                return
            data = bytes(uc_.mem_read(x1, x2))
            if LM_BASE <= x3 < LM_BASE + len(lm):
                off = x3 - LM_BASE
                lm[off : off + len(data)] = data
                uc_.mem_write(x3, data)
                uc_.reg_write(UC_ARM64_REG_X0, len(data))
            else:
                uc_.reg_write(UC_ARM64_REG_X0, -14 & 0xFFFFFFFFFFFFFFFF)
        elif nr == 222:  # mmap(addr, len, prot, flags, fd, offset)
            sz = (x1 + 0xFFF) & ~0xFFF
            addr = mmap_ptr
            mmap_ptr += sz + 0x1000
            uc_.mem_map(addr, sz, UC_PROT_READ | UC_PROT_WRITE)
            if (x4 & 0xFFFFFFFF) in fds and fds[x4 & 0xFFFFFFFF]["kind"] == "devmem":
                foff = uc_.reg_read(UC_ARM64_REG_X5) - AVCAM_PHYS
                uc_.mem_write(addr, bytes(av_map[foff : foff + x1]))
                fds[x4 & 0xFFFFFFFF]["mapped"] = (addr, foff, x1)
            uc_.reg_write(UC_ARM64_REG_X0, addr)
        elif nr == 215:  # munmap(addr, len)
            for f in fds.values():
                if f.get("kind") == "devmem" and "mapped" in f and f["mapped"][0] == x0:
                    addr, foff, mlen = f.pop("mapped")
                    av_map[foff : foff + mlen] = bytes(uc_.mem_read(addr, mlen))
            uc_.reg_write(UC_ARM64_REG_X0, 0)
        elif nr == 61:  # getdents64
            uc_.reg_write(UC_ARM64_REG_X0, 0)
        elif nr == 175:  # geteuid
            uc_.reg_write(UC_ARM64_REG_X0, 0)
        else:
            uc_.reg_write(UC_ARM64_REG_X0, -38 & 0xFFFFFFFFFFFFFFFF)

    uc.hook_add(UC_HOOK_INTR, hook_intr)
    for ctor in elf_info["init_vas"]:
        uc.reg_write(UC_ARM64_REG_SP, STACK_TOP - 0x100)
        uc.reg_write(UC_ARM64_REG_LR, HALT)
        uc.emu_start(ELF_BASE + ctor, HALT, count=20_000_000)
    # Flush any unclosed mmap
    for f in fds.values():
        if f.get("kind") == "devmem" and "mapped" in f:
            addr, foff, mlen = f["mapped"]
            av_map[foff : foff + mlen] = bytes(uc.mem_read(addr, mlen))
    return result_bytes.decode("utf8", "replace")


def apply_json_patches(av: bytearray, lm: bytearray, *names: str) -> None:
    for n in names:
        d = json.loads((DES / f"{n}.json").read_text(encoding="utf8"))
        for p in d["patches"]:
            off = int(p["file_off"], 16)
            nw = bytes.fromhex(p["new"])
            old = bytes.fromhex(p["old"])
            buf = av if p["binary"] == "av-cam.bin" else lm
            assert buf[off : off + len(old)] == old, f"{n}: old mismatch @ {p['binary']}+{off:#x}"
            buf[off : off + len(nw)] = nw


def test_encoders_elf(av_stock: bytes, lm_stock: bytes) -> dict:
    summary = {}
    pairs = [
        ("O19", "O20", "ogfile2560_hs_s_zv_v3"),
        ("ON19", "ON20", "ogfile2560_hs_s_zv_v3nm"),
        ("OI19", "OI20", "ogfilesi2560_zv_v2"),
        ("W19", "W20", "ogfile4224_zv_v2"),
        ("WN19", "WN20", "ogfile4224nm_zv_v2"),
        ("WR19", "WR20", "ogfile4224r300_zv_v2"),
    ]
    for app, put, des in pairs:
        ai = _audit_encoder_elf(HELPER_ZV / f"libJit_zv_{app}.so")
        pi = _audit_encoder_elf(HELPER_ZV / f"libJit_zv_{put}.so")
        av, lm = bytearray(av_stock), bytearray(lm_stock)

        # Fresh apply (kview aliases av, modeling coherent cached kernel view)
        t1 = run_encoder_elf(ai, av, av, lm)
        assert "DONE: every site" in t1 and "!! " not in t1, t1[-400:]
        want_av, want_lm = bytearray(av_stock), bytearray(lm_stock)
        apply_json_patches(want_av, want_lm, des)
        assert av == want_av and lm == want_lm, f"{app}: patched mismatch"

        # Idempotent re-apply
        t2 = run_encoder_elf(ai, av, av, lm)
        assert "NOTHING TO DO" in t2 and av == want_av and lm == want_lm

        # Putback -> exact stock
        t3 = run_encoder_elf(pi, av, av, lm)
        assert "DONE: every site" in t3 and "!! " not in t3, t3[-400:]
        assert av == av_stock and lm == lm_stock

        # Re-putback idempotent
        t4 = run_encoder_elf(pi, av, av, lm)
        assert "NOTHING TO DO" in t4

        # Refusal on 1-byte guard corruption & kview mismatch
        av_bad, lm_bad = bytearray(av_stock), bytearray(lm_stock)
        av_bad[0x38F848 + 0x20] ^= 1
        t_guard = run_encoder_elf(ai, av_bad, av_bad, lm_bad)
        assert "nothing is written" in t_guard and lm_bad == lm_stock

        av_kv, kv_kv, lm_kv = bytearray(av_stock), bytearray(av_stock), bytearray(lm_stock)
        kv_kv[0x38F848 + 0x20] ^= 1
        t_kv = run_encoder_elf(ai, av_kv, kv_kv, lm_kv)
        assert "nothing is written" in t_kv and av_kv == av_stock and lm_kv == lm_stock

        summary[app] = {"size": len(ai["bytes"]), "put_size": len(pi["bytes"])}

    # Combo apply: O19 + OI19 then reverse OI20 + O20
    av, lm = bytearray(av_stock), bytearray(lm_stock)
    for st in ("O19", "OI19"):
        t = run_encoder_elf(_audit_encoder_elf(HELPER_ZV / f"libJit_zv_{st}.so"), av, av, lm)
        assert "DONE: every site" in t
    want_av, want_lm = bytearray(av_stock), bytearray(lm_stock)
    apply_json_patches(want_av, want_lm, "ogfile2560_hs_s_zv_v3", "ogfilesi2560_zv_v2")
    assert av == want_av and lm == want_lm
    for st in ("OI20", "O20"):
        t = run_encoder_elf(_audit_encoder_elf(HELPER_ZV / f"libJit_zv_{st}.so"), av, av, lm)
        assert "DONE: every site" in t
    assert av == av_stock and lm == lm_stock
    summary["combo_O19_OI19"] = "ok"
    return summary


# ------------------------------------------------------------ 3. av-cam.bin & libmpr.so AArch64 emulation

def _setup_av_uc(av: bytes) -> tuple:
    uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    uc.reg_write(UC_ARM64_REG_CPACR_EL1, 3 << 20)
    uc.mem_map(AVB, 0x1200000, UC_PROT_ALL)
    uc.mem_write(AVB, av)
    STACK = AVB + 0x2000000
    SCRATCH = AVB + 0x2100000
    HALT = AVB + 0x2200000
    uc.mem_map(STACK - 0x40000, 0x40000, UC_PROT_READ | UC_PROT_WRITE)
    uc.mem_map(SCRATCH, 0x40000, UC_PROT_READ | UC_PROT_WRITE)
    uc.mem_map(HALT, 0x1000, UC_PROT_ALL)
    uc.mem_write(HALT, struct.pack("<I", 0xD4000000))

    # Track UNITFN unit_type (at 0x218fb8) and allocated unit_ids (at 0x228288)
    unit_trace = {"unit_type": None, "unit_ids": []}

    # Hook external stubs / log calls
    def hook_code(uc_, addr, size, _):
        off = addr - AVB
        if off == 0x2F67C:  # memset(dst, c, n)
            dst = uc_.reg_read(UC_ARM64_REG_X0)
            c = uc_.reg_read(UC_ARM64_REG_X1) & 0xFF
            n = uc_.reg_read(UC_ARM64_REG_X2)
            uc_.mem_write(dst, bytes([c]) * n)
            uc_.reg_write(UC_ARM64_REG_PC, uc_.reg_read(UC_ARM64_REG_LR))
        elif off == 0x218FB8:
            unit_trace["unit_type"] = struct.unpack("<I", uc_.mem_read(uc_.reg_read(UC_ARM64_REG_SP) + 8, 4))[0]
        elif off == 0x228288:
            unit_trace["unit_ids"].append(uc_.reg_read(UC_ARM64_REG_W2))
            uc_.reg_write(UC_ARM64_REG_X0, 1)
            uc_.reg_write(UC_ARM64_REG_PC, uc_.reg_read(UC_ARM64_REG_LR))
        elif off in (0x277CDC, 0x277D1C):  # log helpers -> return 0
            uc_.reg_write(UC_ARM64_REG_X0, 0)
            uc_.reg_write(UC_ARM64_REG_PC, uc_.reg_read(UC_ARM64_REG_LR))

    for stub in (0x2F67C, 0x218FB8, 0x228288, 0x277CDC, 0x277D1C):
        uc.hook_add(UC_HOOK_CODE, hook_code, begin=AVB + stub, end=AVB + stub + 4)

    def hook_intr(uc_, intno, _):
        if uc_.reg_read(UC_ARM64_REG_PC) == HALT:
            uc_.emu_stop()
    uc.hook_add(UC_HOOK_INTR, hook_intr)
    return uc, STACK, SCRATCH, HALT, unit_trace


def _call_av(uc, STACK, HALT, fn_off: int, *args: int) -> int:
    for i, reg in enumerate((UC_ARM64_REG_X0, UC_ARM64_REG_X1, UC_ARM64_REG_X2, UC_ARM64_REG_X3, UC_ARM64_REG_X4, UC_ARM64_REG_X5)):
        uc.reg_write(reg, args[i] if i < len(args) else 0)
    uc.reg_write(UC_ARM64_REG_SP, STACK - 0x200)
    uc.reg_write(UC_ARM64_REG_LR, HALT)
    uc.emu_start(AVB + fn_off, HALT, count=2_000_000)
    return uc.reg_read(UC_ARM64_REG_X0)


def test_avcam_and_libmpr(av_stock: bytes, lm_stock: bytes) -> dict:
    out = {}
    for label, names, w, h, want_unit, want_count, exp_mp4_wh in (
        ("3840x2560_meta+si", ("ogfile2560_hs_s_zv_v3", "ogfilesi2560_zv_v2"), 3840, 2560, 4, 49, (3840, 2560)),
        ("3840x2560_nometa", ("ogfile2560_hs_s_zv_v3nm",), 3840, 2560, 4, 43, (3840, 2160)),
        ("4224x2816_meta", ("ogfile4224_zv_v2",), 4224, 2816, 4, 43, (4224, 2816)),
        ("4224x2816_r300", ("ogfile4224r300_zv_v2",), 4224, 2816, 4, 43, (4224, 2816)),
        ("4224x2816_nometa", ("ogfile4224nm_zv_v2",), 4224, 2816, 4, 43, (3840, 2160)),
    ):
        av, lm = bytearray(av_stock), bytearray(lm_stock)
        apply_json_patches(av, lm, *names)
        uc, STACK, SCRATCH, HALT, unit_trace = _setup_av_uc(bytes(av))
        ctx = SCRATCH
        req = SCRATCH + 0x2000
        uc.mem_write(ctx, b"\0" * 0x10000)
        uc.mem_write(ctx + 0x10AC, struct.pack("<I", 0))
        uc.mem_write(ctx + 0xE120, struct.pack("<I", 0))
        for off_neg in (0x106C, 0x107C, 0x108C, 0x109C):
            uc.mem_write(ctx + off_neg, struct.pack("<i", -1))

        # Test CLIPFN (0x194c74) on 3840x2160 stock -> 23 AND on (w, h) -> 23 (clip-format code 1 -> (w, h, 23))
        clip_in = SCRATCH + 0x3000
        uc.mem_write(clip_in, b"\0" * 0x100)
        uc.mem_write(clip_in + 0xB9, bytes([1]))
        uc.mem_write(clip_in + 0xA0, struct.pack("<HH", w, h))
        clip_code = _call_av(uc, STACK, HALT, 0x194C74, clip_in) & 0xFFFFFFFF
        assert clip_code == 23, f"{label}: CLIPFN({w}x{h})={clip_code}"

        # Verify MATCH + UNITFN for EVERY patched descriptor!
        # Read descriptor list from JSON
        descs = []
        for n in names:
            descs.extend(json.loads((DES / f"{n}.json").read_text(encoding="utf8"))["descriptors"])
        assert len(descs) == want_count
        unit_rows_seen = set()
        for item in descs:
            o = DESC + item["descriptor"] * DSIZE
            f = struct.unpack_from("<7I", av, o)
            mode0 = struct.unpack_from("<I", av, o + 0x40)[0]
            # f = (codec, infr, codfr, f0c, cls, chroma, bitl)
            uc.mem_write(req, b"\0" * 0x100)
            uc.mem_write(req + 0x08, struct.pack("<HH", w, h))
            uc.mem_write(req + 0x18, struct.pack("<I", f[0]))
            uc.mem_write(req + 0x1C, struct.pack("<I", f[1]))
            uc.mem_write(req + 0x20, struct.pack("<I", f[3]))  # f0c
            uc.mem_write(req + 0x24, struct.pack("<I", f[2]))  # codfr
            uc.mem_write(req + 0x38, struct.pack("<I", f[4]))  # cls
            uc.mem_write(req + 0x78, struct.pack("<II", f[5], f[6]))
            uc.mem_write(req + 0x88, struct.pack("<II", 2, mode0))
            matched_idx = _call_av(uc, STACK, HALT, 0x220E84, ctx, req) & 0xFFFFFFFF
            assert matched_idx == item["descriptor"], f"{label} desc #{item['descriptor']}: matched {matched_idx}"

            unit_trace["unit_type"] = None
            unit_trace["unit_ids"].clear()
            ok_u = _call_av(uc, STACK, HALT, 0x218E1C, ctx, req, 0, 0) & 0xFFFFFFFF
            assert ok_u == 1, f"{label} desc #{item['descriptor']}: UNITFN failed (w0={ok_u})"
            utype = unit_trace["unit_type"]
            expected_utype = 4 if f[0] == 0x18 else 3
            assert utype == expected_utype, f"{label} desc #{item['descriptor']} codec={f[0]:#x}: unit_type={utype} != {expected_utype}"
            want_ids = [0x486, 0x474, 0x47A, 0x477] if (w == 3840) else [0x477, 0x486, 0x47A, 0x474]
            assert unit_trace["unit_ids"] == want_ids, f"{label} desc #{item['descriptor']}: unit_ids={unit_trace['unit_ids']} != {want_ids}"
            unit_rows_seen.add((utype, tuple(unit_trace["unit_ids"])))

        # Verify high-rate modes (50p=1, 59.94p=0, 100p=8, 120p=6) are NOT matched at open-gate w x h
        for bad_codfr in (0, 1, 6, 8):
            for codec in (4, 0xE, 0x18):
                uc.mem_write(req, b"\0" * 0x100)
                uc.mem_write(req + 0x08, struct.pack("<HH", w, h))
                uc.mem_write(req + 0x18, struct.pack("<I", codec))
                uc.mem_write(req + 0x24, struct.pack("<I", bad_codfr))
                uc.mem_write(req + 0x88, struct.pack("<II", 2, 0))
                matched_idx = _call_av(uc, STACK, HALT, 0x220E84, ctx, req) & 0xFFFFFFFF
                assert matched_idx == 0xFFFFFFFF, f"{label}: high-rate codfr={bad_codfr} codec={codec:#x} matched #{matched_idx}"

        # Emulate libmpr.so config (0x207D14)
        uc_lm = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
        uc_lm.reg_write(UC_ARM64_REG_CPACR_EL1, 3 << 20)
        LM_BASE = 0x10000000
        LM_SZ = (len(lm) + 0xFFF) & ~0xFFF
        uc_lm.mem_map(LM_BASE, LM_SZ, UC_PROT_ALL)
        uc_lm.mem_write(LM_BASE, bytes(lm))
        uc_lm.mem_map(0x20000000, 0x20000, UC_PROT_READ | UC_PROT_WRITE)
        uc_lm.mem_map(0x30000000, 0x1000, UC_PROT_ALL)
        uc_lm.mem_write(0x30000000, struct.pack("<I", 0xD4000000))
        uc_lm.hook_add(UC_HOOK_INTR, lambda u, _n, _u: u.emu_stop() if u.reg_read(UC_ARM64_REG_PC) == 0x30000000 else None)

        mp4_results = {}
        mp4_codes = (2, 5, 9) if "ogfilesi2560_zv_v2" in names else (2, 5)
        for code in mp4_codes:
            cfg_in = 0x20000000
            cfg_out = 0x20001000
            uc_lm.mem_write(cfg_in, b"\0" * 0x100)
            uc_lm.mem_write(cfg_out, b"\0" * 0x100)
            uc_lm.mem_write(cfg_in + 0x0C, struct.pack("<I", code))
            uc_lm.mem_write(cfg_in + 0x10, struct.pack("<I", 10))
            uc_lm.mem_write(cfg_in + 0x14, struct.pack("<I", 5))
            uc_lm.reg_write(UC_ARM64_REG_X0, cfg_out)
            uc_lm.reg_write(UC_ARM64_REG_X1, cfg_in)
            uc_lm.reg_write(UC_ARM64_REG_SP, 0x2001FF00)
            uc_lm.reg_write(UC_ARM64_REG_LR, 0x30000000)
            uc_lm.emu_start(LM_BASE + 0x207D14, 0x30000000, count=100_000)
            ch, cw = struct.unpack_from("<HH", uc_lm.mem_read(cfg_out + 0x40, 4))
            assert (cw, ch) == exp_mp4_wh, f"{label} cfg code={code}: got {(cw, ch)} != {exp_mp4_wh}"
            mp4_results[code] = (cw, ch)
        out[label] = {
            "matched_descs": want_count,
            "unit_types": sorted(unit_rows_seen),
            "mp4_cfg": mp4_results,
        }
    return out


# ------------------------------------------------------------ 4. VCD MIPS32 (0x800659d8) + DmmCfg.bin

def _vcd_plan(vcd: bytes, width: int, height: int, is_hevc: int, is_422: int, pred_mode: int,
              is_two_core: int = 1, ebc_ld: int = 0, ebc_cd: int = 4) -> dict:
    """Run vcd_firmware_imola2.bin 0x800659d8 under MIPS32LE Unicorn (KSEG0 at phys 0) and apply 0x80066744..0x800667dc sums."""
    uc = Uc(UC_ARCH_MIPS, UC_MODE_MIPS32 | UC_MODE_LITTLE_ENDIAN, cpu=UC_CPU_MIPS32_74KF)
    uc.mem_map(0x00000000, 0x02000000, UC_PROT_ALL)
    uc.mem_write(0x00000000, vcd)
    SP = 0x81FFF000
    RA = 0x80000004
    CFG_PHYS, CFG_VA = 0x01F00000, 0x81F00000
    OUT_PHYS, OUT_VA = 0x01F01000, 0x81F01000
    cfg = bytearray(0x20)
    struct.pack_into("<HH", cfg, 0, width, height)
    cfg[4] = 1 if is_two_core else 0
    cfg[5] = 0 if is_422 else 1
    cfg[6] = 1 if is_hevc else 0
    cfg[7] = pred_mode
    cfg[8] = ebc_ld
    cfg[9] = ebc_cd
    cfg[0xB] = 1
    cfg[0xD] = 1
    uc.mem_write(CFG_PHYS, bytes(cfg))
    uc.mem_write(OUT_PHYS, b"\0" * 64)
    uc.reg_write(UC_MIPS_REG_A0, CFG_VA)
    uc.reg_write(UC_MIPS_REG_A1, OUT_VA)
    uc.reg_write(UC_MIPS_REG_A2, 2 if is_hevc else 1)
    uc.reg_write(UC_MIPS_REG_A3, 0 if pred_mode > 0 else 1)
    uc.reg_write(UC_MIPS_REG_SP, SP)
    uc.reg_write(UC_MIPS_REG_RA, RA)
    uc.emu_start(0x800659D8, RA, count=500_000)
    ww = list(struct.unpack_from("<16I", uc.mem_read(OUT_PHYS, 64)))
    cd = (ww[0] * ww[1] + ww[2] * ww[3] + 0x200 + 0x7FFF) & ~0x7FFF
    ld_raw = ww[4] * ww[5] + ww[6] * ww[7]
    ld = ((ld_raw + 0x400 if ld_raw else 0) + 0x7FFF) & ~0x7FFF
    multi = (ww[8] * ww[9] + ww[10] * ww[11] + ww[12] * ww[13] + 0x7FFF) & ~0x7FFF
    return {"ww": ww, "cd": cd, "ld": ld, "multi": multi, "single_frame_cd": ww[0] + ww[2]}


def test_vcd_chmem(vcd: bytes) -> dict:
    # Calibration against FX3 5760x3840 ground truth: ld=66,387,968(4:2:0)/88,506,368(4:2:2), multi=25,559,040(PM=3)
    cal0 = _vcd_plan(vcd, 5760, 3840, is_hevc=1, is_422=0, pred_mode=3, is_two_core=1, ebc_ld=0, ebc_cd=4)
    cal2 = _vcd_plan(vcd, 5760, 3840, is_hevc=1, is_422=1, pred_mode=3, is_two_core=1, ebc_ld=0, ebc_cd=4)
    assert cal0["ld"] == 66_387_968, f"cal0 ld={cal0['ld']} ww={cal0['ww']}"
    assert cal2["ld"] == 88_506_368, f"cal2 ld={cal2['ld']} ww={cal2['ww']}"
    assert cal2["multi"] == 25_559_040, cal2["multi"]

    cases = {
        "3840x2560_hevc_422_pm3": _vcd_plan(vcd, 3840, 2560, 1, 1, 3, is_two_core=0, ebc_ld=4, ebc_cd=0),
        "3840x2560_avc_422_pm3": _vcd_plan(vcd, 3840, 2560, 0, 1, 3, is_two_core=0, ebc_ld=4, ebc_cd=0),
        "3840x2560_si_422_pm0": _vcd_plan(vcd, 3840, 2560, 0, 1, 0, is_two_core=1, ebc_ld=4, ebc_cd=0),
        "4224x2816_hevc_422_pm3": _vcd_plan(vcd, 4224, 2816, 1, 1, 3, is_two_core=1, ebc_ld=0, ebc_cd=4),
        "4224x2816_hevc_420_pm3": _vcd_plan(vcd, 4224, 2816, 1, 0, 3, is_two_core=1, ebc_ld=0, ebc_cd=4),
        "4224x2816_avc_422_pm3": _vcd_plan(vcd, 4224, 2816, 0, 1, 3, is_two_core=1, ebc_ld=0, ebc_cd=4),
    }
    # Verify 3840x2560 fits DmmCfg.bin row 2 (0x486=100.8M, 0x474=50.8M, 0x477=14.2M)
    for k in ("3840x2560_hevc_422_pm3", "3840x2560_avc_422_pm3"):
        r = cases[k]
        assert r["ld"] <= DMM_POOL_SIZES[0x474]
        assert r["multi"] <= DMM_POOL_SIZES[0x477]
    r_si = cases["3840x2560_si_422_pm0"]
    assert r_si["ld"] == 0 and r_si["cd"] <= DMM_POOL_SIZES[0x486] and r_si["multi"] <= DMM_POOL_SIZES[0x477]

    # Verify 4224x2816 fits DmmCfg.bin row 3 (0x477=14.2M, 0x486=100.8M, 0x474=50.8M):
    # single-plane Y+C (or 1-frame 4:2:0) fits 0x477 (14.2M); ld <= 0x486 (100.8M); multi <= 0x474 (50.8M)
    assert cases["4224x2816_hevc_420_pm3"]["single_frame_cd"] <= DMM_POOL_SIZES[0x477]
    for k in ("4224x2816_hevc_422_pm3", "4224x2816_hevc_420_pm3", "4224x2816_avc_422_pm3"):
        r = cases[k]
        assert r["ld"] <= DMM_POOL_SIZES[0x486]
        assert r["multi"] <= DMM_POOL_SIZES[0x474]
    return cases


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fw-dev", help="Path to ZV-E1 2.02 extracted dev directory")
    args = ap.parse_args()
    dev = find_fw(args.fw_dev)

    cp = fw_file(dev, "nflasha8_unpacked/cpapp-b.bin", "nflasha8/cpapp-b.bin").read_bytes()
    av = fw_file(dev, "nflasha3_unpacked/av-cam.bin", "nflasha3/av-cam.bin").read_bytes()
    lm = fw_file(dev, "nflasha15_unpacked/lib/libmpr.so", "nflasha15/lib/libmpr.so").read_bytes()
    vcd = fw_file(dev, "nflasha15_unpacked/codec/vcd_firmware_imola2.bin", "nflasha15/codec/vcd_firmware_imola2.bin").read_bytes()

    print("=== [1] Sensor cpapp-b.bin + O5/O6 & W5/W6 ELF Unicorn ===")
    s_res = test_sensor(cp)
    for k, v in s_res.items():
        print(f"  {k}: sites={v['sites']} timings={v['timings']}")

    print("=== [2] Encoder ELF Unicorn (O19..WR20 + O19+OI19 combo) ===")
    e_res = test_encoders_elf(av, lm)
    print(" ", e_res)

    print("=== [3] av-cam.bin (MATCH/UNITFN/CLIPFN) & libmpr.so AArch64 Unicorn ===")
    av_res = test_avcam_and_libmpr(av, lm)
    for k, v in av_res.items():
        print(f"  {k}: {v}")

    print("=== [4] VCD MIPS32 (0x800659d8) + DmmCfg.bin pools ===")
    vcd_res = test_vcd_chmem(vcd)
    for k, v in vcd_res.items():
        print(f"  {k}: cd={v['cd']:,} ld={v['ld']:,} multi={v['multi']:,}")


if __name__ == "__main__":
    main()
