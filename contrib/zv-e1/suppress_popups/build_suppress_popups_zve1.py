#!/usr/bin/env python3
"""Generate hs10bit_zve1_v1 and ntscpal_zve1_v1 design JSONs, PB_H headers, and libJit_zv_{HS,NP}{36,37,38}.so for ZV-E1 2.02.

Implements Erlla Method 13 as two independent 100% volatile RAM-only appFw.so step sets:
  1. hs10bit_zve1_v1 (26 sites, 104 bytes): suppresses XAVC HS 4:2:2 10bit playback environment caution
     0x42a -> 0x48b (CAUTION_ID_NO_CAUTION_DISPLAY) across File Format caller (0x1bf0b80), 12 caution
     getters (0x1d69c18..0x1d6a13c), and 13 .data.rel.ro option rows. Takes effect immediately in RAM.
  2. ntscpal_zve1_v1 (2 sites, 8 bytes): skips "Running on NTSC." (0x353) / "Running on PAL." (0x35b) modal
     checks in rep_boot_controller::init. Applies to warm standby/resume cycles only (not cold boot).

Zero flash, NAND, Backup.bin, or sdboot-loader writes.
OFFLINE-EMULATED ONLY — not yet tested on physical hardware.

Usage:
  python build_suppress_popups_zve1.py [--appfw PATH] [--compile]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
CT6 = ROOT / "windows/tools/camera_tests/CT6_memory_read_check"
S3 = CT6 / "helper_zv"
DESIGNS_DIR = ROOT / "windows/tools/modding/designs"
PB_C = HERE / "suppress_popups_pb.c"

APPFW_SHA256 = "88146fa5f5844b45de9f20ab5f1750aa6e821e10658af37f88ce7d4d76a833f8"
SEG1_VA_START = 0x04B0A8F8
SEG1_FOFF_START = 0x04AFA8F8
SEG1_DELTA = SEG1_VA_START - SEG1_FOFF_START


def va_to_foff(va: int) -> int:
    return va if va < SEG1_VA_START else va - SEG1_DELTA


NTSCPAL_PATCHES = [
    ("NTSCPAL-boot-1", 0x02145CFC, "95050034", "2c000014", "rep_boot_controller::init", "cbz w21, #0x2145dac -> b #0x2145dac (skip NTSC/PAL modal 1)"),
    ("NTSCPAL-boot-2", 0x021461D8, "55040034", "22000014", "rep_boot_controller::init", "cbz w21, #0x2146260 -> b #0x2146260 (skip NTSC/PAL modal 2)"),
]

NTSCPAL_GUARDS = [
    (0x00000000, 16, "7f454c46020101030000000000000000", "ELF64 header magic"),
    (0x02145CEC, 16, "bf801d94150040b9e00313aaa5d13194", "rep_boot_controller::init NTSC/PAL site 1 pre-guard"),
    (0x02145D00, 16, "f80400341f070071e0040054b4d200d0", "rep_boot_controller::init NTSC/PAL site 1 post-guard"),
    (0x021461C8, 16, "887f1d94150040b9e00313aa6ed03194", "rep_boot_controller::init NTSC/PAL site 2 pre-guard"),
    (0x021461DC, 16, "780300341f070071a0030054b4d200b0", "rep_boot_controller::init NTSC/PAL site 2 post-guard"),
]

HS10BIT_OPTION_ROW_VAS = (
    0x05584E6C, 0x05584FDC, 0x0559001C, 0x0559018C, 0x05599F44, 0x0559A0B4,
    0x055A360C, 0x055A377C, 0x055AAA3C, 0x055B05E4, 0x055B0754, 0x055B809C,
    0x055B820C,
)

HS10BIT_PATCHES = [
    ("HS10-fmt-branch", 0x01BF0B80, "e1050037", "2f000014", "FileFormatSelect", "tbnz w1, #0, #0x1bf0c3c -> b #0x1bf0c3c (skip 0x42a push)"),
    ("HS10-get-1",  0x01D69C18, "41858052", "61918052", "caution_getter_1",  "mov w1, #0x42a -> mov w1, #0x48b"),
    ("HS10-get-2",  0x01D69D58, "54858052", "74918052", "caution_getter_2",  "mov w20, #0x42a -> mov w20, #0x48b"),
    ("HS10-get-3",  0x01D69E54, "54858052", "74918052", "caution_getter_3",  "mov w20, #0x42a -> mov w20, #0x48b"),
    ("HS10-get-4",  0x01D69E90, "40858052", "60918052", "caution_getter_4",  "mov w0, #0x42a -> mov w0, #0x48b"),
    ("HS10-get-5",  0x01D69EDC, "40858052", "60918052", "caution_getter_5",  "mov w0, #0x42a -> mov w0, #0x48b"),
    ("HS10-get-6",  0x01D69F2C, "40858052", "60918052", "caution_getter_6",  "mov w0, #0x42a -> mov w0, #0x48b"),
    ("HS10-get-7",  0x01D69F7C, "40858052", "60918052", "caution_getter_7",  "mov w0, #0x42a -> mov w0, #0x48b"),
    ("HS10-get-8",  0x01D69FB8, "41858052", "61918052", "caution_getter_8",  "mov w1, #0x42a -> mov w1, #0x48b"),
    ("HS10-get-9",  0x01D6A004, "40858052", "60918052", "caution_getter_9",  "mov w0, #0x42a -> mov w0, #0x48b"),
    ("HS10-get-10", 0x01D6A0B0, "40858052", "60918052", "caution_getter_10", "mov w0, #0x42a -> mov w0, #0x48b"),
    ("HS10-get-11", 0x01D6A100, "40858052", "60918052", "caution_getter_11", "mov w0, #0x42a -> mov w0, #0x48b"),
    ("HS10-get-12", 0x01D6A13C, "41858052", "61918052", "caution_getter_12", "mov w1, #0x42a -> mov w1, #0x48b"),
    *[
        (f"HS10-opt-{idx}", va, "2a040000", "8b040000", "option_row_table", "option-row caution_id 0x42a -> 0x48b (.data.rel.ro)")
        for idx, va in enumerate(HS10BIT_OPTION_ROW_VAS, 1)
    ],
]

HS10BIT_GUARDS = [
    (0x00000000, 16, "7f454c46020101030000000000000000", "ELF64 header magic"),
    (0x01BF0B70, 16, "a11480d20108a0f22124d79ae10321aa", "File Format hs10bit pre-guard"),
    (0x01BF0B84, 16, "40858052b3c20591b7030191a04300b9", "File Format hs10bit post-guard"),
    (0x01D69C08, 16, "e00313aa947e0051df4141949f060071", "caution getter 1 pre-guard"),
    (0x01D69D48, 16, "e00313aa904141949f12007100578052", "caution getter 2 pre-guard"),
    (0x01D69E44, 16, "bf1a007160000054bf32007181f8ff54", "caution getter 3 pre-guard"),
    (0x01D69E80, 16, "737e0051424141947f06007101578052", "caution getter 4 pre-guard"),
    (0x01D69ECC, 16, "737e00512f4141947f06007101578052", "caution getter 5 pre-guard"),
    (0x01D69F1C, 16, "800000547f4200716091805241000054", "caution getter 6 pre-guard"),
    (0x01D69F6C, 16, "800000547f5e00716091805241000054", "caution getter 7 pre-guard"),
    (0x01D69FA8, 16, "140040b9e00313aaf74041949f120071", "caution getter 8 pre-guard"),
    (0x01D69FF4, 16, "e00313aae54041949f02007101898052", "caution getter 9 pre-guard"),
    (0x01D6A0A0, 16, "800000547f4200716091805241000054", "caution getter 10 pre-guard"),
    (0x01D6A0F0, 16, "800000547f5e00716091805241000054", "caution getter 11 pre-guard"),
    (0x01D6A12C, 16, "140040b9e00313aa964041949f120071", "caution getter 12 pre-guard"),
    (0x05584E5C, 16, "bfa40002ffffffffad850002ffffffff", "option-row 1 pre-guard (.data.rel.ro)"),
    (0x05584FCC, 16, "d8a40002ffffffffc6850002ffffffff", "option-row 2 pre-guard (.data.rel.ro)"),
    (0x0559000C, 16, "bfa40002ffffffffad850002ffffffff", "option-row 3 pre-guard (.data.rel.ro)"),
    (0x0559017C, 16, "d8a40002ffffffffc6850002ffffffff", "option-row 4 pre-guard (.data.rel.ro)"),
    (0x05599F34, 16, "c9a40002ffffffffb8850002ffffffff", "option-row 5 pre-guard (.data.rel.ro)"),
    (0x0559A0A4, 16, "bfa40002ffffffffad850002ffffffff", "option-row 6 pre-guard (.data.rel.ro)"),
    (0x055A35FC, 16, "c9a40002ffffffffb8850002ffffffff", "option-row 7 pre-guard (.data.rel.ro)"),
    (0x055A376C, 16, "bfa40002ffffffffad850002ffffffff", "option-row 8 pre-guard (.data.rel.ro)"),
    (0x055AAA2C, 16, "cfa40002ffffffffbe850002ffffffff", "option-row 9 pre-guard (.data.rel.ro)"),
    (0x055B05D4, 16, "bfa40002ffffffffad850002ffffffff", "option-row 10 pre-guard (.data.rel.ro)"),
    (0x055B0744, 16, "d8a40002ffffffffc6850002ffffffff", "option-row 11 pre-guard (.data.rel.ro)"),
    (0x055B808C, 16, "c9a40002ffffffffb8850002ffffffff", "option-row 12 pre-guard (.data.rel.ro)"),
    (0x055B81FC, 16, "bfa40002ffffffffad850002ffffffff", "option-row 13 pre-guard (.data.rel.ro)"),
]

SPECS = {
    "hs10bit_zve1_v1": {
        "title": "Suppress XAVC HS 4:2:2 10bit caution popup (0x42a -> 0x48b, volatile RAM)",
        "timing_note": "Takes effect immediately in RAM; cold boot restores stock.",
        "caution_ids": {"hs10bit": "0x42a", "no_caution": "0x48b"},
        "prefix": "HS",
        "patches": HS10BIT_PATCHES,
        "guards": HS10BIT_GUARDS,
    },
    "ntscpal_zve1_v1": {
        "title": "Suppress NTSC/PAL boot modal popups (0x353/0x35b, volatile RAM, warm resume only)",
        "timing_note": "Applies to warm standby/resume cycles only (not cold boot).",
        "caution_ids": {"ntsc": "0x353", "pal": "0x35b"},
        "prefix": "NP",
        "patches": NTSCPAL_PATCHES,
        "guards": NTSCPAL_GUARDS,
    },
}


def fmt_c_bytes(data: bytes) -> str:
    padded = list(data) + [0] * (16 - len(data))
    return "{ " + ", ".join(f"0x{b:02x}" for b in padded) + " }"


def verify_layout_and_binary(design_name: str, appfw_path: Path | None) -> None:
    spec = SPECS[design_name]
    covered: set[int] = set()
    for pid, va, old_hex, new_hex, _, _ in spec["patches"]:
        foff = va_to_foff(va)
        assert len(old_hex) == 8 and len(new_hex) == 8 and old_hex != new_hex, pid
        for b in range(foff, foff + 4):
            assert b not in covered, f"{design_name}: overlapping patch byte at foff 0x{b:x}"
            covered.add(b)
    for va, ln, exp_hex, note in spec["guards"]:
        foff = va_to_foff(va)
        assert 1 <= ln <= 16 and len(bytes.fromhex(exp_hex)) == ln, note
        for b in range(foff, foff + ln):
            assert b not in covered, f"{design_name}: guard {note} overlaps patch at foff 0x{b:x}"

    if appfw_path is None:
        return
    raw = appfw_path.read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    if sha != APPFW_SHA256:
        raise SystemExit(f"appFw.so SHA-256 mismatch: got {sha}, expected {APPFW_SHA256}")
    for va, ln, exp_hex, note in spec["guards"]:
        foff = va_to_foff(va)
        if raw[foff:foff + ln] != bytes.fromhex(exp_hex):
            raise SystemExit(f"{design_name} guard mismatch at va=0x{va:x} foff=0x{foff:x} ({note})")
    for pid, va, old_hex, _, _, _ in spec["patches"]:
        foff = va_to_foff(va)
        if raw[foff:foff + 4] != bytes.fromhex(old_hex):
            raise SystemExit(f"{design_name} site mismatch at va=0x{va:x} foff=0x{foff:x} ({pid})")


def write_design(design_name: str) -> str:
    spec = SPECS[design_name]
    design = {
        "schema_version": 1,
        "design": design_name,
        "build": "zv_202",
        "camera": "ZV-E1, firmware 2.02",
        "title": spec["title"],
        "status": "OFFLINE-EMULATED ONLY — not yet tested on physical hardware",
        "timing_note": spec["timing_note"],
        "target_library": "appFw.so",
        "persistent_writes": False,
        "caution_ids": spec["caution_ids"],
        "artifact_sha256": {"appFw.so": APPFW_SHA256},
        "patches": [
            {
                "id": pid,
                "binary": "appFw.so",
                "kind": "code" if va < SEG1_VA_START else "data.rel.ro",
                "function": fn,
                "file_off": f"0x{va_to_foff(va):x}",
                "va": f"0x{va:x}",
                "old": old_hex,
                "new": new_hex,
                "code": va < SEG1_VA_START,
                "note": note,
            }
            for pid, va, old_hex, new_hex, fn, note in spec["patches"]
        ],
        "guards": [
            {
                "binary": "appFw.so",
                "file_off": f"0x{va_to_foff(va):x}",
                "va": f"0x{va:x}",
                "len": ln,
                "expected": exp_hex,
                "note": note,
            }
            for va, ln, exp_hex, note in spec["guards"]
        ],
    }
    txt = json.dumps(design, indent=1) + "\n"
    (DESIGNS_DIR / f"{design_name}.json").write_text(txt, encoding="utf8")
    (HERE / f"{design_name}.json").write_text(txt, encoding="utf8")
    build_id = hashlib.sha256(txt.encode("utf8")).hexdigest()[:32]

    s0_entries = [
        f"    {{ 0x{va:x}, {ln}, 0, {fmt_c_bytes(bytes.fromhex(exp_hex))}, {{ 0 }} }}, /* guard: {note} */"
        for va, ln, exp_hex, note in spec["guards"] if va < SEG1_VA_START
    ] + [
        f"    {{ 0x{va:x}, 4, 1, {fmt_c_bytes(bytes.fromhex(old_hex))}, {fmt_c_bytes(bytes.fromhex(new_hex))} }}, /* {pid} */"
        for pid, va, old_hex, new_hex, _, _ in spec["patches"] if va < SEG1_VA_START
    ]
    ds_items = [
        (va, ln, 0, exp_hex, "00" * ln, f"guard: {note}")
        for va, ln, exp_hex, note in spec["guards"] if va >= SEG1_VA_START
    ] + [
        (va, 4, 1, old_hex, new_hex, pid)
        for pid, va, old_hex, new_hex, _, _ in spec["patches"] if va >= SEG1_VA_START
    ]
    ds_entries = [
        f"    {{ 0x{va:x}, {ln}, {kind}, {fmt_c_bytes(bytes.fromhex(old_h))}, {fmt_c_bytes(bytes.fromhex(new_h))} }}, /* {note} */"
        for va, ln, kind, old_h, new_h, note in ds_items
    ]
    ds_foffs = [f"    0x{va_to_foff(va):x}, /* 0x{va:x} */" for va, *_ in ds_items]
    pb_max = max(64, len(s0_entries) + 8, len(ds_entries) + 8)
    hdr = "\n".join([
        "/* Generated by contrib/zv-e1/suppress_popups/build_suppress_popups_zve1.py. Do not edit. */",
        f"/* appFw.so {APPFW_SHA256[:16]}... (ZV-E1, firmware 2.02). */",
        f'#define PB_DESIGN "{design_name}"',
        '#define PB_LIB "appFw.so"',
        f'#define PB_BUILD_ID "{build_id}"',
        f"#define PB_N_S0 {len(s0_entries)}",
        f"#define PB_N_DS {len(ds_entries)}",
        "#define PB_N_PTR 0",
        "#define PB_N_TREE 0",
        "#define PB_BLOCK_BYTES 0",
        f"#define PB_MAX {pb_max}",
        "static const struct pb_site pb_s0[PB_N_S0] = {",
        *s0_entries,
        "};",
        *(
            ["static const struct pb_site pb_ds[PB_N_DS] = {", *ds_entries, "};",
             "static const u32 pb_ds_foff[PB_N_DS] = {", *ds_foffs, "};"]
            if ds_entries else
            ["static const struct pb_site pb_ds[1] = { { 0 } };", "static const u32 pb_ds_foff[1] = { 0 };"]
        ),
        "static const struct pb_ptr pb_ptr[1] = { { 0 } };",
        "static const struct pb_treev pb_trees[1] = { { 0 } };",
        "static const u8 pb_block[1] = { 0 };",
        "",
    ])
    (HERE / f"expected_pb_{design_name}.h").write_text(hdr, encoding="utf8")
    return build_id


def compile_libs(design_name: str, build_id: str) -> None:
    prefix = SPECS[design_name]["prefix"]
    base_flags = [
        sys.executable, "-m", "ziglang", "cc", "-target", "aarch64-linux-gnu",
        "-std=gnu11", "-O1", "-Wall", "-Wextra", "-Werror", "-fPIC", "-shared",
        "-nostdlib", "-ffreestanding", "-fno-stack-protector", "-fno-builtin",
        "-fno-asynchronous-unwind-tables", "-Wl,-soname,libJit.so",
        "-Wl,--no-undefined", "-Wl,-z,now", "-g0", "-s", "-Wl,-z,max-page-size=4096",
    ]
    for lvl in (36, 37, 38):
        out_so = S3 / f"libJit_zv_{prefix}{lvl}.so"
        subprocess.run(
            base_flags + [
                f"-DLEVEL={lvl}",
                f'-DPB_H="expected_pb_{design_name}.h"',
                f'-DPB_BUILD_ID="{build_id}"',
                "-I", str(HERE),
                str(PB_C),
                "-o", str(out_so),
            ],
            check=True,
        )
        sha = hashlib.sha256(out_so.read_bytes()).hexdigest()
        print(f"{prefix}{lvl} size={out_so.stat().st_size} sha={sha}")


def main() -> int:
    ap = argparse.ArgumentParser(description="Build hs10bit_zve1_v1 and ntscpal_zve1_v1 designs and .so helpers.")
    ap.add_argument("--appfw", type=Path, default=None, help="Optional ZV-E1 2.02 appFw.so path for verification")
    ap.add_argument("--compile", action="store_true", help="Compile libJit_zv_{HS,NP}{36,37,38}.so via ziglang")
    args = ap.parse_args()

    appfw_path = args.appfw or (Path(os.environ["ZVE1_APPFW"]) if os.environ.get("ZVE1_APPFW") else None)
    for design_name in SPECS:
        verify_layout_and_binary(design_name, appfw_path)
        build_id = write_design(design_name)
        print(f"wrote {design_name} build_id={build_id}")
        if args.compile:
            compile_libs(design_name, build_id)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
