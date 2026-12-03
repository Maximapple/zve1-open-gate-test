"""Design ftpsub_zv_v1 (ZV-E1 2.02; part of the FTP settings UI stack: the Save / Load page was usable on one PAL ZV-E1): the FTP Save/Load settings page (descriptor 0x5552d30, item 0x6d7).

  python gen_ftpsub_zv.py ZVE1_APPFW AV_CAM_BIN LIVE_DUMPF_RESULT LCDCYCLE_HEADER OUT_DIR

The page opens on the ZV-E1 but is empty: the descriptor, its 14 condition objects and their rows carry per-model class words that are 1 for the newer cameras (columns 14 / 15..18: GL, FX3,
FX30, A7 IV) and 0 for this camera's column 13. This writes column 15's value (1) into column 13 of the descriptor, of every condition object that is 1 in column 15 and 0 in column 13, and of
their rows by the same test. Objects and rows that are 0 in column 15 (hidden or older-camera-only) are not touched.
"""
import hashlib
import json
import re
import struct
import sys
from pathlib import Path

ZV_SHA = "88146fa5f5844b45de9f20ab5f1750aa6e821e10658af37f88ce7d4d76a833f8"
FOFF = 0x10000
COLUMN, SRC_COLUMN = 13, 15
REC_WORDS = 0x1C                           # record + 0x1c: u16 per column
OBJ_COL13 = 0x46                           # condition object + 0x2c + 2 * 13 (the site ftpcols writes)
CODE_GUARDS = [(0x0, 16), (0x19149AC, 16), (0x1CAE51C, 16), (0x1CA1788, 16), (0x1CB4798, 16), (0x3A64BC0, 16), (0x1D6C0A0, 16)]
FIRST_LOAD_END = 0x4AFB000


def relocs(z):
    shoff = struct.unpack_from("<Q", z, 0x28)[0]
    es, n, si = struct.unpack_from("<HHH", z, 0x3A)
    secs = [struct.unpack_from("<IIQQQQIIQQ", z, shoff + i * es) for i in range(n)]
    nm = lambda s: z[secs[si][4] + s:z.index(b"\0", secs[si][4] + s)].decode()
    rela = [s for s in secs if nm(s[0]) == ".rela.dyn"][0]
    return {struct.unpack_from("<Q", z, o)[0] for o in range(rela[4], rela[4] + rela[5], 24)}


def hx(b):
    return ", ".join("0x%02x" % x for x in b.ljust(16, b"\0"))


def main(zv_path, av_path, dump_path, lcd_header, out_dir):
    z, av = Path(zv_path).read_bytes(), Path(av_path).read_bytes()
    assert hashlib.sha256(z).hexdigest() == ZV_SHA, "not the ZV-E1 2.02 appFw.so"
    rel = relocs(z)
    u16 = lambda va: struct.unpack_from("<H", z, va - FOFF)[0]
    u32 = lambda va: struct.unpack_from("<I", z, va - FOFF)[0]
    u64 = lambda va: struct.unpack_from("<Q", z, va - FOFF)[0]
    desc = 0x5552D30
    assert u32(desc + 0x18) == 0x6D7 and u32(desc + 0x60) == 14
    patches, entries, skipped = [], [], []

    def add(site, src, note):
        assert u16(site) == 0 and u16(src) == 1, "unexpected words at %#x" % site
        assert all(r not in rel for r in range(site - 8, site + 12)), "a relocation lies beside %#x" % site
        patches.append(dict(binary="appFw.so", kind="data", file_off=hex(site - FOFF), va=hex(site), old="0000", new="0100", code=False, note=note))
        entries.append((site, 2, 1, b"\0\0", b"\1\0", note[:60]))
        entries.append((site - 6, 6, 0, z[site - 6 - FOFF:site - FOFF], b"", "guard before"))
        entries.append((site + 2, 8, 0, z[site + 2 - FOFF:site + 10 - FOFF], b"", "guard after"))

    site = desc + 0x3A + 2 * COLUMN
    add(site, desc + 0x3A + 2 * SRC_COLUMN, "descriptor %#x word column 13" % desc)
    for k in range(14):
        obj = u64(desc + 0x70 + 16 * k + 8)
        if not (u16(obj + OBJ_COL13) == 0 and u16(obj + OBJ_COL13 + 4) == 1):
            skipped.append(hex(obj))
            continue
        add(obj + OBJ_COL13, obj + OBJ_COL13 + 4, "object %#x word column 13" % obj)
        cnt, arr = u32(obj + 0x54), u64(obj + 0x58)
        for j in range(cnt):
            rec = arr + 0xB8 * j
            if u16(rec + REC_WORDS + 2 * COLUMN) == 0 and u16(rec + REC_WORDS + 2 * SRC_COLUMN) == 1:
                add(rec + REC_WORDS + 2 * COLUMN, rec + REC_WORDS + 2 * SRC_COLUMN, "object %#x record %d class word column 13" % (obj, j))
            else:
                skipped.append("%#x rec %d" % (obj, j))
    entries.sort()
    assert all(a[0] + a[1] <= b[0] for a, b in zip(entries, entries[1:])), "entries overlap"
    MP_MAX = 192
    assert len(entries) <= MP_MAX
    lm = []
    for va, n in CODE_GUARDS:
        assert va + n <= FIRST_LOAD_END
        lm.append((va, n, 0, z[va:va + n], b"", "code guard"))
    lm.sort()

    head = Path(lcd_header).read_text(encoding="utf8")
    av_block = re.search(r"static const struct mp_site mp_av\[\] = \{[^\n]*\n(.*?)\n\};", head, re.S).group(0)
    for m in re.finditer(r"\{ (0x[0-9a-f]+), (\d+), 0, \{ ([^}]*) \}", av_block):
        off, n, by = int(m.group(1), 16), int(m.group(2)), bytes(int(x, 16) for x in m.group(3).split(","))[:int(m.group(2))]
        assert av[off:off + n] == by, "av-cam.bin guard %#x differs from the firmware file" % off

    live_base, rng = None, []
    for line in Path(dump_path).read_text(errors="replace").splitlines():
        if line.strip().startswith("appfw base"):
            live_base = int(line.split()[2], 16)
        if line.startswith("appdata "):
            p = line.split()
            rng.append((int(p[2], 16), bytes.fromhex(p[3])))
    assert live_base
    covered = 0
    for va, n, kind, stock, changed, note in entries:
        hit = [(a, b) for a, b in rng if a <= va and va + n <= a + len(b)]
        assert hit, "the live dump does not cover %#x (%s)" % (va, note)
        a, b = hit[0]
        assert b[va - a:va - a + n] == stock, "live camera differs from the file at %#x (%s)" % (va, note)
        covered += 1
    print("checks passed: %d sites (descriptor, objects and records), %d ld entries, %d code guards; the live dump agrees on all %d entries" % (len(patches), len(entries), len(lm), covered))

    design = dict(design="ftpsub_zv_v1", title="ZV-E1 2.02: FTP page entries 0x282 and 0x283 and their rows get the class-column flag, for column 13",
                  generated_by="gen_ftpsub_zv.py", library="appFw.so", artifact_sha256={"appFw.so": ZV_SHA}, build="zve1_202",
                  mechanism="readcheck.c levels 19 / 20 with MP_LD (data-segment table written through /proc/self/mem)",
                  class_column=dict(column=COLUMN, copied_from_column=SRC_COLUMN, words="u16 at record + 0x1c + 2 * column"),
                  code_guards=[dict(va=hex(v), len=n, stock=s.hex()) for v, n, _, s, _, _ in lm],
                  left_alone=dict(items=skipped, why="0 in column 15 as well: hidden for the newer cameras or shown only by older ones"),
                  not_checked=["that FTP works end to end: the settings UI was usable on one PAL ZV-E1 (2.02) with Wi-Fi Connect on, no transfer to a server was tested", "that these two entries are FTP settings the ZV-E1 should have (the evidence: GL, FX30 and A7 IV show them)", "that choosing On starts FTP"],
                  patches=patches)
    out = Path(out_dir)
    with open(out / "ftpsub_zv_v1.json", "w", encoding="utf8", newline="\n") as f:
        f.write(json.dumps(design, indent=1) + "\n")
    h = ["/* Generated by gen_ftpsub_zv.py from ftpsub_zv_v1.json (ZV-E1 2.02). Do not edit. */",
         "/* appFw.so %s... (2.02). kind 1: a site; kind 0: a guard (bytes as in the file). */" % ZV_SHA[:16],
         '#define MP_DESIGN "ftpsub_zv_v1"', '#define MP_LIB "appFw.so"', "#define MP_LD 1", "#define MP_MAX %d" % MP_MAX]
    avs = [int(m.group(1), 16) for m in re.finditer(r"\{ (0x[0-9a-f]+), \d+, 0, \{", av_block)]
    first = min(avs) & ~0xFFF
    span = ((max(int(m.group(1), 16) + int(m.group(2)) for m in re.finditer(r"\{ (0x[0-9a-f]+), (\d+), 0, \{", av_block)) - first) + 0xFFF) & ~0xFFF
    h += ["#define MP_AV_FIRST 0x%xUL                 /* av-cam.bin: guards only, nothing written there */" % first, "#define MP_AV_BYTES 0x%xUL" % span,
          "struct mp_site { u32 off; u8 len; u8 kind; u8 stock[16]; u8 changed[16]; };"]
    h.append(av_block.replace("static const struct mp_site mp_av[] = {", "static const struct mp_site mp_av[] = {      /* av-cam.bin: file offsets */", 1))
    h.append("static const struct mp_site mp_lm[] = {      /* appFw.so, first mapping: file offset = virtual address */")
    h += ["    { 0x%x, %d, %d, { %s }, { %s } }," % (v, n, k, hx(s), hx(c)) for v, n, k, s, c, _ in lm] + ["};"]
    h.append("static const struct mp_site mp_ld[] = {      /* appFw.so data segment: virtual addresses (the load base is added) */")
    h += ["    { 0x%x, %d, %d, { %s }, { %s } },   /* %s */" % (v, n, k, hx(s), hx(c), nt) for v, n, k, s, c, nt in entries] + ["};"]
    h.append("static const u64 mp_ld_foff[] = {           /* file offsets of the entries of mp_ld (virtual address - 0x10000) */")
    h += ["    0x%x," % (v - FOFF) for v, *_ in entries] + ["};"]
    with open(out / "expected_mp_ftpsub_zv_v1.h", "w", encoding="utf8", newline="\n") as f:
        f.write("\n".join(h) + "\n")
    print("wrote", out / "ftpsub_zv_v1.json", out / "expected_mp_ftpsub_zv_v1.h")


if __name__ == "__main__":
    if len(sys.argv) != 6:
        raise SystemExit(__doc__)
    main(*sys.argv[1:])
