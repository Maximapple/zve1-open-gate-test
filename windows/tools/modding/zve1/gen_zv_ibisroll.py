"""Build the ZV-E1 2.02 4-Axis Anamorphic IBIS Roll Lock design (`ibisroll_zv_v1`) and its C header.

  python -B windows/tools/modding/zve1/gen_zv_ibisroll.py [--cpapp PATH]

Clean-room verified against ZV-E1 2.02 cpapp-b.bin (load base 0x108000):
  - 0x00aa0306..0x00aa03e6 dispatches Pitch/Yaw optical IBIS (0x00a8447e -> 0x00a83fd4) when [0x0194ebb0+4] == 5,
    and Roll IBIS (0x00a9bb8a -> b.w 0x00a9c22c) when [0x0194ebb0+0x10] == 5.
  - 0x00a9c22c is the Roll IBIS filter/integrator: at 0x00a9c23a it calls 0x00aa2830 ([0x016771d0+0x24]) and
    branches via `beq #0xa9c300` (5ed0) at 0x00a9c240. Replacing 5ed0 with `nop` (00bf) sends every call through
    the reset path (0x00a9c242..0x00a9c2fc), zeroing 0x01a06670 (Roll X), 0x01a06674 (Roll angle), and
    0x0194b868..0x0194b890 (Roll filter state), then returning cleanly via `b.w #0xa9cb60`.
  - 0x00a9cd60 (get_roll_xy -> 0x01677328+0x1c/0x1e via 0x00aa29f8) reads 0x01a06670 (ldrh r2,[r2] at 0x00a9cd68)
    and 0x01a06672 (ldrh r0,[r0] at 0x00a9cd74). Patching them to `movs r2,#0` (0022) and `movs r0,#0` (0020)
    guarantees (0, 0) even if 0x01a06672 held a residual pre-apply value.
  - 0x00a9cd7a (get_roll_angle_1) and 0x00a9cd88 (get_roll_angle_2) both execute `ldrsh.w r0,[r0]` (b0f90000)
    from 0x01a06674. Replacing those with `mov.w r0,#0` (4ff00000) at 0x00a9cd80 (+2) and 0x00a9cd90 locks all
    Roll angle consumers to 0 while leaving Pitch/Yaw and X/Y 4-axis stabilization untouched.

100% volatile RAM-only (offline-emulated only, not yet tested on physical hardware).
"""
import argparse
import hashlib
import json
import os
from pathlib import Path

BASE = 0x108000
EXPECTED_CPAPP_SHA256 = "8e1ee4c48ee1c94c9edd6fe71f6633b7ba689d71ca4998feb1a421bf7b49de2a"

ROOT = Path(__file__).resolve().parents[4]
DEFAULT_CPAPP = Path.home() / ".paradev/zve1fw/out/firmware.tar_unpacked/0700_part_image/dev/nflasha8_unpacked/cpapp-b.bin"
DESIGN_OUT = ROOT / "windows/tools/modding/designs/ibisroll_zv_v1.json"
HEADER_OUT = ROOT / "windows/tools/camera_tests/CT6_memory_read_check/helper/expected_words_ibisroll_zv_v1.h"

SITES_SPEC = [
    (0x00A9C240, "5ed046f2", "00bf46f2",
     "0x00a9c240: beq #0xa9c300 (5ed0) -> nop (00bf); force Roll IBIS filter to run its reset block"),
    (0x00A9CD68, "12880280", "00220280",
     "0x00a9cd68: ldrh r2,[r2] (1288) -> movs r2,#0 (0022) in get_roll_xy (0x01a06670)"),
    (0x00A9CD74, "00880880", "00200880",
     "0x00a9cd74: ldrh r0,[r0] (0088) -> movs r0,#0 (0020) in get_roll_xy (0x01a06672)"),
    (0x00A9CD80, "a010b0f9", "a0104ff0",
     "0x00a9cd82: ldrsh.w r0,[r0] (b0f90000) -> mov.w r0,#0 (4ff00000) in get_roll_angle_1 (aligned word at 0x00a9cd80)"),
    (0x00A9CD90, "b0f90000", "4ff00000",
     "0x00a9cd90: ldrsh.w r0,[r0] (b0f90000) -> mov.w r0,#0 (4ff00000) in get_roll_angle_2 (0x01a06674)"),
]

GUARDS_SPEC = [
    (0x00A9C230, 16, "16-byte prologue guard before 0x00a9c240 (push.w/sub/mov/bl 0xaa2830/cmp r0,#0)"),
    (0x00A9C244, 16, "16-byte reset-block guard after 0x00a9c240 (zeroes 0x01a06670 and 0x0194b878)"),
    (0x00A9CD58, 16, "16-byte guard before 0x00a9cd68 (0x00a9cd58..0x00a9cd68)"),
    (0x00A9CD6C, 8, "8-byte guard between 0x00a9cd68 and 0x00a9cd74 (movw/movt 0x01a06672)"),
    (0x00A9CD78, 8, "8-byte guard between 0x00a9cd74 and 0x00a9cd80 (bx lr; movw/movt 0x01a06674)"),
    (0x00A9CD84, 12, "12-byte guard between 0x00a9cd80 and 0x00a9cd90 (bx lr; movw/movt 0x01a06674)"),
    (0x00A9CD94, 16, "16-byte epilogue guard after 0x00a9cd90 (0x00a9cd94..0x00a9cda4)"),
]


def resolve_cpapp(cli_path):
    cand = Path(cli_path) if cli_path else Path(os.environ.get("ZVE1_CPAPP", str(DEFAULT_CPAPP)))
    if not cand.is_file():
        raise SystemExit(f"cpapp-b.bin not found at {cand}; pass --cpapp or set ZVE1_CPAPP")
    data = cand.read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    if sha != EXPECTED_CPAPP_SHA256:
        raise SystemExit(f"cpapp-b.bin sha256 mismatch: got {sha}, expected {EXPECTED_CPAPP_SHA256}")
    return data


def build_design(cpapp):
    sites = []
    for addr, old_hex, new_hex, what in SITES_SPEC:
        old = bytes.fromhex(old_hex)
        new = bytes.fromhex(new_hex)
        assert addr % 4 == 0 and (addr & 63) <= 60
        assert len(old) == len(new) == 4 and old != new
        actual = cpapp[addr - BASE:addr - BASE + 4]
        assert actual == old, f"{addr:#x}: cpapp has {actual.hex()}, expected {old_hex}"
        sites.append({"ram_address": hex(addr), "old": old_hex, "new": new_hex, "what": what})

    guards = []
    for addr, length, what in GUARDS_SPEC:
        assert 0 < length <= 16
        b = cpapp[addr - BASE:addr - BASE + length]
        for s_addr, _, _, _ in SITES_SPEC:
            assert not (addr < s_addr + 4 and s_addr < addr + length), f"guard {addr:#x} overlaps site {s_addr:#x}"
        guards.append({"ram_address": hex(addr), "bytes": b.hex(), "what": what})

    return {
        "design": "ibisroll_zv_v1",
        "build": "zve1_202",
        "camera": "ZV-E1, firmware 2.02",
        "kind": "ram_words",
        "title": "4-Axis Anamorphic IBIS Roll Lock (disable Roll axis compensation, preserve Pitch/Yaw/X/Y)",
        "artifact_sha256": EXPECTED_CPAPP_SHA256,
        "generated_by": "windows/tools/modding/zve1/gen_zv_ibisroll.py",
        "status": "offline-emulated only, not yet tested on physical hardware",
        "sites": sites,
        "guards": guards,
        "restore": "put back all 5 words to stock (r17 / ibisroll-putback), or cold boot (battery out for 10 seconds)",
    }


def render_header(design):
    hx = lambda b: ", ".join("0x%02x" % x for x in b)
    sites = [(int(s["ram_address"], 16), bytes.fromhex(s["old"]), bytes.fromhex(s["new"])) for s in design["sites"]]
    guards = [(int(g["ram_address"], 16), bytes.fromhex(g["bytes"])) for g in design["guards"]]
    out = [
        "/* Generated by windows/tools/modding/zve1/gen_zv_ibisroll.py from modding/designs/ibisroll_zv_v1.json (ZV-E1 2.02). Do not edit. */",
        "/* Words of the coprocessor's RAM tables (cpapp-b.bin 2.02): %d site(s), %d guard(s). */" % (len(sites), len(guards)),
        '#define WORDS_DESIGN "ibisroll_zv_v1"',
        "struct ram_word { u32 address; u8 stock[4]; u8 changed[4]; };",
        "static const struct ram_word ram_words[] = {",
    ]
    out += ["    { 0x%x, { %s }, { %s } }," % (a, hx(o), hx(n)) for a, o, n in sites]
    out += [
        "};",
        "/* bytes beside the sites that must be as listed before anything is written */",
        "struct ram_guard { u32 address; u32 len; u8 bytes[16]; };",
        "static const struct ram_guard ram_guards[] = {",
    ]
    out += ["    { 0x%x, %d, { %s } }," % (a, len(b), hx(b + b"\0" * (16 - len(b)))) for a, b in guards]
    out += ["};"]
    return "\n".join(out) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cpapp", help="path to unpacked ZV-E1 2.02 cpapp-b.bin")
    args = ap.parse_args()
    cpapp = resolve_cpapp(args.cpapp)
    design = build_design(cpapp)
    DESIGN_OUT.write_bytes((json.dumps(design, indent=1) + "\n").encode("utf8"))
    HEADER_OUT.write_bytes(render_header(design).encode("utf8"))
    print(f"Wrote {DESIGN_OUT.relative_to(ROOT)} and {HEADER_OUT.relative_to(ROOT)} ({len(design['sites'])} sites, {len(design['guards'])} guards)")


if __name__ == "__main__":
    main()
