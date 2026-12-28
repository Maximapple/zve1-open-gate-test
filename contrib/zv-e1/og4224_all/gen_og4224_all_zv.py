# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# Copyright (C) 2026 Maximapple (contributor; see NOTICE)
"""Generate ogfile4224_all_zv_v1 (g18-g20) and pb42kblk_zv_v1 (g36-g38) designs & headers.

SAFETY / CORRECTNESS CATCH vs external v3.0.1 mod:
  All 8 XAVC S-I 4K (codec == 0x18) profiles already have native (UseCore=2, +0x3c=7/8, +0x70=2).
  We promote (0, 1, 0) -> (2, 6, 2) ONLY on the 84 Long-GOP profiles (codec in {0x04, 0x0e})
  and preserve native (2, 7/8, 2) on all 8 XAVC S-I profiles!

OFFLINE-EMULATED ONLY — not yet tested on physical hardware.

Usage:
  python gen_og4224_all_zv.py /path/to/av-cam.bin /path/to/libmpr.so OUT_DIR
"""
import hashlib
import json
import struct
import sys
from pathlib import Path

AVCAM_SHA = "36b49addab28db7010966b2ac2b89b75a0c99e8a8fa0e33c331f2733d15eb455"
LIBMPR_SHA = "e45dde41291cf45dd80897e0d9fa03818c1cdc14ae4d466c64f3d48af419e7cd"

DESC_BASE, DESC_COUNT, DESC_STRIDE = 0x38F8E8, 0x287, 0x88
PROF_T1_BASE, PROF_T1_COUNT = 0x3A50A0, 0x15E
PROF_T2_BASE, PROF_T2_COUNT = 0x3BAEA0, 0x12B
PROF_STRIDE = 0x100

AV_FIXED_WORDS = [
    # (off, old_u32, new_u32)
    (0x38F878, 0x00000000, 0x00000477),
    (0x38F87C, 0x00000473, 0x00000486),
    (0x38F880, 0x00000476, 0x00000474),
    (0x38F884, 0x00000479, 0x0000047A),
    (0x38D800, 0x00002000, 0x00001080),
    (0x38D804, 0x000010E0, 0x00000B00),
    (0x38D808, 0x00000003, 0x00000017),
    (0x38D840, 0x00000F00, 0x00001080),
    (0x38D844, 0x00000870, 0x00000B00),
    (0x356788, 0x0F000000, 0x10800000),
    (0x35678C, 0x0F000870, 0x10800B00),
    (0x356790, 0x00000870, 0x00000B00),
    (0x356794, 0x0F000000, 0x10800000),
    (0x356798, 0x00000870, 0x00000B00),
    (0x35679C, 0x0F000000, 0x10800000),
    (0x3567A0, 0x00000870, 0x00000B00),
]

AV_CODE_WORDS = [
    (0x1A07A4, 0x540000C1, 0x540000C3),
    (0x1A07B0, 0x54000061, 0x54000063),
    (0x2191D4, 0x91595108, 0x91600108),
    (0x2191E0, 0x52A3F489, 0x52A90009),
]

LM_COMB_OFFS = [0x2B2CFC, 0x2B2D2C, 0x2B2D74, 0x2B2DA4, 0x2B2DD4]
LM_CODE_WORDS = [
    (0x207D8C, 0x52810E06, 0x52816006),
    (0x207D90, 0x5281E007, 0x52821007),
    (0x207DD8, 0x52810E06, 0x52816006),
    (0x207DDC, 0x5281E007, 0x52821007),
    (0x209370, 0x5283C001, 0x52821001),
    (0x20A924, 0x79405423, 0x5281E003),
    (0x20AD60, 0x79405420, 0x5281E000),
    (0x20ADA4, 0x79405420, 0x5281E000),
    (0x20AF84, 0x5283C000, 0x52821000),
    (0x207AAC, 0x52821C02, 0x52816002),
    (0x2079C0, 0x52800660, 0x52800780),
    (0x2079F0, 0x52800680, 0x52800780),
    (0x207A98, 0x1100CC00, 0x52800780),
]

# Stateless 8-insn (32B) playback guard cave in libmpr.so .rela.dyn (0x4df18..0x678f8), disjoint from xml3x2 (0x67208..0x6725c)
PB_CAVE_VA = 0x67280
PB_HOOK_VA = 0xF9270
PB_HOOK_OLD = 0x7116803F  # cmp w1, #0x5a0


def enc_b(src, dst):
    d = dst - src
    assert d % 4 == 0 and -(1 << 27) <= d < (1 << 27)
    return 0x14000000 | ((d // 4) & 0x3FFFFFF)


def find_prof(av, key):
    for b, c in ((PROF_T1_BASE, PROF_T1_COUNT), (PROF_T2_BASE, PROF_T2_COUNT)):
        for i in range(c):
            o = b + i * PROF_STRIDE
            if struct.unpack_from("<I", av, o + 0x20)[0] == key:
                return o
    return None


def hx(b):
    return ", ".join("0x%02x" % x for x in b)


def main():
    if len(sys.argv) != 4:
        raise SystemExit("usage: gen_og4224_all_zv.py av-cam.bin libmpr.so OUT_DIR")
    av = Path(sys.argv[1]).read_bytes()
    lm = Path(sys.argv[2]).read_bytes()
    out = Path(sys.argv[3])
    out.mkdir(parents=True, exist_ok=True)
    assert hashlib.sha256(av).hexdigest() == AVCAM_SHA, "av-cam.bin SHA-256 mismatch"
    assert hashlib.sha256(lm).hexdigest() == LIBMPR_SHA, "libmpr.so SHA-256 mismatch"

    for off, oldv, _ in AV_FIXED_WORDS + AV_CODE_WORDS:
        got = struct.unpack_from("<I", av, off)[0]
        assert got == oldv, "av-cam %#x: got %#x want %#x" % (off, got, oldv)
    for off in LM_COMB_OFFS:
        assert struct.unpack_from("<I", lm, off)[0] == 0x08700F00, "libmpr comb %#x mismatch" % off
    for off, oldv, _ in LM_CODE_WORDS:
        got = struct.unpack_from("<I", lm, off)[0]
        assert got == oldv, "libmpr code %#x: got %#x want %#x" % (off, got, oldv)

    profs = []
    n_lgop = n_si = 0
    for i in range(DESC_COUNT):
        doff = DESC_BASE + i * DESC_STRIDE
        codec, d4, fps = struct.unpack_from("<III", av, doff)
        w, h = struct.unpack_from("<HH", av, doff + 0x76)
        if codec not in (0x18, 0x04, 0x0E) or d4 != 0 or w != 3840 or h != 2160 or fps in (6, 8):
            continue
        key = struct.unpack_from("<I", av, doff + 0x28)[0]
        poff = find_prof(av, key)
        assert poff is not None
        assert struct.unpack_from("<I", av, poff + 0x04)[0] == 0x08700F00
        assert struct.unpack_from("<II", av, poff + 0x34) == (3840, 2160)
        uc, f3c = struct.unpack_from("<II", av, doff + 0x38)
        f70 = av[doff + 0x70]
        if codec == 0x18:
            assert uc == 2 and f3c in (7, 8) and f70 == 2, (key, uc, f3c, f70)
            promote = 0
            n_si += 1
        else:
            assert (uc, f3c, f70) == (0, 1, 0), (key, uc, f3c, f70)
            promote = 1
            n_lgop += 1
        orig_4c = struct.unpack_from("<H", av, poff + 0x4C)[0]
        orig_56 = struct.unpack_from("<H", av, poff + 0x56)[0]
        if codec == 0x0E:
            assert struct.unpack_from("<I", av, poff + 0x8A)[0] == 0x08700F00
            orig_lvl = av[poff + 0x9E]
        else:
            assert struct.unpack_from("<I", av, poff + 0x8E)[0] == 0x08700F00
            orig_lvl = av[poff + 0xA7]
        profs.append({
            "key": key,
            "desc_off": doff,
            "prof_off": poff,
            "codec": codec,
            "orig_4c": orig_4c,
            "orig_56": orig_56,
            "orig_lvl": orig_lvl,
            "orig_3c": f3c,
            "promote": promote,
        })
    assert n_lgop == 84 and n_si == 8 and len(profs) == 92, (n_lgop, n_si)

    av_first = 0x1A0000
    av_last = (max(p["prof_off"] + 0x100 for p in profs) + 0xFFF) & ~0xFFF
    av_bytes = av_last - av_first
    av_guards = [
        (DESC_BASE, av[DESC_BASE:DESC_BASE + 16]),
        (PROF_T1_BASE, av[PROF_T1_BASE:PROF_T1_BASE + 16]),
        (PROF_T2_BASE, av[PROF_T2_BASE:PROF_T2_BASE + 16]),
        (0x1A0794, av[0x1A0794:0x1A07A4]),
        (0x2191C4, av[0x2191C4:0x2191D4]),
    ]

    og_json = {
        "design": "ogfile4224_all_zv_v1",
        "model": "ZV-E1",
        "firmware": "2.02",
        "artifact_sha256": {"av-cam.bin": AVCAM_SHA, "libmpr.so": LIBMPR_SHA},
        "counts": {"total": 92, "long_gop_promoted": 84, "xavc_si_preserved": 8, "av_fixed_words": len(AV_FIXED_WORDS), "av_code_words": len(AV_CODE_WORDS), "lm_comb": len(LM_COMB_OFFS), "lm_code": len(LM_CODE_WORDS)},
        "av_first": hex(av_first),
        "av_bytes": av_bytes,
        "av_guards": [{"off": hex(a), "len": len(b), "bytes": b.hex()} for a, b in av_guards],
        "av_fixed_words": [{"off": hex(a), "old": hex(o), "new": hex(n)} for a, o, n in AV_FIXED_WORDS],
        "av_code_words": [{"off": hex(a), "old": hex(o), "new": hex(n)} for a, o, n in AV_CODE_WORDS],
        "lm_comb_offs": [hex(a) for a in LM_COMB_OFFS],
        "lm_code_words": [{"off": hex(a), "old": hex(o), "new": hex(n)} for a, o, n in LM_CODE_WORDS],
        "profiles": [{**p, "desc_off": hex(p["desc_off"]), "prof_off": hex(p["prof_off"])} for p in profs],
        "note": "OFFLINE-EMULATED ONLY. Preserves native (2, 7/8, 2) on all 8 XAVC S-I 4K profiles. Pair with sensor step + dmm7slot_zv_v5.",
    }
    (out / "ogfile4224_all_zv_v1.json").write_text(json.dumps(og_json, indent=1) + "\n")

    lines = [
        "/* Generated by gen_og4224_all_zv.py from ZV-E1 2.02 av-cam.bin + libmpr.so. Do not edit. */",
        '#define OGALL_DESIGN "ogfile4224_all_zv_v1"',
        "#define OGALL_AV_FIRST 0x%xUL" % av_first,
        "#define OGALL_AV_BYTES 0x%xUL" % av_bytes,
        "struct og_guard { u32 off; u32 len; u8 bytes[16]; };",
        "static const struct og_guard og_av_guards[] = {",
    ]
    for a, b in av_guards:
        lines.append("    { 0x%xU, %dU, { %s } }," % (a, len(b), hx(b)))
    lines.append("};")
    lines.append("struct og_word { u32 off; u32 old_w; u32 new_w; };")
    lines.append("static const struct og_word og_av_fixed[] = {")
    for a, o, n in AV_FIXED_WORDS:
        lines.append("    { 0x%xU, 0x%08xU, 0x%08xU }," % (a, o, n))
    lines.append("};")
    lines.append("static const struct og_word og_av_code[] = {")
    for a, o, n in AV_CODE_WORDS:
        lines.append("    { 0x%xU, 0x%08xU, 0x%08xU }," % (a, o, n))
    lines.append("};")
    lines.append("static const u32 og_lm_comb[] = { %s };" % ", ".join("0x%xU" % x for x in LM_COMB_OFFS))
    lines.append("static const struct og_word og_lm_code[] = {")
    for a, o, n in LM_CODE_WORDS:
        lines.append("    { 0x%xU, 0x%08xU, 0x%08xU }," % (a, o, n))
    lines.append("};")
    lines.append("struct og_prof { u32 desc_off; u32 prof_off; u16 orig_4c; u16 orig_56; u8 codec; u8 orig_lvl; u8 promote; u8 pad; };")
    lines.append("static const struct og_prof og_profs[] = {")
    for p in profs:
        lines.append("    { 0x%xU, 0x%xU, 0x%xU, 0x%xU, 0x%02xU, 0x%02xU, %dU, 0U }," % (
            p["desc_off"], p["prof_off"], p["orig_4c"], p["orig_56"], p["codec"], p["orig_lvl"], p["promote"]))
    lines.append("};")
    (out / "expected_og4224_all_zv_v1.h").write_text("\n".join(lines) + "\n")

    # ---- Part 2: pb42kblk_zv_v1 (stateless 8-insn leaf cave in libmpr.so .rela.dyn)
    assert struct.unpack_from("<I", lm, PB_HOOK_VA)[0] == PB_HOOK_OLD
    cave_old = lm[PB_CAVE_VA:PB_CAVE_VA + 32]
    cave_words = [
        0x7140043F,  # cmp w1, #1, lsl #12  (width > 4096)
        0x540000A8,  # b.hi +0x14 (block)
        0x7128005F,  # cmp w2, #0xa00       (height > 2560)
        0x54000068,  # b.hi +0x0c (block)
        PB_HOOK_OLD, # cmp w1, #0x5a0       (replayed hooked instruction)
        enc_b(PB_CAVE_VA + 20, PB_HOOK_VA + 4),
        0x52800000,  # mov w0, #0
        0xD65F03C0,  # ret
    ]
    cave_new = b"".join(struct.pack("<I", w) for w in cave_words)
    hook_new = enc_b(PB_HOOK_VA, PB_CAVE_VA)
    pb_guard_pre = lm[PB_HOOK_VA + 4:PB_HOOK_VA + 20]

    pb_json = {
        "design": "pb42kblk_zv_v1",
        "model": "ZV-E1",
        "firmware": "2.02",
        "binary": "libmpr.so",
        "artifact_sha256": {"libmpr.so": LIBMPR_SHA},
        "cave_va": hex(PB_CAVE_VA),
        "cave_old": cave_old.hex(),
        "cave_new": cave_new.hex(),
        "hook_va": hex(PB_HOOK_VA),
        "hook_old": hex(PB_HOOK_OLD),
        "hook_new": hex(hook_new),
        "hook_post_guard": pb_guard_pre.hex(),
        "note": "Stateless 8-insn leaf cave blocking playback of >4096x2560 clips in ConvertLibSizeAndFrameRateToMprStreamProperty. Disjoint from xml3x2 (0x67208..0x6725c). OFFLINE-EMULATED ONLY.",
    }
    (out / "pb42kblk_zv_v1.json").write_text(json.dumps(pb_json, indent=1) + "\n")

    ph = [
        "/* Generated by gen_og4224_all_zv.py from ZV-E1 2.02 libmpr.so. Do not edit. */",
        '#define PB_DESIGN "pb42kblk_zv_v1"',
        "#define PB_CAVE_VA 0x%xU" % PB_CAVE_VA,
        "#define PB_HOOK_VA 0x%xU" % PB_HOOK_VA,
        "#define PB_HOOK_OLD 0x%08xU" % PB_HOOK_OLD,
        "#define PB_HOOK_NEW 0x%08xU" % hook_new,
        "static const u8 pb_cave_old[32] = { %s };" % hx(cave_old),
        "static const u8 pb_cave_new[32] = { %s };" % hx(cave_new),
        "static const u8 pb_hook_post[16] = { %s };" % hx(pb_guard_pre),
    ]
    (out / "expected_pb42kblk_zv_v1.h").write_text("\n".join(ph) + "\n")
    print("generated ogfile4224_all_zv_v1 (92 profiles: 84 Long-GOP promoted, 8 XAVC S-I preserved) and pb42kblk_zv_v1 (cave 0x67280..0x672a0, hook 0xf9270)")


if __name__ == "__main__":
    main()
