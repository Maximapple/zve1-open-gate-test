"""Design pageunhide (ZV-E1 2.02): give a hidden menu page, its items or its choice records the class-column flag of a column that shows them, for this camera's column 13.

  python gen_pageunhide_zv.py LEAF SRC_COLUMN MODE NAME ZVE1_APPFW AV_CAM_BIN LCDCYCLE_HEADER OUT_DIR

  LEAF         leaf descriptor address, e.g. 0x558de20 (the Wi-Fi-only FTP page) or 0x5552d30 (the Remote Shoot Function page with PC Remote Cnct Method)
  SRC_COLUMN   a column that shows the page and every item you want (the page's own list tells which)
  MODE         cols: the leaf's class word and its items' class words (u16 at leaf + 0x3a / item + 0x2c, + 2 * column); recs: the items' choice records (record + 0x1c)
  NAME         design name, e.g. ftpcols2_zv_v1

Same method as the other menu-word designs (readcheck.c levels 19 / 20 with -DMP_LD): every site must hold 0 in the file with the source column's 1 beside it; no relocation lies in or beside a site;
plain bytes around each site and the relocated pointer words of the leaf head are guarded and must be as in the file when the library runs. Not checked here (the library checks at run time): the live camera.
The items are found from the leaf itself (count at +0x60, {key, pointer} pairs from +0x70), so nothing is copied from a list.
"""
import hashlib
import json
import re
import struct
import sys
from pathlib import Path

ZV_SHA = "88146fa5f5844b45de9f20ab5f1750aa6e821e10658af37f88ce7d4d76a833f8"
FOFF = 0x10000
COLUMN = 13
LEAF_WORDS, ITEM_WORDS, REC_WORDS = 0x3A, 0x2C, 0x1C
CODE_GUARDS = [(0x0, 16), (0x19149AC, 16), (0x1CAE51C, 16), (0x1CA1788, 16), (0x1CB4798, 16), (0x3A64BC0, 16), (0x1D6C0A0, 16)]
FIRST_LOAD_END = 0x4AFB000
HALF = 26


def relocs(z):
    shoff = struct.unpack_from("<Q", z, 0x28)[0]
    es, n, si = struct.unpack_from("<HHH", z, 0x3A)
    secs = [struct.unpack_from("<IIQQQQIIQQ", z, shoff + i * es) for i in range(n)]
    nm = lambda s: z[secs[si][4] + s:z.index(b"\0", secs[si][4] + s)].decode()
    rela = [s for s in secs if nm(s[0]) == ".rela.dyn"][0]
    out = {}
    for o in range(rela[4], rela[4] + rela[5], 24):
        off, info, add = struct.unpack_from("<QQq", z, o)
        out[off] = (info & 0xFFFFFFFF, add)
    return out


def hx(b):
    return ", ".join("0x%02x" % x for x in b.ljust(16, b"\0"))


def guard_span(z, rel, a, b, skip):
    fo = lambda va: va - FOFF
    out, va = [], a
    while va < b:
        if any(s <= va < e for s, e in skip):
            va = max(e for s, e in skip if s <= va < e)
            continue
        if va in rel:
            typ, add = rel[va]
            assert typ == 1027 and va + 8 <= b and struct.unpack_from("<q", z, fo(va))[0] == add, "relocated word at %#x is not a plain relative relocation inside the span" % va
            assert not any(s < va + 8 and va < e for s, e in skip)
            out.append((va, 8, 2, struct.pack("<Q", add)))
            va += 8
            continue
        assert not any(r < va < r + 8 for r in range(va - 7, va) if r in rel), "the span starts inside a relocated word at %#x" % va
        end = va
        while end < b and end - va < 16 and end not in rel and not any(s <= end < e for s, e in skip):
            end += 1
        assert end > va
        out.append((va, end - va, 0, z[fo(va):fo(end)]))
        va = end
    return out


def main(leaf_s, src_s, mode, name, zv_path, av_path, lcd_header, out_dir):
    leaf, src = int(leaf_s, 0), int(src_s)
    z, av = Path(zv_path).read_bytes(), Path(av_path).read_bytes()
    assert hashlib.sha256(z).hexdigest() == ZV_SHA, "not the ZV-E1 2.02 appFw.so"
    rel = relocs(z)
    fo = lambda va: va - FOFF
    u16 = lambda va: struct.unpack_from("<H", z, fo(va))[0]
    u32 = lambda va: struct.unpack_from("<I", z, fo(va))[0]
    u64 = lambda va: struct.unpack_from("<Q", z, fo(va))[0]
    n_items = u32(leaf + 0x60)
    assert 1 <= n_items <= 200
    items = []
    for k in range(n_items):
        ent = leaf + 0x70 + 16 * k
        assert (ent + 8) in rel
        items.append((u64(ent), u64(ent + 8)))
    objs = sorted({p for _, p in items})
    patches, entries = [], []
    if mode == "cols":
        sites = [(leaf + LEAF_WORDS + 2 * COLUMN, leaf + LEAF_WORDS + 2 * src, "leaf")]
        sites += [(p + ITEM_WORDS + 2 * COLUMN, p + ITEM_WORDS + 2 * src, "item %#x" % p) for p in objs]
        sites = [s for s in sites if u16(s[0]) == 0 and u16(s[1]) == 1]
        for va, sv, what in sites:
            assert all(r not in rel for r in range(va - 8, va + 10)), "a relocation lies beside site %#x" % va
            patches.append(dict(binary="appFw.so", kind="data", file_off=hex(fo(va)), va=hex(va), old="0000", new="0100", code=False, note=what))
        skip = [(int(p["va"], 16), int(p["va"], 16) + 2) for p in patches]
        spans = [(leaf, leaf + 0x6E)] + [(int(p["va"], 16) - HALF, int(p["va"], 16) + HALF) for p in patches[1:]]
        for a, b in spans:
            entries += [(v, n, k, st, b"", "guard") for v, n, k, st in guard_span(z, rel, a, b, skip)]
        entries += [(int(p["va"], 16), 2, 1, b"\0\0", b"\1\0", p["note"][:60]) for p in patches]
    else:
        for obj in objs:
            cnt, arr = u32(obj + 0x54), u64(obj + 0x58)
            for j in range(cnt):
                rec = arr + 0xB8 * j
                words = [u16(rec + REC_WORDS + 2 * c) for c in range(19)]
                site = rec + REC_WORDS + 2 * COLUMN
                if words[COLUMN] != 0 or words[src] != 1:
                    continue
                assert all(r not in rel for r in range(rec + 0x30, rec + 0x44)), "a relocation lies in the span of record %#x" % rec
                patches.append(dict(binary="appFw.so", kind="data", file_off=hex(fo(site)), va=hex(site), old="0000", new="0100", code=False, note="object %#x record %d" % (obj, j)))
                entries.append((site, 2, 1, b"\0\0", b"\1\0", patches[-1]["note"][:60]))
                entries.append((site - 6, 6, 0, z[fo(site - 6):fo(site)], b"", "guard before"))
                entries.append((site + 2, 8, 0, z[fo(site + 2):fo(site + 10)], b"", "guard after"))
    entries.sort()
    assert all(a[0] + a[1] <= b[0] for a, b in zip(entries, entries[1:])), "entries overlap"
    MP_MAX = 192
    assert len(entries) <= MP_MAX, "%d entries" % len(entries)
    lm = [(va, n, 0, z[va:va + n], b"", "code guard") for va, n in CODE_GUARDS]
    lm.sort()
    head = Path(lcd_header).read_text(encoding="utf8")
    av_block = re.search(r"static const struct mp_site mp_av\[\] = \{[^\n]*\n(.*?)\n\};", head, re.S).group(0)
    for m in re.finditer(r"\{ (0x[0-9a-f]+), (\d+), 0, \{ ([^}]*) \}", av_block):
        off, n, by = int(m.group(1), 16), int(m.group(2)), bytes(int(x, 16) for x in m.group(3).split(","))[:int(m.group(2))]
        assert av[off:off + n] == by, "av-cam.bin guard %#x differs from the firmware file" % off
    print("%s: leaf %#x '%s', %d items, %d sites (%s), %d ld entries" % (name, leaf, "", n_items, len(patches), mode, len(entries)))
    design = dict(design=name, title="ZV-E1 2.02: class-column flag of column %d for leaf %#x (%s), copied from column %d" % (COLUMN, leaf, mode, src), generated_by="gen_pageunhide_zv.py",
                  library="appFw.so", artifact_sha256={"appFw.so": ZV_SHA}, build="zve1_202", mechanism="readcheck.c levels 19 / 20 with MP_LD",
                  class_column=dict(column=COLUMN, copied_from_column=src, leaf_descriptor=hex(leaf), mode=mode),
                  code_guards=[dict(va=hex(v), len=n, stock=s.hex()) for v, n, _, s, _, _ in lm], not_checked=["that FTP works end to end: the settings UI was usable on one PAL ZV-E1 (2.02) with Wi-Fi Connect on, no transfer to a server was tested", "against a live dump (the library checks the live bytes before writing)"], patches=patches)
    out = Path(out_dir)
    (out / (name + ".json")).write_text(json.dumps(design, indent=1) + "\n", encoding="utf8")
    h = ["/* Generated by gen_pageunhide_zv.py %s (ZV-E1 2.02). Do not edit. */" % name, "/* appFw.so %s... (2.02). kind 1: a site; kind 0: a guard; kind 2 (mp_ld only): a relocated pointer word. */" % ZV_SHA[:16],
         '#define MP_DESIGN "%s"' % name, '#define MP_LIB "appFw.so"', "#define MP_LD 1", "#define MP_MAX %d" % MP_MAX]
    avs = [int(m.group(1), 16) for m in re.finditer(r"\{ (0x[0-9a-f]+), \d+, 0, \{", av_block)]
    first = min(avs) & ~0xFFF
    span = ((max(int(m.group(1), 16) + int(m.group(2)) for m in re.finditer(r"\{ (0x[0-9a-f]+), (\d+), 0, \{", av_block)) - first) + 0xFFF) & ~0xFFF
    h += ["#define MP_AV_FIRST 0x%xUL" % first, "#define MP_AV_BYTES 0x%xUL" % span, "struct mp_site { u32 off; u8 len; u8 kind; u8 stock[16]; u8 changed[16]; };"]
    h.append(av_block.replace("static const struct mp_site mp_av[] = {", "static const struct mp_site mp_av[] = {      /* av-cam.bin: file offsets */", 1))
    h.append("static const struct mp_site mp_lm[] = {      /* appFw.so, first mapping: file offset = virtual address */")
    h += ["    { 0x%x, %d, %d, { %s }, { %s } }," % (v, n, k, hx(s), hx(c)) for v, n, k, s, c, _ in lm] + ["};"]
    h.append("static const struct mp_site mp_ld[] = {      /* appFw.so data segment: virtual addresses (the load base is added) */")
    h += ["    { 0x%x, %d, %d, { %s }, { %s } },   /* %s */" % (v, n, k, hx(s), hx(c), nt) for v, n, k, s, c, nt in entries] + ["};"]
    h.append("static const u64 mp_ld_foff[] = {           /* file offsets of the entries of mp_ld (virtual address - 0x10000) */")
    h += ["    0x%x," % fo(v) for v, *_ in entries] + ["};"]
    (out / ("expected_mp_%s.h" % name)).write_text("\n".join(h) + "\n", encoding="utf8")


if __name__ == "__main__":
    if len(sys.argv) != 9:
        raise SystemExit(__doc__)
    main(*sys.argv[1:])
