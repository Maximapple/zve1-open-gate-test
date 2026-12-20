# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
"""Generate the 12MP 3840x2560 59.94p / 50p open-gate designs and helper headers for ZV-E1 2.02.

OFFLINE-EMULATED ONLY - not yet tested on physical hardware.
CAVEAT: ZV-E1 2.02 ships vcd_firmware_imola2.bin SW_VER_45_21_10_0 (10,606,796 B), which is 327 KB smaller than
SW_VER_46_21_02_0 used on A7S III 5.01 / FX3 7.02 / FX3A 2.02 / A7R V 4.00. All 4 main layers (cpapp-b.bin, DmmCfg.bin,
libmpr.so, av-cam.bin) are verified here, but VCD microcode differences at 3840x2560 @ 59.94p have NOT been inspected.

Writes:
  - windows/tools/modding/designs/ogsq60_zv_v1.json           (steps V5 / V6: 0x820 sensor side, NTSC + PAL MULTI_REC)
  - windows/tools/modding/designs/ogfile2560_60p_zv_v1.json   (steps Y19 / Y20: 26 descriptors + 64 profile heights)
  - windows/tools/modding/designs/encmem_zv_v1.json           (steps Z19 / Z20: unit_table row 3 LD 0x474 -> 0x486)
  - windows/tools/camera_tests/CT6_memory_read_check/helper/expected_sites_ogsq60_zv_v1.h
  - windows/tools/camera_tests/CT6_memory_read_check/helper/expected_mp_ogfile2560_60p_zv_v1.h
  - windows/tools/camera_tests/CT6_memory_read_check/helper/expected_mp_encmem_zv_v1.h
"""
import hashlib
import json
import os
import struct
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
DESIGNS = ROOT / "windows/tools/modding/designs"
HELPER = ROOT / "windows/tools/camera_tests/CT6_memory_read_check/helper"

ZV_CP_SHA = "8e1ee4c48ee1c94c9edd6fe71f6633b7ba689d71ca4998feb1a421bf7b49de2a"
ZV_AV_SHA = "36b49addab28db7010966b2ac2b89b75a0c99e8a8fa0e33c331f2733d15eb455"
ZV_LM_SHA = "e45dde41291cf45dd80897e0d9fa03818c1cdc14ae4d466c64f3d48af419e7cd"

CP_BASE = 0x108000
REC_SZ = 0x170
MODE_820_IDX = 10
MODE_8C0_IDX = 12
MODE_E011_IDX = 36
RECS_L, RECS_R = 0xD35F14, 0xD36ACC

# ZV-E1 2.02 cpapp-b.bin table layout (from modding/zve1/build_og_zv.py, verified against cpapp-b.bin)
T = {
    "ids": 0xDCC524, "colmap": 0xDCDD00, "rx": 0xDCCD10, "rx2": 0xDCD634, "d": 0xDCD8A4,
    "tim": 0xDCCEE4, "tim_b": 0xDCCEE4 + 0x3A8, "win": 0xEB6292, "st1": 0xEB685C,
    "lc": 0xEB6E26, "crop": 0xDCC5C0, "rl": 0xEB7048, "geo": 0xD7BF68 + MODE_820_IDX * 12,
}
ROW = {"colmap": 8, "rx": 12, "rx2": 16, "d": 28, "tim": 24, "tim_b": 24, "win": 38, "st1": 38, "lc": 14, "crop": 20, "rl": 16}

# ZV-E1 2.02 av-cam.bin table offsets
UNIT_TABLE = 0x38F848
ROW3_OFF = UNIT_TABLE + 3 * 16  # 0x38F878
CLIP_ROW1 = 0x38D800
DESC_BASE = 0x38F8E8
DESC_STRIDE = 0x88
DESC_COUNT = 648
AVC_PROF_BASE = 0x3A52A0
AVC_PROF_CNT = 105
HEVC_PROF_BASE = 0x3BAEA0
HEVC_PROF_CNT = 222
PROF_STRIDE = 0x100
AV_VA_BASE = 0xFFFFFFC001000000

# 26 target descriptors (codec in 4, 14; w=3840, h=2160, rc in 0,1; in_rate=0; skip HEVC 4:2:0 8-bit)
H_OLD, H_NEW = 2160, 2560
RATE_NAME = {0: "59.94p", 1: "50p"}
FMT_NAME = {(0, 0): "4:2:0 8-bit", (0, 1): "4:2:0 10-bit", (1, 1): "4:2:2 10-bit"}


def _fw_dir():
    cands = []
    if os.environ.get("ZV_FW_DIR"):
        cands.append(Path(os.environ["ZV_FW_DIR"]))
    cands.append(ROOT / "windows/work/extracted/zve1_202")
    for base in cands:
        for cp_rel in ("0700_part_image/dev/nflasha8/cpapp-b.bin", "0700_part_image/dev/nflasha8_unpacked/cpapp-b.bin", "cpapp-b.bin"):
            for av_rel in ("0700_part_image/dev/nflasha7_unpacked/av-cam.bin", "0700_part_image/dev/nflasha3_unpacked/av-cam.bin", "av-cam.bin"):
                for lm_rel in ("0700_part_image/dev/nflasha15/lib/libmpr.so", "0700_part_image/dev/nflasha15_unpacked/lib/libmpr.so", "libmpr.so"):
                    cp, av, lm = base / cp_rel, base / av_rel, base / lm_rel
                    if cp.is_file() and av.is_file() and lm.is_file():
                        return cp, av, lm
    raise SystemExit("ZV_FW_DIR not set and unpacked zve1_202 firmware not found")


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _c_bytes(b):
    pad = b + b"\x00" * (16 - len(b))
    return "{ " + ", ".join("0x%02x" % x for x in pad) + " }"


def _trow(h, v, p, e):
    return struct.pack("<3I", h, v, 1 | p << 8 | e << 16) * 2


def _calc_drvparam(cp_bytes, idx, variant, tim_addr):
    """Run ZV-E1 2.02 ARM32 Thumb-2 constructor 0x96f224 + calculator 0x390fa0 in Unicorn."""
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_CODE
    from unicorn import arm_const as A

    mu = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    mu.mem_map(CP_BASE, (len(cp_bytes) + 0xFFFF) & ~0xFFFF)
    mu.mem_write(CP_BASE, cp_bytes)
    mu.mem_map(0x1900000, 0x200000)
    mu.mem_map(0x2500000, 0x100000)
    mu.mem_map(0x3000000, 0x20000)
    mu.mem_map(0x4000000, 0x1000)
    mu.mem_write(0x4000000, struct.pack("<H", 0x4770))
    mu.reg_write(A.UC_ARM_REG_C1_C0_2, mu.reg_read(A.UC_ARM_REG_C1_C0_2) | (0xF << 20))
    mu.reg_write(A.UC_ARM_REG_FPEXC, 0x40000000)

    def on_log(uc, _a, _sz, _u):
        uc.reg_write(A.UC_ARM_REG_PC, uc.reg_read(A.UC_ARM_REG_LR))

    mu.hook_add(UC_HOOK_CODE, on_log, begin=0xB268AC, end=0xB268AE)
    obj, rec_base, sp = 0x2580000, 0x25D9FA4, 0x3018000
    stack_args = [
        0xDCC5C0, 0xEB628E, 0xDCC8CC, 0xDCCD10,
        0xDCCEE4, 0xDCCEE4 + 0x3A8, 0xEB6292, 0xEB685C,
        0xDCD634, 0xDCD8A4, 0xEB6E26, 0xDCDCE8,
        0xEB7048,
    ]
    mu.mem_write(sp, struct.pack("<%dI" % len(stack_args), *stack_args))
    mu.reg_write(A.UC_ARM_REG_R0, obj)
    mu.reg_write(A.UC_ARM_REG_R1, 0x27)
    mu.reg_write(A.UC_ARM_REG_R2, 0xDCC524)
    mu.reg_write(A.UC_ARM_REG_R3, rec_base)
    mu.reg_write(A.UC_ARM_REG_SP, sp)
    mu.reg_write(A.UC_ARM_REG_LR, 0x4000001)
    mu.emu_start(0x96F224 | 1, 0x4000000, count=50000)
    mu.mem_write(obj + 0x0C, bytes([variant]))

    rec_out = 0x2520000
    mu.mem_write(sp, struct.pack("<II", rec_out, RECS_R))
    mu.reg_write(A.UC_ARM_REG_R0, obj)
    mu.reg_write(A.UC_ARM_REG_R1, RECS_L)
    mu.reg_write(A.UC_ARM_REG_R2, tim_addr)
    mu.reg_write(A.UC_ARM_REG_R3, idx)
    mu.reg_write(A.UC_ARM_REG_SP, sp)
    mu.reg_write(A.UC_ARM_REG_LR, 0x4000001)
    mu.emu_start(0x390FA0 | 1, 0x4000000, count=500000)
    return bytes(mu.mem_read(rec_out, REC_SZ))


def _write_mp_header(path, design, comment, av_entries, lm_entries, av_first, av_span, mp_max):
    lines = [
        "/* Generated by modding/zve1/gen_og60p_zv.py from modding/designs/%s.json (ZV-E1 2.02). Do not edit. */" % design,
        "/* %s */" % comment,
        "/* av-cam.bin %s..., libmpr.so %s... (2.02). OFFLINE-EMULATED ONLY - VCD SW_VER_45_21_10_0 unverified. */" % (ZV_AV_SHA[:16], ZV_LM_SHA[:16]),
        '#define MP_DESIGN "%s"' % design,
        "#define MP_AV_FIRST 0x%xUL" % av_first,
        "#define MP_AV_BYTES 0x%xUL" % av_span,
        "#define MP_MAX %d" % mp_max,
        "struct mp_site { u32 off; u8 len; u8 kind; u8 stock[16]; u8 changed[16]; };",
        "static const struct mp_site mp_av[] = {",
    ]
    for off, kind, stock, changed in av_entries:
        if kind == 0:
            changed = b"\x00" * len(stock)
        assert 1 <= len(stock) <= 16 and len(stock) == len(changed)
        lines.append("    { 0x%x, %d, %d, %s, %s }," % (off, len(stock), kind, _c_bytes(stock), _c_bytes(changed)))
    lines.append("};")
    lines.append("static const struct mp_site mp_lm[] = {")
    for off, kind, stock, changed in lm_entries:
        if kind == 0:
            changed = b"\x00" * len(stock)
        assert 1 <= len(stock) <= 16 and len(stock) == len(changed)
        lines.append("    { 0x%x, %d, %d, %s, %s }," % (off, len(stock), kind, _c_bytes(stock), _c_bytes(changed)))
    lines.append("};")
    path.write_text("\n".join(lines) + "\n", encoding="ascii")


def _build_ogsq60(cp):
    ids = struct.unpack_from("<39I", cp, T["ids"] - CP_BASE)
    assert ids[MODE_820_IDX] == 0x820 and ids[MODE_8C0_IDX] == 0x8C0 and ids[MODE_E011_IDX] == 0xE011

    og_v2 = json.loads((DESIGNS / "ogsq_zv_v2.json").read_text(encoding="utf-8"))
    # Self-check calculator against HW-verified ogsq_zv_v2 0x8c0 stock & design records
    chk_stk = _calc_drvparam(cp, MODE_8C0_IDX, 0, T["tim"] + MODE_8C0_IDX * ROW["tim"])
    assert chk_stk.hex() == og_v2["stored_record"]["stock"], "0x390fa0 failed to reproduce ogsq_zv_v2 stock 0x8c0"
    cp_v2 = bytearray(cp)
    for p in og_v2["patches"]:
        a = int(p["addr"], 16) - CP_BASE
        b = bytes.fromhex(p["new"])
        cp_v2[a : a + len(b)] = b
    chk_des = bytearray(_calc_drvparam(bytes(cp_v2), MODE_8C0_IDX, 0, T["tim"] + MODE_8C0_IDX * ROW["tim"]))
    chk_des[6], chk_des[7] = 16, 19
    assert bytes(chk_des).hex() == og_v2["stored_record"]["design"], "0x390fa0 failed to reproduce ogsq_zv_v2 design 0x8c0"

    req_sites = []
    for p in og_v2["patches"]:
        if p["kind"] == "R":
            req_sites.append({"addr": p["addr"], "bytes": p["new"], "stock": p["old"], "from": "ogsq_zv_v2 kind R"})
    assert len(req_sites) == 2

    at = lambda t, i=MODE_820_IDX: T[t] + ROW[t] * i
    rd = lambda a, n: cp[a - CP_BASE : a - CP_BASE + n]
    patches = []

    def add_patch(addr, new, note, old=None):
        cur = rd(addr, len(new))
        assert old is None or cur == old, (hex(addr), cur.hex(), old.hex())
        assert cur != new
        patches.append({"kind": "S", "addr": hex(addr), "old": cur.hex(), "new": new.hex(), "note": note, "where": "file"})

    def as_source(label, table, lo, hi, note):
        a, b = rd(at(table) + lo, hi - lo), rd(at(table, MODE_E011_IDX) + lo, hi - lo)
        k = 0
        while k < len(a):
            if a[k] == b[k]:
                k += 1
                continue
            j = k
            while j < len(a) and (a[j] != b[j] or (j + 1 < len(a) and a[j + 1] != b[j + 1])):
                j += 1
            k0, j1 = k & ~1, (j + 1) & ~1
            add_patch(at(table) + lo + k0, b[k0:j1], "%s+%#x %s" % (label, lo + k0, note))
            k = j1

    add_patch(at("colmap"), struct.pack("<I", 1), "C column map: register matrix column 11 -> 1 (as 0xe011)", old=struct.pack("<I", 11))
    as_source("R1", "rx", 0, 8, "receiver type: 6, 3 -> 0, 2, as 0xe011 (12-bit link)")
    as_source("R2", "rx2", 0, 8, "receiver type, second table: 6, 3 -> 0, 2")
    as_source("D", "d", 4, 6, "0xdcd8a4 +4: 478 -> 484 (as 0xe011)")
    as_source("W", "win", 0x12, 0x1C, "stream-0 window row: 0xe011's")
    as_source("A", "st1", 0x16, 0x20, "aux stream-1 row: 0xe011's")
    as_source("LC", "lc", 0x8, 0xE, "LC row: 0xe011's")
    as_source("CR", "crop", 0x6, 0x14, "crop row: 0xe011's")
    add_patch(T["geo"] + 10, struct.pack("<H", 0), "G geometry row of 0x820: V offset 220 -> 0", old=struct.pack("<H", 220))
    add_patch(at("tim"), _trow(313, 3828, 29, 23), "T.tim, 59.94 system: 287, 4172, P149, E137 -> 313, 3828, P29, E23 (1,201,200 units, 59.9401 fps)",
              old=_trow(287, 4172, 149, 137))
    add_patch(at("tim_b"), _trow(313, 4600, 23, 1), "T.tim_b, 50 system: 287, 5004, P139, E107 -> 313, 4600, P23, E1 (1,440,000 units, 50.0000 fps)",
              old=_trow(287, 5004, 139, 107))
    add_patch(at("rl") + 12, struct.pack("<2H", 728, 728), "L read-out table: row fields 618 -> 728 (2832 / 4 + 20)", old=struct.pack("<2H", 618, 618))
    assert len(patches) == 19, "expected 19 patches, got %d" % len(patches)

    # Confirm zero overlap with ogsq_zv_v2
    for op in og_v2["patches"]:
        oa, ob = int(op["addr"], 16), int(op["addr"], 16) + len(bytes.fromhex(op["old"]))
        for p in patches:
            pa, pb = int(p["addr"], 16), int(p["addr"], 16) + len(bytes.fromhex(p["old"]))
            assert not (pa < ob and oa < pb), "overlap with ogsq_zv_v2 at %#x" % oa

    # Compute 0x820 NTSC and PAL stored records using ZV-E1's own ARM32 calculator 0x390fa0
    cp_new = bytearray(cp)
    for rs in req_sites:
        a = int(rs["addr"], 16) - CP_BASE
        b = bytes.fromhex(rs["bytes"])
        cp_new[a : a + len(b)] = b
    for p in patches:
        a = int(p["addr"], 16) - CP_BASE
        b = bytes.fromhex(p["new"])
        cp_new[a : a + len(b)] = b
    rec_n_stk = _calc_drvparam(cp, MODE_820_IDX, 0, T["tim"] + MODE_820_IDX * ROW["tim"])
    rec_p_stk = _calc_drvparam(cp, MODE_820_IDX, 1, T["tim_b"] + MODE_820_IDX * ROW["tim_b"])
    rec_n_new = bytearray(_calc_drvparam(bytes(cp_new), MODE_820_IDX, 0, T["tim"] + MODE_820_IDX * ROW["tim"]))
    rec_p_new = bytearray(_calc_drvparam(bytes(cp_new), MODE_820_IDX, 1, T["tim_b"] + MODE_820_IDX * ROW["tim_b"]))
    rec_n_new[6], rec_n_new[7] = 16, 19
    rec_p_new[6], rec_p_new[7] = 16, 19
    rec_n_new, rec_p_new = bytes(rec_n_new), bytes(rec_p_new)

    offs = sorted({i for i in range(REC_SZ) if rec_n_stk[i] != rec_n_new[i] or rec_p_stk[i] != rec_p_new[i]})
    assert 0x11A not in offs and 0x11B not in offs, "touched ZV-E1 runtime bytes +0x11a/+0x11b!"

    (DESIGNS / "ogsq60_zv_v1.json").write_text(json.dumps({
        "design": "ogsq60_zv_v1",
        "build": "zve1_202",
        "title": "Drive mode 0x820 sensor side for 3840x2560 59.94p (NTSC) / 50p (PAL) with MULTI_REC stored records (ZV-E1 2.02)",
        "status": "OFFLINE-EMULATED ONLY - not yet tested on physical hardware. CAVEAT: ZV-E1 2.02 ships vcd_firmware_imola2.bin SW_VER_45_21_10_0 (327 KB smaller than SW_VER_46_21_02_0).",
        "artifact_sha256": {"cpapp-b.bin": ZV_CP_SHA},
        "mode_id": "0x820",
        "mode_index": MODE_820_IDX,
        "record_size": REC_SZ,
        "timing": {
            "tim": {"hmax": 313, "vmax": 3828, "p": 29, "e": 23, "units": 1201200, "fps": 59.94006, "system": "59.94 system"},
            "tim_b": {"hmax": 313, "vmax": 4600, "p": 23, "e": 1, "units": 1440000, "fps": 50.0, "system": "50 system"},
        },
        "required_sites": req_sites,
        "patches": patches,
        "stored_records": {
            "0x820": {
                "ntsc": {"stock": rec_n_stk.hex(), "design": rec_n_new.hex()},
                "pal": {"stock": rec_p_stk.hex(), "design": rec_p_new.hex()},
            }
        },
        "rec_offs": [hex(o) for o in offs],
    }, indent=1) + "\n", encoding="utf-8")

    # Emit expected_sites_ogsq60_zv_v1.h
    def barr(b):
        return "{ " + ", ".join("0x%02x" % x for x in b) + " }"

    lines = [
        "/* Generated by modding/zve1/gen_og60p_zv.py from ZV-E1 2.02 cpapp-b.bin (%s...) and ARM32 calc 0x390fa0. Do not edit. */" % ZV_CP_SHA[:16],
        "/* ogsq60_zv_v1: drive mode 0x820 (59.94p NTSC and 50p PAL, MULTI_REC) - OFFLINE-EMULATED ONLY (VCD SW_VER_45_21_10_0 unverified). */",
    ]
    for i, rs in enumerate(req_sites):
        rb = bytes.fromhex(rs["bytes"])
        lines.append("static const u8 site%d_req[%d] = %s;" % (i, len(rb), barr(rb)))
    for j, p in enumerate(patches, start=len(req_sites)):
        ob, nb = bytes.fromhex(p["old"]), bytes.fromhex(p["new"])
        lines.append("static const u8 site%d_old[%d] = %s;" % (j, len(ob), barr(ob)))
        lines.append("static const u8 site%d_new[%d] = %s;" % (j, len(nb), barr(nb)))
    n_tbl = len(req_sites) + len(patches)
    ns = barr([rec_n_stk[o] for o in offs])
    ps = barr([rec_p_stk[o] for o in offs])
    nn = barr([rec_n_new[o] for o in offs])
    pn = barr([rec_p_new[o] for o in offs])
    lines += [
        "#define MULTI_REC 1",
        "#define N_RECS 1",
        "#define REC_VARIANTS 2",
        '#define REC_VARIANTS_TEXT "NTSC 60 Hz or PAL 50 Hz"',
        "#define REC_BYTES %d" % len(offs),
        "static const u32 rec_modes[N_RECS] = { 0x820 };",
        'static const char *const rec_mode_text[N_RECS] = { "0x820" };',
        'static const char *const rec_variant_name[REC_VARIANTS] = { "NTSC (60 Hz)", "PAL (50 Hz)" };',
        "static const unsigned short rec_offs[REC_BYTES] = { %s };" % ", ".join(hex(o) for o in offs),
        "static const u8 rec_stock[N_RECS][REC_VARIANTS][REC_BYTES] = { { %s, %s } };" % (ns, ps),
        "static const u8 rec_new[N_RECS][REC_VARIANTS][REC_BYTES] = { { %s, %s } };" % (nn, pn),
        '#define SITES_TEXT "%d"' % n_tbl,
        '#define ALL_TEXT "%d"' % (n_tbl + 1),
        "struct cp_site { u64 address; u32 length; const u8 *stock; const u8 *changed; const unsigned short *offs; u32 noffs; };",
        "static const struct cp_site cp_sites[] = {",
    ]
    for i, rs in enumerate(req_sites):
        lines.append("    { %s, %d, site%d_req, site%d_req, 0, 0 }," % (rs["addr"], len(bytes.fromhex(rs["bytes"])), i, i))
    for j, p in enumerate(patches, start=len(req_sites)):
        lines.append("    { %s, %d, site%d_old, site%d_new, 0, 0 }," % (p["addr"], len(bytes.fromhex(p["old"])), j, j))
    lines.append("};")
    (HELPER / "expected_sites_ogsq60_zv_v1.h").write_text("\n".join(lines) + "\n", encoding="ascii")
    return len(offs)


def _build_ogfile_and_encmem(av, lm):
    for i in range(DESC_COUNT):
        r = av[DESC_BASE + i * DESC_STRIDE : DESC_BASE + (i + 1) * DESC_STRIDE]
        codec = struct.unpack_from("<I", r, 0)[0]
        w = struct.unpack_from("<H", r, 0x76)[0]
        if codec in (4, 14) and w >= 3840:
            assert r[0x72] == 1, "descriptor #%d has one_core != 1" % i

    prof_map = {}
    for base, cnt in ((AVC_PROF_BASE, AVC_PROF_CNT), (HEVC_PROF_BASE, HEVC_PROF_CNT)):
        for i in range(cnt):
            o = base + i * PROF_STRIDE
            k = struct.unpack_from("<I", av, o + 0x20)[0]
            if k:
                prof_map.setdefault(k, []).append(o)

    l19 = json.loads((DESIGNS / "ogfile2560_hs_s_zv_v2.json").read_text(encoding="utf-8"))
    l19_av_a0 = [p for p in l19["patches"] if p["kind"] == "A0-unit"][0]
    l19_av_a3 = [p for p in l19["patches"] if p["kind"] == "A3-clip"][0]
    l19_lm_comb = [p for p in l19["patches"] if p["kind"] == "L1-comb"]
    assert int(l19_av_a0["file_off"], 16) == ROW3_OFF
    assert int(l19_av_a3["file_off"], 16) == CLIP_ROW1
    assert len(l19_lm_comb) == 4

    av_entries = [
        (ROW3_OFF, 0, bytes.fromhex(l19_av_a0["new"]), b""),
        (CLIP_ROW1, 0, bytes.fromhex(l19_av_a3["new"]), b""),
    ]
    descriptors, patches, seen = [], [], set()
    old_h16, new_h16 = struct.pack("<H", H_OLD), struct.pack("<H", H_NEW)
    old_h32, new_h32 = struct.pack("<I", H_OLD), struct.pack("<I", H_NEW)

    for i in range(DESC_COUNT):
        o = DESC_BASE + i * DESC_STRIDE
        r = av[o : o + DESC_STRIDE]
        codec, _f4, rate, f0c, qc, chroma, depth = struct.unpack_from("<7I", r, 0)
        w, h = struct.unpack_from("<HH", r, 0x76)
        if codec not in (4, 14) or w != 3840 or h != H_OLD or rate not in (0, 1) or f0c != 0:
            continue
        if struct.unpack_from("<I", r, 0x38)[0] != 0:
            continue
        if codec == 14 and (chroma, depth) == (0, 0):
            continue  # skip HEVC 4:2:0 8-bit
        assert r[0x72] == 1
        key = struct.unpack_from("<I", r, 0x28)[0]
        fmt, rname = FMT_NAME[(chroma, depth)], RATE_NAME[rate]

        d_hoff = o + 0x78
        assert av[d_hoff : d_hoff + 2] == old_h16 and d_hoff not in seen
        seen.add(d_hoff)
        patches.append({
            "binary": "av-cam.bin", "kind": "A1-desc",
            "file_off": hex(d_hoff), "va": hex(AV_VA_BASE + d_hoff),
            "old": old_h16.hex(), "new": new_h16.hex(),
            "note": "descriptor #%d (%s, %s, input rate 0, quality class %d, key %d): height -> 2560" % (i, fmt, rname, qc, key),
            "code": False,
        })
        av_entries.append((d_hoff, 1, old_h16, new_h16))
        av_entries.append((o + 0x28, 0, struct.pack("<I", key), b""))

        p_hits = [po for po in prof_map[key] if struct.unpack_from("<I", av, po)[0] == codec]
        assert len(p_hits) == 1
        po = p_hits[0]
        lvl = av[po + (0xA7 if codec == 4 else 0x9E)]
        descriptors.append({
            "descriptor": i, "codec": codec, "format": fmt, "rate": rname,
            "coding_rate_code": rate, "input_rate": 0, "quality_class": qc,
            "profile_key": key, "one_core": r[0x72], "level_byte": lvl,
        })
        for poff, sz, old_b, new_b in ((0x06, 2, old_h16, new_h16), (0x38, 4, old_h32, new_h32), (0x8C, 2, old_h16, new_h16)):
            if av[po + poff : po + poff + sz] == old_b:
                site = po + poff
                assert site not in seen
                seen.add(site)
                patches.append({
                    "binary": "av-cam.bin", "kind": "A2-profile",
                    "file_off": hex(site), "va": hex(AV_VA_BASE + site),
                    "old": old_b.hex(), "new": new_b.hex(),
                    "note": "profile key %d: raster height +%#04x -> 2560" % (key, poff),
                    "code": False,
                })
                av_entries.append((site, 1, old_b, new_b))

    assert len(descriptors) == 26 and len(patches) == 90, (len(descriptors), len(patches))

    write_ranges = [(int(p["file_off"], 16), int(p["file_off"], 16) + len(bytes.fromhex(p["old"]))) for p in patches]
    for other_name in ("ogfile2560_hs_s_zv_v2.json", "ogfile2560_hs_s_zv_v1.json", "ogfile4224_zv_v1.json", "ogfile4224r300_zv_v1.json"):
        other = json.loads((DESIGNS / other_name).read_text(encoding="utf-8"))
        for op in other["patches"]:
            if op["binary"] != "av-cam.bin":
                continue
            oa, ob = int(op["file_off"], 16), int(op["file_off"], 16) + len(bytes.fromhex(op["old"]))
            for wa, wb in write_ranges:
                assert not (wa < ob and oa < wb), "overlap with %s at %#x" % (other_name, oa)

    av_entries.sort(key=lambda e: (e[0], e[1]))
    av_first = min(e[0] for e in av_entries) & ~0xFFF
    av_last = (max(e[0] + len(e[2]) for e in av_entries) + 0xFFF) & ~0xFFF
    av_span = av_last - av_first
    lm_entries = [(0, 0, lm[:16], b"")]
    for p in sorted(l19_lm_comb, key=lambda x: int(x["file_off"], 16)):
        lm_entries.append((int(p["file_off"], 16), 0, bytes.fromhex(p["new"]), b""))

    (DESIGNS / "ogfile2560_60p_zv_v1.json").write_text(json.dumps({
        "design": "ogfile2560_60p_zv_v1",
        "title": "3840x2560 on XAVC HS 4K and XAVC S 4K at 59.94p and 50p (ZV-E1 2.02): 26 descriptors and profiles (2160 -> 2560), layered on ogfile2560_hs_s_zv_v2 (M19)",
        "generated_by": "windows/tools/modding/zve1/gen_og60p_zv.py",
        "status": "OFFLINE-EMULATED ONLY - not yet tested on physical hardware. CAVEAT: ZV-E1 2.02 ships vcd_firmware_imola2.bin SW_VER_45_21_10_0 (327 KB smaller than SW_VER_46_21_02_0).",
        "build": "zve1_202",
        "artifact_sha256": {"libmpr.so": ZV_LM_SHA, "av-cam.bin": ZV_AV_SHA},
        "apply_after": "ogfile2560_hs_s_zv_v2",
        "rates": {"0": "59.94p", "1": "50p"},
        "descriptors": descriptors,
        "patches": patches,
    }, indent=1) + "\n", encoding="utf-8")
    _write_mp_header(
        HELPER / "expected_mp_ogfile2560_60p_zv_v1.h",
        "ogfile2560_60p_zv_v1",
        "26 descriptors + 64 profile height patches = 90 writes, guarded by M19/L19 and descriptor keys.",
        av_entries, lm_entries, av_first, av_span, mp_max=160,
    )

    ld_off = ROW3_OFF + 4
    assert struct.unpack_from("<I", av, ld_off)[0] == 0x473
    (DESIGNS / "encmem_zv_v1.json").write_text(json.dumps({
        "design": "encmem_zv_v1",
        "title": "Encoder LD memory for 3840x2560 59.94p / 50p long-GOP (ZV-E1 2.02): unit-type row 3 LD block 0x474 (50,790,400 B) -> 0x486 (100,794,368 B)",
        "generated_by": "windows/tools/modding/zve1/gen_og60p_zv.py",
        "status": "OFFLINE-EMULATED ONLY - not yet tested on physical hardware. CAVEAT: ZV-E1 2.02 ships vcd_firmware_imola2.bin SW_VER_45_21_10_0.",
        "build": "zve1_202",
        "artifact_sha256": {"libmpr.so": ZV_LM_SHA, "av-cam.bin": ZV_AV_SHA},
        "apply_after": "ogfile2560_60p_zv_v1",
        "requires": "ogfile2560_hs_s_zv_v2 (M19) / v1 (L19): 'old' is 0x474, not stock 0x473",
        "blocks": {"0x474": 50790400, "0x486": 100794368, "parent": "0x668"},
        "patches": [{
            "binary": "av-cam.bin", "kind": "A0-unit-ld",
            "file_off": hex(ld_off), "va": hex(AV_VA_BASE + ld_off),
            "old": struct.pack("<I", 0x474).hex(), "new": struct.pack("<I", 0x486).hex(),
            "note": "unit-type row 3, LD block id 0x474 -> 0x486",
            "code": False,
        }],
    }, indent=1) + "\n", encoding="utf-8")
    enc_av = [
        (UNIT_TABLE + 2 * 16, 0, struct.pack("<4I", 0x486, 0x474, 0x477, 0x47A), b""),
        (ROW3_OFF, 0, struct.pack("<I", 0x486), b""),
        (ld_off, 1, struct.pack("<I", 0x474), struct.pack("<I", 0x486)),
        (ROW3_OFF + 8, 0, struct.pack("<2I", 0x477, 0x47A), b""),
    ]
    _write_mp_header(
        HELPER / "expected_mp_encmem_zv_v1.h",
        "encmem_zv_v1",
        "1 word at 0x38f87c (row 3 LD 0x474 -> 0x486), guarded by M19/L19's row 2 and row 3 CD/Multi/ES words.",
        enc_av, [(0, 0, lm[:16], b"")], ROW3_OFF & ~0xFFF, 0x1000, mp_max=16,
    )


def main():
    cp_p, av_p, lm_p = _fw_dir()
    cp, av, lm = cp_p.read_bytes(), av_p.read_bytes(), lm_p.read_bytes()
    assert _sha(cp) == ZV_CP_SHA
    assert _sha(av) == ZV_AV_SHA
    assert _sha(lm) == ZV_LM_SHA
    nrec = _build_ogsq60(cp)
    _build_ogfile_and_encmem(av, lm)
    print("Wrote ZV-E1 ogsq60_zv_v1 (19 patches + %d rec bytes, NTSC+PAL), ogfile2560_60p_zv_v1 (90 sites), encmem_zv_v1 (1 site)" % nrec)


if __name__ == "__main__":
    main()
