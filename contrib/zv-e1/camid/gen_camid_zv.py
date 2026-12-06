"""Design camid_zv_v1 (ZV-E1 2.02; menus checked on one PAL ZV-E1, clip naming tested v1 only — v2 offline-emulated only): show the hidden Camera ID / Reel Number / Camera Position / Cam ID + Reel# Settings rows of File Settings
and the "Cam ID + Reel#" choice of File Name Format, without triggering BKID 0x02cf1728 (0x30fe) UNSETTLED reel-number scan lockout.

  python gen_camid_zv.py ZVE1_APPFW AV_CAM_BIN LCDCYCLE_HEADER OUT_HEADER_DIR OUT_DESIGN_DIR

What the firmware needs (re-derived here from the file, every number below is asserted):
  * the leaf File Settings 0x555fb48 lists eight items; the four items Cam ID + Reel# Settings (key 0xcc), Camera ID (0xcd), Reel Number (0xce) and Camera Position (0xcf) have the class word
    of column 13 (this camera) = 0 and the class word of column 0 = 1: four u16, 0 -> 1 (item + 0x2c + 26);
  * the choice records of Camera ID (26 of A..Z), Camera Position (3 of L / C / R) and File Name Format record 1 (Cam ID + Reel#) have the same word (record + 0x1c + 26) = 0 and column 0 = 1: 30 u16;
  * File Name Format (key 0xcb, property id 0x590 at item + 0x64, five choice records) takes the support of its choices from the table at 0x4ff4c00 (24 bytes per property id): the entry of
    0x590 is { function 0x28f8dbc, array 0x45670b0, count 5 }; the function returns array[index] for an index below the count, and the array is { 1, 0, 1, 1, 1 }: choice 1 is "not supported".
    One byte, 0x45670b1, 0 -> 1 (a read-only mapping of the code, written through /proc/self/mem like the kit's code sites).
  * Two guarded branch skips in the Cam ID / Reel naming handler (0x327e1e8: b.ne -> b #0x327e214; 0x3283ba8: b.ne -> b #0x3283be0) prevent setting app state 0x30fe (BKID 0x02cf1728, attr=0x0040)
    to 0 (UNSETTLED) while Cam ID + Reel# is active, which otherwise blocks Movie REC on all 46 appFw.so gates and persists across Camera Settings Reset.
Every site and every byte around it that this design relies on is guarded: the library refuses (writes nothing) if any is not as in the 2.02 file, then it applies all 38 sites or none.
Paired with camid_bkclamp_zv_v1 (C36..C38), which clamps Backup_write payloads for BKID 0x02cf1728 (0/1 -> 2 OFF) and BKID 0x02cf02a3 (1+ -> 0 Standard) so flash Backup.bin stays stock-safe.
"""
import hashlib
import json
import re
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ftp"))
sys.dont_write_bytecode = True
import gen_pageunhide_zv as G  # noqa: E402

ZV_SHA, FOFF, COLUMN, SRC = G.ZV_SHA, G.FOFF, G.COLUMN, 0
LEAF = 0x555FB48
ITEM_KEYS = {0xCC: "Cam ID + Reel# Settings", 0xCD: "Camera ID", 0xCE: "Reel Number", 0xCF: "Camera Position"}
REC_KEYS = {0xCB: "File Name Format", 0xCD: "Camera ID", 0xCF: "Camera Position"}
PID, PRED_TABLE, PRED_FN, ARRAY, ARRAY_N, SITE = 0x590, 0x4FF4C00, 0x28F8DBC, 0x45670B0, 5, 0x45670B1
FN_GUARD = [(PRED_FN, 16), (PRED_FN + 16, 16)]
STATE = 0x7E49C26                    # the bss byte that File Name Format's choice 1 reads as "unavailable" (non-zero = greyed): found with gen_ftpbytes_zv.decode on the File Settings leaf; 1 at stock in every live dump
# Prevent 0x30fe (BKID 0x02cf1728) from being set to 0 (UNSETTLED) in the reel-scan setup handlers:
SKIP_REEL_SITES = (
    (0x327E1E8, bytes.fromhex("61010054"), bytes.fromhex("0b000014"), "skip 0x30fe=0 UNSETTLED setter 1 (b.ne -> b #0x327e214)",
     [(0x327E1D4, 16), (0x327E1E4, 4), (0x327E1EC, 16), (0x327E868, 4), (0x327E880, 4)]),
    (0x3283BA8, bytes.fromhex("c1010054"), bytes.fromhex("0e000014"), "skip 0x30fe=0 UNSETTLED setter 2 (b.ne -> b #0x3283be0)",
     [(0x3283B98, 16), (0x3283BAC, 16), (0x3284384, 4), (0x32843B0, 4)]),
)
NAME = "camid_zv_v1"


def main(zv_path, av_path, lcd_header, hdr_dir, design_dir):
    z, av = Path(zv_path).read_bytes(), Path(av_path).read_bytes()
    assert hashlib.sha256(z).hexdigest() == ZV_SHA, "not the ZV-E1 2.02 appFw.so"
    rel = G.relocs(z)
    fo = lambda va: va - FOFF
    u16 = lambda va: struct.unpack_from("<H", z, fo(va))[0]
    u32 = lambda va: struct.unpack_from("<I", z, fo(va))[0]
    u64 = lambda va: struct.unpack_from("<Q", z, fo(va))[0]
    n_items = u32(LEAF + 0x60)
    assert n_items == 8 and u16(LEAF + G.LEAF_WORDS + 2 * COLUMN) == 1, "the leaf is not the visible File Settings page of eight items"
    items = {}
    for k in range(n_items):
        ent = LEAF + 0x70 + 16 * k
        assert (ent + 8) in rel
        items[u64(ent)] = u64(ent + 8)
    assert sorted(items) == list(range(0xC9, 0xD1))
    # ---- 1. the four items: every hidden-for-13 item of the page is one of the four, and the source column shows each
    patches, entries = [], []
    hidden = [key for key, p in items.items() if u16(p + G.ITEM_WORDS + 2 * COLUMN) == 0]
    assert sorted(hidden) == sorted(ITEM_KEYS), "the items hidden for column 13 are not exactly the four of the design: %s" % [hex(k) for k in hidden]
    item_sites = []
    for key in sorted(ITEM_KEYS):
        p = items[key]
        va = p + G.ITEM_WORDS + 2 * COLUMN
        assert u16(va) == 0 and u16(p + G.ITEM_WORDS + 2 * SRC) == 1, "item %#x: column %d is not 0 / column %d is not 1" % (key, COLUMN, SRC)
        assert all(r not in rel for r in range(va - 8, va + 10)), "a relocation lies beside site %#x" % va
        item_sites.append((va, "item %#x %s" % (key, ITEM_KEYS[key])))
    # ---- 2. the choice records
    rec_sites = []
    for key, p in sorted(items.items()):
        cnt, arr = u32(p + 0x54), u64(p + 0x58)
        for j in range(cnt):
            rec = arr + 0xB8 * j
            site = rec + G.REC_WORDS + 2 * COLUMN
            if u16(site) == 0 and u16(rec + G.REC_WORDS + 2 * SRC) == 1:
                assert key in REC_KEYS, "a hidden choice record of item %#x is not in the design" % key
                assert all(r not in rel for r in range(rec + 0x30, rec + 0x44))
                rec_sites.append((site, "%s %#x record %d" % (REC_KEYS[key], p, j), key, j))
    per = {k: [j for (_, _, kk, j) in rec_sites if kk == k] for k in REC_KEYS}
    assert per[0xCB] == [1] and per[0xCD] == list(range(26)) and per[0xCF] == [0, 1, 2], per
    assert len(rec_sites) == 30
    # ---- 3. the support table entry of File Name Format's property (the text byte's meaning)
    fnf = items[0xCB]
    assert u32(fnf + 0x64) == PID and u32(fnf + 0x54) == 5, "File Name Format is not property %#x with five choices" % PID
    ent = PRED_TABLE + 24 * PID
    assert rel.get(ent) == (1027, PRED_FN) and rel.get(ent + 8) == (1027, ARRAY) and u64(ent + 16) == ARRAY_N and (ent + 16) not in rel, "the support entry of property %#x is not { %#x, %#x, %d }" % (PID, PRED_FN, ARRAY, ARRAY_N)
    assert z[ARRAY:ARRAY + ARRAY_N] == bytes([1, 0, 1, 1, 1]) and z[ARRAY + ARRAY_N:ARRAY + 8] == bytes(3), "the support array is not { 1, 0, 1, 1, 1 }"
    assert ARRAY not in rel and SITE not in rel and all(a not in rel for a in range(ARRAY - 7, ARRAY + 8))
    # the lookup function, as the research found it: index in w0, array in x1, count in w2; array[index] for 0 <= index < count
    from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM
    ins = [(i.mnemonic, i.op_str) for i in Cs(CS_ARCH_ARM64, CS_MODE_ARM).disasm(z[PRED_FN:PRED_FN + 32], PRED_FN)]
    assert ins == [("cmp", "w0, w2"), ("mvn", "w3, w0"), ("cset", "w2, lt"), ("ands", "w3, w2, w3, lsr #31"), ("b.eq", "#0x28f8dd4"), ("ldrb", "w3, [x1, w0, sxtw]"), ("mov", "w0, w3"), ("ret", "")], ins
    # the entries that are in the ld table (data segment), with guards
    skip = [(va, va + 2) for va, _ in item_sites] + [(va, va + 2) for va, *_ in rec_sites]
    for va, what in item_sites:
        patches.append(dict(binary="appFw.so", kind="data", file_off=hex(fo(va)), va=hex(va), old="0000", new="0100", code=False, note=what))
        entries.append((va, 2, 1, b"\0\0", b"\1\0", what[:60]))
    for va, what, _, _ in rec_sites:
        patches.append(dict(binary="appFw.so", kind="data", file_off=hex(fo(va)), va=hex(va), old="0000", new="0100", code=False, note=what))
        entries.append((va, 2, 1, b"\0\0", b"\1\0", what[:60]))
    # the choice-1 "unavailable" byte (bss, plain byte, kind 4 as in ftpbytes): it is read by the inhibit function of the choice record 1 of item 0xcb
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "dsq"))
    from fwlib import Elf
    G2 = __import__("gen_ftpbytes_zv")
    G2.LEAF, G2.EXPECT_COUNT = LEAF, 8
    reads = {addr: role for role, addr, key, fn, getter in G2.decode(Elf(zv_path))}
    assert reads.get(STATE) == "item 0xcb choice 1 (option 667)", reads.get(STATE)
    entries.append((STATE, 1, 4, bytes([1]), bytes([0]), "state byte of File Name Format choice 1 (Cam ID + Reel#): 1 (greyed) -> 0"))
    patches.append(dict(binary="appFw.so", kind="bss", va=hex(STATE), old="01", new="00", code=False, note="state byte read by the inhibit function of File Name Format choice 1 (non-zero = greyed)"))
    spans = [(LEAF, LEAF + 0x6E)] + [(va - G.HALF, va + G.HALF) for va, _ in item_sites]
    for a, b in spans:
        entries += [(v, n, k, st, b"", "guard") for v, n, k, st in G.guard_span(z, rel, a, b, skip)]
    for va, what, _, _ in rec_sites:
        entries.append((va - 6, 6, 0, z[fo(va - 6):fo(va)], b"", "guard before"))
        entries.append((va + 2, 8, 0, z[fo(va + 2):fo(va + 10)], b"", "guard after"))
    entries += [(v, n, k, st, b"", "support entry of property %#x" % PID) for v, n, k, st in G.guard_span(z, rel, ent, ent + 24, [])]
    # a guard may not be the same bytes twice (record guards of neighbouring records do not touch: 0xb8 apart); merge identical duplicates by address, then require no overlap
    seen = {}
    for e in entries:
        key = (e[0], e[1])
        if key in seen:
            assert seen[key][:4] == e[:4], "two different entries at %#x" % e[0]
            continue
        seen[key] = e
    entries = sorted(seen.values())
    for a, b in zip(entries, entries[1:]):
        assert a[0] + a[1] <= b[0], "entries overlap: %#x+%d and %#x" % (a[0], a[1], b[0])
    for v, n, k, st, ch, nt in entries:
        if k == 0:
            assert z[fo(v):fo(v) + n] == st
        assert not (k == 1 and any(r in rel for r in range(v - 7, v + n))), "a relocation touches site %#x" % v
    # ---- 4. the code-segment table (first mapping, address = file offset): the kit's guards, the lookup function, the reel-scan skip branches, the array with its one site
    # Assert the two 0x30fe=0 setter bodies hold mov w0, #0x30fe and str wzr before guarding/patching the two branch skips.
    s0_u32 = lambda va: struct.unpack_from("<I", z, va)[0]
    assert s0_u32(0x327E868) == 0x52861FC0 and s0_u32(0x327E880) == 0xB900D3BF, "0x327e868/0x327e880 setter 1 mismatch"
    assert s0_u32(0x3284384) == 0x52861FC0 and s0_u32(0x32843B0) == 0xB91243BF, "0x3284384/0x32843b0 setter 2 mismatch"
    from capstone import Cs as _Cs, CS_ARCH_ARM64 as _A64, CS_MODE_ARM as _ARM
    _md = _Cs(_A64, _ARM)
    lm = [(va, n, 0, z[va:va + n], b"", "code guard") for va, n in G.CODE_GUARDS]
    lm += [(va, n, 0, z[va:va + n], b"", "support lookup function") for va, n in FN_GUARD]
    for va, old, new, note, guards in SKIP_REEL_SITES:
        assert z[va:va + 4] == old, "skip site %#x differs from stock" % va
        assert all(r not in rel for r in range(va - 7, va + 4)), "reloc touches skip site %#x" % va
        d_old = list(_md.disasm(old, va))[0]
        d_new = list(_md.disasm(new, va))[0]
        assert d_old.mnemonic == "b.ne" and d_new.mnemonic == "b" and d_old.op_str == d_new.op_str, (d_old, d_new)
        lm.append((va, 4, 1, old, new, note))
        for gv, gn in guards:
            assert z[gv:gv + gn] and all(r not in rel for r in range(gv - 7, gv + gn))
            lm.append((gv, gn, 0, z[gv:gv + gn], b"", "reel-scan skip guard"))
    lm += [(ARRAY, 1, 0, bytes([1]), b"", "support array, choice 0"), (SITE, 1, 1, bytes([0]), bytes([1]), "support array: choice 1 (Cam ID + Reel#) 0 -> 1"),
           (ARRAY + 2, 3, 0, bytes([1, 1, 1]), b"", "support array, choices 2..4")]
    lm.sort()
    for a, b in zip(lm, lm[1:]):
        assert a[0] + a[1] <= b[0], "code entries overlap: %#x+%d and %#x" % (a[0], a[1], b[0])
    assert all(va + n <= G.FIRST_LOAD_END for va, n, *_ in lm)
    patches.insert(0, dict(binary="appFw.so", kind="rodata", file_off=hex(SITE), va=hex(SITE), old="00", new="01", code=False, note="support array of property 0x590, choice 1 (Cam ID + Reel#)"))
    for va, old, new, note, _ in reversed(SKIP_REEL_SITES):
        patches.insert(0, dict(binary="appFw.so", kind="code", file_off=hex(va), va=hex(va), old=old.hex(), new=new.hex(), code=True, note=note))
    head = Path(lcd_header).read_text(encoding="utf8")
    av_block = re.search(r"static const struct mp_site mp_av\[\] = \{[^\n]*\n(.*?)\n\};", head, re.S).group(0)
    for m in re.finditer(r"\{ (0x[0-9a-f]+), (\d+), 0, \{ ([^}]*) \}", av_block):
        off, n, by = int(m.group(1), 16), int(m.group(2)), bytes(int(x, 16) for x in m.group(3).split(","))[:int(m.group(2))]
        assert av[off:off + n] == by, "av-cam.bin guard %#x differs from the firmware file" % off
    avs = [int(m.group(1), 16) for m in re.finditer(r"\{ (0x[0-9a-f]+), \d+, 0, \{", av_block)]
    first = min(avs) & ~0xFFF
    span = ((max(int(m.group(1), 16) + int(m.group(2)) for m in re.finditer(r"\{ (0x[0-9a-f]+), (\d+), 0, \{", av_block)) - first) + 0xFFF) & ~0xFFF
    mp_max = max(192, (len(entries) + 8 + 15) // 16 * 16)
    n_sites = sum(1 for e in entries if e[2] in (1, 4)) + sum(1 for e in lm if e[2] == 1)
    assert n_sites == 38 and len(patches) == 38
    hx = G.hx
    h = ["/* Generated by gen_camid_zv.py %s (ZV-E1 2.02). Do not edit. */" % NAME,
         "/* appFw.so %s... (2.02). kind 1: a site; kind 0: a guard; kind 2 (mp_ld only): a relocated pointer word. 38 sites: 3 in the code mapping (mp_lm: 2 reel-scan skip branches + 1 support byte), 34 class words and 1 plain bss byte (kind 4) in mp_ld. */" % ZV_SHA[:16],
         '#define MP_DESIGN "%s"' % NAME, '#define MP_LIB "appFw.so"', "#define MP_LD 1", "#define MP_MAX %d" % mp_max,
         "#define MP_AV_FIRST 0x%xUL" % first, "#define MP_AV_BYTES 0x%xUL" % span, "struct mp_site { u32 off; u8 len; u8 kind; u8 stock[16]; u8 changed[16]; };",
         av_block.replace("static const struct mp_site mp_av[] = {", "static const struct mp_site mp_av[] = {      /* av-cam.bin: file offsets */", 1),
         "static const struct mp_site mp_lm[] = {      /* appFw.so, first mapping: file offset = virtual address */"]
    h += ["    { 0x%x, %d, %d, { %s }, { %s } },   /* %s */" % (v, n, k, hx(s), hx(c), nt) for v, n, k, s, c, nt in lm] + ["};"]
    h.append("static const struct mp_site mp_ld[] = {      /* appFw.so data segment: virtual addresses (the load base is added) */")
    h += ["    { 0x%x, %d, %d, { %s }, { %s } },   /* %s */" % (v, n, k, hx(s), hx(c), nt) for v, n, k, s, c, nt in entries] + ["};"]
    h.append("static const u64 mp_ld_foff[] = {           /* file offsets of the entries of mp_ld (virtual address - 0x10000) */")
    h += ["    0x%x," % (0 if k == 4 else fo(v)) for v, n, k, *_ in entries] + ["};"]
    out = Path(hdr_dir)
    (out / ("expected_mp_%s.h" % NAME)).write_text("\n".join(h) + "\n", encoding="utf8")
    design = dict(design=NAME, title="ZV-E1 2.02: show Camera ID, Reel Number, Camera Position, Cam ID + Reel# Settings and the Cam ID + Reel# file name format + skip 0x30fe UNSETTLED reel-scan lockout (v2, offline-emulated only)",
                  generated_by="contrib/zv-e1/camid/gen_camid_zv.py", library="appFw.so", artifact_sha256={"appFw.so": ZV_SHA}, build="zve1_202",
                  mechanism="readcheck.c levels 19 / 20 with MP_LD: 3 sites in the code mapping (2 reel-scan skip branches + 1 support byte), 34 u16 of the data segment and 1 plain bss byte, all or none; paired with camid_bkclamp_zv_v1",
                  class_column=dict(column=COLUMN, copied_from_column=SRC, leaf_descriptor=hex(LEAF)),
                  support=dict(property=hex(PID), table_entry=hex(ent), function=hex(PRED_FN), array=hex(ARRAY), site=hex(SITE)),
                  code_guards=[dict(va=hex(v), len=n, stock=s.hex(), what=nt) for v, n, k, s, c, nt in lm if k == 0],
                  not_checked=["v2 on a camera (only v1 menus + clip naming were tested; v2 0x30fe skip + bkclamp offline-emulated only)"], patches=patches)
    (Path(design_dir) / (NAME + ".json")).write_text(json.dumps(design, indent=1) + "\n", encoding="utf8")
    print("%s: %d sites (3 code, 4 items, 30 records, 1 state byte), %d ld entries, %d lm entries, MP_MAX %d" % (NAME, n_sites, len(entries), len(lm), mp_max))


if __name__ == "__main__":
    if len(sys.argv) != 6:
        raise SystemExit(__doc__)
    main(*sys.argv[1:])
