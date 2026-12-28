# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# Copyright (C) 2026 Maximapple (contributor; see NOTICE)
"""Generate og_highbitrate2_zv_v1.json and expected_hbr2_zv_v1.h from ZV-E1 2.02 av-cam.bin.

Raises bitrate + codec level (Level 6.1: HEVC 0xb7, AVC 0x3d) across 33 high-tier
4K Long-GOP movie profiles (including 50p/60p):
  - hevc_380 (6 profiles, codec 0x0e, fps_code <= 1, stock > 144 Mbps)
  - hevc_240 (11 profiles, codec 0x0e, fps_code > 1 or stock <= 144 Mbps, stock >= 95 Mbps)
  - avc_450  (6 profiles, codec 0x04, fps_code <= 1, stock >= 135 Mbps)
  - avc_300  (10 profiles, codec 0x04, fps_code > 1, stock >= 95 Mbps)

Accepts BOTH stock (16:9) and Open Gate (3840x2560 / 4224x2816) level bytes on check/apply,
and on put back restores og_lvl (0xb4 HEVC / 0x3c AVC) when profile height > 2160 else old_lvl.

OFFLINE-EMULATED ONLY — not yet tested on physical hardware.

Usage:
  python gen_hbr2_zv.py /path/to/av-cam.bin OUT_DIR
"""
import hashlib
import json
import struct
import sys
from pathlib import Path

AVCAM_SHA = "36b49addab28db7010966b2ac2b89b75a0c99e8a8fa0e33c331f2733d15eb455"
DESC_BASE, DESC_COUNT, DESC_STRIDE = 0x38F8E8, 0x287, 0x88
PROF_T1_BASE, PROF_T1_COUNT = 0x3A50A0, 0x15E
PROF_T2_BASE, PROF_T2_COUNT = 0x3BAEA0, 0x12B
PROF_STRIDE = 0x100

TIERS = {
    "hevc_240": (8, 14647, 9, 8239, 7, 131835),
    "hevc_380": (9, 11596, 9, 13122, 7, 209960),
    "avc_300":  (2, 1171874, 9, 10374, 7, 166014),
    "avc_450":  (9, 13732, 9, 15258, 7, 244140),
}


def find_profile(av, key):
    for base, cnt in ((PROF_T1_BASE, PROF_T1_COUNT), (PROF_T2_BASE, PROF_T2_COUNT)):
        for i in range(cnt):
            off = base + i * PROF_STRIDE
            if struct.unpack_from("<I", av, off + 0x20)[0] == key:
                return off
    return None


def hx(b):
    return ", ".join("0x%02x" % x for x in b)


def main():
    if len(sys.argv) != 3:
        raise SystemExit("usage: gen_hbr2_zv.py av-cam.bin OUT_DIR")
    av = Path(sys.argv[1]).read_bytes()
    out = Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    assert hashlib.sha256(av).hexdigest() == AVCAM_SHA, "av-cam.bin SHA-256 mismatch"

    entries = []
    counts = {"hevc_380": 0, "hevc_240": 0, "avc_450": 0, "avc_300": 0}
    for i in range(DESC_COUNT):
        doff = DESC_BASE + i * DESC_STRIDE
        codec = struct.unpack_from("<I", av, doff)[0]
        d4 = struct.unpack_from("<I", av, doff + 4)[0]
        fps_code = struct.unpack_from("<I", av, doff + 8)[0]
        w, h = struct.unpack_from("<HH", av, doff + 0x76)
        if codec not in (0x04, 0x0E) or d4 != 0 or w != 3840 or h != 2160 or fps_code in (6, 8):
            continue
        key = struct.unpack_from("<I", av, doff + 0x28)[0]
        poff = find_profile(av, key)
        if poff is None:
            continue
        if codec == 0x0E:
            br_rel, lvl_rel, new_lvl, og_lvl = 0xAC, 0x9E, 0xB7, 0xB4
        else:
            br_rel, lvl_rel, new_lvl, og_lvl = 0xB0, 0xA7, 0x3D, 0x3C
        old_br = struct.unpack_from("<6I", av, poff + br_rel)
        sh, val = old_br[0], old_br[1]
        if sh > 16:
            continue
        mbps = (((val << 6) + 0x40) << sh) // 1_000_000
        if codec == 0x0E:
            if fps_code <= 1 and mbps > 144:
                tier = "hevc_380"
            elif mbps >= 95:
                tier = "hevc_240"
            else:
                continue
        else:
            if fps_code <= 1 and mbps >= 135:
                tier = "avc_450"
            elif mbps >= 95:
                tier = "avc_300"
            else:
                continue
        counts[tier] += 1
        old_lvl = av[poff + lvl_rel]
        entries.append({
            "key": key,
            "codec": codec,
            "fps_code": fps_code,
            "stock_mbps": mbps,
            "tier": tier,
            "desc_off": doff,
            "prof_off": poff,
            "h_off": poff + 0x38,
            "br_off": poff + br_rel,
            "lvl_off": poff + lvl_rel,
            "old_lvl": old_lvl,
            "og_lvl": og_lvl,
            "new_lvl": new_lvl,
            "old_br": list(old_br),
            "new_br": list(TIERS[tier]),
        })

    print("counts:", counts, "total:", len(entries))
    assert counts == {"hevc_380": 6, "hevc_240": 11, "avc_450": 6, "avc_300": 10}, counts
    assert len(entries) == 33, len(entries)

    # Compute covering av-cam.bin page range
    addrs = [e["desc_off"] for e in entries] + [e["prof_off"] for e in entries]
    first = min(addrs) & ~0xFFF
    last = (max(addrs) + 0x100 + 0xFFF) & ~0xFFF
    span = last - first

    # 16-byte guards at descriptor base and profile table entries (outside patched br/lvl bytes)
    guards = [
        (DESC_BASE, av[DESC_BASE:DESC_BASE + 16]),
        (PROF_T1_BASE, av[PROF_T1_BASE:PROF_T1_BASE + 16]),
        (PROF_T2_BASE, av[PROF_T2_BASE:PROF_T2_BASE + 16]),
    ]
    for e in entries:
        guards.append((e["prof_off"] + 0x20, av[e["prof_off"] + 0x20:e["prof_off"] + 0x30]))

    design = {
        "design": "og_highbitrate2_zv_v1",
        "model": "ZV-E1",
        "firmware": "2.02",
        "binary": "av-cam.bin",
        "avcam_phys": "0x401000000",
        "artifact_sha256": {"av-cam.bin": AVCAM_SHA},
        "counts": counts,
        "note": "Raises 33 high-tier 4K Long-GOP profiles (incl. 50p/60p) to HEVC 240/380M and AVC 300/450M Level 6.1. Accepts both stock and OG level bytes; restores og_lvl when height > 2160. Use a V60/V90 card. OFFLINE-EMULATED ONLY.",
        "av_first": hex(first),
        "av_bytes": span,
        "guards": [{"off": hex(a), "len": len(b), "bytes": b.hex()} for a, b in guards],
        "profiles": [
            {
                **e,
                "desc_off": hex(e["desc_off"]),
                "prof_off": hex(e["prof_off"]),
                "h_off": hex(e["h_off"]),
                "br_off": hex(e["br_off"]),
                "lvl_off": hex(e["lvl_off"]),
                "old_lvl": hex(e["old_lvl"]),
                "og_lvl": hex(e["og_lvl"]),
                "new_lvl": hex(e["new_lvl"]),
            }
            for e in entries
        ],
    }
    (out / "og_highbitrate2_zv_v1.json").write_text(json.dumps(design, indent=1) + "\n")

    lines = [
        "/* Generated by gen_hbr2_zv.py from ZV-E1 2.02 av-cam.bin. Do not edit. */",
        '#define HBR2_DESIGN "og_highbitrate2_zv_v1"',
        "#define HBR2_AV_FIRST 0x%xUL" % first,
        "#define HBR2_AV_BYTES 0x%xUL" % span,
        "struct hbr2_guard { u32 off; u32 len; u8 bytes[16]; };",
        "static const struct hbr2_guard hbr2_guards[] = {",
    ]
    for a, b in guards:
        lines.append("    { 0x%xU, %dU, { %s } }," % (a, len(b), hx(b)))
    lines.append("};")
    lines.append("struct hbr2_prof { u32 br_off; u32 lvl_off; u32 h_off; u8 old_lvl; u8 og_lvl; u8 new_lvl; u8 pad; u32 old_br[6]; u32 new_br[6]; };")
    lines.append("static const struct hbr2_prof hbr2_profs[] = {")
    for e in entries:
        ob = ", ".join("0x%xU" % x for x in e["old_br"])
        nb = ", ".join("0x%xU" % x for x in e["new_br"])
        lines.append("    { 0x%xU, 0x%xU, 0x%xU, 0x%02xU, 0x%02xU, 0x%02xU, 0U, { %s }, { %s } }," % (
            e["br_off"], e["lvl_off"], e["h_off"], e["old_lvl"], e["og_lvl"], e["new_lvl"], ob, nb))
    lines.append("};")
    (out / "expected_hbr2_zv_v1.h").write_text("\n".join(lines) + "\n")
    print("wrote og_highbitrate2_zv_v1.json and expected_hbr2_zv_v1.h (range %#x..%#x, %d guards, 33 profiles)" % (first, last, len(guards)))


if __name__ == "__main__":
    main()
