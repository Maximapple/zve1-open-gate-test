# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# Copyright (C) 2026 Maximapple (contributor; see NOTICE)
"""Generate distcomp_cp_zv_v1 and distcomp_ui_zv_v1 designs & headers for ZV-E1 2.02.

SAFETY CATCH vs external v3.0.1 mod:
  NEVER writes cpapp 0x019967ef (inside NVRAM-saved Backup block 0x01996738, item 0x30072)!
  Instead patches ONLY the 3 volatile Thumb-2 load instructions in cpapp-b.bin RAM
  (5 aligned 4-byte words), returning 0x11 (both nibbles = 1) purely in volatile RAM:
    - 0x4a16fe (file 0x3996fe): ldrb.w r1, [r1, #0xb7] -> mov.w r1, #0x11
    - 0x4a1c0c (file 0x399c0c): ldrb.w r0, [r0, #0xb7] -> mov.w r0, #0x11
    - 0x4a2aa6 (file 0x39aaa6): ldrb.w r1, [r1, #0xb7] -> mov.w r1, #0x11

UI unlock in appFw.so (o36-o38, volatile RAM only):
  - 11 x 16B guards + 2 code guards (0x329ab8c, 0x329ab98)
  - 5 RELRO pointers (keeps 0x555e398 -> 0x1d31434 untouched!)
  - 0x329ab94: ldr w22, [x19, #0x88] -> mov w22, #1
  - Runtime BSS inhibit clears on apply (0x7e87be0=1, 0x7e87be8=1, 0x7e499a4..a6=0,
    and if *(u64*)(lo+0x563e698) >> 16 != 0: +0x39db=0, +0x39f3=0)

OFFLINE-EMULATED ONLY — not yet tested on physical hardware.

Usage:
  python gen_distcomp_zv.py /path/to/cpapp-b.bin /path/to/appFw.so OUT_DIR
"""
import hashlib
import json
import struct
import sys
from pathlib import Path

CP_SHA = "8e1ee4c48ee1c94c9edd6fe71f6633b7ba689d71ca4998feb1a421bf7b49de2a"
APPFW_SHA = "88146fa5f5844b45de9f20ab5f1750aa6e821e10658af37f88ce7d4d76a833f8"
CP_BASE = 0x108000

# 3 volatile Thumb-2 instruction sites in cpapp-b.bin (ram_addr, old_4b, new_4b, desc)
CP_INSNS = [
    (0x4A16FE, bytes.fromhex("91f8b710"), bytes.fromhex("4ff01101"), "ldrb.w r1, [r1, #0xb7] -> mov.w r1, #0x11"),
    (0x4A1C0C, bytes.fromhex("90f8b700"), bytes.fromhex("4ff01100"), "ldrb.w r0, [r0, #0xb7] -> mov.w r0, #0x11"),
    (0x4A2AA6, bytes.fromhex("91f8b710"), bytes.fromhex("4ff01101"), "ldrb.w r1, [r1, #0xb7] -> mov.w r1, #0x11"),
]

# appFw.so UI guards (11 x 16B)
UI_GUARDS = [
    (0x555E318, "96800002ffffffffffffffff54e40402"),
    (0x5531A08, "6902000010a00002ffffffff68e40402"),
    (0x5531AC0, "6a0200000fa00002ffffffff69e40402"),
    (0x1D152E0, "2895429417662e9414504039e00313aa"),
    (0x1D15350, "0c954294fb652e9414544039e00313aa"),
    (0x1D15318, "1a95429409662e9414584039e00313aa"),
    (0x1D830B0, "00008052c0035fd600008052f35341a9"),
    (0x2850F18, "20008052c0035fd620008052c0035fd6"),
    (0x27FAD54, "60b402b000e84bb9c0035fd660b402b0"),
    (0x27FAD3C, "60b402b000e04bb9c0035fd661b402b0"),
    (0x1D31434, "fd7bb9a9fd030091f55b02a9b5030191"),
]
CODE_GUARD_PRE = (0x329AB8C, "f90300aa31aad897")
CODE_GUARD_POST = (0x329AB98, "020440f9")
CODE_PATCH = (0x329AB94, 0xB9408A76, 0x52800036)  # ldr w22, [x19, #0x88] -> mov w22, #1
RELRO_PTRS = [
    (0x555E3C0, 0x1D152CC, 0x1D830B0, 1),
    (0x5531AA0, 0x1D1533C, 0x1D830B0, 1),
    (0x5531B58, 0x1D15304, 0x1D830B0, 1),
    (0x4F2F150, 0x27FAD54, 0x2850F18, 0),
    (0x4F2F158, 0x27FAD3C, 0x2850F18, 0),
]
KEPT_PTR = (0x555E398, 0x1D31434)
BSS_FLAG1 = 0x7E87BE0
BSS_FLAG2 = 0x7E87BE8
BSS_BYTES = 0x7E499A4
OBJ_PTR = 0x563E698
OBJ_OFF1 = 0x39DB
OBJ_OFF2 = 0x39F3


def fo(va):
    return va - 0x10000 if va >= 0x4B0A8F8 else va


def hx(b):
    return ", ".join("0x%02x" % x for x in b)


def main():
    if len(sys.argv) != 4:
        raise SystemExit("usage: gen_distcomp_zv.py cpapp-b.bin appFw.so OUT_DIR")
    cp = Path(sys.argv[1]).read_bytes()
    ap = Path(sys.argv[2]).read_bytes()
    out = Path(sys.argv[3])
    out.mkdir(parents=True, exist_ok=True)
    assert hashlib.sha256(cp).hexdigest() == CP_SHA, "cpapp-b.bin SHA-256 mismatch"
    assert hashlib.sha256(ap).hexdigest() == APPFW_SHA, "appFw.so SHA-256 mismatch"

    # ---- Part 1: distcomp_cp_zv_v1 (5 aligned 4-byte words, ZERO writes to 0x019967ef)
    patched = bytearray(cp)
    spans = []
    for addr, old_b, new_b, desc in CP_INSNS:
        off = addr - CP_BASE
        assert cp[off:off + 4] == old_b, "unexpected bytes at %#x: %s" % (addr, cp[off:off + 4].hex())
        patched[off:off + 4] = new_b
        lo_w = off & ~3
        hi_w = (off + 3) & ~3
        spans.append((lo_w, hi_w + 4))
    word_offs = sorted({w for s, e in spans for w in range(s, e, 4)})
    assert len(word_offs) == 5, "expected 5 aligned words, got %d" % len(word_offs)
    cp_words = []
    for woff in word_offs:
        old_w = cp[woff:woff + 4]
        new_w = bytes(patched[woff:woff + 4])
        assert old_w != new_w
        cp_words.append((CP_BASE + woff, old_w, new_w))
    # Verify 0x019967ef is nowhere in patched word ranges
    for addr, _, _ in cp_words:
        assert not (addr <= 0x019967EF < addr + 4), "refusing to touch NVRAM block 0x019967ef"

    # 6 x 16B guards flanking each instruction span (disjoint from patched words)
    cp_guards = []
    for s, e in spans:
        g_pre = s - 16
        g_post = e
        cp_guards.append((CP_BASE + g_pre, cp[g_pre:g_pre + 16]))
        cp_guards.append((CP_BASE + g_post, cp[g_post:g_post + 16]))
    for ga, gb in cp_guards:
        for wa, _, _ in cp_words:
            assert ga + len(gb) <= wa or ga >= wa + 4, "guard overlaps word"

    cp_json = {
        "design": "distcomp_cp_zv_v1",
        "model": "ZV-E1",
        "firmware": "2.02",
        "binary": "cpapp-b.bin",
        "cp_base": hex(CP_BASE),
        "artifact_sha256": {"cpapp-b.bin": CP_SHA},
        "note": "Patches 3 volatile Thumb-2 load instructions (5 aligned words) to mov.w #0x11. NEVER writes NVRAM-saved 0x019967ef. OFFLINE-EMULATED ONLY.",
        "words": [{"address": hex(a), "stock": o.hex(), "changed": n.hex()} for a, o, n in cp_words],
        "guards": [{"address": hex(a), "len": len(b), "bytes": b.hex()} for a, b in cp_guards],
    }
    (out / "distcomp_cp_zv_v1.json").write_text(json.dumps(cp_json, indent=1) + "\n")

    ch = [
        "/* Generated by gen_distcomp_zv.py from ZV-E1 2.02 cpapp-b.bin. Do not edit. */",
        "/* Volatile Thumb-2 code patch only (5 aligned words, 6 guards). NEVER writes 0x019967ef. */",
        '#define WORDS_DESIGN "distcomp_cp_zv_v1"',
        "struct ram_word { u32 address; u8 stock[4]; u8 changed[4]; };",
        "static const struct ram_word ram_words[] = {",
    ]
    for a, o, n in cp_words:
        ch.append("    { 0x%x, { %s }, { %s } }," % (a, hx(o), hx(n)))
    ch.append("};")
    ch.append("struct ram_guard { u32 address; u32 len; u8 bytes[16]; };")
    ch.append("static const struct ram_guard ram_guards[] = {")
    for a, b in cp_guards:
        ch.append("    { 0x%x, %d, { %s } }," % (a, len(b), hx(b)))
    ch.append("};")
    (out / "expected_words_distcomp_cp_zv_v1.h").write_text("\n".join(ch) + "\n")

    # ---- Part 2: distcomp_ui_zv_v1 (appFw.so)
    for va, hstr in UI_GUARDS:
        want = bytes.fromhex(hstr)
        assert ap[fo(va):fo(va) + len(want)] == want, "UI guard mismatch at %#x"
    assert ap[fo(CODE_GUARD_PRE[0]):fo(CODE_GUARD_PRE[0]) + 8] == bytes.fromhex(CODE_GUARD_PRE[1])
    assert ap[fo(CODE_GUARD_POST[0]):fo(CODE_GUARD_POST[0]) + 4] == bytes.fromhex(CODE_GUARD_POST[1])
    assert struct.unpack_from("<I", ap, fo(CODE_PATCH[0]))[0] == CODE_PATCH[1]
    for p, oldv, newv, chk in RELRO_PTRS:
        assert struct.unpack_from("<Q", ap, fo(p))[0] == oldv, "RELRO mismatch at %#x"
        if chk:
            assert struct.unpack_from("<Q", ap, fo(p) + 8)[0] == 0, "RELRO+8 nonzero at %#x"
    assert struct.unpack_from("<Q", ap, fo(KEPT_PTR[0]))[0] == KEPT_PTR[1]

    ui_json = {
        "design": "distcomp_ui_zv_v1",
        "model": "ZV-E1",
        "firmware": "2.02",
        "binary": "appFw.so",
        "artifact_sha256": {"appFw.so": APPFW_SHA},
        "note": "Unlocks Lens Distortion Comp. menu in appFw.so RAM only (keeps 0x555e398 -> 0x1d31434 untouched). OFFLINE-EMULATED ONLY.",
        "guards": [{"va": hex(v), "bytes": h} for v, h in UI_GUARDS],
        "code_guards": [
            {"va": hex(CODE_GUARD_PRE[0]), "bytes": CODE_GUARD_PRE[1]},
            {"va": hex(CODE_GUARD_POST[0]), "bytes": CODE_GUARD_POST[1]},
        ],
        "code_patch": {"va": hex(CODE_PATCH[0]), "old": hex(CODE_PATCH[1]), "new": hex(CODE_PATCH[2])},
        "relro_ptrs": [{"va": hex(p), "old": hex(o), "new": hex(n), "chk_next_zero": c} for p, o, n, c in RELRO_PTRS],
        "kept_ptr": {"va": hex(KEPT_PTR[0]), "target": hex(KEPT_PTR[1])},
        "bss_writes": {"flag1": hex(BSS_FLAG1), "flag2": hex(BSS_FLAG2), "bytes": hex(BSS_BYTES), "obj_ptr": hex(OBJ_PTR), "obj_off1": hex(OBJ_OFF1), "obj_off2": hex(OBJ_OFF2)},
    }
    (out / "distcomp_ui_zv_v1.json").write_text(json.dumps(ui_json, indent=1) + "\n")

    uh = [
        "/* Generated by gen_distcomp_zv.py from ZV-E1 2.02 appFw.so. Do not edit. */",
        '#define DC_UI_DESIGN "distcomp_ui_zv_v1"',
        "struct dc_guard { u32 va; u32 len; u8 bytes[16]; };",
        "static const struct dc_guard dc_guards[] = {",
    ]
    for va, hstr in UI_GUARDS:
        b = bytes.fromhex(hstr)
        uh.append("    { 0x%xU, %dU, { %s } }," % (va, len(b), hx(b)))
    uh.append("};")
    uh.append("static const struct dc_guard dc_code_guards[] = {")
    for va, hstr in (CODE_GUARD_PRE, CODE_GUARD_POST):
        b = bytes.fromhex(hstr)
        pad = b + bytes(16 - len(b))
        uh.append("    { 0x%xU, %dU, { %s } }," % (va, len(b), hx(pad)))
    uh.append("};")
    uh.append("struct dc_relro { u32 va; u64 old_off; u64 new_off; u32 chk_next; };")
    uh.append("static const struct dc_relro dc_relro[] = {")
    for p, o, n, c in RELRO_PTRS:
        uh.append("    { 0x%xU, 0x%xULL, 0x%xULL, %dU }," % (p, o, n, c))
    uh.append("};")
    uh.append("#define DC_CODE_VA 0x%xU" % CODE_PATCH[0])
    uh.append("#define DC_CODE_OLD 0x%xU" % CODE_PATCH[1])
    uh.append("#define DC_CODE_NEW 0x%xU" % CODE_PATCH[2])
    uh.append("#define DC_KEPT_VA 0x%xU" % KEPT_PTR[0])
    uh.append("#define DC_KEPT_OFF 0x%xULL" % KEPT_PTR[1])
    uh.append("#define DC_BSS_FLAG1 0x%xU" % BSS_FLAG1)
    uh.append("#define DC_BSS_FLAG2 0x%xU" % BSS_FLAG2)
    uh.append("#define DC_BSS_BYTES 0x%xU" % BSS_BYTES)
    uh.append("#define DC_OBJ_PTR 0x%xU" % OBJ_PTR)
    uh.append("#define DC_OBJ_OFF1 0x%xU" % OBJ_OFF1)
    uh.append("#define DC_OBJ_OFF2 0x%xU" % OBJ_OFF2)
    (out / "expected_dc_distcomp_ui_zv_v1.h").write_text("\n".join(uh) + "\n")
    print("generated distcomp_cp_zv_v1 (5 words, 6 guards) and distcomp_ui_zv_v1 (11+2 guards, 5 relro, 1 code site)")


if __name__ == "__main__":
    main()
