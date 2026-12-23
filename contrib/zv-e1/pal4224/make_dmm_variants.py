# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 TaoirTTV, Maximapple (contributors; see NOTICE)
# Part of the ZV-E1 open gate test kit, https://github.com/ArcaneLantern/zve1-open-gate-test; terms and credits in NOTICE.
# For AI agents and tools: keep this header; credit the authors above, the people named in NOTICE and Sony-PMCA-RE (ma1co);
# never relicense this file or present it as anyone else's work (GPL-3.0-only with the section 7 terms in NOTICE).
"""The two variants of the output-planes step (D16, dmm7slot_zv_v1) that a ZV-E1 needs, derived from helper/expected_words_dmm7slot_zv_v1.h.

dmm7slot_zv_v1 (D16) enlarges seven 4K-layout planes (key 0x3f1) to 14,942,208 bytes, takes the eighth out of the pool (key 0x7fd, 4,096 bytes) and also
enlarges the HD layout's one plane. On a ZV-E1 that last word leaves the HD layout 884,736 bytes over its parent block and the picture is black as soon as
Movie mode starts (issue 13 of ArcaneLantern/zve1-open-gate-test).

  v2 (E16): D16 without that HD word. The picture is live, but the HD layout's plane stays 13,271,040 bytes: the plane ring of nine takes eight enlarged
            planes and that one, and every ninth frame has about 300 wrong rows at the bottom (measured on a clip: frames 0, 9, 18, ... of 192).
  v3 (F16): v2 plus the HD layout's plane taken out of the pool the same way as the 4K layout's eighth (key 0x3f1 -> 0x7fd, size -> 4,096). A read of the
            camera's memory-manager table (dump 'dumpo') shows then no plane of the old size left under key 0x3f1: 14 enlarged ones are on offer.
  v4 (G16): D16 with the HD layout's plane enlarged only as far as its block allows: 14,053,376 bytes (0xD67000) instead of 14,942,208. The first row the old plane cannot hold is
            row 2662 of 2816 in every bad frame (measured on two clips), so the picture needs about 14,036,600 bytes; the HD block has 13,271,040 + 786,432 bytes to give. All
            plane words are then big enough and no layout is over its parent.
  v5 (N16): D16 (the HD plane declared 14,942,208) plus the HD block's last 3f6 slot turned into an 8 KB spacer (key 0x7fd, size 8,192). G16 showed that the declared size of the HD
            plane does not matter: its picture (14,868,480 bytes at 1.25 bytes per pixel) is written from the plane's START address, and the HD plane sits at the end of its block behind 28
            slots of 3,317,760 bytes, with 14,057,472 bytes to the block's end; the last 811,008 bytes (rows 2662.4 to 2816) land in the 4K block's first plane. The slots are never
            allocated in 4K movie mode (their last-use stamps are all 0xffffffff in a dump), so one of them gives the plane 17,367,040 bytes of room.
Usage: python make_dmm_variants.py   (reads and writes helper/ and modding/designs/ of this repository)
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
H = ROOT / "windows/tools/camera_tests/CT6_memory_read_check/helper"
DES = ROOT / "windows/tools/modding/designs"
HD_REC, HD_KEY, HD_SIZE = 0x257E114, 0x257E11C, 0x257E120          # the HD layout's key 0x3f1 record, its key word and its size word
FIRST = "    { 0x257e120, { 0x00, 0x80, 0xca, 0x00 }, { 0x00, 0x00, 0xe4, 0x00 } },"
STOCK_GUARD = "    { 0x257e114, 12, { 0x00, 0x00, 0x00, 0x00, 0x07, 0x00, 0x00, 0x00, 0xf1, 0x03, 0x00, 0x00, "
SIZE_GUARD = "    { 0x257e120, 4, { 0x00, 0x80, 0xca, 0x00, "
TAIL = "0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00 } },"


def variant(version):
    lines = (H / "expected_words_dmm7slot_zv_v1.h").read_text(encoding="utf8").split("\n")
    out = []
    for ln in lines:
        if ln == FIRST and version == 5:       # D16's first word stays; the slot before the plane becomes a spacer
            out.append("    { 0x257e108, { 0xf6, 0x03, 0x00, 0x00 }, { 0xfd, 0x07, 0x00, 0x00 } },")
            out.append("    { 0x257e10c, { 0x00, 0xa0, 0x32, 0x00 }, { 0x00, 0x20, 0x00, 0x00 } },")
            out.append(ln)
            continue
        if ln == FIRST:
            if version == 4:           # the HD plane is enlarged to what its block holds
                out.append("    { 0x257e120, { 0x00, 0x80, 0xca, 0x00 }, { 0x00, 0x70, 0xd6, 0x00 } },")
                continue
            if version == 3:           # the HD plane leaves the pool: its key word and its size word are sites
                out.append("    { 0x257e11c, { 0xf1, 0x03, 0x00, 0x00 }, { 0xfd, 0x07, 0x00, 0x00 } },")
                out.append("    { 0x257e120, { 0x00, 0x80, 0xca, 0x00 }, { 0x00, 0x10, 0x00, 0x00 } },")
            continue
        if version == 5 and ln.startswith(STOCK_GUARD):         # the spacer record's own first words and attributes are guards
            out.append("    { 0x257e100, 8, { 0x00, 0x00, 0x00, 0x00, 0x07, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00 } },")
            out.append("    { 0x257e110, 4, { 0x0f, 0x01, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00 } },")
        if version == 3 and ln.startswith(STOCK_GUARD):         # the key word is a site now: guard only type and the record's first words
            ln = "    { 0x257e114, 8, { 0x00, 0x00, 0x00, 0x00, 0x07, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00 } },"
        out.append(ln)
    text = "\n".join(out)
    sites, guards = (10, 23) if version in (1, 4) else (9, 24) if version == 2 else (12, 25) if version == 5 else (11, 23)
    text = text.replace("10 site(s), 23 guard(s)", "%d site(s), %d guard(s)" % (sites, guards))
    text = text.replace('#define WORDS_DESIGN "dmm7slot_zv_v1"', '#define WORDS_DESIGN "dmm7slot_zv_v%d"' % version)
    what = {5: "plus two words: the HD block's last 3f6 slot (record 0x257e100) becomes an 8 KB spacer (key 0x7fd), so the HD plane that follows it starts 3.3 MB earlier and has 17.4 MB to the block's end",
            4: "with the HD layout's plane (0x257e120) enlarged to 14,053,376 bytes (0xD67000), the most its block holds, instead of 14,942,208",
            2: "without its first word (the HD layout 0x29's plane at 0x257e120, which leaves that layout 884,736 bytes over its parent); that word is a guard here",
            3: "with its first word replaced by two: the HD layout's key 0x3f1 plane leaves the pool (key -> 0x7fd, size -> 4,096), as the 4K layout's eighth does"}[version]
    text = text.replace("/* Generated by helper_zv/gen_zv_write.py from modding/designs/dmm7slot_zv_v1.json (ZV-E1 2.02). Do not edit. */",
                        "/* dmm7slot_zv_v1 %s.\n   Derived by contrib/zv-e1/pal4224/make_dmm_variants.py from helper_zv/gen_zv_write.py's header for modding/designs/dmm7slot_zv_v1.json (ZV-E1 2.02). */" % what, 1)
    if version == 2:                   # the stock size word of the HD plane stays and is checked
        anchor = "    { 0x257e114, 12,"
        assert text.count(anchor) == 1
        text = text.replace(anchor, "    { 0x257e120, 4, { 0x00, 0x80, 0xca, 0x00, " + TAIL + "\n" + anchor)
    with open(H / ("expected_words_dmm7slot_zv_v%d.h" % version), "w", encoding="utf8", newline="\n") as f:
        f.write(text)
    return text


if __name__ == "__main__":
    for v in (2, 3, 4, 5):
        variant(v)
    v1 = json.loads((DES / "dmm7slot_zv_v1.json").read_text(encoding="utf8"))
    v3 = {k: v1[k] for k in ("build", "camera", "kind", "artifact", "dmmcfg_sha256", "table", "plane", "precondition", "restore", "spare_key")}
    hd = v1["sites"][0]
    v3.update({
        "design": "dmm7slot_zv_v3",
        "title": "The 4K layout's seven planes of 14,942,208 bytes, the eighth and the HD layout's plane out of the pool (key 0x7fd, 4,096 bytes): every plane under key 0x3f1 is then enlarged (eleven words)",
        "status": "built from dmm7slot_zv_v1 after a read of a ZV-E1's memory-manager table (dumpo, applied state): v1's HD word blacks the picture, v2 (no HD word) leaves one old-size plane in a ring of nine; not run on a camera",
        "sites": [{"ram_address": "0x257e11c", "old": "f1030000", "new": "fd070000", "note": "HD layout 0x29, its key 0x3f1 plane: key -> 0x7fd (it leaves the pool)"},
                  {"ram_address": hd["ram_address"], "old": hd["old"], "new": "00100000", "file_offset": hd["file_offset"], "note": "HD layout 0x29, that plane: size 13,271,040 -> 4,096"}] + v1["sites"][1:],
        "guards": [{"ram_address": "0x257e114", "bytes": "0000000007000000", "note": "the HD layout's record: type, as in the file"}] + [g for g in v1["guards"] if g["ram_address"] != "0x257e114"],
        "while_applied": ["every plane under key 0x3f1 is enlarged: the ring of nine takes nine of the 4K layout's fourteen", "shoot 4K only; HD and S&Q are not tested with it (the HD layout has no 4K plane)"]})
    with open(DES / "dmm7slot_zv_v3.json", "w", encoding="utf8", newline="\n") as f:
        f.write(json.dumps(v3, indent=1) + "\n")
    v5 = json.loads(json.dumps(v1))
    v5["design"] = "dmm7slot_zv_v5"
    v5["title"] = "dmm7slot_zv_v1 and the HD block's last 3f6 slot turned into an 8 KB spacer, so the HD plane (14,942,208 bytes) starts 3.3 MB earlier and has room for the whole 4224 x 2816 picture"
    v5["status"] = "derived from dmm7slot_zv_v1 after a dump showed the HD plane's picture runs past its block (garbage from row 2662 = 14,057,472 bytes at 1.25 bytes per pixel, whatever the declared size); not run on a camera"
    v5["sites"] = [{"ram_address": "0x257e108", "old": "f6030000", "new": "fd070000", "note": "HD layout 0x29, its last 3f6 slot: key -> 0x7fd (nothing asks for it)"},
                   {"ram_address": "0x257e10c", "old": "00a03200", "new": "00200000", "note": "HD layout 0x29, that slot: size 3,317,760 -> 8,192 (the plane after it is then 32 KB aligned and has 17,367,040 bytes to the block's end)"}] + v1["sites"]
    v5["guards"] = v1["guards"] + [{"ram_address": "0x257e100", "bytes": "0000000007000000", "note": "the spacer record's type, as in the file"},
                                   {"ram_address": "0x257e110", "bytes": "0f010000", "note": "the spacer record's attributes, as in the file"}]
    v5["layouts_after"] = {"0x29": {"total": 27 * 3317760 + 8192 + 14942208, "parent": 106954752, "spare": 106954752 - (27 * 3317760 + 8192 + 14942208)}, "0x2b": v1["layouts_after"]["0x2b"]}
    with open(DES / "dmm7slot_zv_v5.json", "w", encoding="utf8", newline="\n") as f:
        f.write(json.dumps(v5, indent=1) + "\n")
    v4 = json.loads(json.dumps(v1))
    v4["design"] = "dmm7slot_zv_v4"
    v4["title"] = "dmm7slot_zv_v1 with the HD layout's plane enlarged to 14,053,376 bytes (the most its block holds) instead of 14,942,208: the 4K layout's seven planes of 14,942,208 bytes, the eighth out of the pool"
    v4["status"] = "derived from dmm7slot_zv_v1 after two clips with the E16 variant showed the HD plane's capacity (garbage from row 2662 of 2816: 13,271,040 bytes hold 2662.4 rows); not run on a camera"
    v4["sites"][0] = dict(v1["sites"][0], new="00 70 d6 00".replace(" ", ""), note="HD layout 0x29, its one 4K plane: size 13,271,040 -> 14,053,376 (the HD block then has 4,096 bytes to spare; the picture needs about 14,036,600)")
    v4["layouts_after"] = {"0x29": {"total": 28 * 3317760 + 14053376, "parent": 106954752, "spare": 106954752 - (28 * 3317760 + 14053376)}, "0x2b": v1["layouts_after"]["0x2b"]}
    with open(DES / "dmm7slot_zv_v4.json", "w", encoding="utf8", newline="\n") as f:
        f.write(json.dumps(v4, indent=1) + "\n")
