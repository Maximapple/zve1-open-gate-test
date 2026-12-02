"""Design ceiiso_zv_v1 (ZV-E1 2.02, research, local, NEVER RUN on a camera): an ADDITION to cineei2 that makes the stock "Cine EI forces the ISO to the base ISO" rule work on this body. DATA ONLY: one 8-byte pointer.

  python gen_ceiiso_zv.py ZVE1_APPFW OUT_DIR   -> OUT_DIR/expected_ce_ceiiso_zv_v1.h and ceiiso_zv_v1.json

THE PROBLEM (camera, research/eiround1 + ceicells): with the camera's ISO on AUTO when Cine EI is chosen the live view is black (EI = base ISO 12800) or blown out; with a MANUAL ISO (the base value) it is normal.
WHY (task XB, research/ceixbody/README.md, ~90 %): the stock engine forces ISO := the base ISO when Cine EI is picked (the chain 812 CINE_EI -> 813 -> 817 -> kind-1 rules on 818 -> kind-1 force of PRM 1293), but only
for bodies whose menu-item class (PRM_FEATURE_MANAGER_menu_item, rule source 107) has an entry in the class map: LAX (4404) and ALCIN_UUD (4405: base 800 / 12800). The ZV-E1 is class SA (4408), whose slot is EMPTY
(all zero), so the force never fires; only the grey-out half of the stock behaviour works (ISO greyed and left on AUTO).
THE MAP: the rule object at 0x4bcb8d0 holds the pointer to the class map 0x5a798f8 (one 8-byte slot per class value, slot = 0x5a798f8 + 8 * (class - 4403)): 0x5a79900 (LAX) -> lo + 0x4c17f60, 0x5a79908 (ALCIN_UUD) -> lo + 0x4c1ff60
(both are R_AARCH64_RELATIVE entries in .rela.dyn; the loader adds the library base), all other slots 0, SA = 0x5a79920.
THE FIX: *(0x5a79920) := *(0x5a79908) read LIVE (never a constant: the library base is random). Put back: 0x5a79920 := 0. The slots are in .data (writable, not RELRO), like the menu class bytes cineei2 already writes.
Guards (all asserted against the file here, re-checked at run time by the helper): the 5 neighbouring slots (0 / LAX pointer / 0 / 0), the rule object's table pointer and its source / size word, the source slot's run-time value = lo + 0x4c1ff60.
Same effect on the stock FX3 / A7S III firmware (class ALCIN_UUD): ISO forced to the base value, the user's request stays AUTO."""
import hashlib
import json
import struct
import sys
from pathlib import Path

ZV_SHA = "88146fa5f5844b45de9f20ab5f1750aa6e821e10658af37f88ce7d4d76a833f8"
NAME = "ceiiso_zv_v1"
SRC_VA, DST_VA = 0x5A79908, 0x5A79920
TABLE_VA = 0x5A798F8
RULE_OBJ = 0x4BCB8D0
SLOT_CLASS = {0x5A798F8: 4403, 0x5A79900: 4404, 0x5A79908: 4405, 0x5A79910: 4406, 0x5A79918: 4407, 0x5A79920: 4408}
GUARD_VAS = (0x5A798F8, 0x5A79900, SRC_VA, 0x5A79910, 0x5A79918, RULE_OBJ, RULE_OBJ + 8)


def segs(z):
    phoff = struct.unpack_from("<Q", z, 0x20)[0]
    es, n = struct.unpack_from("<HH", z, 0x36)
    out = []
    for i in range(n):
        t, fl, off, va, pa, fsz, msz, al = struct.unpack_from("<IIQQQQQQ", z, phoff + i * es)
        if t == 1:
            out.append((off, va, fsz, msz, fl))
    return out


def foff(z, va):
    for off, v, fsz, msz, fl in segs(z):
        if v <= va < v + fsz:
            return off + va - v
    raise AssertionError("va %#x is not file backed" % va)


def relative_relocs(z):
    shoff = struct.unpack_from("<Q", z, 0x28)[0]
    es, n, si = struct.unpack_from("<HHH", z, 0x3A)
    secs = [struct.unpack_from("<IIQQQQIIQQ", z, shoff + i * es) for i in range(n)]
    nm = lambda s: z[secs[si][4] + s:z.index(b"\0", secs[si][4] + s)].decode()
    rd = [s for s in secs if nm(s[0]) == ".rela.dyn"][0]
    rel = {}
    for k in range(rd[5] // 24):
        off, info, add = struct.unpack_from("<QQq", z, rd[4] + 24 * k)
        rel[off] = (info & 0xFFFFFFFF, add)
    return rel


def main(appfw, out_dir):
    z = Path(appfw).read_bytes()
    assert hashlib.sha256(z).hexdigest() == ZV_SHA, "not the ZV-E1 2.02 appFw.so"
    rel = relative_relocs(z)
    sg = [s for s in segs(z) if s[1] <= SRC_VA < s[1] + s[2]][0]
    assert sg[4] & 2, "the data segment holding the class map is not writable"       # PF_W
    relro = [s for s in range(0)]                                                       # (the GNU_RELRO range ends at 0x567d000 < 0x5a798f8: asserted next)
    assert TABLE_VA > 0x567D000, "the class map lies in the RELRO range"
    # the table and the slots
    assert DST_VA - TABLE_VA == 8 * (4408 - 4403) and SRC_VA - TABLE_VA == 8 * (4405 - 4403)
    guards = []
    for va in GUARD_VAS:
        v = struct.unpack_from("<Q", z, foff(z, va))[0]
        if va in rel:
            assert rel[va][0] == 0x403, "slot %#x is not an R_AARCH64_RELATIVE entry" % va
            guards.append((va, 1, rel[va][1]))                   # run time value = lo + addend
            assert v == rel[va][1] or v == 0, "slot %#x: file value %#x vs addend %#x" % (va, v, rel[va][1])
        else:
            guards.append((va, 0, v))                           # run time value = the constant
    assert DST_VA not in rel and struct.unpack_from("<Q", z, foff(z, DST_VA))[0] == 0, "the SA slot is not an empty, relocation-free slot"
    gmap = {va: (k, v) for va, k, v in guards}
    assert gmap[0x5A798F8] == (0, 0) and gmap[0x5A79910] == (0, 0) and gmap[0x5A79918] == (0, 0)
    assert gmap[0x5A79900] == (1, 0x4C17F60) and gmap[SRC_VA] == (1, 0x4C1FF60)
    assert gmap[RULE_OBJ] == (1, TABLE_VA) and gmap[RULE_OBJ + 8] == (0, 0x6B00000332)
    # what the two slot targets are (for the notes): both are 0x20-byte records {ptr, 0, 2, 0, ptr, 0, 1, 0}
    for add in (0x4C17F60, 0x4C1FF60):
        w = struct.unpack_from("<8I", z, foff(z, add))
        assert w[2] == 2 and w[6] == 1 and w[1] == 0 and w[3] == 0, [hex(x) for x in w]
    h = ["/* Generated by gen_ceiiso_zv.py ceiiso_zv_v1, every value checked against appFw.so %s... (ZV-E1, 2.02). Do not edit. */" % ZV_SHA[:16],
         '#define CE_DESIGN "%s"' % NAME,
         "#define CE_SRC_VA 0x%xu" % SRC_VA, "#define CE_DST_VA 0x%xu" % DST_VA, "#define CE_SRC_ADD 0x%xull" % gmap[SRC_VA][1], "#define CE_NGUARD %du" % len(guards),
         "/* kind 0: the 8 bytes at va must equal val; kind 1: they must equal (appFw.so load base + val) */",
         "static const struct ce_guard { u32 va; u32 kind; u64 val; } ce_guards[CE_NGUARD] = {"]
    h += ["    { 0x%xu, %du, 0x%xull }," % (va, k, v) for va, k, v in guards]
    h += ["};"]
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / ("expected_ce_%s.h" % NAME)).write_bytes(("\n".join(h) + "\n").encode("ascii"))
    des = dict(design=NAME, build="zve1_202", camera="ZV-E1, firmware 2.02", title="Cine EI forces the ISO to the base ISO (research, an addition to cineei2): the class map slot of the ZV-E1's menu-item class SA gets the pointer of the ALCIN_UUD slot",
               source="own design after task XB", artifact_sha256={"appFw.so": ZV_SHA}, src_va=hex(SRC_VA), dst_va=hex(DST_VA), src_addend=hex(gmap[SRC_VA][1]), table_va=hex(TABLE_VA), rule_object=hex(RULE_OBJ),
               guards=[dict(va=hex(va), kind="lo+val" if k else "const", val=hex(v), cls=SLOT_CLASS.get(va)) for va, k, v in guards],
               patches=[dict(binary="appFw.so", kind="D-ptr", va=hex(DST_VA), old="0000000000000000", new="(appFw.so load base + %#x) copied live from %#x" % (gmap[SRC_VA][1], SRC_VA), code=False,
                             note="class map slot of TYPE_MENU_ITEM_SA (4408) := the ALCIN_UUD slot (4405)")],
               not_checked=["on a camera", "an engine-internal cache of the class-map pointer", "that the effective ISO reaches the sequences exactly as a manual pick does"])
    (out / ("%s.json" % NAME)).write_bytes((json.dumps(des, indent=1) + "\n").encode("utf8"))
    print("ceiiso design: %d guards (%d relocated pointers), 1 data pointer %#x := *%#x (lo + %#x); data segment %#x..%#x writable, class map %#x after the RELRO end 0x567d000" %
          (len(guards), sum(1 for g in guards if g[1]), DST_VA, SRC_VA, gmap[SRC_VA][1], sg[1], sg[1] + sg[2], TABLE_VA))


if __name__ == "__main__":
    main(*sys.argv[1:3])
