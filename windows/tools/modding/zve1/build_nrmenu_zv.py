#!/usr/bin/env python3
"""Build nrmenu_zv_v1 design JSON and expected_pb_nrmenu_zv_v1.h for ZV-E1 2.02.

RAM-only native menu item ('Video NR' on leaf 0x550d900 / group 1014 -> Setup > Display Option
and Custom Key > Shooting group 0x3abc204 gid=0x03 slot 5, rows 3100..3104)
+ appFw.so 2560-height 4K playback classifier bypass.
Offline-emulated only, not yet tested on physical hardware.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

from elftools.elf.elffile import ELFFile

ROOT = Path(__file__).resolve().parents[4]
SRC = ROOT / "windows/tools/modding/zve1/nr_menu.c"
DSQ_DESIGN = ROOT / "windows/tools/modding/designs/dsqmenu_zv_v1.json"
DESIGN_OUT = ROOT / "windows/tools/modding/designs/nrmenu_zv_v1.json"
HEADER_OUT = ROOT / "windows/tools/camera_tests/CT6_memory_read_check/helper/expected_pb_nrmenu_zv_v1.h"

APPFW_SHA256 = "88146fa5f5844b45de9f20ab5f1750aa6e821e10658af37f88ce7d4d76a833f8"
RW_DELTA = 0x10000

# Forbidden addresses/strings that must never appear inside PB_BLOCK:
FORBIDDEN_U32 = (0x01D4E804, 0x01D61B60)  # stock 0x7c5 setter & commit
FORBIDDEN_STRINGS = (b"/dev/pcidma", b"/setting/mode", b"ld.so.preload")

# seg0 (PT_LOAD[0], file_off == VA) guards:
S0_GUARDS = [
    (0x0000000, 16, bytes.fromhex("7f454c46020101030000000000000000"), "ELF64 header magic"),
    (0x3AB7550, 4, bytes.fromhex("06000000"), "custom-key table tab count (6)"),
    (0x3ABC204, 8, bytes.fromhex("0300000074600002"), "custom-key table group 0x03 header"),
    (0x2518810, 16, bytes.fromhex("c0035fd600e001511fdc1f71e0879f1a"), "playback 4K height classifier guard"),
    (0x2D0F1B8, 16, bytes.fromhex("5fbc2171e3df81522080437a20008052"), "playback resolution classify pre-guard"),
    (0x2D0F1DC, 16, bytes.fromhex("00080011c0035fd660008052c0035fd6"), "playback resolution classify post-guard"),
]

# seg0 patches: Custom Key group 0x03 (Shooting) free slot 5 (data index 0x3f7 -> group 1014) + 6 playback 4K height sites
S0_PATCHES = [
    (0x3ABC760, "00000000", "f7030000", "custom-key group 0x03 slot 5: data index 0x3f7 (Video NR)"),
    (0x3ABC81A, "0000000000000000000000000000", "0101000000010101000000010000", "custom-key group 0x03 slot 5 column-13 key types"),
    (0x3ABC20C, "05000000", "06000000", "custom-key group 0x03 item count 5 -> 6"),
    # 3840x2560 height acceptance in appFw.so playback UI (complements P29/P30 avdec32)
    (0x2518824, "1fc02171", "00c02151", "playback height 2160..2560 check: sub w0, w0, #0x870"),
    (0x2518828, "e0179f1a", "1f400671", "playback height 2160..2560 check: cmp w0, #0x190"),
    (0x251882C, "c0035fd6", "fcffff17", "playback height 2160..2560 check: b 0x251881c"),
    (0x2518830, "00c42151", "00042851", "playback height >2560 bucket: sub w0, w0, #0xa01"),
    (0x2D0F1CC, "5fc02171", "5f002871", "classify resolution 2160..2560 cmp w2, #0xa00"),
    (0x2D0F1D4, "2000407a", "2090407a", "classify resolution 2160..2560 ccmp ls"),
]

# seg1 (PT_LOAD[1], file_off = VA - 0x10000): leaf 0x550d900 + rows 3100..3104
DS_GUARDS = [
    (0x550D960, 8, bytes.fromhex("ffffffffc5070000"), "leaf 1015 +0x60 setting 0x7c5 guard"),
    (0x54C71E0, 8, bytes.fromhex("00000000c5070000"), "row 3100 value 0 & setting 0x7c5 guard"),
    (0x54C7298, 8, bytes.fromhex("01000000c5070000"), "row 3101 value 1 & setting 0x7c5 guard"),
    (0x54C7350, 8, bytes.fromhex("02000000c5070000"), "row 3102 value 2 & setting 0x7c5 guard"),
    (0x54C7408, 8, bytes.fromhex("03000000c5070000"), "row 3103 value 3 & setting 0x7c5 guard"),
    (0x54C74C0, 8, bytes.fromhex("04000000c5070000"), "row 3104 value 4 & setting 0x7c5 guard"),
]

DS_PATCHES = [
    # rows 3100..3104 col-13 shown flag (+0x36)
    (0x54C71B6, "0000", "0100", "row 3100 +0x36 col-13 flag 0 -> 1"),
    (0x54C726E, "0000", "0100", "row 3101 +0x36 col-13 flag 0 -> 1"),
    (0x54C7326, "0000", "0100", "row 3102 +0x36 col-13 flag 0 -> 1"),
    (0x54C73DE, "0000", "0100", "row 3103 +0x36 col-13 flag 0 -> 1"),
    (0x54C7496, "0000", "0100", "row 3104 +0x36 col-13 flag 0 -> 1"),
    # leaf 1015 (+0x18 press/release events from unused donor leaf 0x550d9c0, +0x24 key screen, +0x46 col-13, +0x54 count 7->5)
    (0x550D918, "0100002001000020", "7000160271001602", "leaf 1015 press/release events 0x2160070/0x2160071"),
    (0x550D924, "8b040000", "c5000000", "leaf 1015 key selector screen 0x48b -> 0xc5"),
    (0x550D946, "0000", "0100", "leaf 1015 +0x46 col-13 flag 0 -> 1"),
    (0x550D954, "07000000", "05000000", "leaf 1015 row count 7 -> 5"),
]

# M-label slots in seg1 (kind = 2; written in RAM by label_make() on first menu open, restored to file bytes on putback)
DS_LABELS = [
    (0x550D900, "db631c02", "leaf 1015 +0x0 (text) -> Video NR"),
    (0x550D90C, "cc631c02", "leaf 1015 +0xc (help) -> Video NR"),
    (0x54C7184, "d0631c02", "row 3100 +0x4 (text) -> Stock NR"),
    (0x54C718C, "ce631c02", "row 3100 +0xc (help) -> Stock NR"),
    (0x54C723C, "d2631c02", "row 3101 +0x4 (text) -> NR Off"),
    (0x54C7244, "ce631c02", "row 3101 +0xc (help) -> NR Off"),
    (0x54C72F4, "d4631c02", "row 3102 +0x4 (text) -> NR+LIM Off"),
    (0x54C72FC, "ce631c02", "row 3102 +0xc (help) -> NR+LIM Off"),
    (0x54C73AC, "d6631c02", "row 3103 +0x4 (text) -> 3DNR Off"),
    (0x54C73B4, "ce631c02", "row 3103 +0xc (help) -> 3DNR Off"),
    (0x54C7464, "d8631c02", "row 3104 +0x4 (text) -> Spatial Off"),
    (0x54C746C, "ce631c02", "row 3104 +0xc (help) -> Spatial Off"),
]

# Callback pointers in seg1: (va, old_target_in_appfw, sym_name, note)
PTR_SPECS = [
    (0x550D978, 0x01CE138C, "nr_get", "leaf 1015 +0x78 getter"),
    (0x550D980, 0x01D4E804, "nr_set", "leaf 1015 +0x80 setter"),
    (0x550D988, 0x01D61B60, "nr_commit", "leaf 1015 +0x88 commit"),
    (0x550D9A8, 0x01CE11CC, "nr_avail", "leaf 1015 +0xa8 availability"),
    (0x54C7218, 0x01CE1354, "nr_avail", "row 3100 +0x98 inhibit"),
    (0x54C72D0, 0x01CE131C, "nr_avail", "row 3101 +0x98 inhibit"),
    (0x54C7388, 0x01CE12E4, "nr_avail", "row 3102 +0x98 inhibit"),
    (0x54C7440, 0x01CE12AC, "nr_avail", "row 3103 +0x98 inhibit"),
    (0x54C74F8, 0x01CE1274, "nr_avail", "row 3104 +0x98 inhibit"),
]

# event_container (0x75ca3d8): remap unused donor 0x550d9c0 events 0x2160070 / 0x2160071 from 1001 -> 1014
TREES = [
    (0x75CA3D8, 0x2160070, 1001, 1014, "event->group: press 0x2160070 -> Video NR group 1014"),
    (0x75CA3D8, 0x2160071, 1001, 1014, "event->group: release 0x2160071 -> Video NR group 1014"),
]


def compile_block() -> tuple[bytes, dict[str, int]]:
    zig = [sys.executable, "-m", "ziglang"]
    lds = (
        "ENTRY(nr_get)\nSECTIONS {\n  . = 0;\n  .text : { *(.text.0hdr) *(.text*) *(.rodata*) }\n"
        "  /DISCARD/ : { *(.comment) *(.note*) *(.eh_frame*) *(.data*) *(.bss*) *(.got*) }\n}\n"
    )
    cflags = [
        "-target", "aarch64-linux-gnu", "-Oz", "-ffreestanding", "-fno-builtin", "-fno-stack-protector",
        "-fPIE", "-fno-plt", "-ffixed-x18", "-mgeneral-regs-only", "-fno-asynchronous-unwind-tables",
        "-ffunction-sections", "-Wall", "-Wextra", "-Werror",
    ]
    def build_once(offs: dict[str, int]) -> tuple[bytes, dict[str, int]]:
        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            src = tdp / "nr_menu.c"
            src.write_bytes(SRC.read_bytes())
            (tdp / "link.ld").write_text(lds, encoding="ascii")
            obj, elf = tdp / "m.o", tdp / "m.elf"
            defs = [
                f"-DNR_E_AVAIL={offs['nr_avail']}u",
                f"-DNR_E_GET={offs['nr_get']}u",
                f"-DNR_E_SET={offs['nr_set']}u",
                f"-DNR_E_COMMIT={offs['nr_commit']}u",
                f"-DNR_E_COND={offs['nr_cond']}u",
            ]
            subprocess.run(zig + ["cc"] + cflags + defs + ["-c", str(src), "-o", str(obj)], check=True)
            subprocess.run(zig + ["cc", "-target", "aarch64-linux-gnu", "-nostdlib", "-static", "-Wl,-T," + str(tdp / "link.ld"), str(obj), "-o", str(elf)], check=True)
            ef = ELFFile(io.BytesIO(elf.read_bytes()))
            text = ef.get_section_by_name(".text")
            assert text["sh_addr"] == 0
            bad = [s.name for s in ef.iter_sections() if s.name.startswith(".rela") or s.name in (".got", ".data", ".bss", ".dynamic")]
            assert not bad, f"Unexpected sections in block: {bad}"
            sym = {s.name: s["st_value"] for s in ef.get_section_by_name(".symtab").iter_symbols() if s.name}
            return text.data(), sym

    _, s1 = build_once({k: 0 for k in ("nr_avail", "nr_get", "nr_set", "nr_commit", "nr_cond")})
    blob, sym = build_once(s1)
    assert all(sym[k] == s1[k] for k in ("nr_avail", "nr_get", "nr_set", "nr_commit", "nr_cond"))
    for fu in FORBIDDEN_U32:
        if struct.pack("<I", fu) in blob:
            raise SystemExit(f"Forbidden Sony callback 0x{fu:x} found inside compiled block")
    for fs in FORBIDDEN_STRINGS:
        if fs in blob:
            raise SystemExit(f"Forbidden string {fs!r} found inside compiled block")
    return blob, sym


def verify_disjoint_from_dsqmenu() -> None:
    if not DSQ_DESIGN.is_file():
        return
    dsq = json.loads(DSQ_DESIGN.read_text(encoding="utf8"))
    dsq_ranges = []
    for key in ("patches", "label_slots"):
        for item in dsq.get(key, []):
            off = int(item["file_off"], 16)
            ln = len(bytes.fromhex(item["old"])) if isinstance(item["old"], str) else int(item.get("length", 4))
            dsq_ranges.append((off, off + ln, item.get("va")))
    for ptr in dsq.get("pointers", []):
        off = int(ptr["file_off"], 16)
        dsq_ranges.append((off, off + 8, ptr.get("va")))
    dsq_trees = {(t["container"], t["key"]) for t in dsq.get("trees", [])}

    ours = (
        [(va, va + len(bytes.fromhex(o)), hex(va)) for va, o, _, _ in S0_PATCHES]
        + [(va - RW_DELTA, va - RW_DELTA + len(bytes.fromhex(o)), hex(va)) for va, o, _, _ in DS_PATCHES]
        + [(va - RW_DELTA, va - RW_DELTA + 4, hex(va)) for va, _, _ in DS_LABELS]
        + [(va - RW_DELTA, va - RW_DELTA + 8, hex(va)) for va, *_ in PTR_SPECS]
    )
    for os_, oe, ova in ours:
        for ds, de, dva in dsq_ranges:
            if os_ < de and ds < oe:
                raise SystemExit(f"Range overlap between nrmenu {ova} and dsqmenu {dva}")
    for cva, key, *_ in TREES:
        if (hex(cva), key) in dsq_trees:
            raise SystemExit(f"Tree key collision with dsqmenu: {hex(cva)} key={key}")


def verify_against_appfw(appfw_path: Path | None) -> None:
    # Internal non-overlap between guards and patches
    s0_patch_ranges = [(va, va + len(bytes.fromhex(o)), n) for va, o, _, n in S0_PATCHES]
    for go, gl, _, gn in S0_GUARDS:
        for po, pe, pn in s0_patch_ranges:
            if go < pe and po < go + gl:
                raise SystemExit(f"seg0 guard {go:#x} ({gn}) overlaps {pn}")
    ds_patch_ranges = (
        [(va, va + len(bytes.fromhex(o)), n) for va, o, _, n in DS_PATCHES]
        + [(va, va + 4, n) for va, _, n in DS_LABELS]
        + [(va, va + 8, n) for va, *_, n in PTR_SPECS]
    )
    for go, gl, _, gn in DS_GUARDS:
        for po, pe, pn in ds_patch_ranges:
            if go < pe and po < go + gl:
                raise SystemExit(f"seg1 guard {go:#x} ({gn}) overlaps {pn}")
    if appfw_path is None:
        return
    raw = appfw_path.read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    if sha != APPFW_SHA256:
        raise SystemExit(f"appFw.so SHA-256 mismatch: got {sha}, expected {APPFW_SHA256}")
    ef = ELFFile(io.BytesIO(raw))
    rels = {}
    for rel in ef.get_section_by_name(".rela.dyn").iter_relocations():
        if rel["r_info_type"] == 1027:
            rels[rel["r_offset"]] = rel["r_addend"]
    for off, length, expected, note in S0_GUARDS:
        if raw[off:off + length] != expected:
            raise SystemExit(f"seg0 guard mismatch at {off:#x} ({note})")
    for va, old_h, _, note in S0_PATCHES:
        ob = bytes.fromhex(old_h)
        if raw[va:va + len(ob)] != ob:
            raise SystemExit(f"seg0 site mismatch at {va:#x} ({note})")
    for va, length, expected, note in DS_GUARDS:
        fo = va - RW_DELTA
        if raw[fo:fo + length] != expected:
            raise SystemExit(f"seg1 guard mismatch at {va:#x} ({note})")
    for va, old_h, _, note in DS_PATCHES:
        fo, ob = va - RW_DELTA, bytes.fromhex(old_h)
        if raw[fo:fo + len(ob)] != ob:
            raise SystemExit(f"seg1 site mismatch at {va:#x} ({note})")
    for va, old_h, note in DS_LABELS:
        fo, ob = va - RW_DELTA, bytes.fromhex(old_h)
        if raw[fo:fo + len(ob)] != ob:
            raise SystemExit(f"label mismatch at {va:#x} ({note})")
    for va, old_t, _, note in PTR_SPECS:
        got = rels.get(va)
        if got != old_t:
            raise SystemExit(f"ptr reloc mismatch at {va:#x} ({note}): got {got}, expected {old_t:#x}")


def fmt16(b: bytes) -> str:
    arr = list(b) + [0] * (16 - len(b))
    return "{ " + ", ".join(f"0x{x:02x}" for x in arr) + " }"


def write_outputs(blob: bytes, sym: dict[str, int]) -> None:
    design = {
        "schema_version": 1,
        "design": "nrmenu_zv_v1",
        "build": "zve1_202",
        "camera": "ZV-E1, firmware 2.02",
        "title": "RAM-only Video NR native menu + Custom Key + 2560p playback classifier (volatile RAM)",
        "status": "offline-emulated only, not yet tested on physical hardware",
        "target_library": "appFw.so",
        "persistent_writes": False,
        "rw_delta": f"0x{RW_DELTA:x}",
        "artifact_sha256": {"appFw.so": APPFW_SHA256},
        "block": {
            "bytes": len(blob),
            "sha256": hashlib.sha256(blob).hexdigest(),
            "entries": {k: f"0x{sym[k]:x}" for k in ("nr_avail", "nr_get", "nr_set", "nr_commit", "nr_cond")},
            "image": blob.hex(),
        },
        "s0_guards": [{"va": f"0x{o:x}", "file_off": f"0x{o:x}", "len": l, "bytes": b.hex(), "note": n} for o, l, b, n in S0_GUARDS],
        "s0_patches": [{"va": f"0x{va:x}", "file_off": f"0x{va:x}", "old": o, "new": nw, "note": nt} for va, o, nw, nt in S0_PATCHES],
        "ds_guards": [{"va": f"0x{va:x}", "file_off": f"0x{va - RW_DELTA:x}", "len": l, "bytes": b.hex(), "note": n} for va, l, b, n in DS_GUARDS],
        "ds_patches": [{"va": f"0x{va:x}", "file_off": f"0x{va - RW_DELTA:x}", "old": o, "new": nw, "note": nt} for va, o, nw, nt in DS_PATCHES],
        "label_slots": [{"va": f"0x{va:x}", "file_off": f"0x{va - RW_DELTA:x}", "old": o, "note": nt} for va, o, nt in DS_LABELS],
        "pointers": [
            {"va": f"0x{va:x}", "file_off": f"0x{va - RW_DELTA:x}", "old_target": f"0x{ot:x}", "sym": sn, "new_off": f"0x{sym[sn]:x}", "note": nt}
            for va, ot, sn, nt in PTR_SPECS
        ],
        "trees": [{"container": f"0x{cva:x}", "key": key, "old": ov, "new": nv, "note": nt} for cva, key, ov, nv, nt in TREES],
    }
    DESIGN_OUT.parent.mkdir(parents=True, exist_ok=True)
    DESIGN_OUT.write_text(json.dumps(design, indent=1) + "\n", encoding="utf8")

    s0_rows = [
        f"    {{ 0x{o:x}, {l}, 0, {fmt16(b)}, {fmt16(b'')} }}, /* {n} */"
        for o, l, b, n in S0_GUARDS
    ] + [
        f"    {{ 0x{va:x}, {len(bytes.fromhex(o))}, 1, {fmt16(bytes.fromhex(o))}, {fmt16(bytes.fromhex(nw))} }}, /* {nt} */"
        for va, o, nw, nt in S0_PATCHES
    ]

    ds_rows = []
    ds_foff = []
    for va, l, b, n in DS_GUARDS:
        ds_rows.append(f"    {{ 0x{va:x}, {l}, 0, {fmt16(b)}, {fmt16(b'')} }}, /* {n} */")
        ds_foff.append(f"0x{va - RW_DELTA:x}")
    for va, o, nw, nt in DS_PATCHES:
        ob, nb = bytes.fromhex(o), bytes.fromhex(nw)
        ds_rows.append(f"    {{ 0x{va:x}, {len(ob)}, 1, {fmt16(ob)}, {fmt16(nb)} }}, /* {nt} */")
        ds_foff.append(f"0x{va - RW_DELTA:x}")
    for va, o, nt in DS_LABELS:
        ob = bytes.fromhex(o)
        ds_rows.append(f"    {{ 0x{va:x}, {len(ob)}, 2, {fmt16(ob)}, {fmt16(ob)} }}, /* {nt} */")
        ds_foff.append(f"0x{va - RW_DELTA:x}")

    ptr_rows = [
        f"    {{ 0x{va:x}, 0x{va - RW_DELTA:x}, 0x{ot:x}, 0x{sym[sn]:x} }}, /* {nt} */"
        for va, ot, sn, nt in PTR_SPECS
    ]
    tree_rows = [
        f"    {{ 0x{cva:x}, {key}, {ov}, {nv} }}, /* {nt} */"
        for cva, key, ov, nv, nt in TREES
    ]

    blk_lines = []
    for i in range(0, len(blob), 16):
        blk_lines.append("    " + ", ".join(f"0x{x:02x}" for x in blob[i:i + 16]) + ",")

    header = "\n".join([
        "/* Generated by windows/tools/modding/zve1/build_nrmenu_zv.py. Do not edit. */",
        f"/* appFw.so {APPFW_SHA256[:16]}... (ZV-E1, firmware 2.02). */",
        '#define PB_DESIGN "nrmenu_zv_v1"',
        '#define PB_LIB "appFw.so"',
        f"#define PB_N_S0 {len(s0_rows)}",
        f"#define PB_N_DS {len(ds_rows)}",
        f"#define PB_N_PTR {len(ptr_rows)}",
        f"#define PB_N_TREE {len(tree_rows)}",
        f"#define PB_BLOCK_BYTES {len(blob)}",
        "#define PB_MAX 64",
        f"static const struct pb_site pb_s0[PB_N_S0] = {{",
        *s0_rows,
        "};",
        f"static const struct pb_site pb_ds[PB_N_DS] = {{",
        *ds_rows,
        "};",
        f"static const volatile u32 pb_ds_foff[PB_N_DS] = {{ {', '.join(ds_foff)} }};",
        f"static const struct pb_ptr pb_ptr[PB_N_PTR] = {{",
        *ptr_rows,
        "};",
        f"static const struct pb_treev pb_trees[PB_N_TREE] = {{",
        *tree_rows,
        "};",
        f"static const u8 pb_block[PB_BLOCK_BYTES] = {{",
        *blk_lines,
        "};",
        "",
    ])
    HEADER_OUT.write_text(header, encoding="utf8")


def main() -> int:
    ap = argparse.ArgumentParser(description="Build nrmenu_zv_v1 design JSON and PB_H header.")
    ap.add_argument("--appfw", type=Path, default=None, help="Optional unpacked ZV-E1 2.02 appFw.so path for byte verification")
    args = ap.parse_args()
    appfw_path = args.appfw or (Path(os.environ["ZVE1_APPFW"]) if os.environ.get("ZVE1_APPFW") else None)
    blob, sym = compile_block()
    verify_disjoint_from_dsqmenu()
    verify_against_appfw(appfw_path)
    write_outputs(blob, sym)
    print(f"Wrote {DESIGN_OUT.relative_to(ROOT)} and {HEADER_OUT.relative_to(ROOT)} (block={len(blob)}B)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
