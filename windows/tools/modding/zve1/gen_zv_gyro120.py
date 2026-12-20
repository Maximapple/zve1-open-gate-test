# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
"""Build the ZV-E1 2.02 4K 100p/120p Gyroflow metadata (`gyro120_zv_v1`) design and C header.

  python -B windows/tools/modding/zve1/gen_zv_gyro120.py [--libmpr PATH] [--avcam PATH]

Binary-proven against ZV-E1 2.02 libmpr.so (SHA-256 e45dde41291cf45d...):
  - mpr::GetLmbMlogRecStatus (0x0c320c, size 0x17c) sets LmbMlogRecStatus = 1 (enabling
    LmbMlog gyroscope/accelerometer/imager/lens KLV logging) for 1 <= fps <= 120 when:
      * DeviceType == 9 (CFexpress Type A — absent on ZV-E1), OR
      * DeviceType == 3 && FileSystemType == 4 (exFAT) && speed > 80 (V90), OR
      * fps <= 60 (0x3c).
  - At 0x0c337c..0x0c3384:
      0x0c337c: cmp  w0, #0x3c
      0x0c3380: b.ls #0xc3350   (89feff54 -> f4ffff17: b #0xc3350)
      0x0c3384: b    #0xc3288
  - Changing only 0x0c3380 from `b.ls #0xc3350` to `b #0xc3350` keeps:
      * 1 <= fps <= 120 and captureFps <= 120 and captureType != 2 checks intact,
      * DeviceType == 3 (SD) / DeviceType == 9 check intact,
      * proxy metadata gate (*out2 = 0 when proxy != 0) intact.
  - Note: per-frame rtmd reservation grows from 0xc00 (3,072 B) to 0x2c00 (11,264 B)
    (+8,192 B/frame, ~983 KB/s at 120p). Slow SD cards (V30/V60) may hit write stalls.

100% volatile RAM-only (OFFLINE-EMULATED ONLY — not yet tested on physical hardware).
"""
import argparse
import hashlib
import json
import os
import struct
from pathlib import Path

EXPECTED_LM_SHA256 = "e45dde41291cf45dd80897e0d9fa03818c1cdc14ae4d466c64f3d48af419e7cd"
EXPECTED_AV_SHA256 = "36b49addab28db7010966b2ac2b89b75a0c99e8a8fa0e33c331f2733d15eb455"

SITE_OFF = 0x0C3380
TARGET_OFF = 0x0C3350
AV_GUARD_OFF = 0x38F868
AV_FIRST = 0x38F000
AV_BYTES = 0x1000

ROOT = Path(__file__).resolve().parents[4]
DESIGN_OUT = ROOT / "windows/tools/modding/designs/gyro120_zv_v1.json"
HEADER_OUT = ROOT / "windows/tools/camera_tests/CT6_memory_read_check/helper/expected_mp_gyro120_zv_v1.h"


def encode_b(pc, target):
    diff = target - pc
    assert diff % 4 == 0 and -(1 << 27) <= diff < (1 << 27)
    return struct.pack("<I", 0x14000000 | ((diff >> 2) & 0x03FFFFFF))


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


def build_design(lm, av):
    old = lm[SITE_OFF:SITE_OFF + 4]
    new = encode_b(SITE_OFF, TARGET_OFF)
    assert old == bytes.fromhex("89feff54"), f"{SITE_OFF:#x}: got {old.hex()}, expected 89feff54 (b.ls #0xc3350)"
    assert new == bytes.fromhex("f4ffff17"), f"unexpected branch encoding {new.hex()}"

    av_guard = av[AV_GUARD_OFF:AV_GUARD_OFF + 16]
    assert struct.unpack("<4I", av_guard) == (0x486, 0x474, 0x477, 0x47A)

    lm_guards = [
        (0x0, lm[:16], "ELF64 header guard"),
        (SITE_OFF - 16, lm[SITE_OFF - 16:SITE_OFF], "16-byte guard before 0x0c3380 (SD exFAT>80 check + cmp w0, #0x3c)"),
        (SITE_OFF + 4, lm[SITE_OFF + 4:SITE_OFF + 20], "16-byte guard after 0x0c3380 (b #0xc3288 + next function prologue)"),
    ]

    span_lo, span_hi = SITE_OFF - 16, SITE_OFF + 20
    for dj in sorted((ROOT / "windows/tools/modding/designs").glob("*.json")):
        if dj == DESIGN_OUT:
            continue
        other = json.loads(dj.read_text(encoding="utf8"))
        for p in other.get("patches", []) + other.get("sites", []):
            if p.get("binary") == "libmpr.so":
                a = int(p["file_off"], 16)
                n = len(p["old"]) // 2
                assert not (a < span_hi and span_lo < a + n), f"overlap with {dj.name} at {a:#x}"
    hevc = ROOT / "contrib/zv-e1/hevc25/hevc25_zv_v1.json"
    if hevc.is_file():
        d = json.loads(hevc.read_text(encoding="utf8"))
        for p in d.get("sites", []) + d.get("guards", []):
            a = int(p["off"], 16)
            n = len(p.get("old", p.get("bytes", ""))) // 2
            assert not (a < span_hi and span_lo < a + n), f"overlap with hevc25 at {a:#x}"

    return {
        "design": "gyro120_zv_v1",
        "build": "zve1_202",
        "camera": "ZV-E1, firmware 2.02",
        "kind": "main_proc",
        "title": "4K 100p/120p Gyroflow Metadata (relax SD card speed/exFAT fps<=60 cap in mpr::GetLmbMlogRecStatus)",
        "artifact_sha256": {
            "libmpr.so": EXPECTED_LM_SHA256,
            "av-cam.bin": EXPECTED_AV_SHA256,
        },
        "generated_by": "windows/tools/modding/zve1/gen_zv_gyro120.py",
        "status": "OFFLINE-EMULATED ONLY — not yet tested on physical hardware",
        "av_guards": [
            {"file_off": hex(AV_GUARD_OFF), "bytes": av_guard.hex(), "what": "read-only av-cam.bin identity guard"},
        ],
        "sites": [
            {
                "binary": "libmpr.so",
                "file_off": hex(SITE_OFF),
                "old": old.hex(),
                "new": new.hex(),
                "what": "mpr::GetLmbMlogRecStatus 0x0c3380: b.ls #0xc3350 (fps <= 60) -> b #0xc3350 (allow 1 <= fps <= 120 on SD cards)",
            }
        ],
        "guards": [
            {"binary": "libmpr.so", "file_off": hex(a), "bytes": b.hex(), "what": w}
            for a, b, w in lm_guards
        ],
        "restore": "put back with W20 (gyro-120p-putback), or cold boot (battery out for 10 seconds)",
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
