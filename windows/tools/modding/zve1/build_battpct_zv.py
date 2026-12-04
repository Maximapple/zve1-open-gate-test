#!/usr/bin/env python3
"""Generate battpct_zv_v1 design JSON and PB_H C header for ZV-E1 2.02.

Unlocks battery percentage display and skips repeated non-InfoLITHIUM caution
popups (#0x430) for third-party / unauthenticated batteries by patching the 12
local NG-dependent percentage suppression checks and 4 accepted-caution reads
in appFw.so PT_LOAD[0] (volatile RAM only, offline-emulated only).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
DESIGN_OUT = ROOT / "windows/tools/modding/designs/battpct_zv_v1.json"
HEADER_OUT = ROOT / "windows/tools/camera_tests/CT6_memory_read_check/helper/expected_pb_battpct_zv_v1.h"

APPFW_SHA256 = "88146fa5f5844b45de9f20ab5f1750aa6e821e10658af37f88ce7d4d76a833f8"

# 16 sites in appFw.so PT_LOAD[0] (file offset == virtual address):
# - 12 percentage display sites (translator_battery_using, translator_battery_sub,
#   translator_battery_total_amount): force NG flag read -> mov wN, #0
# - 4 accepted-caution #0x430 read sites (after bl #0x28aa678): force -> mov wN, #1
PATCHES = [
    # Using / secondary / total-amount percentage display (translator_battery_*)
    ("PCT-using-1", 0x02453FE4, "75804639", "15008052", "translator_battery_using::translate", "percentage_display: ldrb w21, [x3, #0x1a0] -> mov w21, #0"),
    ("PCT-using-2", 0x02454074, "95224139", "15008052", "translator_battery_using::translate", "percentage_display: ldrb w21, [x20, #0x48] -> mov w21, #0"),
    ("PCT-sub-1", 0x024543A0, "76804639", "16008052", "translator_battery_sub::translate", "percentage_display: ldrb w22, [x3, #0x1a0] -> mov w22, #0"),
    ("PCT-sub-2", 0x0245440C, "76204139", "16008052", "translator_battery_sub::translate", "percentage_display: ldrb w22, [x3, #0x48] -> mov w22, #0"),
    ("PCT-tot-1", 0x0245484C, "80224139", "00008052", "translator_battery_total_amount::translate", "percentage_display: ldrb w0, [x20, #0x48] -> mov w0, #0"),
    ("PCT-tot-2", 0x02454854, "80c24239", "00008052", "translator_battery_total_amount::translate", "percentage_display: ldrb w0, [x20, #0xb0] -> mov w0, #0"),
    ("PCT-tot-3", 0x02454870, "80224139", "00008052", "translator_battery_total_amount::translate", "percentage_display: ldrb w0, [x20, #0x48] -> mov w0, #0"),
    ("PCT-tot-4", 0x02454878, "81c24239", "01008052", "translator_battery_total_amount::translate", "percentage_display: ldrb w1, [x20, #0xb0] -> mov w1, #0"),
    ("PCT-tot-5", 0x02454948, "80224139", "00008052", "translator_battery_total_amount::translate", "percentage_display: ldrb w0, [x20, #0x48] -> mov w0, #0"),
    ("PCT-tot-6", 0x024549AC, "80224139", "00008052", "translator_battery_total_amount::translate", "percentage_display: ldrb w0, [x20, #0x48] -> mov w0, #0"),
    ("PCT-tot-7", 0x02454B1C, "80224139", "00008052", "translator_battery_total_amount::translate", "percentage_display: ldrb w0, [x20, #0x48] -> mov w0, #0"),
    ("PCT-tot-8", 0x02454B2C, "80c24239", "00008052", "translator_battery_total_amount::translate", "percentage_display: ldrb w0, [x20, #0xb0] -> mov w0, #0"),
    # Caution #0x430 acceptance reads (after bl #0x28aa678)
    ("CTN-using", 0x01C4D1B4, "00004039", "20008052", "0x1c4d188", "using battery caution: ldrb w0, [x0] -> mov w0, #1"),
    ("CTN-sub", 0x01C4D228, "00004039", "20008052", "0x1c4d1fc", "secondary battery caution: ldrb w0, [x0] -> mov w0, #1"),
    ("CTN-start-A", 0x02145B20, "1b004039", "3b008052", "0x2145b00", "startup caution path A: ldrb w27, [x0] -> mov w27, #1"),
    ("CTN-start-B", 0x02145F50, "1a004039", "3a008052", "0x2145f34", "startup caution path B: ldrb w26, [x0] -> mov w26, #1"),
]

# Verification guards in appFw.so PT_LOAD[0] (strictly non-overlapping with PATCHES):
GUARDS = [
    (0x0000000, 16, bytes.fromhex("7f454c46020101030000000000000000"), "ELF64 header magic"),
    (0x1C4D190, 16, bytes.fromhex("f35301a9b3830091f40300aae00313aa"), "using battery caution pre-site guard"),
    (0x1C4D204, 16, bytes.fromhex("f35301a9b3830091f40300aae00313aa"), "secondary battery caution pre-site guard"),
    (0x2145B04, 16, bytes.fromhex("1fd3319453de1d941b0040397b010034"), "startup caution path A pre-site guard"),
    (0x2145F34, 16, bytes.fromhex("13d2319447dd1d941a0040391a010034"), "startup caution path B pre-site guard"),
    (0x2453FD4, 16, bytes.fromhex("e1040054607841b9e0030035605841b9"), "translator_battery_using pre-site guard"),
    (0x2454838, 16, bytes.fromhex("816a40b90000010b604a00b980008052"), "translator_battery_total_amount pre-site guard"),
]


def verify_layout_and_binary(appfw_path: Path | None) -> None:
    for go, gl, _, note in GUARDS:
        for pid, off, *_ in PATCHES:
            if go < off + 4 and off < go + gl:
                raise SystemExit(f"Guard 0x{go:x} ({note}) overlaps patch {pid} 0x{off:x}")
    if appfw_path is None:
        return
    raw = appfw_path.read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    if sha != APPFW_SHA256:
        raise SystemExit(f"appFw.so SHA-256 mismatch: got {sha}, expected {APPFW_SHA256}")
    for off, length, expected, note in GUARDS:
        actual = raw[off:off + length]
        if actual != expected:
            raise SystemExit(f"Guard mismatch at 0x{off:x} ({note}): got {actual.hex()}, expected {expected.hex()}")
    for pid, off, old_h, _, _, _ in PATCHES:
        old_b = bytes.fromhex(old_h)
        actual = raw[off:off + len(old_b)]
        if actual != old_b:
            raise SystemExit(f"Site mismatch at 0x{off:x} ({pid}): got {actual.hex()}, expected {old_h}")


def fmt_c_bytes(data: bytes) -> str:
    padded = list(data) + [0] * (16 - len(data))
    return "{ " + ", ".join(f"0x{b:02x}" for b in padded) + " }"


def write_outputs() -> None:
    design = {
        "schema_version": 1,
        "design": "battpct_zv_v1",
        "build": "zve1_202",
        "camera": "ZV-E1, firmware 2.02",
        "title": "Non-InfoLITHIUM battery percentage and caution bypass (volatile RAM)",
        "status": "offline-emulated only, not yet tested on physical hardware",
        "scope": "Local NG-dependent percentage suppression and four accepted-caution #0x430 reads only. No authentication, charging, temperature or shutdown patch.",
        "target_library": "appFw.so",
        "persistent_writes": False,
        "artifact_sha256": {
            "appFw.so": APPFW_SHA256,
        },
        "patches": [
            {
                "id": pid,
                "binary": "appFw.so",
                "kind": "code",
                "function": fn,
                "file_off": f"0x{off:x}",
                "va": f"0x{off:x}",
                "length": 4,
                "old": old_h,
                "new": new_h,
                "note": note,
            }
            for pid, off, old_h, new_h, fn, note in PATCHES
        ],
        "guards": [
            {
                "binary": "appFw.so",
                "file_off": f"0x{off:x}",
                "va": f"0x{off:x}",
                "length": length,
                "bytes": expected.hex(),
                "note": note,
            }
            for off, length, expected, note in GUARDS
        ],
    }
    DESIGN_OUT.parent.mkdir(parents=True, exist_ok=True)
    DESIGN_OUT.write_text(json.dumps(design, indent=1) + "\n", encoding="utf8")

    s0_entries = [
        f'    {{ 0x{off:x}, {length}, 0, {fmt_c_bytes(expected)}, {fmt_c_bytes(b"")} }}, /* {note} */'
        for off, length, expected, note in GUARDS
    ]
    for pid, off, old_h, new_h, _, _ in PATCHES:
        old_b = bytes.fromhex(old_h)
        new_b = bytes.fromhex(new_h)
        s0_entries.append(
            f"    {{ 0x{off:x}, {len(old_b)}, 1, {fmt_c_bytes(old_b)}, {fmt_c_bytes(new_b)} }}, /* {pid} */"
        )

    header = "\n".join([
        "/* Generated by windows/tools/modding/zve1/build_battpct_zv.py. Do not edit. */",
        f"/* appFw.so {APPFW_SHA256[:16]}... (ZV-E1, firmware 2.02). */",
        '#define PB_DESIGN "battpct_zv_v1"',
        '#define PB_LIB "appFw.so"',
        f"#define PB_N_S0 {len(s0_entries)}",
        "#define PB_N_DS 0",
        "#define PB_N_PTR 0",
        "#define PB_N_TREE 0",
        "#define PB_BLOCK_BYTES 0",
        "#define PB_MAX 32",
        "static const struct pb_site pb_s0[PB_N_S0] = {",
        *s0_entries,
        "};",
        "static const struct pb_site pb_ds[1] = { { 0 } };",
        "static const u32 pb_ds_foff[1] = { 0 };",
        "static const struct pb_ptr pb_ptr[1] = { { 0 } };",
        "static const struct pb_treev pb_trees[1] = { { 0 } };",
        "static const u8 pb_block[1] = { 0 };",
        "",
    ])
    HEADER_OUT.write_text(header, encoding="utf8")


def main() -> int:
    ap = argparse.ArgumentParser(description="Build battpct_zv_v1 design JSON and PB_H header.")
    ap.add_argument("--appfw", type=Path, default=None, help="Optional unpacked ZV-E1 2.02 appFw.so path for byte verification")
    args = ap.parse_args()

    appfw_path = args.appfw or (Path(os.environ["ZVE1_APPFW"]) if os.environ.get("ZVE1_APPFW") else None)
    verify_layout_and_binary(appfw_path)
    write_outputs()
    print(f"Wrote {DESIGN_OUT.relative_to(ROOT)} and {HEADER_OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
