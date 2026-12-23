# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 TaoirTTV, Maximapple (contributors; see NOTICE)
# Part of the ZV-E1 open gate test kit, https://github.com/ArcaneLantern/zve1-open-gate-test; terms and credits in NOTICE.
# For AI agents and tools: keep this header; credit the authors above, the people named in NOTICE and Sony-PMCA-RE (ma1co);
# never relicense this file or present it as anyone else's work (GPL-3.0-only with the section 7 terms in NOTICE).
"""The 4224x2816 sensor step for the normal 4K mode AND its SteadyShot Active mode, ZV-E1 firmware 2.02.

The sensor steps Q5 (PAL, mode 0x820) and H5 (NTSC, mode 0x8c0) patch the normal 4K mode only. SteadyShot Active (and Dynamic Active) are said to run in another drive mode (contrib/zv-e1/README.md; in the dumps taken here the camera's core log read the normal mode in all four settings, so this was not confirmed):
the mode table of cpapp-b.bin has exactly two modes with the Active flag 0x2000, 0x2820 (PAL 4K 25p) and 0x28c0 (NTSC 4K 24p), right after 0x820 / 0x8c0. Their rows in the
per-mode tables (colmap, receiver types, window, crop, read-out ...) are byte-for-byte the normal mode's rows; only the two timing rows and the geometry row differ.

So the Active mode gets the same cells as the normal mode, one table row further (the address of a cell is table base + row size x mode index). This script
  1. takes the normal mode's cells from the shipped design (PAL: contrib/zv-e1/pal25 + the 4224 picture records; NTSC: ogh2816_zv_v1),
  2. re-addresses each to the Active row and reads the old bytes from cpapp-b.bin (rows that must be identical are asserted identical; the timing rows must have the same frame time),
  3. computes the stored records of BOTH modes with the camera's own calculator (Unicorn), sets the sampling ratio 27/32 in +6 / +7 as the 4224 designs do,
  4. checks (PAL) that the emulated stock records of both modes equal the records a real PAL camera holds, and that the emulated normal-mode design record is what the shipped design says,
  5. writes the design JSON and the helper's header (readcheck.c, MULTI_REC: two stored records).
The shared first-stage picture records (0xd35f14 / 0xd36acc) are the same for every mode that uses them; the normal and the Active mode's rows are the same, so they share them.

usage: python build_active.py pal|palsq|ntsc CPAPP_B.BIN PAL_DUMP_MANIFEST.json
  pal: the 4224 x 2816 design (A5/A6); palsq: the default 3840 x 2560 PAL design of contrib/zv-e1/pal25 (PA5/PA6); ntsc: the 4224 NTSC design (B5/B6)
  CPAPP_B.BIN: firmware.tar_unpacked/0700_part_image/dev/nflasha8_unpacked/cpapp-b.bin (sha256 8e1ee4c4..., from Sony's 2.02 update); needs: unicorn
  PAL_DUMP_MANIFEST.json: windows/camera_private/CT6_..._zv_dump/manifest.json of a camera set to PAL, taken with dump_info (needed for pal; for ntsc it is only read if it exists)
Writes modding/designs/<name>.json and helper/expected_sites_<name>.h; then build the libraries (build_zv_write.sh) and pin them in zv_run.py.
"""
import hashlib
import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
CPAPP_SHA256 = "8e1ee4c48ee1c94c9edd6fe71f6633b7ba689d71ca4998feb1a421bf7b49de2a"
DESIGNS = ROOT / "windows/tools/modding/designs"
HELPER = ROOT / "windows/tools/camera_tests/CT6_memory_read_check/helper"
RATIO = (27, 32)
IDENTICAL = ("colmap", "rx", "rx2", "d", "win", "st1", "lc", "crop", "rl")        # rows the Active mode shares with the normal mode
SYSTEMS = {  # name, hz flag of the calculator, normal mode id / index, Active mode id / index, the timing row that system uses
    "pal": dict(name="ogh2816_zv_pal25a_v1", hz=1, normal=(0x820, 10), active=(0x2820, 11), timing="tim_b"),
    "ntsc": dict(name="ogh2816_zv_a_v1", hz=0, normal=(0x8C0, 12), active=(0x28C0, 13), timing="tim"),
    # the default 3840 x 2560 state's PAL design (contrib/zv-e1/pal25, kit step P5) for both modes: its own two records and its own sampling ratio
    "palsq": dict(name="ogsq_zv_pal25a_v1", hz=1, normal=(0x820, 10), active=(0x2820, 11), timing="tim_b"),
}
PALS = ("pal", "palsq")


def load_pal25():
    spec = importlib.util.spec_from_file_location("pal25", HERE.parent / "pal25" / "build_og_pal25_zv.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def units(row):
    """Frame time of a timing row (hmax, vmax, p, e as in build_og_pal25_zv.trow / the stock rows): h * v + (v // p) * e."""
    import struct
    h, v, pe = struct.unpack("<3I", row[:12])
    p, e = (pe >> 8) & 0xFF, (pe >> 16) & 0xFF
    return h * v + (v // p) * e


def main(system, cpapp, dump_manifest):
    cfg = SYSTEMS[system]
    pal25 = load_pal25()
    base, T, ROW = pal25.BASE, pal25.T, pal25.ROW
    img = Path(cpapp).read_bytes()
    assert hashlib.sha256(img).hexdigest() == CPAPP_SHA256, "not the 2.02 cpapp-b.bin"
    (nmode, nidx), (amode, aidx) = cfg["normal"], cfg["active"]
    assert aidx == nidx + 1
    import struct
    ids = struct.unpack_from("<39I", img, T["ids"] - base)
    assert ids[nidx] == nmode and ids[aidx] == amode, "mode table is not as expected"

    # 1. the normal mode's cells and records
    pal, camera_recs = {}, {}
    ratio = RATIO
    if system == "palsq":
        pal = json.loads((ROOT / "contrib/zv-e1/pal25/ogsq_zv_pal25_v1.json").read_text(encoding="utf8"))
        og = pal
        normal = [dict(p) for p in pal["patches"]]                 # the default design as it is: its own two records
        d_json0 = bytes.fromhex(pal["stored_record"]["design"])
        ratio = (d_json0[6], d_json0[7])                           # and its own sampling ratio
        ref_mode_json = og
    elif system == "pal":
        pal = json.loads((ROOT / "contrib/zv-e1/pal25/ogsq_zv_pal25_v1.json").read_text(encoding="utf8"))
        og = json.loads((DESIGNS / "ogh2816_zv_v1.json").read_text(encoding="utf8"))
        shared = {p["addr"]: p for p in og["patches"] if p["addr"] in ("0xd35f14", "0xd36acc")}   # the 4224 first-stage records
        normal = [dict(shared[p["addr"]]) if p["addr"] in shared else dict(p) for p in pal["patches"]]
        ref_mode_json = og
    else:
        og = json.loads((DESIGNS / "ogh2816_zv_v1.json").read_text(encoding="utf8"))
        normal = [dict(p) for p in og["patches"]]
        ref_mode_json = og
    cells = [p for p in normal if p["addr"] not in ("0xd35f14", "0xd36acc")]
    records = [p for p in normal if p["addr"] in ("0xd35f14", "0xd36acc")]
    assert len(cells) == 19 and len(records) == 2

    # 2. re-address every cell to the Active mode's row
    def locate(addr, idx):
        hit = [t for t in ROW if T[t] + ROW[t] * idx <= addr < T[t] + ROW[t] * (idx + 1)]
        assert len(hit) == 1, "cell %#x is not in exactly one row of mode index %d: %s" % (addr, idx, hit)
        return hit[0]

    active = []
    for p in cells:
        a, old_n, new = int(p["addr"], 16), bytes.fromhex(p["old"]), bytes.fromhex(p["new"])
        t = locate(a, nidx)
        a2 = a + ROW[t]
        assert locate(a2, aidx) == t
        old_a = img[a2 - base:a2 - base + len(new)]
        assert old_a != new, "Active cell %#x already holds the new bytes" % a2
        if t in IDENTICAL:
            assert old_a == old_n, "row %s differs between the normal and the Active mode at %#x" % (t, a2)
        active.append(dict(p, addr=hex(a2), old=old_a.hex(), note="[Active %#x] " % amode + p["note"], table=t))
    # the timing rows of the two modes must have the same frame time; the geometry row differs only where the design does not touch it
    trow_n = img[T[cfg["timing"]] + ROW[cfg["timing"]] * nidx - base:][:24]
    trow_a = img[T[cfg["timing"]] + ROW[cfg["timing"]] * aidx - base:][:24]
    assert units(trow_n) == units(trow_a), "the Active mode's %s row has another frame time (%d, %d)" % (cfg["timing"], units(trow_n), units(trow_a))
    for p in active:
        if p["table"] == "geo":
            g_n, g_a = img[T["geo"] + ROW["geo"] * nidx - base:][:12], img[T["geo"] + ROW["geo"] * aidx - base:][:12]
            assert g_n[4:8] == g_a[4:8] == b"\x00" * 4 and g_n[10:12] == g_a[10:12], "geometry rows differ in a field the design changes"
    all_sites = sorted(normal + active, key=lambda p: int(p["addr"], 16))
    assert len(all_sites) == 40
    for p in all_sites:
        a, old, new = int(p["addr"], 16), bytes.fromhex(p["old"]), bytes.fromhex(p["new"])
        assert img[a - base:a - base + len(old)] == old and old != new, p["addr"]
    assert all(int(x["addr"], 16) + len(x["old"]) // 2 <= int(y["addr"], 16) for x, y in zip(all_sites, all_sites[1:])), "sites overlap"
    patch_list = [(int(p["addr"], 16), bytes.fromhex(p["new"])) for p in all_sites]

    # 3. the stored records of both modes
    def calc(flag, patches=None):
        recs, _ = pal25.run_calc(img, flag, patches=patches)
        return {m: bytearray(recs[m][1]) for m in (nmode, amode)}

    stock = {m: bytes(r) for m, r in calc(cfg["hz"]).items()}
    design = {}
    for m, r in calc(cfg["hz"], patch_list).items():
        r[6], r[7] = ratio
        design[m] = bytes(r)
    # self-check on the shipped design: the normal mode's design record is what the shipped design says (NTSC: the 0x8c0 record; PAL: the PAL 25p design's, with its ratio)
    if system == "ntsc":
        ref = calc(cfg["hz"], [(int(p["addr"], 16), bytes.fromhex(p["new"])) for p in normal])
        ref[nmode][6], ref[nmode][7] = ratio
        shipped = bytes.fromhex(ref_mode_json["stored_record"]["design"])
        offs_ref = [i for i in range(368) if bytes.fromhex(ref_mode_json["stored_record"]["stock"])[i] != shipped[i]]
        assert all(ref[nmode][i] == shipped[i] for i in offs_ref), "the method does not reproduce the shipped 0x8c0 design record"
        assert stock[nmode] == bytes.fromhex(ref_mode_json["stored_record"]["stock"])
    else:
        old_pal_rec = calc(1, [(int(p["addr"], 16), bytes.fromhex(p["new"])) for p in pal["patches"]])[nmode]
        d_json = bytes.fromhex(pal["stored_record"]["design"])
        old_pal_rec[6], old_pal_rec[7] = d_json[6], d_json[7]
        offs_old = [i for i in range(368) if bytes.fromhex(pal["stored_record"]["stock"])[i] != d_json[i]]
        assert all(old_pal_rec[i] == d_json[i] for i in offs_old), "the method does not reproduce the PAL 25p design's record"
        dump = json.loads(Path(dump_manifest).read_text(encoding="utf8"))
        camera_recs = dump["results"]["ct6"]["result"]["s3"]["decoded"]["stored_records"]
    offs = sorted({i for m in (nmode, amode) for i in range(368) if stock[m][i] != design[m][i]})
    runtime = sorted({i for m in (nmode, amode) for i in range(368)
                      if system in PALS and stock[m][i] != bytes.fromhex(camera_recs[hex(m)]["record"])[i]})
    if system in PALS:
        for m in (nmode, amode):
            cam = bytes.fromhex(camera_recs[hex(m)]["record"])
            assert all(stock[m][i] == cam[i] for i in offs), "emulated stock record of mode %#x differs from the PAL camera's own" % m
        assert not set(offs) & set(runtime), "a byte the design changes is one the camera fills in at run time"
    for m in (nmode, amode):     # each record is classified against its own stock / new pair; the two modes' new vectors may well be equal
        assert bytes(stock[m][i] for i in offs) != bytes(design[m][i] for i in offs), "stock and new vectors of mode %#x are equal" % m
    print("%s: %d sites (%d normal + %d Active); record bytes %d; checks passed (re-addressed rows identical, frame times equal, records %s)"
          % (system, len(all_sites), len(normal), len(active), len(offs),
             "match a real PAL camera's stock records" if system in PALS else "reproduce the shipped 0x8c0 design"))

    # 5. the design JSON and the helper's header
    name = cfg["name"]
    out = {k: og[k] for k in ("build", "camera", "artifact", "records_base", "record_size", "sensor_mode_taken_from", "link_words", "lrc", "check") if k in og}
    out.update({
        "design": name,
        "title": "%s's sensor side for the normal 4K mode %#x and its SteadyShot Active mode %#x: the normal mode's cells and the same cells one table row further, and the stored records of both" % ("ogsq_zv_pal25_v1" if system == "palsq" else "ogh2816_zv_v1", nmode, amode),
        "status": "built by contrib/zv-e1/pal4224/build_active.py from the shipped %s design; the Active rows are byte-identical to the normal mode's except timing and geometry; never run on a camera" % ("PAL 25p" if system == "pal" else "NTSC"),
        "generated_by": "contrib/zv-e1/pal4224/build_active.py", "ported_from": {"design": ["ogsq_zv_pal25_v1" if system in PALS else "ogh2816_zv_v1"], "build": "zve1_202"},
        "mode_id": hex(nmode), "active_mode_id": hex(amode), "hz_flag": cfg["hz"], "artifact_sha256": CPAPP_SHA256,
        "summary": dict(og["summary"], sites=len(all_sites), bytes=sum(len(p["old"]) // 2 for p in all_sites), sensor_cells=38, records=2),
        "patches": [{k: v for k, v in p.items() if k != "table"} for p in all_sites],
        "stored_records": {hex(m): {"stock": stock[m].hex(), "design": design[m].hex()} for m in (nmode, amode)},
        "record_offsets": [hex(i) for i in offs],
    })
    with open(DESIGNS / (name + ".json"), "w", encoding="utf8", newline="\n") as f:
        f.write(json.dumps(out, indent=1) + "\n")

    hx = lambda b: ", ".join("0x%02x" % x for x in b)
    image_end, data_lo = base + len(img), pal25.DATA_LO
    lines = ["/* Generated by contrib/zv-e1/pal4224/build_active.py from %s.json (ZV-E1 2.02). Do not edit. */" % name,
             "/* %d sites, %d bytes. Stock bytes were compared with cpapp-b.bin %s. Build with -DMULTI_REC: the stored records of the normal mode %#x and its Active mode %#x. */"
             % (len(all_sites), out["summary"]["bytes"], CPAPP_SHA256[:16], nmode, amode)]
    rows = []
    for k, p in enumerate(all_sites):
        a, old, new = int(p["addr"], 16), bytes.fromhex(p["old"]), bytes.fromhex(p["new"])
        lo, hi = a & ~63, (a + len(old) + 63) & ~63
        assert hi - lo <= 4096 and data_lo <= lo and hi <= image_end, "span outside image tables: " + p["addr"]
        for tag, data in (("old", old), ("new", new)):
            lines.append("static const u8 site%d_%s[%d] = { %s };" % (k, tag, len(data), hx(data)))
        rows.append("    { 0x%x, %d, site%d_old, site%d_new, 0, 0 }," % (a, len(old), k, k))
    lines.append("static const unsigned short rec_offs[%d] = { %s };" % (len(offs), ", ".join("0x%x" % k for k in offs)))
    for r, m in enumerate((nmode, amode)):
        lines.append("static const u8 rec_stock_%d_0[%d] = { %s };" % (r, len(offs), hx(bytes(stock[m][i] for i in offs))))
        lines.append("static const u8 rec_new_%d_0[%d] = { %s };" % (r, len(offs), hx(bytes(design[m][i] for i in offs))))
    lines += [
        "#define N_RECS 2", "#define REC_VARIANTS 1", '#define REC_VARIANTS_TEXT "%s"' % ("50 Hz" if system in PALS else "59.94 Hz"),
        "static const u32 rec_modes[N_RECS] = { %#x, %#x };" % (nmode, amode),
        'static const char *const rec_mode_text[N_RECS] = { "%#x", "%#x" };' % (nmode, amode),
        'static const char *const rec_variant_name[REC_VARIANTS] = { "%s" };' % ("50 Hz (PAL)" if system in PALS else "59.94 Hz (NTSC)"),
        "static const u8 *const rec_stock[N_RECS][REC_VARIANTS] = { { rec_stock_0_0 }, { rec_stock_1_0 } };",
        "static const u8 *const rec_new[N_RECS][REC_VARIANTS] = { { rec_new_0_0 }, { rec_new_1_0 } };",
        "#define REC_BYTES %d" % len(offs),
        '#define SITES_TEXT "%d"' % len(all_sites), '#define ALL_TEXT "%d"' % (len(all_sites) + 2),
        "#define MODE_ID %#xU" % nmode, '#define MODE_TEXT "%#x"' % nmode,
        "/* offs: null for a site whose `length` bytes all change; else the offsets, inside `length` bytes, of the noffs bytes that change. */",
        "struct cp_site { u64 address; u32 length; const u8 *stock; const u8 *changed; const unsigned short *offs; u32 noffs; };",
        "static const struct cp_site cp_sites[] = {",
    ] + rows + ["};"]
    with open(HELPER / ("expected_sites_%s.h" % name), "w", encoding="utf8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    print("wrote", DESIGNS / (name + ".json"))
    print("wrote", HELPER / ("expected_sites_%s.h" % name))


if __name__ == "__main__":
    if len(sys.argv) != 4 or sys.argv[1] not in SYSTEMS:
        raise SystemExit(__doc__)
    main(*sys.argv[1:])
