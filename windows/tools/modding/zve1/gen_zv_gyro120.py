# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
"""Build the ZV-E1 2.02 4K 100p/120p Gyroflow metadata (`gyro120_zv_v1`) design and C header.

  python -B windows/tools/modding/zve1/gen_zv_gyro120.py [--libmpr PATH] [--avcam PATH]

Binary-proven against ZV-E1 2.02 libmpr.so (SHA-256 e45dde41291cf45d...):
  - The 5 Catalyst Browse / Gyroflow KLV groups (20520000..20520004: ImagerControlInformation,
    LensControlInformation, DistortionCorrection, Gyroscope 0xe43b, Accelerometor 0xe44b) come from
    LmbCollo (type=0, 0x824 B), NOT LmbMlog (type=1, 0x2000 B, tag 0xf010).
  - Live clip C1790.MP4 (4K 100p with the old LmbMlog-only patch) proved LmbMlog (0xf010, 0x2000 B)
    was present, while all five 20520000..20520004 groups were absent and XML reported status="none".
  - Two <= 60p gates in libmpr.so disable LmbCollo at 100p/120p (paired with cpapp-b.bin
    gyro120_cp_zv_v1 W16/W17 at VA 0x00b1d460):
      1. xavcsMovieMeta::IsColloEnabled (0x0f6304):
           cmp w0, #0x3c (1ff00071) -> cmp w0, #0x78 (1fe00171)
         Allows up to 120p; interlaced 50i/60i and 200p/240p remain disabled.
      2. xavcsMovieMeta::GetLargeMetaInfoForCollo (0x0f5a38, 0x0f5a64..0x0f5a70):
           0x0f5a38: cmp w2, #7 (5f1c0071) -> cmp w2, #9 (5f240071)
           0x0f5a64: jump-table dispatch -> cmp w2, #3; b.ls #0xf5aac; nop; nop
                     (5f0c0071290200541f2003d51f2003d5)
         Routes FrameRate enums 0..3 to DUAL_FRAME (0xf5aac), 5/7/8/9 to SINGLE_FRAME (0xf5a74,
         reading MetaInfo+0xb2/+0x204), and >= 10 (200p/240p) to {NULL, NULL}.
         Enums 4/6 (interlaced) are already excluded by IsColloEnabled.
  - Dropping the old GetLmbMlogRecStatus (0x0c3380) patch avoids +8 KB/frame of 0xf010 overhead
    on slower SD cards; LmbCollo fits inside the stock 0x0c00 (3,072 B) rtmd reservation.

100% volatile RAM-only (paired with W16/W17 gyro120_cp_zv_v1).
"""
import argparse
import hashlib
import json
import os
import struct
from pathlib import Path

EXPECTED_LM_SHA256 = "e45dde41291cf45dd80897e0d9fa03818c1cdc14ae4d466c64f3d48af419e7cd"
EXPECTED_AV_SHA256 = "36b49addab28db7010966b2ac2b89b75a0c99e8a8fa0e33c331f2733d15eb455"

AV_GUARD_OFF = 0x38F868
AV_FIRST = 0x38F000
AV_BYTES = 0x1000

SITES_SPEC = [
    (
        0x0F5A38,
        bytes.fromhex("5f1c0071"),
        bytes.fromhex("5f240071"),
        "xavcsMovieMeta::GetLargeMetaInfoForCollo 0x0f5a38: cmp w2, #7 -> cmp w2, #9 (allow FrameRate enums 8=100p, 9=120p; >=10 stays NULL)",
    ),
    (
        0x0F5A64,
        bytes.fromhex("00486238610000102088208b00001fd6"),
        bytes.fromhex("5f0c0071290200541f2003d51f2003d5"),
        "xavcsMovieMeta::GetLargeMetaInfoForCollo 0x0f5a64: cmp w2, #3; b.ls #0xf5aac; nop; nop (0..3 dual-frame, 5/7/8/9 single-frame)",
    ),
    (
        0x0F6304,
        bytes.fromhex("1ff00071"),
        bytes.fromhex("1fe00171"),
        "xavcsMovieMeta::IsColloEnabled 0x0f6304: cmp w0, #0x3c -> cmp w0, #0x78 (allow up to 120p; interlace and 200p/240p stay off)",
    ),
]

GUARDS_SPEC = [
    (0x0, 16, "ELF64 header guard"),
    (0x0F5A28, 16, "16-byte guard before 0x0f5a38 (GetLargeMetaInfoForCollo entry)"),
    (0x0F5A40, 16, "16-byte guard after 0x0f5a38 (GetLargeMetaInfoForCollo prologue)"),
    (0x0F5A74, 16, "16-byte guard after 0x0f5a64 (SINGLE_FRAME path)"),
    (0x0F62F4, 16, "16-byte guard before 0x0f6304 (IsColloEnabled fps lookup)"),
    (0x0F6308, 16, "16-byte guard after 0x0f6304 (IsColloEnabled return)"),
]

ROOT = Path(__file__).resolve().parents[4]
DESIGN_OUT = ROOT / "windows/tools/modding/designs/gyro120_zv_v1.json"
HEADER_OUT = ROOT / "windows/tools/camera_tests/CT6_memory_read_check/helper/expected_mp_gyro120_zv_v1.h"


def resolve_bin(cli_path, env_var, name, expected_sha, fallbacks):
    candidates = []
    if cli_path:
        candidates.append(Path(cli_path))
    if os.environ.get(env_var):
        candidates.append(Path(os.environ[env_var]))
    if os.environ.get("ZVE1_FW_DIR"):
        fw = Path(os.environ["ZVE1_FW_DIR"])
        candidates.extend([fw / name, *list(fw.rglob(name))])
    candidates.extend(fallbacks)
    for cand in candidates:
        if cand.is_file():
            data = cand.read_bytes()
            sha = hashlib.sha256(data).hexdigest()
            if sha != expected_sha:
                raise SystemExit(f"{name} sha256 mismatch at {cand}: got {sha}, expected {expected_sha}")
            return data
    raise SystemExit(f"ZV-E1 2.02 {name} not found; pass CLI flag or set {env_var} / ZVE1_FW_DIR")


def encode_cmp_w_imm(rn, imm):
    assert 0 <= rn <= 31 and 0 <= imm <= 0xFFF
    return struct.pack("<I", 0x7100001F | (imm << 10) | (rn << 5))


def encode_b_cond(pc, target, cond):
    diff = target - pc
    assert diff % 4 == 0 and -(1 << 20) <= diff < (1 << 20)
    return struct.pack("<I", 0x54000000 | (((diff >> 2) & 0x7FFFF) << 5) | cond)


def build_design(lm, av):
    # Cross-check encodings procedurally
    assert encode_cmp_w_imm(2, 9) == SITES_SPEC[0][2]
    assert encode_cmp_w_imm(2, 3) + encode_b_cond(0x0F5A68, 0x0F5AAC, 9) + struct.pack("<II", 0xD503201F, 0xD503201F) == SITES_SPEC[1][2]
    assert encode_cmp_w_imm(0, 0x78) == SITES_SPEC[2][2]

    covered = []
    sites_out = []
    for off, old, new, what in SITES_SPEC:
        got = lm[off:off + len(old)]
        assert got == old, f"{off:#x}: got {got.hex()}, expected {old.hex()}"
        covered.append((off, off + len(old), f"site {off:#x}"))
        sites_out.append({
            "binary": "libmpr.so",
            "file_off": hex(off),
            "old": old.hex(),
            "new": new.hex(),
            "what": what,
        })

    guards_out = []
    for off, ln, what in GUARDS_SPEC:
        b = lm[off:off + ln]
        for lo, hi, lbl in covered:
            assert not (off < hi and lo < off + ln), f"guard {off:#x} overlaps {lbl}"
        covered.append((off, off + ln, f"guard {off:#x}"))
        guards_out.append({
            "binary": "libmpr.so",
            "file_off": hex(off),
            "bytes": b.hex(),
            "what": what,
        })

    av_guard = av[AV_GUARD_OFF:AV_GUARD_OFF + 16]
    assert struct.unpack("<4I", av_guard) == (0x486, 0x474, 0x477, 0x47A)

    # Verify non-overlap with all other libmpr.so designs
    for dj in sorted((ROOT / "windows/tools/modding/designs").glob("*.json")):
        if dj == DESIGN_OUT:
            continue
        other = json.loads(dj.read_text(encoding="utf8"))
        for p in other.get("patches", []) + other.get("sites", []):
            if p.get("binary") == "libmpr.so":
                a = int(p["file_off"], 16)
                n = len(p["old"]) // 2
                for lo, hi, lbl in covered:
                    if lo == 0:
                        continue
                    assert not (a < hi and lo < a + n), f"overlap with {dj.name} at {a:#x} ({lbl})"
    hevc = ROOT / "contrib/zv-e1/hevc25/hevc25_zv_v1.json"
    if hevc.is_file():
        d = json.loads(hevc.read_text(encoding="utf8"))
        for p in d.get("sites", []) + d.get("guards", []):
            a = int(p["off"], 16)
            n = len(p.get("old", p.get("bytes", ""))) // 2
            for lo, hi, lbl in covered:
                if lo == 0:
                    continue
                assert not (a < hi and lo < a + n), f"overlap with hevc25 at {a:#x} ({lbl})"

    return {
        "design": "gyro120_zv_v1",
        "build": "zve1_202",
        "camera": "ZV-E1, firmware 2.02",
        "kind": "main_proc",
        "title": "4K 100p/120p Gyroflow Metadata (enable LmbCollo up to 120p in libmpr.so; pair with gyro120_cp_zv_v1 W16/W17)",
        "artifact_sha256": {
            "libmpr.so": EXPECTED_LM_SHA256,
            "av-cam.bin": EXPECTED_AV_SHA256,
        },
        "generated_by": "windows/tools/modding/zve1/gen_zv_gyro120.py",
        "status": "OFFLINE-EMULATED ONLY — pending live 4K 100p clip verification",
        "av_guards": [
            {"file_off": hex(AV_GUARD_OFF), "bytes": av_guard.hex(), "what": "read-only av-cam.bin identity guard"},
        ],
        "sites": sites_out,
        "guards": guards_out,
        "restore": "put back with W20/W17 (gyro-120p-putback), or cold boot (battery out for 10 seconds)",
    }


def render_header(design):
    hx = lambda b: ", ".join("0x%02x" % x for x in b.ljust(16, b"\0"))
    row = lambda a, kind, old, new: "    { 0x%x, %d, %d, { %s }, { %s } }," % (a, len(old), kind, hx(old), hx(new))
    av_rows = [(int(g["file_off"], 16), 0, bytes.fromhex(g["bytes"]), b"") for g in design["av_guards"]]
    lm_rows = [(int(g["file_off"], 16), 0, bytes.fromhex(g["bytes"]), b"") for g in design["guards"]]
    lm_rows += [(int(s["file_off"], 16), 1, bytes.fromhex(s["old"]), bytes.fromhex(s["new"])) for s in design["sites"]]
    lm_rows.sort()
    out = [
        "/* Generated by windows/tools/modding/zve1/gen_zv_gyro120.py from modding/designs/gyro120_zv_v1.json (ZV-E1 2.02). Do not edit. */",
        "/* av-cam.bin %s..., libmpr.so %s... (2.02). kind 1: a site; kind 0: a guard (read-only). */" % (EXPECTED_AV_SHA256[:16], EXPECTED_LM_SHA256[:16]),
        '#define MP_DESIGN "gyro120_zv_v1"',
        "#define MP_AV_FIRST 0x%xUL" % AV_FIRST,
        "#define MP_AV_BYTES 0x%xUL" % AV_BYTES,
        "struct mp_site { u32 off; u8 len; u8 kind; u8 stock[16]; u8 changed[16]; };",
        "static const struct mp_site mp_av[] = {",
    ]
    out += [row(*r) for r in av_rows]
    out += ["};", "static const struct mp_site mp_lm[] = {"]
    out += [row(*r) for r in lm_rows]
    out += ["};"]
    return "\n".join(out) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--libmpr", help="path to unpacked ZV-E1 2.02 libmpr.so")
    ap.add_argument("--avcam", help="path to unpacked ZV-E1 2.02 av-cam.bin")
    args = ap.parse_args()
    lm = resolve_bin(args.libmpr, "ZVE1_LIBMPR", "libmpr.so", EXPECTED_LM_SHA256,
                     [ROOT / "windows/work/extracted/zve1_202/0700_part_image/dev/nflasha15/lib/libmpr.so"])
    av = resolve_bin(args.avcam, "ZVE1_AVCAM", "av-cam.bin", EXPECTED_AV_SHA256,
                     [ROOT / "windows/work/extracted/zve1_202/0700_part_image/dev/nflasha8/av-cam.bin"])
    design = build_design(lm, av)
    DESIGN_OUT.write_bytes((json.dumps(design, indent=1) + "\n").encode("utf8"))
    HEADER_OUT.write_bytes(render_header(design).encode("utf8"))
    print(f"Wrote {DESIGN_OUT.relative_to(ROOT)} and {HEADER_OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
