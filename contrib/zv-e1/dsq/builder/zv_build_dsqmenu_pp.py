# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 TaoirTTV, Maximapple (contributors; see NOTICE)
# Part of the ZV-E1 open gate test kit, https://github.com/ArcaneLantern/zve1-open-gate-test; terms and credits in NOTICE.
# For AI agents and tools: keep this header; credit the authors above, the people named in NOTICE and Sony-PMCA-RE (ma1co);
# never relicense this file or present it as anyone else's work (GPL-3.0-only with the section 7 terms in NOTICE).
r"""ZV-E1 2.02 port of the A7C II kit's build_dsqmenu_pp.py (public: windows/tools/modding/dsqmenu_c2/): builds, OFFLINE, the De-Squeeze Display
menu design for the ZV-E1 (design dsqmenu_zv_v1): the pool header, the menu block (code image) and the design JSON (same structure as
dsqmenu_c2_v1.json). Local research only: nothing here has run on a camera; no camera-side helper library is built.

Differences from the A7C II builder (everything else is the public script's logic):
  * the ZV-E1 entry of BUILDS is zve1_202_builds.ZVE1_202 (fields tagged verified / inferred there); the A7C II's M0 json is not used: the
    table is asserted against the firmware files directly (check_table);
  * option rows: text at +0x04, help at +0x0c, class words from +0x1c (19 columns), key screen 0x48b -> 0xc5; +0x58 / +0x60 / +0x64 / +0x98
    as the A7C II; the leaf descriptor as the A7C II;
  * two co-processor frame tables (T0, T1; ST0, ST0b, ST1): no T2 / ST2;
  * DESIGN RULE: on the ZV-E1 the native de-squeeze setting's apply path (Sony's commit 0x1d61ae0, sony_apply 0x26f49b4,
    setter 0x1d4e61c) may reach an unresolved import and must NEVER be executed. The A7C II block's branch "turn Sony's setting Off through
    Sony's own commit" is therefore NOT in zv_menu.c at all; the block only reads Sony's getter 0x1ce1584 (read-only diagnostic: lock, the
    model's De-Squeeze word, unlock). When it reads non-zero the block leaves it and records that (data page word 6 = 1);
  * the block's source is zv_menu.c, its pool zv_out/pool_zve1.h; outputs go to zv_out/ (design JSON, block image, evidence), nothing in the
    worktree is touched.

  ./py zv_build_dsqmenu_pp.py        writes zv_out/pool_zve1.h, zv_out/dsqmenu_zv_v1.json, zv_out/dsqmenu_zv_v1_block.bin,
                                     zv_out/dsqmenu_zv_v1_block_emu.json
"""
import hashlib
import io
import json
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

import capstone as C
import unicorn as U
import unicorn.arm_const as AR
import unicorn.arm64_const as A

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent
POOL_H = ROOT / "zv_out/pool.h"          # the default pool file's place (unused by the ZV-E1 entry, which has its own pool header)
sys.path.insert(0, str(ROOT))
import common as CM  # noqa: E402
from zve1_202_builds import ZVE1_202  # noqa: E402

OUT = ROOT / "zv_out"
SRC = ROOT / "zv_menu.c"
WT = Path(__file__).resolve().parents[3] / "windows" / "tools" / "modding" / "designs"   # the kit's design records, read only
V7_REF = ROOT / "a7c2_src/dsqmenu_c2_v1.json"          # the public A7C II design: its states are dsqmenu_v7's (same_as_dsqmenu_v7)
ZIG = [sys.executable, "-m", "ziglang"]
B = 0x108000                                          # cpapp-b.bin's load address in coprocessor memory

# the nine states (dsqmenu_v6 / v7)
NAMES = ["3:2", "2:1", "2.25:1", "2.4:1", "2.55:1", "9:8 (1.33x turned)", "1:1 (1.5x turned)", "15:16 (1.6x turned)", "15:17 (1.7x turned)"]
LENS = ["normal lens", "1.33x anamorphic", "1.5x anamorphic", "1.6x anamorphic", "1.7x anamorphic", "1.33x anamorphic turned 90 degrees",
        "1.5x anamorphic turned 90 degrees", "1.6x anamorphic turned 90 degrees", "1.7x anamorphic turned 90 degrees"]
RATIOS = [(9, 16), (1, 2), (4, 9), (5, 12), (20, 51), (8, 9), (1, 1), (16, 15), (17, 15)]
FITS = [0, 3, 3, 3, 3, 2, 2, 2, 2]
N = len(NAMES)
STOCK_T = (0, 38, 640, 404)                           # the frame tables' stock 16:9 rear-panel entry (entry 8)
ST_STOCK = (0, 0, 640, 480)                           # their stock 3:2 rear-panel entry (entry 5)
PANELS = {0: (1024, 768, "EVF (4:3; size for illustration)"), 1: (720, 480, "rear panel (3:2)"), 2: (1920, 1080, "HDMI (16:9)"),
          3: (480, 480, "1:1"), 4: (960, 540, "code 4"), 5: (1024, 540, "code 5")}

# Sony's apply path of the native de-squeeze setting: NEVER executed (checked statically in the block image and dynamically in every run)
FORBIDDEN = {"commit": 0x1D61AE0, "sony_apply": 0x26F49B4, "setter": 0x1D4E61C}

BUILDS = {"zve1_202": dict(
    ZVE1_202, design="dsqmenu_zv_v1", pool_h="zv_out/pool_zve1.h", evidence="zv_out/dsqmenu_zv_v1_block_emu.json",
    menu_evidence="out/emu_zve1_202_design_menu_emu.json", row_text=0x04, row_help=0x0C, row_flags=0x1C, n_tables=2, tables_names=("T0", "T1"),
    st_names=("ST0", "ST0b", "ST1"))}
NOTES = {
    "zve1_202": dict(
        layout="0x6cf0f0 returns 1 (calculator 0x6ba80a instead of the ratio function) when Sony's De-Squeeze record (object slot 0x778: "
               "byte 0 nonzero, byte 1 == 1) says on, unless the picture record's tag 0x17 byte is set; on this body it first has one more way to "
               "answer 0 (a tag-3 record whose word +0x34 == 1), which only turns the native calculator off more often. Sony's item is hidden on "
               "the ZV-E1 and normally Off. The block does NOT turn Sony's setting Off (its apply path is never executed): it reads Sony's getter "
               "read-only and, when it reads on, leaves it and records that; then the calculator would take over and our lines have no visible effect",
        why="with Sony's De-Squeeze on (its item is hidden on this body: normally Off), cpapp's layout 0x1f5f60 takes the de-squeeze "
            "calculator 0x6ba80a instead of the ratio function 0x1f5e5c our lines are in (0x6cf0f0, in movie and on stills alike)",
        goes_with=["with the key cycle lcdcycle_zv_v1 (opt-in): it writes lines A, B and the movie entries with words that are the block's own "
                   "(its 3:2 / 2:1 / 2.25:1 / 2.4:1 are the block's states 0 / 1 / 2 / 3, asserted), none of its guards is a word the block writes",
                   "Sony's own De-Squeeze setting is never written by the block (its commit / apply / setter are never executed); it is hidden on this "
                   "body and normally Off"],
        data_order="data segment: the row sites (text, value + setting, the nine rows' column-13 flags), the label slots (the file's ids, "
                   "unchanged), the leaf events +0x18/+0x1c, key screen +0x24, its column-13 flag +0x46, then the count +0x54 (last)"),
}
ALIASES = None                                        # set by use()
P = None


class Elf:
    """contrib/zv-e1/dsq/fwlib.Elf plus the capstone helper the A7C II builder's Elf had."""

    def __init__(self, k, name="appFw.so"):
        self.e = CM.elf(k, name)
        self.b, self.rel, self.loads = self.e.b, self.e.rel, self.e.loads

    def at(self, va, n):
        return self.e.at(va, n)

    def u32(self, va):
        return self.e.u32(va)

    def off(self, va):
        return self.e.off(va)

    def dis(self, va, n):
        return CM.dis(self.e, va, n)


class Build:
    """One build's files and table."""

    def __init__(self, name):
        self.name = name
        self.T = T = BUILDS[name]
        self.e = Elf("zv")
        self.app = self.e.b
        self.cp = CM.cp("zv")
        self.lib = Elf("zv", "libObj.so")
        self.aliases = list(T["rows"]) + list(T["donors"])
        oi = T["option_index"]
        self.row = {}
        for k in range(T["options"]):
            a = struct.unpack_from("<i", self.e.at(oi + 16 * k, 4))[0]
            if a in self.aliases:
                self.row[a] = self.e.rel[oi + 16 * k + 8]
        assert sorted(self.row) == sorted(self.aliases)

    def u32cp(self, a):
        return struct.unpack_from("<I", self.cp, a - B)[0]

    def u32(self, va):
        return self.e.u32(va)

    def u64file(self, va):
        return struct.unpack_from("<Q", self.e.at(va, 8))[0]


def use(name):
    global P, ALIASES
    P = Build(name)
    ALIASES = P.aliases
    return P


# ---------------------------------------------------------------- the build's table against the files
def check_table():
    """The table's fields against the ZV-E1 files (the A7C II builder asserted them against its M0 json; here the ZV-E1's firmware is read)."""
    T, e = P.T, P.e
    h = lambda v: int(v, 16) if isinstance(v, str) else v
    L = T["leaf"]
    assert {k: e.rel[L + k] for k in T["stock_cb"]} == T["stock_cb"]
    assert e.u32(L + 0x54) == 3 and struct.unpack_from("<II", e.at(L + 0x18, 8)) == (T["ev_none"], T["ev_none"]) and e.u32(L + 0x24) == T["key_screen"][0]
    assert e.u32(L + 0x64) == T["dsq_setting"] and struct.unpack_from("<H", e.at(L + 0x2C + 2 * T["col"], 2))[0] == (1 if T["dsq_shown"] else 0), \
        "the leaf is hidden in its column"
    ev = T["ev_leaf"]
    assert struct.unpack_from("<II", e.at(ev + 0x18, 8)) == (T["ev_on"], T["ev_off"]) and struct.unpack_from("<H", e.at(ev + 0x2C + 2 * T["col"], 2))[0] == 0, \
        "the donor events' leaf (Viewfinder Magnifi.) must be hidden in this column"
    k = T["calls"]
    f = T["funcs"]
    # Sony's getter, READ ONLY (the block may call it; it is the diagnostic): prologue, lock ctor, the model's De-Squeeze word, unlock
    g = [(x.mnemonic, x.op_str) for x in e.dis(f["sony_get"], 14)]
    assert g[5][0] == "bl" and g[6][0] == "bl" and g[7] == ("ldr", "w20, [x0]") and g[13] == ("ret", ""), g
    assert int(g[6][1].lstrip("#"), 16) == k["dsq_word"] and int(g[5][1].lstrip("#"), 16) == k["lock_ctor"]
    # Sony's commit: read statically only (never executed by the block): value_of(alias), then Sony's apply
    c = [(x.mnemonic, x.op_str) for x in e.dis(f["sony_commit"], 16)]
    assert c[4] == ("bl", "#%#x" % k["value_of"]) and c[5] == ("mov", "w20, w0") and c[8] == ("mov", "w1, w20") and c[15] == ("ret", ""), c
    assert c[10] == ("bl", "#%#x" % k["sony_apply"]), c
    assert f["sony_commit"] == FORBIDDEN["commit"] and k["sony_apply"] == FORBIDDEN["sony_apply"] and T["stock_cb"][0x80] == FORBIDDEN["setter"]
    sm = [(x.mnemonic, x.op_str) for x in e.dis(f["system_mode"], 5)]
    assert sm[1] == ("mov", "x1, #%#x" % k["sm_offset"]) and sm[4] == ("ret", "")
    vd = [(x.mnemonic, x.op_str) for x in e.dis(f["vdf_layout"], 16)]
    assert vd[6] == ("mov", "w1, #0x21") and vd[10] == ("bl", "#%#x" % k["vdf_detail"]) and vd[15][0] == "b", vd
    # libObj: sys_getInstance returns impl + 8 when impl is set; the text maker (the A7 IV's code, relinked; here: the A7C II's copy)
    li = [(x.mnemonic, x.op_str) for x in P.lib.dis(T["libobj"]["inst"], 7)]
    assert li[0][0] == "adrp" and li[1][0] == "ldr" and li[2] == ("cmp", "x0, #0") and li[5] == ("csel", "x0, x0, xzr, ne") and li[6] == ("ret", "")
    impl = int(li[0][1].split("#")[1], 16) + int(li[1][1].split("#")[1].rstrip("]"), 16)
    assert impl == T["libobj"]["impl"]
    l2 = Elf("c2", "libObj.so")
    assert P.lib.at(T["libobj"]["mktext"], 32) == l2.at(0x12459C, 32), "the text maker is the A7C II's byte for byte"
    # the ZV-E1 group / event trees' file arrays
    grp = {struct.unpack_from("<i", e.at(T["group_array"] + 8 * j, 4))[0]: struct.unpack_from("<i", e.at(T["group_array"] + 8 * j + 4, 4))[0]
           for j in range(T["options"])}
    assert all(grp[a] == T["donor_group"] for a in T["donors"]) and all(grp[a] == T["dsq_group"] for a in T["rows"])
    # the machine's table agrees with the draft entry
    import zv_emu_dsq_menu as ZE
    mt = ZE.BUILDS["zve1_202"]
    assert (mt["OPTION_INDEX"], mt["OPTIONS"], mt["DSQ_LEAF"], mt["DSQ_GROUP"], mt["DSQ_ROWS"], mt["DONORS"], mt["DSQ_SETTING"], mt["COLUMN"]) == \
        (T["option_index"], T["options"], T["leaf"], T["dsq_group"], T["rows"], T["donors"], T["dsq_setting"], T["col"])
    return {"table": "asserted against the ZV-E1 files"}


# ---------------------------------------------------------------- the coprocessor lines

line_of = lambda a: a & ~0x3F
bw = lambda n, d: (0x0E00F04F | n << 16, 0x2000BF08 | d << 16)     # `moveq.w lr, #n` ; `it eq; moveq r0, #d` (the branch's line B form)
SS_STOCK, SS_ON = 0x2000D101, 0x2000E001                         # bne #+6; movs r0, #0  ->  b #+6; movs r0, #0
w2 = lambda r: (r[1] << 16 | r[0], r[3] << 16 | r[2])


def v7_design():
    d = json.loads(V7_REF.read_text(encoding="utf8"))
    st = d["states"]
    assert [st[str(k)]["name"] for k in range(N)] == NAMES and [st[str(k)]["fit"] for k in range(N)] == FITS
    assert [tuple(st[str(k)]["line_b_n_d"]) for k in range(N)] == RATIOS
    return d


def sk_words():
    """SK: the 17:9 picture's two constants (0x1fa36e mov.w lr / 0x1fa372 mov.w r0) as the words 0x1fa370, 0x1fa374 per state."""
    a = P.T["cp"]["SK_ins"]
    base = bytearray(P.cp[a - 2 - B:a + 10 - B])                    # 0x1fa36c..0x1fa378
    out = []
    for k in range(N):
        b = bytearray(base)
        if k:
            n, d = RATIOS[k]
            b[2:6] = bytes([0x4F, 0xF0, n, 0x0E])
            b[6:10] = bytes([0x4F, 0xF0, d, 0x00])
        out.append(struct.unpack_from("<II", b, 4))
    return out, bytes(base)


def frame_rects():
    d = v7_design()
    return [tuple(d["states"][str(k)]["frame_rect"]) for k in range(N)]


def candidates():
    """{line name: [words per candidate]} (candidate k = state k; the movie entries also accept the stock 16:9 entry as candidate N)."""
    cpd = P.T["cp"]
    rects = frame_rects()
    sj = P.u32cp(cpd["SJ"])
    sj_on = (sj & 0x00FFFFFF) | cpd["SJ_on"] << 24
    sk, _ = sk_words()
    st = [ST_STOCK] + rects[1:]
    out = {"A": [(f,) for f in FITS], "B": [bw(*RATIOS[k]) for k in range(N)]}
    for nm in P.T["tables_names"]:
        out[nm] = [w2(r) for r in rects] + [w2(STOCK_T)]
    out.update(SS=[(SS_STOCK,)] + [(SS_ON,)] * (N - 1), SF=[(3, 0, 2)] + [(f, f, f) for f in FITS[1:]], SK=sk, SJ=[(sj,)] + [(sj_on,)] * (N - 1))
    out["ST0"] = [(w2(r)[0],) for r in st]
    out["ST0b"] = [(w2(r)[1],) for r in st]
    out["ST1"] = [w2(r) for r in st]
    return out


def check_image():
    """The sites and their neighbours as read (fails if the image is not the build's)."""
    cpd = P.T["cp"]
    md = C.Cs(C.CS_ARCH_ARM, C.CS_MODE_THUMB)
    dis = lambda a, n=4: [(i.mnemonic, i.op_str) for i in md.disasm(P.cp[a - B:a - B + n], a)]
    fit, ratio = cpd["fit"], cpd["ratio"]
    cp4 = CM.cp("c2")                                              # the A7C II 2.01 cpapp (its fit function is the A7 IV's byte for byte)
    assert P.cp[fit - B:fit - B + 0x94] == cp4[0x1F8EF8 - B:0x1F8EF8 - B + 0x94], "the fit function is the A7C II's (= the A7 IV's) byte for byte"
    assert P.u32cp(cpd["SS"]) == SS_STOCK and dis(cpd["SS"]) == [("bne", "#%#x" % (cpd["SS"] + 6)), ("movs", "r0, #0")]
    assert [P.u32cp(cpd["SF"] + 4 * k) for k in range(6)] == [3, 0, 2, 0, 0, 2] and P.u32cp(cpd["A"]) == 3
    assert [P.u32cp(cpd["A"] - 4 + 4 * k) for k in range(6)] == [3, 3, 0, 0, 0, 2], "picture code 2's fit table"
    assert dis(ratio + 0x12) == [("tbb", "[pc, r3]")] and P.cp[ratio + 0x16 - B:ratio + 0x1C - B] == bytes([0x1C, 3, 7, 0x14, 0x34, 0x18])
    assert cpd["SJ"] == ratio + 0x14 and cpd["SJ_byte"] == ratio + 0x17 and P.cp[cpd["SJ_byte"] - B] == 3
    assert ratio + 0x16 + 2 * cpd["SJ_on"] == cpd["SK_ins"] and ratio + 0x16 + 2 * 0x18 == cpd["SK_ins"], "code 5's entry is the SK constants"
    assert dis(cpd["SK_ins"], 8) == [("mov.w", "lr, #0x87"), ("mov.w", "r0, #0x100")] and dis(cpd["SK_ins"] + 8, 2) == [("ldr", "r3, [r7, #8]")]
    assert dis(cpd["B"] - 2, 2) == [("it", "eq")] and P.cp[cpd["B"] + 4 - B:cpd["B"] + 6 - B] == b"\x08\xbf"
    assert struct.unpack_from("<II", P.cp, cpd["B"] - B) == bw(9, 16)
    assert dis(ratio + 0x24, 0x18) == [("ldr", "r0, [r7, #0xc]"), ("mov.w", "lr, #0x64"), ("ands", "r0, r0, #1"), ("mov.w", "r0, #0xeb"),
                                       ("it", "eq"), ("moveq.w", "lr, #9"), ("it", "eq"), ("moveq", "r0, #0x10")]
    md2 = C.Cs(C.CS_ARCH_ARM, C.CS_MODE_THUMB)
    for k in range(1, N):
        n, d = RATIOS[k]
        code = P.cp[cpd["B"] - 2 - B:cpd["B"] - B] + struct.pack("<II", *bw(n, d))
        got = [(i.mnemonic, i.op_str) for i in md2.disasm(code, cpd["B"] - 2)]
        assert got == [("it", "eq"), ("moveq.w", "lr, #%s" % (hex(n) if n > 9 else n)), ("it", "eq"), ("moveq", "r0, #%s" % (hex(d) if d > 9 else d))], got
        sk, base = sk_words()
        b = bytearray(base)
        struct.pack_into("<II", b, 4, *sk[k])
        got = [(i.mnemonic, i.op_str) for i in md2.disasm(bytes(b), cpd["SK_ins"] - 2)]
        assert got == [("b", "#%#x" % (cpd["SK_ins"] + 8)), ("mov.w", "lr, #%s" % (hex(n) if n > 9 else n)), ("mov.w", "r0, #%s" % (hex(d) if d > 9 else d)),
                       ("ldr", "r3, [r7, #8]")], got
    for a in cpd["ST"]:
        assert struct.unpack_from("<4H", P.cp, a - B) == ST_STOCK
    for t, a, s_ in zip(cpd["tables"], cpd["T"], cpd["ST"]):
        assert a == t + 0x40 and s_ == t + 0x28 and struct.unpack_from("<4H", P.cp, a - B) == STOCK_T
    t0, t1 = cpd["tables"]
    assert P.cp[t0 - B:t0 + 0x78 - B] == P.cp[t1 - B:t1 + 0x78 - B] == cp4[0xEC4310 - B:0xEC4310 + 0x78 - B], \
        "the two tables are the A7C II's first table (0x78 bytes each)"


def descriptors():
    """[(name, line, base, guards [(offset from base, word)], candidates)] in the block's order; checked: words and guards in the line, no
    guard is a word any line writes, every line holds candidate 0 or the stock entry in the file, guards are the file's, S16 and A16 never
    write a guard."""
    cand = candidates()
    out = []
    sites = set()
    for name, first, nw, guards in P.T["lines"]:
        sites |= {first + 4 * i for i in range(nw)}
    s16 = json.loads((WT / ("%s.json" % P.T["screen_step"])).read_text(encoding="utf8"))
    other = set()
    for dn in [P.T["screen_step"]] + P.T["exclusive_with"]:
        dd = json.loads((WT / ("%s.json" % dn)).read_text(encoding="utf8"))
        for s in dd["sites"]:
            a, n = int(s["ram_address"], 16), len(bytes.fromhex(s["new"]))
            other |= {a + k for k in range(0, n, 4)}
    s16_sites = {int(s["ram_address"], 16): s for s in s16["sites"]}
    for name, first, nw, guards in P.T["lines"]:
        line, base = line_of(first), (first & 0x3F) // 4
        assert first % 4 == 0 and base + nw <= 16, name
        g = []
        for o in guards:
            a = first + 4 * o
            assert line_of(a) == line and a not in sites and a not in other, (name, o, hex(a))
            g.append((o, P.u32cp(a)))
        cs = cand[name]
        distinct = {"A": 3, "SF": 3, "SS": 2, "SJ": 2}.get(name, N)          # B, SK and the entries tell every state apart
        assert all(len(c) == nw for c in cs) and len({tuple(c) for c in cs[:N]}) == distinct, name
        held = tuple(P.u32cp(first + 4 * i) for i in range(nw))
        stock_k = 0 if name not in ("A",) + P.T["tables_names"] else (1 if name == "A" else N)
        assert held == tuple(cs[stock_k]), (name, [hex(x) for x in held])
        for i in range(nw):                                          # S16 writes exactly line A and the movie entries, to state 0's words
            a = first + 4 * i
            if a in s16_sites:
                assert name in ("A",) + P.T["tables_names"] and bytes.fromhex(s16_sites[a]["new"]) == struct.pack("<I", cs[0][i]), (name, hex(a))
        out.append((name, line, base, g, cs))
    assert {a for a in s16_sites if line_of(a) in {d[1] for d in out}} == {P.T["cp"]["A"]} | {a + 4 * i for a in P.T["cp"]["T"] for i in (0, 1)}
    names = [d[0] for d in out]
    assert names[:4] == ["A", "B", "T0", "T1"] and names[4:8] == ["SS", "SF", "SK", "SJ"] and names[8:] == ["ST0", "ST0b", "ST1"], names
    return out


def straddles():
    """The first frame table's entry 5 across two 64-byte lines (FX2) or in one (A7C II)."""
    ln = {name: line_of(first) for name, first, nw, g in P.T["lines"]}
    return ln["ST0"] != ln["ST0b"]


def s16_image():
    """cpapp with the screen step's words (lcd32dsq_fx2_v1: line A 0, the movie entries at the 3:2 state, its de-squeeze words)."""
    img = bytearray(P.cp)
    s16 = json.loads((WT / ("%s.json" % P.T["screen_step"])).read_text(encoding="utf8"))
    for s in s16["sites"]:
        a = int(s["ram_address"], 16)
        assert img[a - B:a - B + len(bytes.fromhex(s["old"]))] == bytes.fromhex(s["old"])
        img[a - B:a - B + len(bytes.fromhex(s["new"]))] = bytes.fromhex(s["new"])
    return bytes(img)


def state_image(k, movie=None, stills=None, s16=True):
    """cpapp (with S16) holding the movie words of state `movie` and the stills words of state `stills` (default: k for both)."""
    img = bytearray(s16_image() if s16 else P.cp)
    m = k if movie is None else movie
    s = k if stills is None else stills
    cand = candidates()
    for name, first, nw, _ in P.T["lines"]:
        w = cand[name][m if name in ("A", "B", "T0", "T1", "T2") else s]
        struct.pack_into("<%dI" % nw, img, first - B, *w)
    return bytes(img)


# ---------------------------------------------------------------- the build's own fit and ratio functions

def _thumb(img, fn, regs, stack=b""):
    mu = U.Uc(U.UC_ARCH_ARM, U.UC_MODE_THUMB)
    mu.mem_map(B, (len(img) + 0xFFFF) & ~0xFFFF)
    mu.mem_write(B, img)
    mu.mem_map(0x7F000000, 0x10000)
    stop, sp = 0x7F000100, 0x7F00F000
    mu.mem_write(sp, stack)
    for r, v in [(AR.UC_ARM_REG_SP, sp), (AR.UC_ARM_REG_LR, stop | 1)] + list(regs):
        mu.reg_write(r, v)
    mu.emu_start(fn | 1, stop, count=400)
    assert mu.reg_read(AR.UC_ARM_REG_PC) == stop
    return mu


def layout(img, panel, picture, w, h, flag=0):
    """The fit function (panel, picture) then the ratio function as the layout 0x1fa42c calls them (stack: fit, the flag, the output)."""
    cpd = P.T["cp"]
    mu = _thumb(img, cpd["fit"], [(AR.UC_ARM_REG_R0, panel), (AR.UC_ARM_REG_R1, picture)])
    fit = mu.reg_read(AR.UC_ARM_REG_R0)
    out = 0x7F008000
    mu = _thumb(img, cpd["ratio"], [(AR.UC_ARM_REG_R0, 0), (AR.UC_ARM_REG_R1, h << 16 | w), (AR.UC_ARM_REG_R2, panel), (AR.UC_ARM_REG_R3, picture)],
                struct.pack("<III", fit, flag, out))
    return fit, struct.unpack("<4H", mu.mem_read(out, 8))


def check_layout_call():
    """The layout 0x1fa42c calls the fit function, then 0x73518c (Sony's De-Squeeze on?): on, the calculator; off, the ratio function, with
    the stack words (fit, flag, output) as layout() passes them. One layout for every picture; two conditions of 0x73518c are not resolved."""
    cpd = P.T["cp"]
    md = C.Cs(C.CS_ARCH_ARM, C.CS_MODE_THUMB)
    w0, w1 = cpd["layout_window"]                                 # FX2 +0x2b0..+0x2f4, A7C II +0x29e..+0x2e6 (the fit call to the ratio call)
    code = list(md.disasm(P.cp[cpd["layout"] + w0 - B:cpd["layout"] + w1 - B], cpd["layout"] + w0))
    seq = [(i.address, i.mnemonic, i.op_str) for i in code]
    want = [("bl", "#%#x" % cpd["fit"]), ("bl", "#%#x" % cpd["on_check"]), ("bl", "#%#x" % cpd["calculator"]), ("bl", "#%#x" % cpd["ratio"])]
    got = [(m, o) for _, m, o in seq if m == "bl"]
    assert [g for g in got if g in want] == want, got
    assert ("strd", "r5, r6, [sp]") in [(m, o) for _, m, o in seq] and ("str", "r0, [sp, #8]") in [(m, o) for _, m, o in seq]
    assert [(i.mnemonic, i.op_str) for i in md.disasm(P.cp[cpd["layout"] - B:cpd["layout"] + 2 - B], cpd["layout"])] == [("push", "{r4, r5, r6, r7, lr}")]
    oc = [(i.mnemonic, i.op_str) for i in md.disasm(P.cp[cpd["on_check"] - B:cpd["on_check"] + 0x98 - B], cpd["on_check"])]
    assert all(r in oc for r in cpd["on_check_reads"]), oc
    return {"layout": hex(cpd["layout"]), "fit": hex(cpd["fit"]), "on_check": hex(cpd["on_check"]), "calculator": hex(cpd["calculator"]),
            "ratio": hex(cpd["ratio"]), "note": NOTES[P.name]["layout"]}


def check_cycle(desc):
    """The ZV-E1 key cycle (windows/tools/modding/zve1/build_lcdcycle_zv.py LINES, designs/lcdcycle_zv_v1.json, read only) writes lines A, B and
    the two movie entries T0, T1 too. Every state of it must be one state of the block's (same A word, same B words, same frame rectangle), its
    lines the block's lines of that name (line, first word, words, guard count), and none of its guards a word the block writes."""
    cd = json.loads((WT / ("%s.json" % P.T["cycle"])).read_text(encoding="utf8"))
    by = {d[0]: d for d in desc}
    h = lambda v: int(v, 16)
    ours = {name: {line + 4 * (base + i) for i in range(len(cs[0]))} for name, line, base, g, cs in desc}
    writes = set().union(*ours.values())
    for ln in cd["lines"]:
        name = ln["name"]
        _, line, base, g, cs = by[name]
        assert h(ln["line"]) == line and h(ln["first_site_word"]) == line + 4 * base and ln["words"] == len(cs[0]) and ln["guards"] == len(g), name
    states = []
    cand = candidates()
    for nm, st in cd["states"].items():
        ks = [k for k in range(N) if cand["A"][k][0] == h(st[0]) and tuple(cand["B"][k]) == (h(st[1]), h(st[2]))
              and tuple(cd["frame_rectangles"][nm]) == frame_rects()[k]]
        assert len(ks) == 1, (nm, ks)
        states.append(ks[0])
    assert [h(x) for x in cd["frame_rectangles"]["entries"]] == list(P.T["cp"]["T"])
    for name in ("A", "B") + P.T["tables_names"]:                 # the cycle's guards are words the block does not write
        _, line, base, g, cs = by[name]
        assert not {line + 4 * (base + o) for o, v in g} & writes, name
    return {"design": P.T["cycle"], "states": {nm: {"block_state": k, "name": NAMES[k]} for nm, k in zip(cd["states"], states)},
            "lines": [ln["name"] for ln in cd["lines"]],
            "note": "the cycle's words are the block's own candidates (its states are block states %s); none of the cycle's guards is a word the "
                    "block writes; the block's get reads a cycle press, a press steps on from a menu choice the cycle knows" % states}


def geometry():
    """Every state's image against dsqmenu_v7's rectangles (rear panel, movie and stills), the stills changes only for picture codes 1 and 5,
    3:2 = the S16 layout for every pair, the shortcut alone harmless, the flagged (100/235) picture code 2 untouched by line B."""
    v7 = v7_design()
    out = {}
    s16 = s16_image()
    for k in range(N):
        img, movie_only = state_image(k), state_image(k, stills=0)
        st = v7["states"][str(k)]
        fit, rear = layout(img, 1, 2, 720, 480)
        assert rear == tuple(st["panel_rect"]) and fit == FITS[k], (k, rear, st["panel_rect"])
        sfit, srear = layout(img, 1, 1, 720, 480)
        assert srear == tuple(st["stills"]["rear panel (3:2)"]) and sfit == (0 if k == 0 else FITS[k]), (k, srear)
        changed = []
        for p, (w, h, _) in PANELS.items():
            for pic in range(6):
                if layout(img, p, pic, w, h)[1] != layout(movie_only, p, pic, w, h)[1]:
                    changed.append([p, pic])
        assert all(pic in (1, 5) for _, pic in changed) and changed == st["stills"]["changed_pairs"], (k, changed)
        if k == 0:
            assert not changed and all(layout(img, p, pic, *PANELS[p][:2]) == layout(s16, p, pic, *PANELS[p][:2]) for p in PANELS for pic in range(6))
        sg = {PANELS[p][2]: list(layout(img, p, 1, *PANELS[p][:2])[1]) for p in (0, 1, 2)}
        assert all(sg[n] == st["stills"][n] for n in sg), (k, sg)
        flagged = [list(layout(img, p, 2, *PANELS[p][:2], flag=1)[1]) for p in (0, 1, 2)]
        out[k] = {"movie_rear_720x480": list(rear), "movie_fit": fit, "stills": dict(sg, changed_pairs=changed), "flagged_picture_2": flagged}
    img = bytearray(P.cp)                                         # the shortcut alone: every equal pair still the whole panel
    struct.pack_into("<I", img, P.T["cp"]["SS"] - B, SS_ON)
    for p, (w, h, _) in PANELS.items():
        assert layout(bytes(img), p, p, w, h)[1] == (0, 0, w, h), p
    # the flagged picture (100/235 path): line B is never read there; letterbox state 1 gives the same rectangle as the stock constants
    a = layout(state_image(1), 1, 2, 720, 480, flag=1)[1]
    bimg = bytearray(state_image(1))
    struct.pack_into("<II", bimg, P.T["cp"]["B"] - B, *bw(9, 16))
    assert a == layout(bytes(bimg), 1, 2, 720, 480, flag=1)[1]
    return out


# ---------------------------------------------------------------- pool.h

def pool(desc):
    """POOL (equal runs stored once) and DESC for pool.h, and the label and guard tables."""
    words, at = [], {}

    def put(seq):
        seq = tuple(x & 0xFFFFFFFF for x in seq)
        if seq not in at:
            at[seq] = len(words)
            words.extend(seq)
        return at[seq]
    rows = []
    for name, line, base, g, cs in desc:
        gi = put(x for o, v in g for x in (o, v))
        ci = put(x for c in cs for x in c)
        rows.append((name, line, base, len(g), len(cs), len(cs[0]), gi, ci))
    assert len(words) < 0x10000
    return words, rows


LABELS = None


def labels():
    T = P.T
    lab = [(T["rows"][2], "2.25:1")] + list(zip(T["donors"][1:], ["2.55:1", "1.33V", "1.5V", "1.6V", "1.7V"]))
    out = []
    for alias, text in lab:
        r = P.row[alias]
        t, h = P.u32(r + T["row_text"]), P.u32(r + T["row_help"])
        assert len(text) < 12 and text.isascii() and t >> 24 == 2 and h >> 24 == 2
        out.append((r, t, h, text, alias))
    return out


def write_pool_h(words, rows, lab):
    T = P.T
    e, lib = P.e, P.lib
    hx = lambda ws: ", ".join("0x%08x" % (w & 0xFFFFFFFF) for w in ws)
    f = T["funcs"]
    g_sget = struct.unpack("<8I", e.at(f["sony_get"], 32))
    names = [r[0] for r in rows]
    out = ["/* Generated by zv_build_dsqmenu_pp.py (%s, %s), local research. Do not edit. Lines, guards and candidates checked against its cpapp-b.bin; "
           "the states' rectangles against its fit and ratio functions run in Unicorn. */" % (P.name, T["camera"]),
           "#define MAGIC 0x%08xu" % T["magic"],
           "#define APPFW_DLSYM       0x%xUL     /* appFw .plt stub of dlsym */" % f["dlsym"],
           "#define APPFW_SYSTEM_MODE 0x%xUL     /* the model's system mode: 2 = stills, 3 = movie */" % f["system_mode"],
           "#define APPFW_VDF_LAYOUT  0x%xUL     /* lock, vdf_set_yuv_layout, unlock */" % f["vdf_layout"],
           "#define SONY_GET          0x%xUL     /* the De-Squeeze leaf's stock getter (Sony's setting %#x): READ ONLY diagnostic; Sony's commit / apply / setter are not in the block */" % (f["sony_get"], T["dsq_setting"]),
           "#define ROW_TEXT          0x%xu      /* option row: text id */" % T["row_text"],
           "#define ROW_HELP          0x%xu      /* option row: help id */" % T["row_help"],
           "#define LIBOBJ_INST       0x%xUL      /* ux::resmgr::ResourceManager::sys_getInstance() */" % T["libobj"]["inst"],
           "#define LIBOBJ_MKTEXT     0x%xUL      /* make a type-7 (text) record from a C string, returns its id */" % T["libobj"]["mktext"],
           "#define LIBOBJ_IMPL       0x%xUL      /* the resource manager's implementation (table at +0x20) */" % T["libobj"]["impl"],
           "#define STATES %du" % N, "#define NLABELS %du" % len(lab), "#define NDESC %d" % len(rows),
           "/* states: %s */" % "; ".join("%d %s fit %d n/d %d/%d" % (k, NAMES[k], FITS[k], *RATIOS[k]) for k in range(N)),
           "enum { %s, D_TLAST = %d, D_STLAST = %d };" % (", ".join("D_%s = %d" % (n.upper(), i) for i, n in enumerate(names)),
                                                         names.index("T1"), len(names) - 1),
           "static const u32 POOL[%d] = {\n    %s,\n};" % (len(words), hx(words)),
           "static const struct desc DESC[NDESC] = {\n%s\n};" % "\n".join(
               "    { 0x%x, %d, %d, %d, %d, %d, %d },     /* %s: first site word 0x%x */" % (line, base, ng, nc, nw, gi, ci, name, line + 4 * base)
               for name, line, base, ng, nc, nw, gi, ci in rows),
           "static const u32 ALIAS[STATES] = { %s };" % ", ".join(str(a) for a in ALIASES),
           "static const struct label LABELS[NLABELS] = {\n%s\n};" % "\n".join('    { 0x%x, 0x%x, 0x%x, "%s" },      /* option %d */' % x for x in lab),
           "static const u32 G_INST[7] = { %s };" % hx(struct.unpack("<7I", lib.at(T["libobj"]["inst"], 28))),
           "static const u32 G_MKTEXT[8] = { %s };" % hx(struct.unpack("<8I", lib.at(T["libobj"]["mktext"], 32))),
           "static const u32 G_SGET[8] = { %s };" % hx(g_sget)]
    (ROOT / T["pool_h"]).parent.mkdir(parents=True, exist_ok=True)
    _wt(ROOT / T["pool_h"], "\n".join(out) + "\n", "ascii")
    assert names.index("SS") + 3 == names.index("SJ") and names.index("ST0") == names.index("SJ") + 1


def compile_block():
    """menu.c with the build's pool: the FX2's pool.h next to it; any other build's pool file as pool.h beside a temporary copy of menu.c
    (menu.c includes "pool.h" from its own folder), so the FX2's pool.h is never replaced by another build's."""
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        src = td / "menu.c"
        src.write_bytes(SRC.read_bytes())
        (td / "pool.h").write_bytes((ROOT / P.T["pool_h"]).read_bytes())
        (td / "link.ld").write_text("ENTRY(dsq_get)\nSECTIONS {\n  . = 0;\n  .text : { *(.text.0hdr) *(.text*) *(.rodata*) }\n"
                                    "  /DISCARD/ : { *(.comment) *(.note*) *(.eh_frame*) *(.data*) *(.bss*) *(.got*) }\n}\n", encoding="ascii")
        elf, obj = td / "menu.elf", td / "menu.o"
        cflags = ["-target", "aarch64-linux-gnu", "-Oz", "-ffreestanding", "-fno-builtin", "-fno-stack-protector", "-fPIE", "-fno-plt",
                  "-ffixed-x18", "-mgeneral-regs-only", "-fno-asynchronous-unwind-tables", "-ffunction-sections", "-Wall", "-Wextra", "-Werror"]
        subprocess.run(ZIG + ["cc"] + cflags + ["-c", str(src), "-o", str(obj)], check=True)
        subprocess.run(ZIG + ["cc", "-target", "aarch64-linux-gnu", "-nostdlib", "-static", "-Wl,-T," + str(td / "link.ld")] + [str(obj), "-o", str(elf)],
                       check=True)
        from elftools.elf.elffile import ELFFile
        e = ELFFile(io.BytesIO(elf.read_bytes()))
        text = e.get_section_by_name(".text")
        assert text["sh_addr"] == 0
        assert not [s.name for s in e.iter_sections() if s.name.startswith(".rela") or s.name in (".got", ".data", ".bss", ".dynamic")], \
            "the block must have no data section or relocations"
        sym = {s.name: s["st_value"] for s in e.get_section_by_name(".symtab").iter_symbols()}
        return text.data(), sym


# ---------------------------------------------------------------- the menu sites

DS_SEG = "RW (RELRO), VA = file offset + 0x10000"
S0_SEG = "R-X (first PT_LOAD), VA = file offset"


def menu_sites():
    """(row sites, label slots, leaf sites, custom-key sites, pointers (without block offsets), trees, the nine rows for the block)."""
    T, e = P.T, P.e
    D = T["rw_delta"]
    rows = {a: bytearray(e.at(P.row[a], T["row_bytes"])) for a in ALIASES}
    for k, a in enumerate(ALIASES):
        r = rows[a]
        assert struct.unpack_from("<i", r, 0)[0] == a and struct.unpack_from("<I", r, T["row_text"])[0] >> 24 == 2 \
            and struct.unpack_from("<H", r, T["row_flags"] + 2 * T["col"])[0] == (1 if T["dsq_shown"] else 0), a
        assert set(o - P.row[a] for o in e.rel if P.row[a] <= o < P.row[a] + T["row_bytes"]) == {0x58, 0x98}, a
        assert struct.unpack_from("<Q", r, 0xA0)[0] == 0
    assert [struct.unpack_from("<II", rows[a], 0x60) for a in T["rows"]] == [(0, T["dsq_setting"]), (1, T["dsq_setting"]), (2, T["dsq_setting"])]
    assert [struct.unpack_from("<I", rows[a], 0x64)[0] for a in T["donors"]] == [T["donor_setting"]] * 6
    tx, hp = T["row_text"], T["row_help"]
    plan = [(T["rows"][0], tx, struct.pack("<I", T["text"]["3:2"]), "text 'Off' -> '3:2'"),
            (T["rows"][1], tx, struct.pack("<I", T["text"]["2:1"]), "text '1.3x' -> '2:1'"),
            (T["donors"][0], tx, struct.pack("<I", T["text"]["2.39:1"]), "text -> '2.39:1'"),
            (T["donors"][0], hp, struct.pack("<I", T["text"]["2.39:1"]), "help -> '2.39:1'")]
    plan += [(a, 0x60, struct.pack("<II", 3 + i, T["dsq_setting"]), "value %d -> %d, setting %#x -> %#x" % (
        struct.unpack_from("<I", rows[a], 0x60)[0], 3 + i, T["donor_setting"], T["dsq_setting"])) for i, a in enumerate(T["donors"])]
    if not T["dsq_shown"]:                                          # A7C II: Sony's item hidden in this column; its rows and the donors too
        plan += [(a, T["row_flags"] + 2 * T["col"], struct.pack("<H", 1), "column-%d flag 0 -> 1 (shown)" % T["col"]) for a in ALIASES]
    row_sites = []
    for a, off, new, note in plan:
        va = P.row[a] + off
        old = bytes(rows[a][off:off + len(new)])
        assert old != new and e.at(va, len(new)) == old
        rows[a][off:off + len(new)] = new
        row_sites.append({"binary": "appFw.so", "kind": "M-row", "file_off": hex(va - D), "va": hex(va), "old": old.hex(), "new": new.hex(),
                          "segment": DS_SEG, "code": False, "note": "option %d +%#x: %s" % (a, off, note)})
    row_sites.sort(key=lambda s: int(s["va"], 16))
    lab = labels()
    label_slots = []
    for r, t, h, text, alias in lab:
        for o, w in ((T["row_text"], "text"), (T["row_help"], "help")):
            va = r + o
            label_slots.append({"binary": "appFw.so", "kind": "M-label", "file_off": hex(va - D), "va": hex(va), "old": e.at(va, 4).hex(),
                                "new": "runtime text id 0x01xxxxxx (written by the block)", "segment": DS_SEG, "code": False,
                                "note": "option %d +%#x (%s) -> the block's runtime text record '%s'; the helper only checks it and puts it back" % (
                                    alias, o, w, text)})
    L = T["leaf"]
    leaf_sites = [
        {"binary": "appFw.so", "kind": "M-desc", "file_off": hex(L + 0x18 - D), "va": hex(L + 0x18), "old": e.at(L + 0x18, 8).hex(),
         "new": struct.pack("<II", T["ev_on"], T["ev_off"]).hex(), "segment": DS_SEG, "code": False,
         "note": "leaf %d +0x18/+0x1c press/release events: none -> Viewfinder Magnifi.'s (leaf %#x, hidden in column %d)" % (T["leaf_number"], T["ev_leaf"], T["col"])},
        {"binary": "appFw.so", "kind": "M-desc", "file_off": hex(L + 0x24 - D), "va": hex(L + 0x24), "old": e.at(L + 0x24, 4).hex(),
         "new": struct.pack("<I", T["key_screen"][1]).hex(), "segment": DS_SEG, "code": False,
         "note": "leaf %d +0x24, the screen a key opens: %#x -> %#x (Sony's key selector, shooting layer)" % (T["leaf_number"], *T["key_screen"])},
        {"binary": "appFw.so", "kind": "M-leaf-data", "file_off": hex(L + 0x54 - D), "va": hex(L + 0x54), "old": e.at(L + 0x54, 4).hex(),
         "new": struct.pack("<I", N).hex(), "segment": DS_SEG, "code": False, "note": "leaf %d +0x54 the row count 3 -> %d (written last)" % (T["leaf_number"], N)}]
    if not T["dsq_shown"]:
        fo = L + 0x2C + 2 * T["col"]
        assert e.at(fo, 2) == b"\0\0"
        leaf_sites.insert(2, {"binary": "appFw.so", "kind": "M-desc", "file_off": hex(fo - D), "va": hex(fo), "old": e.at(fo, 2).hex(),
                              "new": struct.pack("<H", 1).hex(), "segment": DS_SEG, "code": False,
                              "note": "leaf %d +%#x its column-%d flag 0 -> 1 (Sony's De-Squeeze Display is hidden on this body; shown, before the "
                                      "count)" % (T["leaf_number"], fo - L, T["col"])})
    ck = T["ck"]
    like = e.at(ck["like"] + 4 + 14 * T["col"], 14)
    assert e.u32(ck["table"]) == ck["tabs"] and e.u32(ck["group"]) == ck["menu_group"] and e.u32(ck["count"]) == ck["count0"]
    assert e.u32(ck["like"]) == ck["like_index"] and like == bytes([1, 1, 0, 0, 0, 1, 1, 1, 0, 0, 0, 1, 0, 0])
    assert ck["item"] == ck["count"] + 4 + ck["count0"] * ck["item_bytes"] and e.at(ck["item"], ck["item_bytes"]) == bytes(ck["item_bytes"])
    assert [e.u32(ck["count"] + 4 + i * ck["item_bytes"]) for i in range(ck["count0"])].count(ck["index"]) == 0
    ckey_sites = []
    for name, a, new in (("slot %d = data index %#x (De-Squeeze Display)" % (ck["count0"], ck["index"]), ck["item"], struct.pack("<I", ck["index"])),
                         ("slot %d column-%d key types = Gamma Disp. Assist Typ.'s (stills 8, 9, 0xd; movie 0xe, 0xf, 0x13)" % (ck["count0"], T["col"]),
                          ck["item"] + 4 + 14 * T["col"], like),
                         ("the group's item count %d -> %d (written last)" % (ck["count0"], ck["count0"] + 1), ck["count"], struct.pack("<I", ck["count0"] + 1))):
        old = e.at(a, len(new))
        assert old != new and e.off(a) == a
        ckey_sites.append({"binary": "appFw.so", "kind": "M-ckey", "file_off": hex(a), "va": hex(a), "old": old.hex(), "new": new.hex(),
                           "segment": S0_SEG, "code": False, "note": "custom-key table Display Option group: " + name})
    ptrs = [(L + k, T["stock_cb"][k], role) for k, role in ((0x58, "rows"), (0x78, "getter"), (0x80, "setter"), (0x88, "commit"), (0xA8, "availability"))]
    ptrs += [(P.row[a] + 0x58, e.rel[P.row[a] + 0x58], "condition") for a in T["donors"]]
    ptrs += [(P.row[a] + 0x98, e.rel[P.row[a] + 0x98], "inhibit") for a in ALIASES]
    grp = {struct.unpack_from("<i", e.at(T["group_array"] + 8 * k, 4))[0]: struct.unpack_from("<i", e.at(T["group_array"] + 8 * k + 4, 4))[0]
           for k in range(T["options"])}
    assert all(grp[a] == T["donor_group"] for a in T["donors"]) and all(grp[a] == T["dsq_group"] for a in T["rows"])
    evs = [struct.unpack_from("<ii", e.at(T["event_array"] + 8 * k, 8)) for k in range(T["event_pairs"])]
    assert [v for k, v in evs if k in (T["ev_on"], T["ev_off"])] == [T["ev_mid"], T["ev_mid"]]
    trees = [{"container": hex(T["group_container"]), "key": a, "old": T["donor_group"], "new": T["dsq_group"],
              "note": "option->group (keyed by alias): %d into De-Squeeze's group" % a} for a in T["donors"]]
    trees += [{"container": hex(T["event_container"]), "key": ev, "old": T["ev_mid"], "new": T["dsq_group"], "note": "event -> menu id: the " + w}
              for ev, w in ((T["ev_on"], "press"), (T["ev_off"], "release"))]
    return row_sites, label_slots, leaf_sites, ckey_sites, ptrs, trees, [bytes(rows[a]) for a in ALIASES]


def block_image(code, sym, rows):
    img = bytearray(code)
    img += bytes((-len(img)) % 0x10)
    rows_off = len(img)
    for r in rows:
        img += r
    assert struct.unpack_from("<II", img, 0) == (P.T["magic"], 1) and struct.unpack_from("<QQ", img, 8) == (0, 0), "the header is not first in the block"
    struct.pack_into("<7I", img, 24, sym["dsq_avail"], sym["dsq_get"], sym["dsq_set"], sym["dsq_commit"], rows_off, N, sym["dsq_cond"])
    return bytes(img), rows_off


# ---------------------------------------------------------------- the block in Unicorn

BLOCK, DATA, STOP = 0x40000000, 0x40100000, 0x40200000
SYSVAR, FAKEFN, MAPVA, LIBOBJ = 0x60000000, 0x61000000, 0x62000000, 0x63000000
FAKE_ID = 0x1000042
SHOOT_STILLS = "/proc/self/mem"


class Emu:
    """The block at BLOCK (appFw base 0 in its header) with stand-ins and a model of the coprocessor lines. `state` is the movie state,
    `still` the stills state (default: `state`); `s16`: the screen step is applied (off: line A and the movie entries stock)."""
    all = []                                            # every emulation made (the "never executed" check looks at all of them)

    def __init__(self, image, state=0, still=None, sysmode=3, fail=None, entries=None, words=None, swords=None, staged=0, lib=None,
                 native=0, sony=None, s16=True):
        self.mu = mu = U.Uc(U.UC_ARCH_ARM64, U.UC_MODE_ARM)
        Emu.all.append(self)
        T = P.T
        self.fail, self.calls, self.fds, self.maps, self.pw = fail or {}, [], set(), [], []
        self.phys = 0x4C0001000
        self.native, self.sony = native, dict({"get_code": True}, **(sony or {}))
        self.forbidden = []                              # every execution of Sony's commit / apply / setter (must stay empty)
        self.lib = dict({"dlsym": True, "guard": True, "impl": True, "table": True, "id": FAKE_ID, "open": True, "short": False, "fail_at": None}, **(lib or {}))
        self.next_id = FAKE_ID
        f = T["funcs"]
        pages = {a & ~0xFFF for a in f.values()} | {(r + o) & ~0xFFF for r in P.row.values() for o in (0, T["row_bytes"] - 1)} \
            | {a & ~0xFFF for a in FORBIDDEN.values()}
        for p in sorted(pages):
            mu.mem_map(p, 0x1000)
            mu.mem_write(p, P.e.at(p, 0x1000).ljust(0x1000, b"\0"))
        if not self.sony["get_code"]:
            mu.mem_write(f["sony_get"] + 8, b"\0\0\0\0")
        mu.mem_map(SYSVAR, 0x1000)
        mu.mem_write(SYSVAR, struct.pack("<I", sysmode))
        mu.mem_map(FAKEFN, 0x1000)
        mu.mem_map(MAPVA, 0x2000)
        mu.mem_map(0x70000000, 0x100000)
        mu.mem_map(BLOCK, (len(image) + 0xFFF) & ~0xFFF)
        img = bytearray(image)
        struct.pack_into("<QQ", img, 8, 0, DATA)
        mu.mem_write(BLOCK, bytes(img))
        mu.mem_map(DATA, 0x1000)
        mu.mem_write(DATA, struct.pack("<I", staged))
        mu.mem_map(STOP, 0x1000)
        # libObj stand-in: its guard words, the resource manager and its table, the text maker
        lo = T["libobj"]
        mu.mem_map(LIBOBJ, 0x300000)
        for a, n in ((lo["inst"], 28), (lo["mktext"], 32)):
            mu.mem_write(LIBOBJ + a, P.lib.at(a, n))
        if not self.lib["guard"]:
            mu.mem_write(LIBOBJ + lo["mktext"] + 12, b"\0\0\0\0")
        impl, table = LIBOBJ + 0x2E0000, LIBOBJ + 0x2F0000
        mu.mem_write(LIBOBJ + lo["impl"], struct.pack("<Q", impl if self.lib["impl"] else 0))
        mu.mem_write(impl + 0x20, struct.pack("<Q", table if self.lib["table"] else 0))
        self.table = table
        # the coprocessor lines
        cand = candidates()
        self.cp = {}
        img0 = state_image(state, movie=state, stills=state if still is None else still, s16=s16)
        if not s16 and state == 0:
            img0 = bytearray(img0)
            struct.pack_into("<I", img0, T["cp"]["A"] - B, 3)
            for a in T["cp"]["T"]:
                struct.pack_into("<4H", img0, a - B, *STOCK_T)
            img0 = bytes(img0)
        for name, first, nw, _ in T["lines"]:
            self.cp.setdefault(line_of(first), bytearray(img0[line_of(first) - B:line_of(first) + 64 - B]))
        if words is not None:
            self.set_words("A", (words[0],))
            self.set_words("B", tuple(words[1:]))
        for name, w in (swords or {}).items():
            self.set_words(name, w)
        if entries is not None:
            for i, r in enumerate(entries):
                self.set_words("T%d" % i, w2(r))
        self.base_cp = {k: bytes(v) for k, v in self.cp.items()}
        for a, fn in ((f["dlsym"], self.h_dlsym), (f["system_mode"], self.h_mode), (f["vdf_layout"], self.h_layout), (f["sony_get"], self.h_sget),
                      (FORBIDDEN["commit"], self.h_forbid), (FORBIDDEN["sony_apply"], self.h_forbid), (FORBIDDEN["setter"], self.h_forbid),
                      (FAKEFN, self.h_alloc), (FAKEFN + 0x10, self.h_free), (FAKEFN + 0x20, self.h_xfer),
                      (LIBOBJ + lo["mktext"], self.h_mktext)):
            mu.hook_add(U.UC_HOOK_CODE, fn, begin=a, end=a)
        mu.hook_add(U.UC_HOOK_INTR, self.svc)

    # helpers
    def r(self, n):
        return self.mu.reg_read(getattr(A, "UC_ARM64_REG_X%d" % n))

    def ret(self, v=None):
        if v is not None:
            self.mu.reg_write(A.UC_ARM64_REG_X0, v & 0xFFFFFFFFFFFFFFFF)
        self.mu.reg_write(A.UC_ARM64_REG_PC, self.r(30))

    def cstr(self, a):
        b = bytes(self.mu.mem_read(a, 80))
        return b[:b.index(0)].decode()

    def desc(self, name):
        return next(d for d in P.T["lines"] if d[0] == name)

    def set_words(self, name, w):
        _, first, nw, _ = self.desc(name)
        struct.pack_into("<%dI" % nw, self.cp[line_of(first)], first & 0x3F, *w)

    def words(self, name):
        _, first, nw, _ = self.desc(name)
        return struct.unpack_from("<%dI" % nw, self.cp[line_of(first)], first & 0x3F)

    # stand-ins
    def h_dlsym(self, mu, a, s, _):
        name = self.cstr(self.r(1))
        self.calls.append(("dlsym", self.r(0), name))
        if name == "_ZN2ux6resmgr15ResourceManager15sys_getInstanceEv":
            return self.ret(LIBOBJ + P.T["libobj"]["inst"] if self.lib["dlsym"] else 0)
        want = {"_Z9dmm_allocjPj": FAKEFN, "_Z8dmm_freej": FAKEFN + 0x10, "sen_dma_transfer": FAKEFN + 0x20}
        self.ret(0 if self.fail.get("dlsym") == name else want.get(name, 0))

    def h_mode(self, mu, a, s, _):
        self.ret(SYSVAR)

    def h_layout(self, mu, a, s, _):
        x0, x1 = self.r(0), self.r(1)
        self.calls.append(("layout", bytes(mu.mem_read(x0, 48)), x1 - x0, bytes(mu.mem_read(x1, 16))))
        self.ret()

    def h_sget(self, mu, a, s, _):
        self.calls.append(("sony_get", self.native))
        self.ret(self.native)

    def h_forbid(self, mu, a, s, _):
        """Sony's commit / apply / setter must never run: recorded (a test then fails) and stopped."""
        self.forbidden.append(a)
        self.calls.append(("FORBIDDEN", a))
        self.ret()

    def h_alloc(self, mu, a, s, _):
        self.calls.append(("alloc", self.r(0)))
        mu.mem_write(self.r(1), struct.pack("<I", 0x77))
        self.ret(0 if self.fail.get("alloc") else self.phys)

    def h_free(self, mu, a, s, _):
        self.calls.append(("free", self.r(0)))
        self.ret(0)

    def h_xfer(self, mu, a, s, _):
        d, src, dst, n = self.r(0) & 0xFFFFFFFF, self.r(1), self.r(2), self.r(3) & 0xFFFFFFFF
        self.calls.append(("xfer", d, src, dst, n))
        if self.fail.get("xfer") == (d, src if d == 0 else dst):
            return self.ret(1)
        va = lambda phys: MAPVA + (phys & 0xFFF)
        if d == 0:
            assert dst == self.phys and n == 64 and src in self.cp, hex(src)
            mu.mem_write(va(dst), bytes(self.cp[src]))
        else:
            assert src == self.phys and n == 64 and dst in self.cp, hex(dst)
            if not self.fail.get("lost"):
                self.cp[dst][:] = bytes(mu.mem_read(va(src), 64))
        self.ret(0)

    def h_mktext(self, mu, a, s, _):
        text = self.cstr(self.r(1))
        self.calls.append(("mktext", self.r(0), text, self.r(2)))
        k = len([c for c in self.calls if c[0] == "mktext"])
        if self.lib["id"] == -1 or (self.lib["fail_at"] is not None and k == self.lib["fail_at"]):
            return self.ret(0xFFFFFFFF)
        if self.lib["id"] != FAKE_ID:
            return self.ret(self.lib["id"])
        mu.mem_write(self.r(2), struct.pack("<QQ", 0x64000010 + 0x20 * k, 0x64000000))
        self.next_id += 1
        self.ret(self.next_id - 1)

    def svc(self, mu, intno, _):
        n = self.r(8)
        X0 = A.UC_ARM64_REG_X0
        if n == 56:
            path = self.cstr(self.r(1))
            self.calls.append(("openat", path, hex(self.r(2))))
            if path == "/proc/self/mem":
                if not self.lib["open"]:
                    return mu.reg_write(X0, (-13) & 0xFFFFFFFFFFFFFFFF)
                self.fds.add(10)
                return mu.reg_write(X0, 10)
            assert path == "/dev/mem" and self.r(2) == 0x101002
            self.fds.add(9)
            return mu.reg_write(X0, 9)
        if n == 222:
            self.calls.append(("mmap", self.r(1), self.r(2), self.r(3), self.r(4), self.r(5)))
            assert self.r(5) == self.phys & ~0xFFF and self.r(4) == 9
            self.maps.append(MAPVA)
            return mu.reg_write(X0, MAPVA)
        if n == 215:
            self.calls.append(("munmap", self.r(0)))
            self.maps.remove(self.r(0))
            return mu.reg_write(X0, 0)
        if n == 57:
            self.calls.append(("close", self.r(0)))
            self.fds.discard(self.r(0))
            return mu.reg_write(X0, 0)
        if n == 68:
            fd, buf, cnt, off = self.r(0), self.r(1), self.r(2), self.r(3)
            data = bytes(mu.mem_read(buf, cnt))
            self.pw.append((fd, off, data))
            self.calls.append(("pwrite", off, data))
            assert fd == 10
            if self.lib["short"]:
                return mu.reg_write(X0, 0)
            mu.mem_write(off, data)
            return mu.reg_write(X0, cnt)
        raise AssertionError("unexpected system call %d" % n)

    def call(self, off, *args):
        mu = self.mu
        for k, v in enumerate(args):
            mu.reg_write(getattr(A, "UC_ARM64_REG_X%d" % k), v)
        keep = {k: 0x1100 + k for k in range(19, 30)}
        for k, v in keep.items():
            mu.reg_write(getattr(A, "UC_ARM64_REG_X%d" % k), v)
        mu.reg_write(A.UC_ARM64_REG_SP, 0x70080000)
        mu.reg_write(A.UC_ARM64_REG_X30, STOP)
        mu.emu_start(BLOCK + off, STOP, count=500000)
        assert mu.reg_read(A.UC_ARM64_REG_PC) == STOP and mu.reg_read(A.UC_ARM64_REG_SP) == 0x70080000
        assert all(self.r(k) == v for k, v in keep.items()), "a callee-saved register was not kept"
        return self.r(0) & 0xFFFFFFFF

    # what the model holds
    def n(self, kind, d=None):
        return sum(1 for c in self.calls if c[0] == kind and (d is None or c[1] == d))

    def data(self):
        return struct.unpack("<8I", self.mu.mem_read(DATA, 32))

    def label(self):
        return self.data()[4:6]

    def rowv(self, alias):
        r = P.row[alias]
        return struct.unpack("<I", self.mu.mem_read(r + P.T["row_text"], 4))[0], struct.unpack("<I", self.mu.mem_read(r + P.T["row_help"], 4))[0]

    def state_of(self, names):
        cand = candidates()
        for k in range(N):
            if all(self.words(n) == tuple(cand[n][k]) for n in names):
                return k
        return None

    def picture(self):
        return self.state_of(("A", "B"))

    def entries(self):
        return [struct.unpack("<4H", struct.pack("<II", *self.words(n))) for n in P.T["tables_names"]]

    def st_entries(self):
        return [struct.unpack("<4H", struct.pack("<II", self.words("ST0")[0], self.words("ST0b")[0]))] + \
               [struct.unpack("<4H", struct.pack("<II", *self.words(n))) for n in ("ST1",)]

    def still(self):
        k = self.state_of(("SS", "SF", "SK", "SJ"))
        st = [ST_STOCK] + frame_rects()[1:]
        return k if k is not None and self.st_entries() == [st[k]] * len(self.st_entries()) else None

    def writes(self):
        return [c[3] for c in self.calls if c[0] == "xfer" and c[1] == 1]

    def released(self):
        return not self.maps and not self.fds and self.n("alloc") == self.n("free")

    def rest_same(self):
        """Every byte of every modelled line outside the site words is as at the start."""
        sites = {}
        for name, first, nw, _ in P.T["lines"]:
            sites.setdefault(line_of(first), []).append((first & 0x3F, 4 * nw))
        for l, b in self.cp.items():
            ref, got = bytearray(self.base_cp[l]), bytearray(b)
            for o, n in sites.get(l, []):
                ref[o:o + n] = got[o:o + n] = bytes(n)
            if ref != got:
                return False
        return True


def tests(image, sym):
    E = {k: sym["dsq_" + k] for k in ("avail", "get", "set", "commit", "cond")}
    T = P.T
    cand = candidates()
    R = frame_rects()
    STR = [ST_STOCK] + R[1:]
    out, fails = [], []

    def case(label, cond):
        out.append({"case": label, "ok": bool(cond)})
        if not cond:
            fails.append(label)
    NT, NST = len(T["tables_names"]), 2                          # movie frame entries (T0, T1); stills entries (ST0+ST0b, ST1)
    for s in range(N):
        e = Emu(image, state=s, still=(s + 3) % N)
        case("get, movie, movie %s / stills %s: returns the movie state %d, nothing written, Sony's setting not touched" % (NAMES[s], NAMES[(s + 3) % N], s),
             e.call(E["get"]) == s and e.picture() == s and not e.writes() and e.n("layout") == 0 and e.released() and not e.forbidden and not e.n("sony_get"))
        e = Emu(image, state=(s + 3) % N, still=s, sysmode=2)
        case("get, stills, stills %s / movie %s: returns the stills state %d, nothing written" % (NAMES[s], NAMES[(s + 3) % N], s),
             e.call(E["get"]) == s and e.still() == s and not e.writes() and e.released())
    e = Emu(image, state=1, staged=6 + 1, sysmode=2)
    case("get while a value is staged (stills): the staged value (6), no coprocessor access", e.call(E["get"]) == 6 and e.n("alloc") == 0)
    e = Emu(image, state=0, sysmode=2)
    e.call(E["set"], 5)
    case("set(5) on stills: stages 5", e.data()[0] == 6)
    e.call(E["set"], N)
    case("set(%d): ignored (%d states)" % (N, N), e.data()[0] == 6)
    for mode, mname in ((3, "movie"), (2, "stills")):
        for s in range(N):
            for t in range(N):
                e = Emu(image, state=s, staged=t + 1, sysmode=mode)
                r = e.call(E["commit"], ALIASES[t])
                ok = (r == 1 and e.picture() == t and e.still() == t and e.n("layout") == (1 if s != t else 0) and e.data()[0] == 0
                      and e.released() and e.rest_same() and e.entries() == [R[t]] * NT and not e.forbidden and e.n("sony_get") == 1 and e.data()[6] == 0)
                case("commit(%d), %s, both from %s to %s: movie and stills lines both at %s, %s; Sony's setting read once (Off), never committed" % (
                    ALIASES[t], mname, NAMES[s], NAMES[t], NAMES[t], "one layout request" if s != t else "nothing written"), ok)
    for sm, ss, t in ((2, 0, 4), (3, 1, 0), (0, 2, 6), (1, 8, 1), (3, 3, 2)):
        for mode in (3, 2):
            e = Emu(image, state=sm, still=ss, staged=t + 1, sysmode=mode)
            r = e.call(E["commit"], ALIASES[t])
            case("commit(%d) in %s with movie %s and stills %s: both at %s, %s layout request" % (
                ALIASES[t], "movie" if mode == 3 else "stills", NAMES[sm], NAMES[ss], NAMES[t], "one" if (sm, ss) != (t, t) else "no"),
                r == 1 and e.picture() == t and e.still() == t and e.n("layout") == (0 if sm == ss == t else 1) and e.rest_same())
    ln = lambda n: line_of(e.desc(n)[1])

    def order(s, t):
        e = Emu(image, state=s, sysmode=2)
        e.call(E["commit"], ALIASES[t])
        return e, e.writes()
    e, w = order(0, 3)
    pos = lambda line: [i for i, x in enumerate(w) if x == line]
    sj, ss_, sf, sk = ln("SJ"), ln("SS"), ln("SF"), ln("SK")
    case("turning the stills de-squeeze on (3:2 -> 2.39:1): SF and SK before the switches SJ then SS (last)",
         pos(ss_)[-1] == len(w) - 1 and max(pos(sf)) < pos(sj)[-1] < pos(ss_)[-1] and max(i for i in pos(sk)) < pos(sj)[-1])
    e, w = order(3, 0)
    stills_lines = {sf, sk}
    case("turning it off (2.39:1 -> 3:2): the switches SS then SJ first, every stills word stock afterwards",
         w.index(ss_) < w.index(sj) < min(i for i, x in enumerate(w) if x in stills_lines and i > w.index(sj)) and e.still() == 0
         and all(e.words(n) == tuple(cand[n][0]) for n in ("SS", "SF", "SK", "SJ")))
    e, w = order(3, 7)
    case("2.39:1 -> 1.6V: fits 3,3,3 -> 2,2,2 and SK n/d 16/15; the switches stay on", e.still() == 7 and e.words("SF") == (2, 2, 2)
         and e.words("SK") == cand["SK"][7] and e.words("SS") == (SS_ON,) and e.words("SJ") == cand["SJ"][1])
    e = Emu(image, state=0, sysmode=3)
    e.call(E["commit"], ALIASES[4])
    case("movie 3:2 -> 2.55:1: line A fit 3 and line B moveq 20/51 (the conditional form kept), the three movie entries (0, 99, 640, 282)",
         e.words("A") == (3,) and e.words("B") == (0x0E14F04F, 0x2033BF08) and e.entries() == [(0, 99, 640, 282)] * NT)
    case("commit in playback (system mode 4): refused, nothing read, Sony's setting not touched",
         (lambda e: e.call(E["commit"], ALIASES[1]) == 0 and e.n("alloc") == 0 and not e.n("sony_get") and e.data()[6] == 4)(Emu(image, state=0, sysmode=4, native=1)))
    for a in (T["rows"][0] - 1, T["rows"][-1] + 1, min(T["donors"]) - 1, max(T["donors"]) + 1, 0):     # FX2: 3168, 3172, 1550, 1557, 0
        e = Emu(image, state=0, sysmode=2, native=1)
        case("commit(%d) on stills, not one of ours: refused (0), nothing read, Sony's setting not touched" % a,
             e.call(E["commit"], a) == 0 and e.n("alloc") == 0 and not e.n("sony_get"))
    case("avail: 0 in movie and on stills, 1 in playback (4) and in other modes (0, 6)",
         [Emu(image, sysmode=m).call(E["avail"]) for m in (3, 2, 4, 0, 6)] == [0, 0, 1, 1, 1])
    e = Emu(image, state=0, sysmode=3)
    case("cond (the borrowed rows' condition): 1, no call, nothing read or made", e.call(E["cond"]) == 1 and not e.calls and e.label() == (0, 0))
    # the screen step not applied
    e = Emu(image, state=0, s16=False, sysmode=2, staged=2 + 1)
    r = e.call(E["commit"], ALIASES[2])
    case("stills, without the screen step (line A 3 and the movie entries stock): the stills lines are written (1), the movie lines untouched",
         r == 1 and e.still() == 2 and e.words("A") == (3,) and e.words("B") == tuple(cand["B"][0]) and e.entries() == [STOCK_T] * NT)
    e = Emu(image, state=0, s16=False, sysmode=3, staged=2 + 1)
    case("the same in movie: refused (0) for movie, nothing of the movie lines written, the stills lines written",
         e.call(E["commit"], ALIASES[2]) == 0 and e.words("A") == (3,) and e.entries() == [STOCK_T] * NT and e.still() == 2)
    e = Emu(image, state=5, words=(3, *cand["B"][5]))
    case("line A not as line B's state (fit 3 with a turned-lens line B): movie refused, nothing of A/B/T written",
         e.call(E["commit"], ALIASES[0]) == 0 and e.words("A") == (3,) and e.words("B") == tuple(cand["B"][5]) and e.entries() == [R[5]] * NT)
    for name in ("A", "B"):
        e = Emu(image, state=0, sysmode=3, staged=2)
        _, first, nw, g = e.desc(name)
        struct.pack_into("<I", e.cp[line_of(first)], (first & 0x3F) + 4 * g[-1], P.u32cp(first + 4 * g[-1]) ^ 0x10000)
        case("a guard of line %s not as expected: movie refused, A, B and the movie entries unchanged" % name,
             e.call(E["commit"], ALIASES[1]) == 0 and e.picture() == 0 and e.entries() == [R[0]] * NT)
    for i in range(NT):
        e = Emu(image, state=0, sysmode=3)
        _, first, nw, g = e.desc("T%d" % i)
        struct.pack_into("<I", e.cp[line_of(first)], (first & 0x3F) + 4 * g[0], P.u32cp(first + 4 * g[0]) ^ 1)
        r = e.call(E["commit"], ALIASES[1])
        others = [x for k, x in enumerate(e.entries()) if k != i]
        case("a guard of movie entry T%d not as expected: that entry unchanged, the other two and A/B written" % i,
             r == 1 and e.picture() == 1 and e.entries()[i] == R[0] and others == [R[1]] * (NT - 1))
    for name in ("SS", "SF", "SK", "SJ"):
        e = Emu(image, state=0, sysmode=2, staged=1 + 1)
        _, first, nw, g = e.desc(name)
        o = g[-1] if name != "SK" else g[-1]
        struct.pack_into("<I", e.cp[line_of(first)], (first & 0x3F) + 4 * o, P.u32cp(first + 4 * o) ^ 0x10000)
        r = e.call(E["commit"], ALIASES[1])
        case("a guard of %s not as expected (stills): no stills word written (every stills line checked first); movie written all the same; returns 0"
             % name, r == 0 and e.picture() == 1 and all(e.words(n) == tuple(cand[n][0]) for n in ("SS", "SF", "SK", "SJ"))
             and e.st_entries() == [ST_STOCK] * NST)
    e = Emu(image, state=2, still=5, swords={"SK": (0xDEAD, 0xBEEF)}, sysmode=2, staged=1 + 1)
    r = e.call(E["commit"], ALIASES[1])
    case("stills constants SK in no known state: stills untouched, get shows 0 (3:2)", r == 0 and e.words("SK") == (0xDEAD, 0xBEEF)
         and Emu(image, state=2, still=5, swords={"SK": (0xDEAD, 0xBEEF)}, sysmode=2).call(E["get"]) == 0)
    e = Emu(image, state=0, still=3, swords={"SS": (SS_STOCK,)}, sysmode=2, staged=4 + 1)
    case("a half-written earlier attempt (stills 2.39:1 with the shortcut still off): the next choice finishes it (switches on)",
         e.call(E["commit"], ALIASES[4]) == 1 and e.still() == 4)
    e = Emu(image, state=1, sysmode=2, staged=5 + 1, fail={"xfer": (1, ln("SK"))})
    r = e.call(E["commit"], ALIASES[5])
    case("the write of the line holding B and SK fails (2:1 -> 1.33V, stills): returns 0; line A left at the target (fit 2, as lcdcycle leaves "
         "it), B and SK still 2:1's, SF written (2, 2, 2), the switches unchanged, one layout request",
         r == 0 and e.words("A") == (2,) and e.words("B") == tuple(cand["B"][1]) and e.words("SK") == tuple(cand["SK"][1]) and e.words("SF") == (2, 2, 2)
         and e.words("SS") == (SS_ON,) and e.n("layout") == 1 and e.released())
    for name, fail in (("_Z9dmm_allocjPj", {"dlsym": "_Z9dmm_allocjPj"}), ("sen_dma_transfer", {"dlsym": "sen_dma_transfer"}), ("alloc", {"alloc": 1})):
        e = Emu(image, state=1, fail=fail)
        case("%s fails: commit returns 0, nothing changed, nothing left mapped or open" % name, e.call(E["commit"], ALIASES[2]) == 0
             and e.picture() == 1 and not e.maps and not e.fds and not e.n("xfer") and (e.released() if name != "alloc" else not e.n("free")))
    e = Emu(image, state=0, fail={"lost": 1})
    case("a write is lost (read back differs): commit returns 0", e.call(E["commit"], ALIASES[1]) == 0)
    # the frame entries straddling two lines (ST0 / ST0b) and the shared lines (B and SK; ST0b and T0)
    e = Emu(image, state=0, sysmode=2)
    e.call(E["commit"], ALIASES[6])
    text = ("stills 3:2 -> 1.5V: the first table's entry 5 (two one-word descriptors ST0 / ST0b) shares T0's 64-byte line and ST1 shares T1's line "
            "on this build; each descriptor holds its words (107, 0, 426, 480) in the entry, written without undoing the other")
    assert ln("T0") == ln("ST0") == ln("ST0b") and ln("T1") == ln("ST1") and ln("A") == ln("SF") and ln("B") == ln("SK")
    case(text, e.st_entries() == [R[6]] * NST and e.still() == 6 and e.picture() == 6 and e.entries() == [R[6]] * NT and e.rest_same())
    # Sony's own De-Squeeze Display: READ ONLY. The block reads Sony's getter once per commit (diagnostic); Sony's commit / apply / setter never run.
    for mode, mname in ((3, "movie"), (2, "stills")):
        e = Emu(image, state=0, sysmode=mode, native=1)
        r = e.call(E["commit"], ALIASES[2])
        seq = [c[0] for c in e.calls if c[0] in ("sony_get", "FORBIDDEN", "xfer") or (c[0] == "dlsym" and "Resource" not in c[2])]
        case("%s, Sony's De-Squeeze reads on (1.3x): Sony's getter called once (read-only), before the first coprocessor access, nothing of Sony's "
             "commit / apply / setter executed, the setting left on (native 1), recorded (word 6 = 1, word 7 = 1); our lines written all the same" % mname,
             r == 1 and seq[0] == "sony_get" and seq.count("sony_get") == 1 and "FORBIDDEN" not in seq and not e.forbidden and e.native == 1
             and e.data()[6:8] == (1, 1) and e.picture() == 2 and e.still() == 2)
    e = Emu(image, state=0, sysmode=3, native=2)
    r = e.call(E["commit"], ALIASES[0])
    case("Sony's De-Squeeze reads on (2.0x) and the choice is the state the lines hold already: left alone, recorded, nothing written, nothing of "
         "Sony's commit executed", r == 1 and not e.forbidden and e.native == 2 and not e.writes() and e.data()[6] == 1)
    e = Emu(image, state=0, sysmode=3, native=0)
    e.call(E["commit"], ALIASES[3])
    case("Sony's De-Squeeze reads Off: recorded as 0 (word 6 = 0, word 7 = 0), getter once, nothing of Sony's commit executed",
         e.data()[6:8] == (0, 0) and e.n("sony_get") == 1 and not e.forbidden and e.picture() == 3)
    e = Emu(image, state=0, sysmode=3, native=1, sony={"get_code": False})
    r = e.call(E["commit"], ALIASES[3])
    case("Sony's getter not the file's code: not called (native 2), our lines written all the same",
         r == 1 and not e.n("sony_get") and not e.forbidden and e.data()[6] == 2 and e.picture() == 3)
    e = Emu(image, state=0, sysmode=3, native=1)
    for k in ("avail", "get", "cond"):
        e.call(E[k])
    e.call(E["set"], 3)
    case("avail, get, set and cond never call Sony's getter, commit, apply or setter", not e.n("sony_get") and not e.forbidden and e.native == 1)
    # labels
    lab = labels()
    e = Emu(image, state=1, sysmode=2)
    e.call(E["avail"])
    mk = [c for c in e.calls if c[0] == "mktext"]
    ids = list(range(FAKE_ID, FAKE_ID + len(lab)))
    case("labels (first call, on stills): the %d records %s in order, each RecordPtr in the data page, each id into its row's text and help "
         "(data segment) through /proc/self/mem" % (len(lab), [x[3] for x in lab]),
         [c[2] for c in mk] == [x[3] for x in lab] and [c[3] for c in mk] == [DATA + 32 + 16 * k for k in range(len(lab))]
         and [e.rowv(x[4]) for x in lab] == [(i, i) for i in ids] and e.label() == (1, ids[0]) and len(e.pw) == 2 * len(lab) and not e.fds
         and ("openat", "/proc/self/mem", "0x2") in e.calls)
    e.call(E["get"])
    case("labels: later calls make nothing", len([c for c in e.calls if c[0] == "mktext"]) == len(lab))
    e = Emu(image, state=1)
    e.mu.mem_write(P.row[lab[2][4]] + T["row_text"], struct.pack("<I", 0x2000001))
    e.call(E["avail"])
    case("labels: one row not as expected: state 4, no record made, nothing written", e.label()[0] == 4 and not [c for c in e.calls if c[0] == "mktext"] and not e.pw)
    e = Emu(image, state=1)
    for x in lab:
        e.mu.mem_write(P.row[x[4]] + T["row_text"], struct.pack("<I", 0x1000007))
        e.mu.mem_write(P.row[x[4]] + T["row_help"], struct.pack("<I", 0x1000007))
    e.call(E["avail"])
    case("labels: the rows hold an earlier block's runtime ids: replaced by new ones (state 1)", e.label() == (1, ids[0]) and e.rowv(lab[0][4]) == (ids[0], ids[0]))
    for text, lib, code in (("the second record cannot be made", {"fail_at": 2}, 3), ("libObj not the expected code", {"guard": False}, 2),
                            ("dlsym does not find sys_getInstance", {"dlsym": False}, 2), ("the resource manager is not set up", {"impl": False}, 3),
                            ("its table is null", {"table": False}, 3), ("the maker returns an id of another kind", {"id": 0x21C6E1B}, 3),
                            ("/proc/self/mem cannot be opened", {"open": False}, 5), ("the write is short", {"short": True}, 5)):
        e = Emu(image, state=1, lib=lib)
        rv = e.call(E["avail"])
        case("labels: %s: state %d, avail still answers (0 in movie), no descriptor left open" % (text, code), e.label()[0] == code and rv == 0 and not e.fds)
    e = Emu(image, state=1, lib={"fail_at": 2})
    e.call(E["avail"])
    case("labels: the second record fails: the first row written, the others the file's",
         e.rowv(lab[0][4]) == (ids[0], ids[0]) and e.rowv(lab[1][4]) == (lab[1][1], lab[1][2]))
    return out, fails


# ---------------------------------------------------------------- main

FORBIDDEN_ADDRS = {  # ZV-E1 2.02: Sony's own apply path for the native De-Squeeze setting must never be reached by the block (it may reach an unresolved import)
    0x1D61AE0: "Sony's commit (leaf +0x88)", 0x26F49B4: "sony_apply", 0x1D4E61C: "Sony's setter (leaf +0x80)",
    0x17DDBC0: "PLT stub of the unresolved import set_de_squeeze_disp", 0x33AE908: "its wrapper", 0x332B13C: "sequence_set_anamo_desqueeze_scale run",
    0x309A7F4: "that sequence's constructor"}
GETTER = 0x1CE1584


def static_scan(code, pool_words=()):
    """Every constant the block's machine code can compose (mov / movz / movk / add or sub of an immediate, with or without lsl, tracked per register from
    a symbolic base 0) and every raw word of its image, against the forbidden addresses; and POSITIVE CONTROLS: Sony's read-only getter, system_mode, dlsym and
    vdf_layout, which the block does use, must be found (a scan that finds none of them is blind and fails the build)."""
    from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM
    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    md.skipdata = True
    imm = lambda t: int(t.strip().lstrip("#"), 0)
    consts, acc = set(), {}
    for i in md.disasm(bytes(code), 0):
        m = i.mnemonic
        ps = [x.strip() for x in i.op_str.split(",")]
        sh = lambda k: imm(ps[k].split("#")[1]) if len(ps) > k and "lsl" in ps[k] else 0
        if m in ("movz", "movn") and len(ps) >= 2:
            acc[ps[0]] = imm(ps[1]) << sh(2)
            consts.add(acc[ps[0]])
        elif m == "movk" and len(ps) >= 2:
            acc[ps[0]] = (acc.get(ps[0], 0) & ~(0xFFFF << sh(2))) | (imm(ps[1]) << sh(2))
            consts.add(acc[ps[0]])
        elif m in ("add", "sub") and len(ps) >= 3 and ps[2].startswith("#"):
            v = imm(ps[2]) << sh(3)
            acc[ps[0]] = acc.get(ps[1], 0) + (v if m == "add" else -v)
            consts.add(acc[ps[0]])
        elif m == "mov" and len(ps) == 2 and ps[1].startswith("#"):
            acc[ps[0]] = imm(ps[1]) & 0xFFFFFFFFFFFFFFFF
            consts.add(acc[ps[0]])
        elif m == "mov" and len(ps) == 2 and ps[1] in acc:
            acc[ps[0]] = acc[ps[1]]
        elif ps and ps[0] in acc and m not in ("str", "cmp", "cmn", "tst", "stp", "b", "bl", "cbz", "cbnz"):
            acc.pop(ps[0], None)
    b = bytes(code)
    raw = {int.from_bytes(b[o:o + 4], "little") for o in range(0, len(b) - 3)} | {int.from_bytes(b[o:o + 8], "little") for o in range(0, len(b) - 7, 4)}
    allv = consts | raw | {int(w) & 0xFFFFFFFF for w in pool_words}
    hits = {hex(v): name for v, name in FORBIDDEN_ADDRS.items() if v in allv}
    if hits:
        raise SystemExit("the block references a forbidden address: %s" % hits)
    f = P.T["funcs"]
    controls = {"sony_get": f["sony_get"], "system_mode": f["system_mode"], "dlsym": f["dlsym"], "vdf_layout": f["vdf_layout"]}
    missing = [n for n, v in controls.items() if v not in allv]
    if missing:
        raise SystemExit("the static scan is blind: it does not find %s, which the block uses" % missing)
    return {"constants": sorted(c for c in consts if c >= 0x100000), "has_getter": f["sony_get"] in allv, "controls_found": sorted(controls)}


def _wt(path, text, enc):
    with open(path, "w", encoding=enc, newline="\n") as f:
        f.write(text)


def main():
    args = sys.argv[1:]
    name = args[args.index("--build") + 1] if "--build" in args else "zve1_202"
    use(name)
    T = P.T
    check_table()
    check_image()
    lay = check_layout_call()
    desc = descriptors()
    cyc = check_cycle(desc)
    geo = geometry()
    words, rows = pool(desc)
    lab = labels()
    write_pool_h(words, rows, [(r, t, h, s, a) for r, t, h, s, a in lab])
    code, sym = compile_block()
    scan = static_scan(code, [w for w in words if isinstance(w, int)])
    print("static scan of the block code: %d composed constants >= 0x100000, none of Sony's commit / apply / setter / the unresolved-import chain; positive controls found: %s" % (
        len(scan["constants"]), ", ".join(scan["controls_found"])))
    row_sites, label_slots, leaf_sites, ckey_sites, ptrs, trees, brows = menu_sites()
    image, rows_off = block_image(code, sym, brows)
    res, fails = tests(image, sym)
    for r in res:
        print(("PASS  " if r["ok"] else "FAIL  ") + r["case"])
    if fails:
        raise SystemExit("%d emulated case(s) failed" % len(fails))
    D = T["rw_delta"]
    off = {"rows": rows_off, "getter": sym["dsq_get"], "setter": sym["dsq_set"], "commit": sym["dsq_commit"], "availability": sym["dsq_avail"],
           "condition": sym["dsq_cond"], "inhibit": sym["dsq_avail"]}
    pointers = [{"va": hex(va), "file_off": hex(va - D), "old_target": hex(t), "new": {"block": off[role]}, "role": role,
                 "note": {"rows": "leaf +0x58 rows -> the block's %d-row array" % N, "getter": "leaf +0x78 getter", "setter": "leaf +0x80 setter",
                          "commit": "leaf +0x88 commit", "availability": "leaf +0xa8 availability",
                          "condition": "row +0x58 condition of a borrowed row -> the block's (1)",
                          "inhibit": "row +0x98 inhibit function -> the block's availability"}[role]}
                for va, t, role in ptrs]
    rects = frame_rects()
    cand = candidates()
    v7 = v7_design()
    e = P.e
    design = {
        "design": T["design"], "build": P.name, "camera": T["camera"],
        "title": "%s: De-Squeeze Display as our own preview setting for movie AND stills, nine choices (3:2 / 2:1 / 2.25:1 / 2.39:1 / 2.55:1 and, for a "
                 "lens turned 90 degrees, 1.33x / 1.5x / 1.6x / 1.7x vertical), selectable, on a movie or stills custom key that opens Sony's selector "
                 "(the A7 IV's dsqmenu_v7 on the ZV-E1; port of the A7C II design dsqmenu_c2_v1)" % T["camera"].split(",")[0],
        "generated_by": "zv_build_dsqmenu_pp.py (local research)", "ported_from": "dsqmenu_c2_v1 (A7C II 2.01) <- dsqmenu_v7 (A7 IV 6.02; its seven-choice movie version v4 works on that camera, F1225)",
        "library": "appFw.so",
        "artifact_sha256": {"appFw.so": hashlib.sha256(P.app).hexdigest(), "libObj.so": hashlib.sha256(P.lib.b).hexdigest(),
                            "cpapp-b.bin": hashlib.sha256(P.cp).hexdigest()},
        "menu_class_column": T["col"], "row_bytes": T["row_bytes"], "rw_delta": hex(D),
        "leaf": {"number": T["leaf_number"], "descriptor": hex(T["leaf"]), "menu_id": T["dsq_group"]},
        "rows": {str(a): hex(P.row[a]) for a in ALIASES},
        "states": {str(k): {"name": NAMES[k], "lens": LENS[k], "fit": FITS[k], "line_b_n_d": list(RATIOS[k]), "panel_rect": geo[k]["movie_rear_720x480"],
                            "frame_rect": list(rects[k]), "alias": ALIASES[k], "stills": geo[k]["stills"], "flagged_picture_2": geo[k]["flagged_picture_2"]}
                   for k in range(N)},
        "same_as_dsqmenu_v7": "every state's rear-panel rectangle (movie and stills), EVF/HDMI stills rectangles and changed picture pairs equal "
                              "the A7C II design dsqmenu_c2_v1.json's, which equal dsqmenu_v7's (asserted)",
        "lines": {name: {"line": hex(line), "base_word": base, "first_word": hex(line + 4 * base), "guards": [[o, hex(v)] for o, v in g],
                         "words_per_candidate": [[hex(w) for w in c] for c in cs]} for name, line, base, g, cs in desc},
        "lines_note": "A movie fit word (S16's site: 0 = the 3:2 state), B the ratio function's conditional constants (moveq form), T0-T2 the movie "
                      "frame entries 8 (S16's sites; candidate %d = the stock 16:9 entry), SS/SF/SK/SJ the stills lines, ST0+ST0b/ST1/ST2 the stills "
                      "frame entries 5 (%s)" % (N, "the first table's entry straddles two 64-byte lines: two descriptors of one word" if straddles() else
                                               "the first table's entry is two descriptors of one word, as on the FX2 where it straddles two "
                                               "64-byte lines; here both are in one line"),
        "coprocessor_layout": lay,
        "aliases": ALIASES,
        "labels": [{"option": a, "text": s} for r, t, h, s, a in lab],
        "native_desqueeze": {"setting": hex(T["dsq_setting"]), "getter": hex(T["funcs"]["sony_get"]), "commit": hex(T["funcs"]["sony_commit"]),
                             "off_alias": T["off_alias"],
                             "how": "the block's commit, in movie or stills and for one of the nine aliases only: checks the first 8 code words of Sony's "
                                    "getter, calls ONLY the getter (lock, the model's De-Squeeze word, unlock) and records what it read in the data page "
                                    "(word 6); Sony's commit %#x, apply %#x and setter %#x are NEVER called (ZV-E1 2.02: the native apply path goes through the "
                                    "unresolved import set_de_squeeze_disp). Sony's setting is left as it was; it is hidden on this body and normally Off. "
                                    "If it read On, cpapp's layout would take Sony's calculator instead of the ratio function our lines are in."
                                    % (T["funcs"]["sony_commit"], T["calls"]["sony_apply"], T["stock_cb"][0x80]),
                             "why": NOTES[P.name]["why"]},
        "goes_with": ["the default open-gate steps incl. the screen step S16 %s (line A and the movie frame entries in the 3:2 state: the block's "
                      "movie lines need it; without it the movie lines are refused, the stills lines still work)" % T["screen_step"]]
                     + NOTES[P.name]["goes_with"],
        "apply_order": ["first segment: the custom-key item (data index, key types) and its count (last)", "tree values", "block",
                        "pointers: leaf rows, get/set/commit/availability, the six donor conditions, the nine inhibit functions",
                        NOTES[P.name]["data_order"]],
        "put_back_order": "the data segment first (the label slots back to the file's ids), the pointers last to first, the tree values last to first, "
                          "the first segment last to first (the custom-key count first); the block stays mapped. The coprocessor words the block wrote "
                          "(movie and stills) stay until a menu choice of 3:2 or a cold boot: choose 3:2 before putting the screen step S16 back "
                          "(S16's put back checks line A, the movie entries and its guards on SS/SF, which a non-3:2 state changes)",
        "patches": ckey_sites + row_sites + leaf_sites,
        "label_slots": label_slots,
        "pointers": pointers,
        "trees": trees,
        "block": {"source": "build/dsqmenu_pp/menu.c + %s" % ("pool.h" if ROOT / T["pool_h"] == POOL_H else T["pool_h"].split("/")[-1] + " (as pool.h)"),
                  "bytes": len(image), "code_bytes": len(code), "rows_off": rows_off,
                  "row_bytes": T["row_bytes"], "magic": hex(T["magic"]), "header": {"base_off": 8, "data_off": 16, "entries_off": 24, "cond_off": 48},
                  "entries": {k: sym["dsq_" + k] for k in ("avail", "get", "set", "commit", "cond")},
                  "data_page": {"bytes": 0x1000, "words": ["staged", "gets", "commits", "last state", "label state", "first label's id", "native step",
                                                           "native turn-offs"], "record_ptrs_off": 32},
                  "pool_words": len(words), "descriptors": len(rows), "sha256": hashlib.sha256(image).hexdigest(), "image": image.hex()},
        "rows_array_note": "the nine rows in the block are the file's rows with the row sites applied; their function pointers (+0x58, +0x98) hold "
                           "the file's bytes (unrelocated). Sony's menu code reads only +0x00, +0x04 and +0x60 of the leaf's array (menu machine, "
                           "%s); the labels go into the rows the option index points at" % T["menu_evidence"],
        "status": "built and emulated (block and menu: contrib/zv-e1/dsq/builder, design:%s; helper: CT6 levels 36/37/38, emu_pb_zv.py); "
                  "run on one ZV-E1 (2.02) on PAL and on NTSC, 2026-11-29 / 30: nine choices in stills and movie, custom key, put back" % T["design"],
    }
    if cyc:
        design["with_cycle"] = cyc
    _wt(ROOT / ("modding/designs/%s.json" % T["design"]), json.dumps(design, indent=1) + "\n", "utf8")
    ev = ROOT / T["evidence"]
    ev.parent.mkdir(parents=True, exist_ok=True)
    _wt(ev, json.dumps({"generated_by": "build/build_dsqmenu_pp.py --build %s" % P.name, "block_bytes": len(image), "code_bytes": len(code),
                              "frame_rects": rects, "geometry": geo, "coprocessor_layout": lay, "cases": res}, indent=1) + "\n", "utf8")
    print("%s: block %d bytes (code %d, rows at %#x, %d descriptors, %d pool words); %d custom-key sites, %d row sites, %d leaf sites, %d label "
          "slots, %d pointers, %d tree values; %d emulated cases pass" % (T["design"], len(image), len(code), rows_off, len(rows), len(words),
                                                                          len(ckey_sites), len(row_sites), len(leaf_sites), len(label_slots),
                                                                          len(pointers), len(trees), len(res)))


if __name__ == "__main__":
    main()
