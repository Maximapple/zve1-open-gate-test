#!/usr/bin/env python3
"""Build merged 4-mode (0x8c0, 0x28c0, 0x820, 0x2820) 59.94 Hz sensor designs for ZV-E1 2.02.

Why 4 modes in one MULTI_REC design:
  0x8c0 (23.98p) and 0x820 (29.97p) share the 3,000-byte table blocks at 0xd35f14 and 0xd36acc.
  Separate sequential sensor steps would fail each other's old-value guards on those shared blocks.
  Combining the disjoint byte edits across (0x8c0, 0x28c0, 0x820, 0x2820) updates all four NTSC
  4K drive modes cleanly in one write step, including SteadyShot Active (0x28c0, 0x2820), and
  computes all 4 stored records at hz_flag=0 (59.94 Hz) using Unicorn emulation of cpapp-b.bin.

Generates:
  windows/tools/modding/designs/ogsq_zv_30_v1.json
  windows/tools/modding/designs/ogh2816_zv_30_v1.json
  windows/tools/camera_tests/CT6_memory_read_check/helper/expected_sites_ogsq_zv_30_v1.h
  windows/tools/camera_tests/CT6_memory_read_check/helper/expected_sites_ogh2816_zv_30_v1.h
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
MOD = HERE.parent
DES = MOD / "designs"
ROOT = HERE.parents[3]
HELPER = ROOT / "windows/tools/camera_tests/CT6_memory_read_check/helper"
PAL25_DIR = ROOT / "contrib/zv-e1/pal25"

BASE = 0x108000
DATA_LO = 0xD00000
REC_SIZE = 368
MODES = (0x8C0, 0x28C0, 0x820, 0x2820)
hx = lambda b: ", ".join(f"0x{x:02x}" for x in b)


def find_cpapp(explicit: str | None) -> Path:
    candidates = []
    if explicit:
        candidates.append(Path(explicit))
    if os.environ.get("ZVE1_FW_DEV"):
        candidates.append(Path(os.environ["ZVE1_FW_DEV"]) / "nflasha8_unpacked/cpapp-b.bin")
        candidates.append(Path(os.environ["ZVE1_FW_DEV"]) / "nflasha8/cpapp-b.bin")
    candidates.append(ROOT / "work/extracted/zve1_202/0700_part_image/dev/nflasha8/cpapp-b.bin")
    for c in candidates:
        if c.is_file():
            return c
    raise FileNotFoundError("cpapp-b.bin not found; pass --cpapp PATH or set ZVE1_FW_DEV")


def load_patches(name: str) -> dict[int, tuple[bytes, bytes, str]]:
    d = json.loads((DES / f"{name}.json").read_text(encoding="utf8"))
    out = {}
    for p in d["patches"]:
        a = int(p["addr"], 16)
        out[a] = (bytes.fromhex(p["old"]), bytes.fromhex(p["new"]), p.get("note", ""))
    return out


def merge_patches(patch_sets: list[dict[int, tuple[bytes, bytes, str]]]) -> list[tuple[int, bytes, bytes, str]]:
    merged: dict[int, list] = {}
    for pset in patch_sets:
        for addr, (old, new, note) in pset.items():
            if addr not in merged:
                merged[addr] = [bytearray(old), bytearray(new), [note] if note else []]
            else:
                mo, mn, notes = merged[addr]
                assert len(mo) == len(old) and bytes(mo) == old, f"stock bytes differ at {addr:#x}"
                for i in range(len(old)):
                    if new[i] != old[i]:
                        if mn[i] != mo[i]:
                            assert mn[i] == new[i], f"byte conflict at {addr:#x}+{i}: {mn[i]:#x} vs {new[i]:#x}"
                        mn[i] = new[i]
                if note and note not in notes:
                    notes.append(note)
    return [(a, bytes(mo), bytes(mn), " | ".join(notes)) for a, (mo, mn, notes) in sorted(merged.items())]


def build_one(cp: bytes, name: str, title: str, raster: list[int], ratio: tuple[int, int],
              patches: list[tuple[int, bytes, bytes, str]], based_on: list[str]) -> dict:
    sys.path.insert(0, str(PAL25_DIR))
    import build_og_pal25_zv  # noqa: E402

    image_end = BASE + len(cp)
    for a, old, new, _ in patches:
        assert len(old) == len(new) and old != new
        assert cp[a - BASE : a - BASE + len(old)] == old, f"stock mismatch at {a:#x}"
        lo, hi = a & ~63, (a + len(old) + 63) & ~63
        assert hi - lo <= 4096 and DATA_LO <= lo and hi <= image_end, f"span out of range at {a:#x}"
    assert all(a + len(o) <= b for (a, o, _, _), (b, _, _, _) in zip(patches, patches[1:])), "patches overlap"

    stock_by_mode, _ = build_og_pal25_zv.run_calc(cp, 0)
    des_by_mode, _ = build_og_pal25_zv.run_calc(cp, 0, [(a, n) for a, _, n, _ in patches])

    changed_modes = [m for m in stock_by_mode if stock_by_mode[m][1] != des_by_mode[m][1]]
    assert set(changed_modes) == set(MODES), f"unexpected changed modes: {[hex(m) for m in changed_modes]}"

    stored_records = {}
    all_offs = {6, 7}
    for m in MODES:
        sr = bytearray(stock_by_mode[m][1])
        dr = bytearray(des_by_mode[m][1])
        assert len(sr) == REC_SIZE and len(dr) == REC_SIZE
        assert sr[6] == 1 and sr[7] == 1 and dr[6] == 1 and dr[7] == 1
        dr[6], dr[7] = ratio[0], ratio[1]
        diffs = {k for k in range(REC_SIZE) if sr[k] != dr[k]}
        assert 6 in diffs and 7 in diffs
        all_offs |= diffs
        stored_records[hex(m)] = {
            "stock": bytes(sr).hex(),
            "design": bytes(dr).hex(),
            "diff_offsets": [hex(k) for k in sorted(diffs)],
        }

    # Include PAL 0x820/0x2820 record diff offsets if any differ, or guard offsets so NTSC vs PAL differ cleanly
    rec_offs = sorted(all_offs)
    assert len(rec_offs) <= 128

    sha = hashlib.sha256(cp).hexdigest()
    return {
        "design": name,
        "title": title,
        "status": "OFFLINE-EMULATED ONLY — NOT YET TESTED ON A PHYSICAL ZV-E1",
        "generated_by": "windows/tools/modding/zve1/build_sensor30_zv.py",
        "based_on": based_on,
        "build": "zve1_202",
        "cpapp_b_sha256": sha,
        "modes": [hex(m) for m in MODES],
        "hz_flag": 0,
        "out_raster": raster,
        "aspect_ratio": [ratio[0], ratio[1]],
        "summary": {
            "sites": len(patches),
            "bytes": sum(len(o) for _, o, _, _ in patches),
            "stored_records": len(MODES),
            "record_bytes_checked": len(rec_offs),
        },
        "record_offsets": [hex(k) for k in rec_offs],
        "stored_records": stored_records,
        "patches": [
            {"addr": hex(a), "file_off": hex(a - BASE), "len": len(o), "old": o.hex(), "new": n.hex(), "note": note}
            for a, o, n, note in patches
        ],
    }


def emit_header(cp: bytes, design: dict) -> tuple[int, int]:
    name = design["design"]
    sha = hashlib.sha256(cp).hexdigest()
    assert design["cpapp_b_sha256"] == sha
    sites = [(int(p["addr"], 16), bytes.fromhex(p["old"]), bytes.fromhex(p["new"])) for p in design["patches"]]
    rec_offs = [int(x, 16) for x in design["record_offsets"]]
    modes = [int(m, 16) for m in design["modes"]]
    assert len(modes) == 4 and 2 < len(rec_offs) <= 128

    out = [
        f"/* Generated by windows/tools/modding/zve1/build_sensor30_zv.py from {name}.json (ZV-E1 2.02). Do not edit. */",
        f"/* {len(sites)} sites, {sum(len(o) for _, o, _ in sites)} bytes. Stock bytes compared with cpapp-b.bin {sha[:16]}. Build with -DMULTI_REC (4 modes, 59.94 Hz). */",
    ]
    rows = []
    for k, (a, old, new) in enumerate(sites):
        assert cp[a - BASE : a - BASE + len(old)] == old
        out.append(f"static const u8 site{k}_old[{len(old)}] = {{ {hx(old)} }};")
        out.append(f"static const u8 site{k}_new[{len(new)}] = {{ {hx(new)} }};")
        rows.append(f"    {{ 0x{a:x}, {len(old)}, site{k}_old, site{k}_new, 0, 0 }},")

    out.append(f"static const unsigned short rec_offs[{len(rec_offs)}] = {{ {', '.join(hex(k) for k in rec_offs)} }};")
    stock_ptrs = []
    new_ptrs = []
    for r_idx, m in enumerate(modes):
        sr = bytes.fromhex(design["stored_records"][hex(m)]["stock"])
        dr = bytes.fromhex(design["stored_records"][hex(m)]["design"])
        s_sel = bytes(sr[k] for k in rec_offs)
        d_sel = bytes(dr[k] for k in rec_offs)
        assert s_sel != d_sel
        out.append(f"static const u8 rec_stock_{r_idx}_0[{len(rec_offs)}] = {{ {hx(s_sel)} }};")
        out.append(f"static const u8 rec_new_{r_idx}_0[{len(rec_offs)}] = {{ {hx(d_sel)} }};")
        stock_ptrs.append(f"{{ rec_stock_{r_idx}_0 }}")
        new_ptrs.append(f"{{ rec_new_{r_idx}_0 }}")

    mode_strs = ", ".join(f'"0x{m:x}"' for m in modes)
    out += [
        f"#define N_RECS {len(modes)}",
        "#define REC_VARIANTS 1",
        '#define REC_VARIANTS_TEXT "59.94 Hz"',
        f"static const u32 rec_modes[N_RECS] = {{ {', '.join(hex(m) for m in modes)} }};",
        f"static const char *const rec_mode_text[N_RECS] = {{ {mode_strs} }};",
        'static const char *const rec_variant_name[REC_VARIANTS] = { "59.94 Hz (NTSC)" };',
        f"static const u8 *const rec_stock[N_RECS][REC_VARIANTS] = {{ {', '.join(stock_ptrs)} }};",
        f"static const u8 *const rec_new[N_RECS][REC_VARIANTS] = {{ {', '.join(new_ptrs)} }};",
        f"#define REC_BYTES {len(rec_offs)}",
        f'#define SITES_TEXT "{len(sites)}"',
        f'#define ALL_TEXT "{len(sites) + len(modes)}"',
        f"#define MODE_ID 0x{modes[0]:x}U",
        f'#define MODE_TEXT "0x{modes[0]:x}"',
        "/* offs: null for a site whose `length` bytes all change; else the offsets, inside `length` bytes, of the noffs bytes that change. */",
        "struct cp_site { u64 address; u32 length; const u8 *stock; const u8 *changed; const unsigned short *offs; u32 noffs; };",
        "static const struct cp_site cp_sites[] = {",
    ] + rows + ["};"]
    (HELPER / f"expected_sites_{name}.h").write_bytes(("\n".join(out) + "\n").encode("utf8"))
    return len(sites), len(rec_offs)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cpapp", help="Path to ZV-E1 2.02 cpapp-b.bin")
    ap.add_argument("--only", choices=("2560", "4224", "all"), default="all", help="Which sensor design(s) to generate")
    args = ap.parse_args()
    cp = find_cpapp(args.cpapp).read_bytes()

    og_v2 = load_patches("ogsq_zv_v2")
    og_pal25a = load_patches("ogsq_zv_pal25a_v1")
    h_v1 = load_patches("ogh2816_zv_v1")
    h_a = load_patches("ogh2816_zv_a_v1")
    h_pal25a = load_patches("ogh2816_zv_pal25a_v1")

    # Active 0x28c0 row-cell delta (identical across 3840x2560 and 4224x2816)
    active_0x28c0 = {k: v for k, v in h_a.items() if k not in h_v1}
    assert len(active_0x28c0) == 19

    specs = []
    if args.only in ("2560", "all"):
        specs.append((
            "ogsq_zv_30_v1",
            "Merged 59.94 Hz (23.98p and 29.97p, normal + SteadyShot Active: 0x8c0, 0x28c0, 0x820, 0x2820) 3840x2560 sensor design (squeezed LRC, 16/19)",
            [3840, 2560],
            (16, 19),
            merge_patches([og_v2, active_0x28c0, og_pal25a]),
            ["ogsq_zv_v2", "ogh2816_zv_a_v1 (0x28c0 active delta)", "ogsq_zv_pal25a_v1"],
        ))
    if args.only in ("4224", "all"):
        specs.append((
            "ogh2816_zv_30_v1",
            "Merged 59.94 Hz (23.98p and 29.97p, normal + SteadyShot Active: 0x8c0, 0x28c0, 0x820, 0x2820) 4224x2816 sensor design (1:1 LRC, 27/32)",
            [4224, 2816],
            (27, 32),
            merge_patches([h_a, h_pal25a]),
            ["ogh2816_zv_a_v1", "ogh2816_zv_pal25a_v1"],
        ))

    for name, title, raster, ratio, patches, based_on in specs:
        d = build_one(cp, name, title, raster, ratio, patches, based_on)
        (DES / f"{name}.json").write_bytes((json.dumps(d, indent=1) + "\n").encode("utf8"))
        ns, nr = emit_header(cp, d)
        print(f"wrote {name}: sites={ns}, bytes={d['summary']['bytes']}, modes={d['modes']}, rec_bytes={nr}")


if __name__ == "__main__":
    main()
