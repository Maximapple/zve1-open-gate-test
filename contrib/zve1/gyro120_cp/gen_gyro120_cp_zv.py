#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
"""Generate gyro120_cp_zv_v1 design JSON, WORDS_H header, and W16/W17 .so helpers for ZV-E1 2.02.

Volatile DMA RAM only: NOPs the `cbnz r0, #0xb1d46c` branch on [0x019aff4c + 1] inside
IsColloProducerEnabled (0x00b1d3f6, all 6 callers Collo-only), leaving [0x019aff4c + 1]
itself untouched so IBIS/SteadyShot (0xb1ec64, 0xb1f156) is completely unaffected.

Paired with libmpr.so gyro120_zv_v1 (W19/W20) for 4K 100p/120p LmbCollo gyro metadata.
Zero flash writes.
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
HELPER_DIR = ROOT / "windows/tools/camera_tests/CT6_memory_read_check/helper_zv"
DESIGN_OUT = ROOT / "windows/tools/modding/designs/gyro120_cp_zv_v1.json"
CONTRIB_DESIGN_OUT = HERE / "gyro120_cp_zv_v1.json"
HEADER_OUT = HERE / "expected_words_gyro120_cp_zv_v1.h"

BASE = 0x108000
EXPECTED_CPAPP_SHA256 = "8e1ee4c48ee1c94c9edd6fe71f6633b7ba689d71ca4998feb1a421bf7b49de2a"

SITES_SPEC = [
    (
        0x00B1D460,
        "607818b9",
        "607800bf",
        "0xb1d460 (IsColloProducerEnabled 0xb1d3f6): keep ldrb r0, [r4, #1] (6078), replace cbnz r0, #0xb1d46c (18b9) -> nop (00bf); single aligned 4-byte write, leaves [0x019aff4c+1] untouched for IBIS",
    ),
]

GUARDS_SPEC = [
    (0x00B1D44E, 16, "4df28331207ac0f2a511097808430006", "16B guard: IsColloProducerEnabled flag check head (cl_off=14..30)"),
    (0x00B1D464, 16, "a07a08b9e07a08b10020b0bd217b0020", "16B guard: IsColloProducerEnabled remaining flag checks (cl_off=36..52)"),
    (0x00B1D474, 12, "19b9e17b002908bf0120b0bd", "12B guard: IsColloProducerEnabled return tail (cl_off=52..64)"),
]


def verify_layout_and_binary(cp_path: Path | None) -> None:
    covered = set()
    for addr, old_hex, new_hex, _ in SITES_SPEC:
        assert addr % 4 == 0, f"unaligned site {addr:#x}"
        assert (addr & 63) <= 60, f"site crosses cache line: {addr:#x}"
        assert len(old_hex) == 8 and len(new_hex) == 8 and old_hex != new_hex
        for b in range(addr, addr + 4):
            assert b not in covered
            covered.add(b)
    for addr, ln, exp_hex, _ in GUARDS_SPEC:
        assert len(exp_hex) == ln * 2 and 1 <= ln <= 16
        assert (addr & 63) + ln <= 64, f"guard crosses cache line: {addr:#x} len={ln}"
        for b in range(addr, addr + ln):
            assert b not in covered, f"guard overlaps site at {b:#x}"

    if cp_path is None:
        return
    raw = cp_path.read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    if sha != EXPECTED_CPAPP_SHA256:
        raise SystemExit(f"cpapp-b.bin SHA-256 mismatch: got {sha}, expected {EXPECTED_CPAPP_SHA256}")
    for addr, old_hex, _, _ in SITES_SPEC:
        got = raw[addr - BASE:addr - BASE + 4].hex()
        if got != old_hex:
            raise SystemExit(f"Site mismatch at {addr:#x}: got {got}, expected {old_hex}")
    for addr, ln, exp_hex, note in GUARDS_SPEC:
        got = raw[addr - BASE:addr - BASE + ln].hex()
        if got != exp_hex:
            raise SystemExit(f"Guard mismatch at {addr:#x} ({note}): got {got}, expected {exp_hex}")


def hx4(b: bytes) -> str:
    return ", ".join(f"0x{x:02x}" for x in b)


def hx16(b: bytes) -> str:
    padded = list(b) + [0] * (16 - len(b))
    return ", ".join(f"0x{x:02x}" for x in padded)


def write_outputs() -> None:
    design = {
        "schema_version": 1,
        "design": "gyro120_cp_zv_v1",
        "build": "zve1_202",
        "camera": "ZV-E1, firmware 2.02",
        "title": "4K 100p/120p LmbCollo gyro producer gate bypass (IsColloProducerEnabled 0xb1d460; volatile CP RAM only; pair with gyro120_zv_v1 W19/W20)",
        "kind": "ram_words",
        "status": "OFFLINE-EMULATED ONLY — pending live 4K 100p clip verification",
        "artifact": "cpapp-b.bin, RAM only (load base 0x108000)",
        "cpapp_sha256": EXPECTED_CPAPP_SHA256,
        "persistent_writes": False,
        "sites": [
            {
                "ram_address": f"0x{addr:x}",
                "file_off": f"0x{addr - BASE:x}",
                "len": 4,
                "old": old_hex,
                "new": new_hex,
                "note": note,
            }
            for addr, old_hex, new_hex, note in SITES_SPEC
        ],
        "guards": [
            {
                "ram_address": f"0x{addr:x}",
                "file_off": f"0x{addr - BASE:x}",
                "len": ln,
                "bytes": exp_hex,
                "note": note,
            }
            for addr, ln, exp_hex, note in GUARDS_SPEC
        ],
        "summary": {
            "sites": len(SITES_SPEC),
            "bytes": len(SITES_SPEC) * 4,
            "function_va": "0xb1d3f6",
            "flag_va": "0x19aff4d",
            "callers": 6,
        },
        "restore": "put back with W17 (gyro-120p-putback, after W20), or cold boot (battery out for 10 seconds)",
    }
    txt = json.dumps(design, indent=1) + "\n"
    DESIGN_OUT.write_text(txt, encoding="utf8")
    CONTRIB_DESIGN_OUT.write_text(txt, encoding="utf8")

    lines = [
        "/* Generated by contrib/zve1/gyro120_cp/gen_gyro120_cp_zv.py. Do not edit. */",
        f"/* cpapp-b.bin {EXPECTED_CPAPP_SHA256[:16]}... (ZV-E1, firmware 2.02, load base 0x108000). */",
        '#define WORDS_DESIGN "gyro120_cp_zv_v1"',
        "struct ram_word { u32 address; u8 stock[4]; u8 changed[4]; };",
        "static const struct ram_word ram_words[] = {",
    ]
    for addr, old_hex, new_hex, note in SITES_SPEC:
        lines.append(
            f"    {{ 0x{addr:x}, {{ {hx4(bytes.fromhex(old_hex))} }}, {{ {hx4(bytes.fromhex(new_hex))} }} }}, /* {note} */"
        )
    lines += [
        "};",
        "struct ram_guard { u32 address; u32 len; u8 bytes[16]; };",
        "static const struct ram_guard ram_guards[] = {",
    ]
    for addr, ln, exp_hex, note in GUARDS_SPEC:
        lines.append(
            f"    {{ 0x{addr:x}, {ln}, {{ {hx16(bytes.fromhex(exp_hex))} }} }}, /* {note} */"
        )
    lines.append("};")
    HEADER_OUT.write_text("\n".join(lines) + "\n", encoding="ascii")


def compile_libs(readcheck_c: Path, sen_so: Path) -> None:
    HELPER_DIR.mkdir(parents=True, exist_ok=True)
    base_flags = [
        sys.executable, "-m", "ziglang", "cc", "-target", "aarch64-linux-gnu",
        "-std=gnu11", "-O1", "-Wall", "-Wextra", "-Werror", "-fPIC", "-shared",
        "-nostdlib", "-ffreestanding", "-fno-stack-protector", "-fno-builtin",
        "-fno-asynchronous-unwind-tables", "-Wl,-soname,libJit.so",
        "-Wl,--no-undefined", "-Wl,-z,now", "-g0", "-s", "-Wl,-z,max-page-size=4096",
    ]
    for lvl in (16, 17):
        out_so = HELPER_DIR / f"libJit_zv_W{lvl + 10}.so"
        subprocess.run(
            base_flags + [
                f"-DLEVEL={lvl}",
                '-DWORDS_H="expected_words_gyro120_cp_zv_v1.h"',
                "-I", str(HERE),
                str(readcheck_c),
                str(sen_so),
                "-o", str(out_so),
            ],
            check=True,
        )
        sha = hashlib.sha256(out_so.read_bytes()).hexdigest()
        print(f"{sha} {out_so.stat().st_size} {out_so.name}")


def main() -> int:
    ap = argparse.ArgumentParser(description="Build gyro120_cp_zv_v1 design JSON, WORDS_H header, and W16/W17 .so helpers.")
    ap.add_argument("--cpapp", type=Path, default=None, help="Optional unpacked ZV-E1 2.02 cpapp-b.bin path")
    ap.add_argument("--sencore", type=Path, default=None, help="Path to unpacked libsencore.so when compiling")
    ap.add_argument("--readcheck", type=Path, default=None, help="Path to readcheck.c when compiling")
    ap.add_argument("--compile", action="store_true", help="Compile W16/W17 .so helpers")
    args = ap.parse_args()

    cp_path = args.cpapp or (Path(os.environ["ZVE1_CPAPP_B"]) if os.environ.get("ZVE1_CPAPP_B") else None)
    verify_layout_and_binary(cp_path)
    write_outputs()
    print(f"Wrote {DESIGN_OUT.relative_to(ROOT)} and {HEADER_OUT.relative_to(ROOT)}")
    if args.compile:
        default_rc = ROOT / "windows/tools/camera_tests/CT6_memory_read_check/helper/readcheck.c"
        rc = args.readcheck or (Path(os.environ["ZVE1_READCHECK_C"]) if os.environ.get("ZVE1_READCHECK_C") else default_rc)
        sen = args.sencore or (Path(os.environ["ZVE1_LIBSENCORE"]) if os.environ.get("ZVE1_LIBSENCORE") else None)
        if not sen or not sen.is_file():
            raise SystemExit("Pass --sencore /path/to/libsencore.so (or set ZVE1_LIBSENCORE) when compiling")
        compile_libs(rc, sen)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
