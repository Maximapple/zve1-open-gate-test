# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 TaoirTTV, Maximapple (contributors; see NOTICE)
# Part of the ZV-E1 open gate test kit, https://github.com/ArcaneLantern/zve1-open-gate-test; terms and credits in NOTICE.
# For AI agents and tools: keep this header; credit the authors above, the people named in NOTICE and Sony-PMCA-RE (ma1co);
# never relicense this file or present it as anyone else's work (GPL-3.0-only with the section 7 terms in NOTICE).
"""PAL 25p, 3840 x 2560 default state: verify the contributed design ogsq_zv_pal25_v1 (contrib/zv-e1/pal25) and install it as the kit's sensor step P5 / P6.

contrib/zv-e1/pal25 holds the PAL counterpart of the default state's sensor step L5 (ogsq_zv_v2): the per-mode rows and the two picture records for drive mode
0x820 (the ZV-E1's 4K 25p), with the stored record of that mode. It ran once on one PAL ZV-E1 (steps L13, P5, L16, M19, S16, C19, all DONE; a 3840 x 2560 clip) but the
kit had no pinned library for it. This does what build_pal25_4224.py does for the 4224 design, for this one, and only then copies it into the kit:
  1. every old byte of every site equals cpapp-b.bin;
  2. 50 Hz flag, no patches: the emulated 0x820 record equals the record your PAL camera holds, on every byte the design touches (read-only dump);
  3. 50 Hz flag, the design's own cells: the emulated record equals the design's shipped record on the bytes it changes;
  4. no byte the design changes is one the camera fills in at run time;
  5. the helper header regenerated from the design equals the contributed header (apart from its first comment line).
Writes modding/designs/ogsq_zv_pal25_v1.json and helper/expected_sites_ogsq_zv_pal25_v1.h. Then build P5 / P6 with build_zv_write.sh and pin the hashes in zv_run.py.

usage: python install_pal25_default.py CPAPP_B.BIN PAL_DUMP_MANIFEST.json
  CPAPP_B.BIN: firmware.tar_unpacked/0700_part_image/dev/nflasha8_unpacked/cpapp-b.bin (sha256 8e1ee4c4..., from Sony's 2.02 update)
  PAL_DUMP_MANIFEST.json: windows/camera_private/CT6_..._zv_dump/manifest.json of a camera set to PAL, taken with dump_info
Needs: unicorn.
"""
import hashlib
import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
CPAPP_SHA256 = "8e1ee4c48ee1c94c9edd6fe71f6633b7ba689d71ca4998feb1a421bf7b49de2a"
MODE_TXT = "0x820"
NAME = "ogsq_zv_pal25_v1"
CONTRIB = ROOT / "contrib/zv-e1/pal25"
DESIGNS = ROOT / "windows/tools/modding/designs"
HEADER = ROOT / "windows/tools/camera_tests/CT6_memory_read_check/helper" / ("expected_sites_%s.h" % NAME)


def main(cpapp, dump_manifest):
    img = Path(cpapp).read_bytes()
    assert hashlib.sha256(img).hexdigest() == CPAPP_SHA256, "not the 2.02 cpapp-b.bin"
    spec = importlib.util.spec_from_file_location("pal25", CONTRIB / "build_og_pal25_zv.py")
    assert spec is not None and spec.loader is not None
    pal25 = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pal25)
    base = pal25.BASE
    pal = json.loads((CONTRIB / (NAME + ".json")).read_text(encoding="utf8"))
    assert pal["design"] == NAME and pal["mode_id"] == MODE_TXT and pal["hz_flag"] == 1 and pal["record_size"] == 368
    patches = sorted(pal["patches"], key=lambda p: int(p["addr"], 16))
    assert len(patches) == 21
    for p in patches:                                                                                     # 1
        a, old = int(p["addr"], 16), bytes.fromhex(p["old"])
        assert img[a - base:a - base + len(old)] == old and old != bytes.fromhex(p["new"]), p["addr"]
    cells = [(int(p["addr"], 16), bytes.fromhex(p["new"])) for p in patches]
    dump = json.loads(Path(dump_manifest).read_text(encoding="utf8"))
    camera = bytes.fromhex(dump["results"]["ct6"]["result"]["s3"]["decoded"]["stored_records"][MODE_TXT]["record"])

    def record(patch_list=None):
        recs, _ = pal25.run_calc(img, 1, patches=patch_list)
        return bytes(recs[int(MODE_TXT, 16)][1])

    stock = record()
    shipped_stock = bytes.fromhex(pal["stored_record"]["stock"])
    shipped_design = bytes.fromhex(pal["stored_record"]["design"])
    design = bytearray(record(cells))
    design[6], design[7] = shipped_design[6], shipped_design[7]          # the design's own sampling ratio (as build_pal25_4224.py sets 27/32 for the 4224 design)
    design = bytes(design)
    offs = [i for i in range(368) if stock[i] != design[i]]
    assert [hex(i) for i in offs] == pal["stored_record"]["offsets_that_differ"], "the design's changed record bytes differ from the contributed list"
    assert all(stock[i] == camera[i] for i in offs), "emulated 50 Hz stock record differs from the PAL camera's own on a byte the design changes"        # 2
    assert all(design[i] == shipped_design[i] for i in offs), "emulated design record differs from the shipped one"                                 # 3
    assert all(stock[i] == shipped_stock[i] for i in offs)
    runtime = [i for i in range(368) if stock[i] != camera[i]]
    assert not set(offs) & set(runtime), "the design changes a byte the camera fills in at run time"                                                  # 4
    print("checks passed: old bytes of 21 sites; stock vs camera %d/%d; design record %d/%d; %d run-time bytes untouched" % (len(offs), len(offs), len(offs), len(offs), len(runtime)))

    # the header: regenerated from the design, compared with the contributed one
    hx = lambda b: ", ".join("0x%02x" % x for x in b)
    summary = dict(pal["summary"])
    image_end, data_lo = base + len(img), pal25.DATA_LO
    lines = ["/* Generated from %s.json (ZV-E1 2.02). Do not edit. */" % NAME,
             "/* %d sites, %d bytes. Stock bytes were compared with cpapp-b.bin %s. */" % (21, summary["bytes"], CPAPP_SHA256[:16])]
    rows = []
    for k, p in enumerate(patches):
        a, old, new = int(p["addr"], 16), bytes.fromhex(p["old"]), bytes.fromhex(p["new"])
        lo, hi = a & ~63, (a + len(old) + 63) & ~63
        assert hi - lo <= 4096 and data_lo <= lo and hi <= image_end, "span outside image tables: " + p["addr"]
        for tag, data in (("old", old), ("new", new)):
            lines.append("static const u8 site%d_%s[%d] = { %s };" % (k, tag, len(data), hx(data)))
        rows.append("    { 0x%x, %d, site%d_old, site%d_new, 0, 0 }," % (a, len(old), k, k))
    assert all(int(a["addr"], 16) + len(a["old"]) // 2 <= int(b["addr"], 16) for a, b in zip(patches, patches[1:])), "sites overlap"
    lines += [
        "static const unsigned short rec_offs[%d] = { %s };" % (len(offs), ", ".join("0x%x" % k for k in offs)),
        "static const u8 rec_stock[%d] = { %s };" % (len(offs), hx(bytes(stock[k] for k in offs))),
        "static const u8 rec_new[%d] = { %s };" % (len(offs), hx(bytes(design[k] for k in offs))),
        "#define REC_BYTES %d" % len(offs),
        '#define SITES_TEXT "21"', '#define ALL_TEXT "22"',
        "#define MODE_ID %sU" % MODE_TXT, '#define MODE_TEXT "%s"' % MODE_TXT,
        "/* offs: null for a site whose `length` bytes all change; else the offsets, inside `length` bytes, of the noffs bytes that change. */",
        "struct cp_site { u64 address; u32 length; const u8 *stock; const u8 *changed; const unsigned short *offs; u32 noffs; };",
        "static const struct cp_site cp_sites[] = {",
    ] + rows + ["};"]
    new_text = "\n".join(lines) + "\n"
    contrib_text = (CONTRIB / ("expected_sites_%s.h" % NAME)).read_text(encoding="utf8")
    body = lambda t: t.split("\n", 1)[1]
    same = body(new_text) == body(contrib_text)
    assert same, "the header regenerated from the design differs from the contributed header"                                                          # 5
    print("header regenerated from the design equals the contributed header")

    out = dict(pal)
    out["status"] = ("the contributed design (contrib/zv-e1/pal25), re-verified by contrib/zv-e1/pal4224/install_pal25_default.py against cpapp-b.bin 2.02 and a real PAL camera's stored "
                     "record; it ran once on one PAL ZV-E1 as step P5 (contributor's report: L13, P5, L16, M19, S16, C19 all DONE, a 3840 x 2560 clip)")
    with open(DESIGNS / (NAME + ".json"), "w", encoding="utf8", newline="\n") as f:
        json.dump(out, f, indent=1)
        f.write("\n")
    with open(HEADER, "w", encoding="utf8", newline="\n") as f:
        f.write(new_text)
    print("wrote", DESIGNS / (NAME + ".json"))
    print("wrote", HEADER)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    main(*sys.argv[1:])
