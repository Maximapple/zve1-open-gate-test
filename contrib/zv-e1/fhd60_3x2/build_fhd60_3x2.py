#!/usr/bin/env python3
"""Build + verify fhd60_3x2_zv_v1 (1920x1280 50p/59.94p 3:2 Open Gate for ZV-E1 2.02, OFFLINE-EMULATED ONLY).

Generates:
  - windows/tools/camera_tests/CT6_memory_read_check/helper/expected_sites_fhd60_3x2_zv_v1.h
  - windows/tools/camera_tests/CT6_memory_read_check/helper/expected_mp_fhd60_3x2_zv_v1.h
Compiles:
  - libJit_zv_fhd{49,5,6}.so    (coprocessor sites + guards + 0x0ae0 NTSC/PAL record; links libsencore.so)
  - libJit_zv_fhd{18,19,20}.so  (av-cam.bin + libmpr.so; DT_NEEDED=[])
Runs:
  - ELF headers, sizes <= 65520, DT_NEEDED audits
  - Real ZV-E1 2.02 Thumb-2 hook + AArch64 cave execution in Unicorn
  - Full coprocessor (fhd49/5/6) & main-processor (fhd18/19/20) ELF lifecycle, refusal & rollback tests in Unicorn
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import struct
import subprocess
import sys
from pathlib import Path

from unicorn import UC_ARCH_ARM, UC_ARCH_ARM64, UC_HOOK_CODE, UC_HOOK_INTR, UC_MODE_ARM, UC_MODE_THUMB, Uc
from unicorn import arm64_const as R64
from unicorn import arm_const as R32

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
HELPER = REPO / "windows/tools/camera_tests/CT6_memory_read_check/helper"
HELPER_ZV = REPO / "windows/tools/camera_tests/CT6_memory_read_check/helper_zv"
DESIGN_JSON = HERE / "fhd60_3x2_zv_v1.json"
SITES_HDR = HELPER / "expected_sites_fhd60_3x2_zv_v1.h"
MP_HDR = HELPER / "expected_mp_fhd60_3x2_zv_v1.h"

DESIGN = "fhd60_3x2_zv_v1"
CP_BASE = 0x108000
CP_RAM_SPAN = 0x1B00000
IMAGER_VA = 0x17F1F64
DRV_GLOB_VA = 0x17F2728
CP_CAVE_LO, CP_CAVE_HI = 0xC44500, 0xC445E0
MPR_CAVE_LO, MPR_CAVE_HI = 0x675E0, 0x67700
AVCAM_PHYS = 0x401000000
MP_AV_FIRST = 0x218000
MP_AV_BYTES = 0x1B0000
LOAD0_LIBMPR = 0x2C7EE4
REC_SIZE = 0x170
MODE_ID = 0x0AE0

SHA_CPAPP = "8e1ee4c48ee1c94c9edd6fe71f6633b7ba689d71ca4998feb1a421bf7b49de2a"
SHA_AVCAM = "36b49addab28db7010966b2ac2b89b75a0c99e8a8fa0e33c331f2733d15eb455"
SHA_LIBMPR = "e45dde41291cf45dd80897e0d9fa03818c1cdc14ae4d466c64f3d48af419e7cd"
SHA_LIBSENCORE = "784e5159c2f4d3c7a108e5c53a3673e037c686e7e5a199d986eadedbb1492f58"

HOOK_ORDER = ("CP-size5", "CP-pict-ratio", "CP-hdmi-pict", "CP-lcdfill")
LM_HOOK_ORDER = (
    "MPR-comb-1", "MPR-comb-2", "MPR-l2-mp4", "MPR-l3-nrt-vline",
    "MPR-l3-nrt-noasp", "L2-lvl-avc", "L2-lvl-hevc", "L4-play-w", "L4-play-h",
)

X64 = lambda n: getattr(R64, f"UC_ARM64_REG_X{n}")
W64 = lambda n: getattr(R64, f"UC_ARM64_REG_W{n}")
R32_ = lambda n: getattr(R32, f"UC_ARM_REG_R{n}")


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_fw(fw_dev: Path) -> dict[str, bytes]:
    paths = {
        "cpapp-b.bin": (fw_dev / "nflasha8_unpacked/cpapp-b.bin", SHA_CPAPP),
        "av-cam.bin": (fw_dev / "nflasha3_unpacked/av-cam.bin", SHA_AVCAM),
        "libmpr.so": (fw_dev / "nflasha15_unpacked/lib/libmpr.so", SHA_LIBMPR),
        "libsencore.so": (fw_dev / "nflasha15_unpacked/lib/libsencore.so", SHA_LIBSENCORE),
    }
    out = {}
    for k, (p, exp) in paths.items():
        if not p.is_file():
            raise FileNotFoundError(f"missing {p}")
        got = _sha256(p)
        assert got == exp, f"{k} sha256 mismatch: {got}"
        out[k] = p.read_bytes()
    out["libsencore_path"] = str(paths["libsencore.so"][0])
    return out


def load_design(fw: dict[str, bytes]) -> dict:
    d = json.loads(DESIGN_JSON.read_text(encoding="utf8"))
    for p in d["patches"]:
        bname = p["binary"]
        raw = fw[bname]
        off = int(p["file_off"], 16)
        old = bytes.fromhex(p["old"])
        new = bytes.fromhex(p["new"])
        assert len(old) == len(new) == p["length"]
        assert raw[off : off + len(old)] == old, f"stock mismatch at {p['id']} ({bname} {hex(off)})"
        if "ram_address" in p:
            assert int(p["ram_address"], 16) == off + CP_BASE
    for g in d["guards"]:
        raw = fw[g["binary"]]
        off = int(g["file_off"], 16)
        gb = bytes.fromhex(g["bytes"])
        assert len(gb) <= 16
        assert raw[off : off + len(gb)] == gb, f"guard mismatch {g['binary']} {hex(off)}"
    cp_cave = next(p for p in d["patches"] if p["id"] == "CP-cave")
    assert int(cp_cave["ram_address"], 16) == CP_CAVE_LO and cp_cave["length"] == CP_CAVE_HI - CP_CAVE_LO
    lm_cave = next(p for p in d["patches"] if p["id"] == "MPR-cave")
    assert int(lm_cave["file_off"], 16) == MPR_CAVE_LO and lm_cave["length"] == MPR_CAVE_HI - MPR_CAVE_LO
    return d


def _hx(b: bytes) -> str:
    return ", ".join(f"0x{x:02x}" for x in b)


def _hx16(b: bytes) -> str:
    return _hx(b + b"\x00" * (16 - len(b)))


def generate_headers(d: dict) -> dict:
    cp_patches = [p for p in d["patches"] if p["binary"] == "cpapp-b.bin"]
    cp_cave = [p for p in cp_patches if p["id"] == "CP-cave"]
    cp_hooks = [next(p for p in cp_patches if p["id"] == hid) for hid in HOOK_ORDER]
    cp_mid = [p for p in cp_patches if p["id"] != "CP-cave" and p["id"] not in HOOK_ORDER]
    cp_ordered = cp_cave + cp_mid + cp_hooks
    assert len(cp_ordered) == len(cp_patches) == 16

    cp_guards = [g for g in d["guards"] if g["binary"] == "cpapp-b.bin"]
    for g in cp_guards:
        ga = int(g["ram_address"], 16)
        gl = len(bytes.fromhex(g["bytes"]))
        for p in cp_ordered:
            pa = int(p["ram_address"], 16)
            assert not (ga < pa + p["length"] and pa < ga + gl), f"guard {hex(ga)} overlaps {p['id']}"

    rec = d["stored_records"]["0x0ae0"]
    rec_offs = [int(x, 16) for x in rec["offsets_that_differ"]]
    assert len(rec_offs) == 65
    ntsc_old, ntsc_new = bytes.fromhex(rec["ntsc"]["stock"]), bytes.fromhex(rec["ntsc"]["design"])
    pal_old, pal_new = bytes.fromhex(rec["pal"]["stock"]), bytes.fromhex(rec["pal"]["design"])
    assert len(ntsc_old) == len(ntsc_new) == len(pal_old) == len(pal_new) == REC_SIZE
    r_ntsc_old = bytes(ntsc_old[o] for o in rec_offs)
    r_ntsc_new = bytes(ntsc_new[o] for o in rec_offs)
    r_pal_old = bytes(pal_old[o] for o in rec_offs)
    r_pal_new = bytes(pal_new[o] for o in rec_offs)

    s_lines = [
        f"/* Generated by contrib/zv-e1/fhd60_3x2/build_fhd60_3x2.py from {DESIGN} (ZV-E1 2.02). Do not edit. */",
        "#define SITES_GUARDS 1",
        "#define SITES_ORDERED 1",
        f"#define SITES_TEXT \"{len(cp_ordered)}\"",
        f"#define ALL_TEXT \"{len(cp_ordered) + 1}\"",
        f"#define MODE_ID 0x{MODE_ID:04x}U",
        f'#define MODE_TEXT "0x{MODE_ID:04x}"',
        "struct cp_guard { u32 address; u32 len; u8 bytes[16]; };",
        "static const struct cp_guard cp_guards[] = {",
    ]
    for g in cp_guards:
        gb = bytes.fromhex(g["bytes"])
        ga = int(g["ram_address"], 16)
        s_lines.append(f"    {{ 0x{ga:x}, {len(gb)}, {{ {_hx16(gb)} }} }},")
    s_lines.append("};")

    for i, p in enumerate(cp_ordered):
        old_b = bytes.fromhex(p["old"])
        new_b = bytes.fromhex(p["new"])
        assert len(old_b) <= 3000
        s_lines.append(f"static const u8 site{i}_old[{len(old_b)}] = {{ {_hx(old_b)} }};")
        s_lines.append(f"static const u8 site{i}_new[{len(new_b)}] = {{ {_hx(new_b)} }};")

    s_lines += [
        f"static const unsigned short rec_offs[{len(rec_offs)}] = {{ {', '.join(hex(o) for o in rec_offs)} }};",
        f"static const u8 rec_stock_0_0[{len(rec_offs)}] = {{ {_hx(r_ntsc_old)} }};",
        f"static const u8 rec_new_0_0[{len(rec_offs)}] = {{ {_hx(r_ntsc_new)} }};",
        f"static const u8 rec_stock_0_1[{len(rec_offs)}] = {{ {_hx(r_pal_old)} }};",
        f"static const u8 rec_new_0_1[{len(rec_offs)}] = {{ {_hx(r_pal_new)} }};",
        "#define N_RECS 1",
        "#define REC_VARIANTS 2",
        '#define REC_VARIANTS_TEXT "NTSC or PAL"',
        "static const u32 rec_modes[N_RECS] = { 0xae0U };",
        'static const char *const rec_mode_text[N_RECS] = { "0x0ae0" };',
        'static const char *const rec_variant_name[REC_VARIANTS] = { "NTSC (60 Hz)", "PAL (50 Hz)" };',
        "static const u8 *const rec_stock[N_RECS][REC_VARIANTS] = { { rec_stock_0_0, rec_stock_0_1 } };",
        "static const u8 *const rec_new[N_RECS][REC_VARIANTS] = { { rec_new_0_0, rec_new_0_1 } };",
        f"#define REC_BYTES {len(rec_offs)}",
        "struct cp_site { u64 address; u32 length; const u8 *stock; const u8 *changed; const unsigned short *offs; u32 noffs; };",
        "static const struct cp_site cp_sites[] = {",
    ]
    for i, p in enumerate(cp_ordered):
        addr = int(p["ram_address"], 16)
        s_lines.append(f"    {{ 0x{addr:x}, {p['length']}, site{i}_old, site{i}_new, 0, 0 }},")
    s_lines.append("};")
    SITES_HDR.write_bytes(("\n".join(s_lines) + "\n").encode("utf8"))

    # --- MP header ---
    av_entries = []
    for g in d["guards"]:
        if g["binary"] == "av-cam.bin":
            gb = bytes.fromhex(g["bytes"])
            off = int(g["file_off"], 16)
            assert MP_AV_FIRST <= off and off + len(gb) <= MP_AV_FIRST + MP_AV_BYTES
            av_entries.append((off, 0, gb, gb))
    for p in d["patches"]:
        if p["binary"] == "av-cam.bin":
            off = int(p["file_off"], 16)
            old_b, new_b = bytes.fromhex(p["old"]), bytes.fromhex(p["new"])
            assert len(old_b) <= 16
            assert MP_AV_FIRST <= off and off + len(old_b) <= MP_AV_FIRST + MP_AV_BYTES
            av_entries.append((off, 1, old_b, new_b))

    lm_guards = [g for g in d["guards"] if g["binary"] == "libmpr.so"]
    lm_patches = [p for p in d["patches"] if p["binary"] == "libmpr.so"]
    lm_cave = next(p for p in lm_patches if p["id"] == "MPR-cave")
    lm_hooks = [next(p for p in lm_patches if p["id"] == hid) for hid in LM_HOOK_ORDER]
    assert len(lm_hooks) + 1 == len(lm_patches)

    lm_entries = []
    for g in lm_guards:
        gb = bytes.fromhex(g["bytes"])
        lm_entries.append((int(g["file_off"], 16), 0, gb, gb))
    c_off = int(lm_cave["file_off"], 16)
    c_old, c_new = bytes.fromhex(lm_cave["old"]), bytes.fromhex(lm_cave["new"])
    for k in range(0, len(c_old), 16):
        lm_entries.append((c_off + k, 1, c_old[k : k + 16], c_new[k : k + 16]))
    for p in lm_hooks:
        old_b, new_b = bytes.fromhex(p["old"]), bytes.fromhex(p["new"])
        assert len(old_b) <= 16
        lm_entries.append((int(p["file_off"], 16), 1, old_b, new_b))

    mp_max = max(len(av_entries), len(lm_entries))
    assert mp_max <= 160

    def fmt_mp(e):
        off, kind, sb, cb = e
        return f"    {{ 0x{off:x}, {len(sb)}, {kind}, {{ {_hx16(sb)} }}, {{ {_hx16(cb)} }} }},"

    m_lines = [
        f"/* Generated by contrib/zv-e1/fhd60_3x2/build_fhd60_3x2.py from {DESIGN} (ZV-E1 2.02). Do not edit. */",
        f'#define MP_DESIGN "{DESIGN}"',
        f"#define MP_AV_FIRST 0x{MP_AV_FIRST:x}UL",
        f"#define MP_AV_BYTES 0x{MP_AV_BYTES:x}UL",
        "#define MP_LM_ORDERED 1",
        "#define MP_MAX 160",
        "struct mp_site { u32 off; u8 len; u8 kind; u8 stock[16]; u8 changed[16]; };",
        "static const struct mp_site mp_av[] = {",
        *[fmt_mp(e) for e in av_entries],
        "};",
        "static const struct mp_site mp_lm[] = {",
        *[fmt_mp(e) for e in lm_entries],
        "};",
    ]
    MP_HDR.write_bytes(("\n".join(m_lines) + "\n").encode("utf8"))
    return {
        "cp_ordered": cp_ordered,
        "cp_guards": cp_guards,
        "rec_offs": rec_offs,
        "r_ntsc_old": r_ntsc_old,
        "r_ntsc_new": r_ntsc_new,
        "r_pal_old": r_pal_old,
        "r_pal_new": r_pal_new,
        "av_entries": av_entries,
        "lm_entries": lm_entries,
    }


def compile_libs(sen_path: str) -> dict[str, Path]:
    cc = [
        sys.executable, "-m", "ziglang", "cc",
        "-target", "aarch64-linux-gnu", "-std=gnu11", "-O1",
        "-Wall", "-Wextra", "-Werror",
        "-fPIC", "-shared", "-nostdlib", "-ffreestanding",
        "-fno-stack-protector", "-fno-builtin", "-fno-asynchronous-unwind-tables",
        "-Wl,-soname,libJit.so", "-Wl,--no-undefined", "-Wl,-z,now", "-g0", "-s",
        "-Wl,-z,max-page-size=4096",
    ]
    built = {}
    for key, lvl in (("fhd49", 49), ("fhd5", 5), ("fhd6", 6)):
        out = HELPER_ZV / f"libJit_zv_{key}.so"
        subprocess.run(
            cc + [
                f"-DLEVEL={lvl}", "-DMULTI_REC",
                f'-DSITES_H="{SITES_HDR.name}"', f'-DDESIGN_LABEL="{DESIGN}"',
                "-DIMAGER=0x17f1f64UL", "-DCTRL_DRVPARAM=0x684U", "-DREC=0x170U",
                "-I", str(HELPER), str(HELPER / "readcheck.c"), sen_path, "-o", str(out),
            ],
            check=True, cwd=HELPER, capture_output=True, text=True,
        )
        built[key] = out
    for key, lvl in (("fhd18", 18), ("fhd19", 19), ("fhd20", 20)):
        out = HELPER_ZV / f"libJit_zv_{key}.so"
        subprocess.run(
            cc + [
                f"-DLEVEL={lvl}", f'-DMP_H="{MP_HDR.name}"',
                "-DAVCAM_PHYS=0x401000000UL",
                "-I", str(HELPER), str(HELPER / "readcheck.c"), "-o", str(out),
            ],
            check=True, cwd=HELPER, capture_output=True, text=True,
        )
        built[key] = out
    return built


def audit_elf(path: Path, need_sencore: bool) -> dict:
    elf = path.read_bytes()
    assert len(elf) <= 65520, f"{path.name}: {len(elf)} > 65520"
    assert elf[:4] == b"\x7fELF" and elf[4] == 2 and elf[5] == 1
    e_type, e_machine = struct.unpack_from("<HH", elf, 0x10)
    assert e_type == 3 and e_machine == 183
    e_phoff, = struct.unpack_from("<Q", elf, 0x20)
    e_phentsize, e_phnum = struct.unpack_from("<HH", elf, 0x36)
    loads, dyn_ph = [], None
    for k in range(e_phnum):
        pt, pf, poff, pva, _, pfsz, pmsz, _ = struct.unpack_from("<IIQQQQQQ", elf, e_phoff + k * e_phentsize)
        if pt == 1:
            loads.append((pva, pfsz, pmsz, poff, pf))
        elif pt == 2:
            dyn_ph = (pva, pfsz, poff)
    assert dyn_ph is not None
    va_to_off = lambda va: next(poff + (va - pva) for pva, pfsz, _, poff, _ in loads if pva <= va < pva + pfsz)
    read_cstr = lambda off: elf[off : elf.index(b"\0", off)].decode("ascii")
    dyns = []
    for o in range(dyn_ph[2], dyn_ph[2] + dyn_ph[1], 16):
        t, v = struct.unpack_from("<qQ", elf, o)
        if t == 0:
            break
        dyns.append((t, v))
    dmap = {t: v for t, v in dyns}
    str_off = va_to_off(dmap[5])
    sym_off = va_to_off(dmap[6])
    needed = [read_cstr(str_off + v) for t, v in dyns if t == 1]
    assert needed == (["libsencore.so"] if need_sencore else []), f"{path.name}: DT_NEEDED={needed}"
    assert read_cstr(str_off + dmap[14]) == "libJit.so"
    assert dmap.get(27, 0) == 8
    _, nchain = struct.unpack_from("<II", elf, va_to_off(dmap[4]))
    syms, undef = {}, set()
    for si in range(nchain):
        st_name, _, _, st_shndx, _, _ = struct.unpack_from("<IBBHQQ", elf, sym_off + si * 24)
        nm = read_cstr(str_off + st_name) if st_name else ""
        syms[si] = nm
        if si > 0 and st_shndx == 0:
            undef.add(nm)
    exp_undef = {"_Z9dmm_allocjPj", "_Z8dmm_freej", "sen_dma_transfer"} if need_sencore else set()
    assert undef == exp_undef, f"{path.name}: undef={undef}"
    relas = []
    for bt, st in ((7, 8), (23, 2)):
        if bt in dmap:
            roff = va_to_off(dmap[bt])
            for j in range(0, dmap[st], 24):
                r_off, r_info, r_add = struct.unpack_from("<QQq", elf, roff + j)
                relas.append((r_off, r_info & 0xFFFFFFFF, r_info >> 32, r_add))
    return {"bytes": elf, "loads": loads, "init_array_va": dmap[25], "syms": syms, "relas": relas}


def make_cp_ram(cp: bytes, d: dict, variant: str, applied: bool = False, bad_rec: bool = False) -> tuple[bytearray, int]:
    ram = bytearray(CP_RAM_SPAN)
    ram[: len(cp)] = cp
    if applied:
        for p in d["patches"]:
            if p["binary"] == "cpapp-b.bin":
                off = int(p["file_off"], 16)
                ram[off : off + p["length"]] = bytes.fromhex(p["new"])
    ctrl_va, obj_va, ids_va, base_va = 0x1900000, 0x1910000, 0x1920000, 0x1930000
    struct.pack_into("<I", ram, IMAGER_VA - CP_BASE, ctrl_va)
    struct.pack_into("<I", ram, ctrl_va - CP_BASE + 0x684, obj_va)
    struct.pack_into("<II", ram, obj_va - CP_BASE + 4, 2, ids_va)
    struct.pack_into("<I", ram, obj_va - CP_BASE + 0x10, base_va)
    struct.pack_into("<II", ram, ids_va - CP_BASE, 0x820, MODE_ID)
    rec_va = base_va + REC_SIZE
    if not bad_rec:
        rec_bytes = bytes.fromhex(d["stored_records"]["0x0ae0"][variant]["design" if applied else "stock"])
        ram[rec_va - CP_BASE : rec_va - CP_BASE + REC_SIZE] = rec_bytes
    return ram, rec_va


def run_cp_elf(elf_info: dict, ram: bytearray, readonly: bool = False, fail_write_num: int | None = None):
    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    mu.reg_write(R64.UC_ARM64_REG_CPACR_EL1, mu.reg_read(R64.UC_ARM64_REG_CPACR_EL1) | (3 << 20))
    LOAD_BASE, STUB_BASE, BUF_VA, BUF_PHYS, STACK_BASE, STOP_ADDR = (
        0x10000000, 0x20000000, 0x30000000, 0x410000000, 0x40000000, 0x50000000
    )
    for b, sz in ((LOAD_BASE, 0x100000), (STUB_BASE, 0x1000), (BUF_VA, 0x2000), (STACK_BASE, 0x100000), (STOP_ADDR, 0x1000)):
        mu.mem_map(b, sz)
    raw = elf_info["bytes"]
    for pva, pfsz, _, poff, _ in elf_info["loads"]:
        mu.mem_write(LOAD_BASE + pva, raw[poff : poff + pfsz])
    stubs = {"_Z9dmm_allocjPj": STUB_BASE, "_Z8dmm_freej": STUB_BASE + 16, "sen_dma_transfer": STUB_BASE + 32}
    for va in stubs.values():
        mu.mem_write(va, struct.pack("<I", 0xD65F03C0))
    for r_off, r_type, r_sym, r_add in elf_info["relas"]:
        val = (LOAD_BASE + r_add) if r_type == 1027 else stubs[elf_info["syms"][r_sym]]
        mu.mem_write(LOAD_BASE + r_off, struct.pack("<Q", val & 0xFFFFFFFFFFFFFFFF))

    st = {"handles": {}, "next_h": 1, "out": bytearray(), "dma_w": [], "dma_r": 0}

    def alloc(uc, *_):
        h = st["next_h"]
        st["next_h"] += 1
        st["handles"][h] = True
        uc.mem_write(uc.reg_read(X64(1)), struct.pack("<I", h))
        uc.reg_write(X64(0), BUF_PHYS)
        uc.reg_write(R64.UC_ARM64_REG_PC, uc.reg_read(R64.UC_ARM64_REG_LR))

    def free(uc, *_):
        assert st["handles"].pop(uc.reg_read(X64(0)), False)
        uc.reg_write(X64(0), 0)
        uc.reg_write(R64.UC_ARM64_REG_PC, uc.reg_read(R64.UC_ARM64_REG_LR))

    def dma(uc, *_):
        d = uc.reg_read(X64(0))
        src, dst, n = uc.reg_read(X64(1)), uc.reg_read(X64(2)), uc.reg_read(X64(3))
        assert n % 64 == 0 and 0 < n <= 4096
        if d == 0:
            assert dst == BUF_PHYS
            st["dma_r"] += 1
            uc.mem_write(BUF_VA, bytes(ram[src - CP_BASE : src - CP_BASE + n]))
            rc = 0
        else:
            assert d == 1 and not readonly and src == BUF_PHYS
            st["dma_w"].append(dst)
            if fail_write_num is not None and len(st["dma_w"]) == fail_write_num:
                rc = 1
            else:
                ram[dst - CP_BASE : dst - CP_BASE + n] = uc.mem_read(BUF_VA, n)
                rc = 0
        uc.reg_write(X64(0), rc)
        uc.reg_write(R64.UC_ARM64_REG_PC, uc.reg_read(R64.UC_ARM64_REG_LR))

    for fn, a in ((alloc, STUB_BASE), (free, STUB_BASE + 16), (dma, STUB_BASE + 32)):
        mu.hook_add(UC_HOOK_CODE, fn, begin=a, end=a + 3)

    def cstr(va: int) -> str:
        bs = bytearray()
        while (b := mu.mem_read(va + len(bs), 1)[0]) != 0:
            bs.append(b)
        return bs.decode("utf8", "replace")

    def svc(uc, *_):
        nr = uc.reg_read(X64(8))
        a = [uc.reg_read(X64(i)) for i in range(6)]
        rc = 0
        if nr == 56:
            path = cstr(a[1])
            if path.endswith("readcheck_result.txt"):
                rc = 10
            elif path == "/dev/mem":
                if readonly:
                    assert (a[2] & 3) == 0
                rc = 11
            elif path.startswith(("/proc/", "/sys/")) or path in ("/tmp", "/tmp_wbshd"):
                assert (a[2] & 3) == 0
                rc = 12
            else:
                raise AssertionError(f"unexpected open {path}")
        elif nr in (61, 63):
            rc = 0
        elif nr == 64:
            assert a[0] == 10
            st["out"] += uc.mem_read(a[1], a[2])
            rc = a[2]
        elif nr == 222:
            assert a[4] == 11
            if readonly:
                assert a[2] == 1
            rc = BUF_VA
        elif nr not in (57, 175, 215):
            raise AssertionError(f"unexpected syscall {nr}")
        uc.reg_write(X64(0), rc)

    mu.hook_add(UC_HOOK_INTR, svc)
    ctor = struct.unpack("<Q", mu.mem_read(LOAD_BASE + elf_info["init_array_va"], 8))[0]
    mu.reg_write(R64.UC_ARM64_REG_SP, STACK_BASE + 0xF0000)
    mu.reg_write(R64.UC_ARM64_REG_LR, STOP_ADDR)
    mu.emu_start(ctor, STOP_ADDR, count=100_000_000)
    assert mu.reg_read(R64.UC_ARM64_REG_PC) == STOP_ADDR and not st["handles"]
    return st["out"].decode("utf8", "replace"), st["dma_w"], st["dma_r"]


def run_mp_elf(
    elf_info: dict, lm_mem: bytearray, av_mem: bytearray, *,
    readonly: bool = False, fail_pwrite_num: int | None = None, fail_kview_write_num: int | None = None,
):
    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    mu.reg_write(R64.UC_ARM64_REG_CPACR_EL1, mu.reg_read(R64.UC_ARM64_REG_CPACR_EL1) | (3 << 20))
    SO, LIB, AVVA, STACK, STOP = 0x10000000, 0x7F00000000, 0x60000000, 0x40000000, 0x50000000
    for base, size in ((SO, 0x100000), (LIB, 0x2C8000), (AVVA, 0x200000), (STACK, 0x100000), (STOP, 0x1000)):
        mu.mem_map(base, size)
    raw = elf_info["bytes"]
    for pva, pfsz, _, poff, _ in elf_info["loads"]:
        mu.mem_write(SO + pva, raw[poff : poff + pfsz])
    mu.mem_write(LIB, bytes(lm_mem[:LOAD0_LIBMPR]))
    for r_off, r_type, _, r_add in elf_info["relas"]:
        assert r_type == 1027
        mu.mem_write(SO + r_off, struct.pack("<Q", SO + r_add))

    st = {"out": bytearray(), "lm_w": [], "kview_reads": 0, "files": {}, "next": 10, "av": None, "av_ro": False}
    maps = b"7f00000000-7f002c8000 r-xp 00000000 fd:00 42 /usr/lib/libmpr.so\n"

    def cstr(va: int) -> str:
        out = bytearray()
        while (c := mu.mem_read(va + len(out), 1)[0]) != 0:
            out.append(c)
        return out.decode("utf8", "replace")

    def svc(uc, *_):
        nr = uc.reg_read(X64(8))
        a = [uc.reg_read(X64(i)) for i in range(6)]
        ret = 0
        if nr == 56:
            name = cstr(a[1])
            if readonly and name == "/dev/mem":
                assert (a[2] & 3) == 0
            ret = st["next"]
            st["next"] += 1
            st["files"][ret] = [name, 0, a[2] & 3]
        elif nr == 57:
            st["files"].pop(a[0])
        elif nr == 63:
            name, pos, _ = st["files"][a[0]]
            chunk = maps[pos : pos + a[2]] if name == "/proc/self/maps" else b""
            if chunk:
                uc.mem_write(a[1], chunk)
            st["files"][a[0]][1] += len(chunk)
            ret = len(chunk)
        elif nr == 64:
            assert st["files"][a[0]][0].endswith("readcheck_result.txt")
            st["out"] += uc.mem_read(a[1], a[2])
            ret = a[2]
        elif nr == 67:
            assert st["files"][a[0]][0] == "/dev/mem"
            o = a[3] - AVCAM_PHYS
            st["kview_reads"] += 1
            if st["av"] is not None and not st["av_ro"]:
                if fail_kview_write_num is not None and st["kview_reads"] == fail_kview_write_num:
                    uc.mem_write(a[1], b"\xff" * a[2])
                    ret = a[2]
                    uc.reg_write(X64(0), ret & 0xFFFFFFFFFFFFFFFF)
                    return
                ao, an = st["av"]
                av_mem[ao : ao + an] = uc.mem_read(AVVA, an)
            uc.mem_write(a[1], bytes(av_mem[o : o + a[2]]))
            ret = a[2]
        elif nr == 68:
            assert not readonly and st["files"][a[0]][0] == "/proc/self/mem"
            assert LIB <= a[3] and a[3] + a[2] <= LIB + LOAD0_LIBMPR
            st["lm_w"].append(a[3] - LIB)
            if fail_pwrite_num is not None and len(st["lm_w"]) == fail_pwrite_num:
                ret = -5
            else:
                bs = bytes(uc.mem_read(a[1], a[2]))
                uc.mem_write(a[3], bs)
                lm_mem[a[3] - LIB : a[3] - LIB + a[2]] = bs
                ret = a[2]
        elif nr == 222:
            assert st["files"][a[4]][0] == "/dev/mem"
            o = a[5] - AVCAM_PHYS
            st["av"] = (o, a[1])
            st["av_ro"] = readonly or (st["files"][a[4]][2] == 0)
            uc.mem_write(AVVA, bytes(av_mem[o : o + a[1]]))
            ret = AVVA
        elif nr == 215:
            o, n = st["av"]
            buf = bytes(uc.mem_read(AVVA, n))
            if st["av_ro"]:
                assert buf == bytes(av_mem[o : o + n])
            else:
                av_mem[o : o + n] = buf
            st["av"] = None
        elif nr in (61, 175):
            ret = 0
        else:
            raise AssertionError(f"unhandled syscall {nr}")
        uc.reg_write(X64(0), ret & 0xFFFFFFFFFFFFFFFF)

    mu.hook_add(UC_HOOK_INTR, svc)
    ctor = struct.unpack("<Q", mu.mem_read(SO + elf_info["init_array_va"], 8))[0]
    mu.reg_write(R64.UC_ARM64_REG_SP, STACK + 0xF0000)
    mu.reg_write(R64.UC_ARM64_REG_LR, STOP)
    mu.emu_start(ctor, STOP, count=100_000_000)
    assert mu.reg_read(R64.UC_ARM64_REG_PC) == STOP and not st["files"] and st["av"] is None
    return st["out"].decode("utf8", "replace"), st["lm_w"], st["kview_reads"]


def verify_thumb2_hooks(cp: bytes, d: dict) -> int:
    patched = bytearray(cp)
    for p in d["patches"]:
        if p["binary"] == "cpapp-b.bin":
            off = int(p["file_off"], 16)
            patched[off : off + p["length"]] = bytes.fromhex(p["new"])
    checks = 0
    for mode in (MODE_ID, 0x820, 0x0):
        mu = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        mu.mem_map(0x100000, 0x1A00000)
        mu.mem_write(CP_BASE, bytes(patched))
        mu.mem_map(0x1B00000, 0x100000)
        # 1. CP-size5 @ 0x4c7b3c -> 0x4c7b9c
        mu.mem_write(0x1800000, struct.pack("<I", mode))
        mu.mem_write(0x19964C4 + 0xB8, struct.pack("<I", 0x04380780))
        mu.reg_write(R32_(6), 0x1800000)
        mu.emu_start(0x4C7B3C | 1, 0x4C7B9C, count=50)
        exp_sz = 0x05000780 if mode == MODE_ID else 0x04380780
        assert mu.reg_read(R32_(0)) == exp_sz, (hex(mode), hex(mu.reg_read(R32_(0))))
        checks += 1
        # 2. CP-pict-ratio @ 0x1f5e90 -> 0x1f5eaa
        mu.mem_write(DRV_GLOB_VA, struct.pack("<H", mode))
        mu.emu_start(0x1F5E90 | 1, 0x1F5EAA, count=50)
        exp_r = (2, 3) if mode == MODE_ID else (9, 16)
        assert (mu.reg_read(R32.UC_ARM_REG_LR), mu.reg_read(R32_(0))) == exp_r
        checks += 1
        # 3. CP-hdmi-pict @ 0x1f5eda -> 0x1f5eb4 (when 0x0ae0 & p2,fit0) else 0x1f5f24
        mu.mem_write(0x1B00100, b"\xaa\xaa\xaa\xaa")
        mu.reg_write(R32.UC_ARM_REG_IP, 0x1B00100)
        mu.reg_write(R32_(1), 0x12340000)
        mu.reg_write(R32_(2), 2)
        mu.reg_write(R32_(3), 0)
        stop_va = 0x1F5EB4 if mode == MODE_ID else 0x1F5F24
        mu.emu_start(0x1F5EDA | 1, stop_va, count=50)
        assert mu.reg_read(R32.UC_ARM_REG_PC) == stop_va
        if mode == MODE_ID:
            assert (mu.reg_read(R32.UC_ARM_REG_LR), mu.reg_read(R32_(0))) == (2, 3)
        else:
            assert mu.reg_read(R32_(0)) == 0x1234 and mu.mem_read(0x1B00100, 4) == b"\0\0\0\0"
        checks += 1
        # 4. CP-lcdfill @ 0x1f5c60 -> bx lr (0x1B00800)
        mu.reg_write(R32.UC_ARM_REG_LR, 0x1B00800 | 1)
        mu.reg_write(R32_(2), 1)
        mu.emu_start(0x1F5C60 | 1, 0x1B00800, count=50)
        assert mu.reg_read(R32_(0)) == (0 if mode == MODE_ID else 3)
        checks += 1
    return checks


def verify_arm64_caves(lm: bytes, d: dict) -> int:
    patched = bytearray(lm[:LOAD0_LIBMPR])
    for p in d["patches"]:
        if p["binary"] == "libmpr.so":
            off = int(p["file_off"], 16)
            patched[off : off + p["length"]] = bytes.fromhex(p["new"])
    checks = 0
    for fps, w, h in ((5, 1920, 1280), (7, 1920, 1080), (2, 1920, 1080), (5, 3840, 2160)):
        mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
        mu.mem_map(0, 0x2C8000)
        mu.mem_write(0, bytes(patched))
        mu.mem_map(0x400000, 0x20000)
        # MPR-comb-1 @ 0xc9834 -> 0xc9838
        struct.pack_into("<HH", b0 := bytearray(16), 4, w, h)
        mu.mem_write(0x400000, bytes(b0))
        mu.mem_write(0x401000 + 0x770, struct.pack("<I", fps))
        mu.reg_write(X64(27), 0x400000)
        mu.reg_write(X64(20), 0x401000)
        mu.emu_start(0xC9834, 0xC9838, count=40)
        exp_h = 1280 if (w == 1920 and fps in (5, 7)) else h
        assert mu.reg_read(W64(0)) == exp_h
        checks += 1
        # MPR-l2-mp4 @ 0x207e08 -> 0x207e0c
        mu.mem_write(0x402000 + 0x18, struct.pack("<I", fps))
        mu.reg_write(W64(7), w)
        mu.reg_write(W64(6), h)
        mu.reg_write(X64(1), 0x402000)
        mu.reg_write(X64(0), 0x403000)
        mu.emu_start(0x207E08, 0x207E0C, count=40)
        assert mu.reg_read(W64(6)) == exp_h
        checks += 1
    # MPR-l3-nrt-noasp @ 0x238114 -> 0x238118
    for vline, exp in ((1280, 0), (1080, 1)):
        mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
        mu.mem_map(0, 0x2C8000)
        mu.mem_write(0, bytes(patched))
        mu.mem_map(0x400000, 0x10000)
        mu.mem_write(0x400000 + 0x74, struct.pack("<I", vline))
        mu.reg_write(X64(29), 0x400000)
        mu.emu_start(0x238114, 0x238118, count=20)
        assert mu.reg_read(W64(0)) == exp
        checks += 1
    # L2-lvl-hevc @ 0x207aa4 -> 0x207b20 vs 0x207ac0 vs 0x207b88
    for h, dst in ((1280, 0x207B20), (1080, 0x207AC0), (720, 0x207B88), (2160, 0x207B20)):
        mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
        mu.mem_map(0, 0x2C8000)
        mu.mem_write(0, bytes(patched))
        mu.reg_write(W64(0), h)
        first = []
        def _stop_hevc(uc, a, *_):
            if a in (0x207B20, 0x207AC0, 0x207B88) and not first:
                first.append(a)
                uc.emu_stop()
        mu.hook_add(UC_HOOK_CODE, _stop_hevc)
        mu.emu_start(0x207AA4, 0x207B8C, count=25)
        assert first == [dst], (h, first)
        checks += 1
    # L2-lvl-avc @ 0x207948 -> 0x2079d0 iff >= 0x500 (1280)
    for h, dst in ((1280, 0x2079D0), (2160, 0x2079D0), (1080, 0x207950)):
        mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
        mu.mem_map(0, 0x2C8000)
        mu.mem_write(0, bytes(patched))
        mu.reg_write(W64(0), h)
        first = []
        def _stop_avc(uc, a, *_):
            if a in (0x2079D0, 0x207950) and not first:
                first.append(a)
                uc.emu_stop()
        mu.hook_add(UC_HOOK_CODE, _stop_avc)
        mu.emu_start(0x207948, 0x2079D4, count=10)
        assert first == [dst], (h, first)
        checks += 1
    # L4-play-w/h @ 0x20a194..0x20a19c
    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    mu.mem_map(0, 0x2C8000)
    mu.mem_write(0, bytes(patched))
    mu.emu_start(0x20A194, 0x20A19C, count=10)
    assert mu.reg_read(W64(1)) == 0x05000780
    checks += 1
    return checks


def verify_all(fw: dict[str, bytes], d: dict, meta: dict, built: dict[str, Path]) -> None:
    elfs = {k: audit_elf(p, need_sencore=k in ("fhd49", "fhd5", "fhd6")) for k, p in built.items()}
    t2_n = verify_thumb2_hooks(fw["cpapp-b.bin"], d)
    a64_n = verify_arm64_caves(fw["libmpr.so"], d)

    # --- Coprocessor lifecycle (NTSC + PAL) ---
    ref_cnt, rb_cnt = 0, 0
    for variant in ("ntsc", "pal"):
        ram, _ = make_cp_ram(fw["cpapp-b.bin"], d, variant, applied=False)
        exp_app, _ = make_cp_ram(fw["cpapp-b.bin"], d, variant, applied=True)
        out, w, _ = run_cp_elf(elfs["fhd49"], ram, readonly=True)
        assert "READY: every guard matches and every site is stock" in out and not w
        out, w, _ = run_cp_elf(elfs["fhd5"], ram)
        assert "DONE: all 17 sites hold the target bytes (apply)" in out and len(w) == 17
        assert w[0] == CP_CAVE_LO and w[-1] > 0x1900000 and w[12] == (0x4C7B3C & ~63)  # cave first, hooks after cave
        assert ram == exp_app
        out, w, _ = run_cp_elf(elfs["fhd5"], ram)
        assert "NOTHING TO DO" in out and not w
        out, w, _ = run_cp_elf(elfs["fhd49"], ram, readonly=True)
        assert "APPLIED: every guard matches and every site is target" in out and not w
        out, w, _ = run_cp_elf(elfs["fhd6"], ram)
        assert "DONE: all 17 sites hold the target bytes (put back)" in out and len(w) == 17
        assert w[-1] == CP_CAVE_LO  # cave restored last
        exp_stk, _ = make_cp_ram(fw["cpapp-b.bin"], d, variant, applied=False)
        assert ram == exp_stk

    # CP refusals: each guard (incl hdmi32 0x1f5ed0) + hfr_fallback 0x1f5c60 + bad rec
    for g in meta["cp_guards"]:
        ram, _ = make_cp_ram(fw["cpapp-b.bin"], d, "ntsc")
        snap = bytes(ram)
        ram[int(g["file_off"], 16)] ^= 0x01
        bad = bytes(ram)
        out, w, _ = run_cp_elf(elfs["fhd5"], ram)
        assert "nothing is written" in out and not w and bytes(ram) == bad and bytes(ram) != snap
        ref_cnt += 1
    for p in (next(x for x in meta["cp_ordered"] if x["id"] == "CP-lcdfill"),):
        ram, _ = make_cp_ram(fw["cpapp-b.bin"], d, "ntsc")
        ram[int(p["file_off"], 16)] = 0xAA
        bad = bytes(ram)
        out, w, _ = run_cp_elf(elfs["fhd5"], ram)
        assert "nothing is written" in out and not w and bytes(ram) == bad
        ref_cnt += 1
    ram_badrec, _ = make_cp_ram(fw["cpapp-b.bin"], d, "ntsc", bad_rec=True)
    snap_badrec = bytes(ram_badrec)
    out, w, _ = run_cp_elf(elfs["fhd5"], ram_badrec)
    assert "nothing is written" in out and not w and bytes(ram_badrec) == snap_badrec
    ref_cnt += 1

    # CP rollbacks: fail mid-apply & mid-putback
    for k in (1, 5, 13, 17):
        ram, _ = make_cp_ram(fw["cpapp-b.bin"], d, "ntsc")
        snap = bytes(ram)
        out, w, _ = run_cp_elf(elfs["fhd5"], ram, fail_write_num=k)
        assert len(w) == 2 * k and w[k:] == w[:k][::-1]
        assert "NOT DONE: a step failed; every site this run touched was put back" in out
        assert bytes(ram) == snap
        rb_cnt += 1
    for k in (1, 6, 17):
        ram, _ = make_cp_ram(fw["cpapp-b.bin"], d, "pal", applied=True)
        snap = bytes(ram)
        out, w, _ = run_cp_elf(elfs["fhd6"], ram, fail_write_num=k)
        assert len(w) == 2 * k and w[k:] == w[:k][::-1]
        assert "NOT DONE: a step failed; every site this run touched was put back" in out
        assert bytes(ram) == snap
        rb_cnt += 1

    # --- Main processor lifecycle (av-cam + libmpr) ---
    lm = bytearray(fw["libmpr.so"])
    av = bytearray(fw["av-cam.bin"])
    out, lw, _ = run_mp_elf(elfs["fhd18"], lm, av, readonly=True)
    assert "READY: every guard is as in the file and every site holds the stock bytes" in out and not lw
    out, lw, _ = run_mp_elf(elfs["fhd19"], lm, av)
    assert "DONE: every site holds the target bytes (apply)" in out
    assert lw[:18] == [MPR_CAVE_LO + 16 * i for i in range(18)]  # MPR-cave first
    assert len(lw) == 27  # 18 cave chunks + 9 hooks/tables
    for off, kind, _, cb in meta["lm_entries"]:
        if kind == 1:
            assert lm[off : off + len(cb)] == cb
    for off, kind, _, cb in meta["av_entries"]:
        if kind == 1:
            assert av[off : off + len(cb)] == cb
    out, lw, _ = run_mp_elf(elfs["fhd19"], lm, av)
    assert "NOTHING TO DO" in out and not lw
    out, lw, _ = run_mp_elf(elfs["fhd18"], lm, av, readonly=True)
    assert "APPLIED: every guard is as in the file and every site holds the design's bytes" in out and not lw
    out, lw, _ = run_mp_elf(elfs["fhd20"], lm, av)
    assert "DONE: every site holds the target bytes (put back)" in out and len(lw) == 27
    assert lw[-1] == MPR_CAVE_LO  # MPR-cave restored last
    assert bytes(lm) == fw["libmpr.so"] and bytes(av) == fw["av-cam.bin"]

    # MP refusals: av guard, lm guard, xml3x2 (0x20794c), hfr_fallback (0xc9834), kernel view mismatch
    for target, off in (("av", 0x218EA0), ("lm", 0x0), ("lm", 0x675D0), ("lm", 0x20794C), ("lm", 0xC9834)):
        lm2, av2 = bytearray(fw["libmpr.so"]), bytearray(fw["av-cam.bin"])
        if target == "av":
            av2[off] ^= 1
        else:
            lm2[off] ^= 1
        slm, sav = bytes(lm2), bytes(av2)
        out, lw, _ = run_mp_elf(elfs["fhd19"], lm2, av2)
        assert not lw and bytes(lm2) == slm and bytes(av2) == sav
        assert "READY" not in out and "DONE" not in out
        ref_cnt += 1

    # MP rollbacks: fail /proc/self/mem pwrite64 on fhd19 and fhd20 -> both av & lm restored
    for k in (1, 10, 27):
        lm2, av2 = bytearray(fw["libmpr.so"]), bytearray(fw["av-cam.bin"])
        out, lw, _ = run_mp_elf(elfs["fhd19"], lm2, av2, fail_pwrite_num=k)
        assert len(lw) >= k and "NOT DONE" in out
        assert bytes(lm2) == fw["libmpr.so"] and bytes(av2) == fw["av-cam.bin"]
        rb_cnt += 1
    # MP refusal on av-cam kernel-view mismatch during pass 1 (kview #116 < 131 entries)
    lm2, av2 = bytearray(fw["libmpr.so"]), bytearray(fw["av-cam.bin"])
    out, lw, kv = run_mp_elf(elfs["fhd19"], lm2, av2, fail_kview_write_num=116)
    assert kv == 116 and not lw and "nothing is written" in out
    assert bytes(lm2) == fw["libmpr.so"] and bytes(av2) == fw["av-cam.bin"]
    ref_cnt += 1
    # MP rollback on av-cam kernel-view readback mismatch during pass 2 (kview #140 after 131 pass-1 checks)
    lm2, av2 = bytearray(fw["libmpr.so"]), bytearray(fw["av-cam.bin"])
    out, lw, kv = run_mp_elf(elfs["fhd19"], lm2, av2, fail_kview_write_num=140)
    assert kv >= 140 and not lw and "NOT DONE" in out
    assert bytes(lm2) == fw["libmpr.so"] and bytes(av2) == fw["av-cam.bin"]
    rb_cnt += 1

    print(
        f"fhd60_3x2_zv_v1: 6 ELF audited | t2={t2_n} a64={a64_n} "
        f"| refusals={ref_cnt} rollbacks={rb_cnt} | ALL PASS"
    )


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fw-dev", type=Path, default=Path(os.environ.get("ZV_FW_DEV", "")))
    ap.add_argument("--skip-emu", action="store_true")
    args = ap.parse_args()
    if not str(args.fw_dev):
        ap.error("--fw-dev or ZV_FW_DEV is required")
    fw = load_fw(args.fw_dev)
    d = load_design(fw)
    meta = generate_headers(d)
    built = compile_libs(fw["libsencore_path"])
    for k, p in built.items():
        print(f"built {p.name}: {p.stat().st_size} B sha256={_sha256(p)}")
    if not args.skip_emu:
        verify_all(fw, d, meta, built)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
