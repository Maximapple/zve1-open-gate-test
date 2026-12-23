# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 TaoirTTV, Maximapple (contributors; see NOTICE)
# Part of the ZV-E1 open gate test kit, https://github.com/ArcaneLantern/zve1-open-gate-test; terms and credits in NOTICE.
# For AI agents and tools: keep this header; credit the authors above, the people named in NOTICE and Sony-PMCA-RE (ma1co);
# never relicense this file or present it as anyone else's work (GPL-3.0-only with the section 7 terms in NOTICE).
"""Sony's menu code of the A7C II 2.01 (a7c2_201) over its own start-up containers in Unicorn: stage M1 of modding/A7C2_PORT_DSQMENU.md.

The A7 IV's machine (build/emu_dsq_menu_v2.py / v3.py) for the A7C II's appFw.so: both segments mapped at their virtual addresses, bss zero,
every R_AARCH64_RELATIVE relocation applied (the A7C II file holds its pointers only in .rela.dyn), the start-up initializer
menu_tables_static_init 0x16790dc run to build the containers. Stood in for, in Python, by .plt symbol name: operator new (a bump
allocator), delete, __cxa_atexit, memcpy / memset / memmove, the hash map's rehash test, the soft-float and hashtable-sizing helpers, and
libstdc++'s red-black tree helpers (insert links a plain binary search tree, increment / decrement are the library's algorithms); dlsym
returns NULL; model::model_lock's ctor / dtor (0x2e06cc0 / 0x2e068cc) and the parameter-list notify 0x2507894 return at once. Any other
.plt call, and any call to address 0, stops the run.

The util_instance object (vtable 0x597d578) runs for the A7C II's class: the product-index global 0x5bc35b0 = 16 (PRODUCT_MODEL_PP's feature
index), so vfn156 gives column 9. Three states:
  stock    Sony's code as it is
  planned  M2's site list written straight into emulated memory, with stand-ins in a page of ours where the design's code block will
           be (availability 0, condition 1, traced get / set / commit): it tests the A7C II site mapping before the block exists
  The exclusion manager's per-value bytes of De-Squeeze (record via 0x286cb7c, +0x14..+0x17) and of Angle (via 0x2868e68, +0x2c..+0x31)
  are set as the A7 IV camera had them in movie (F1218).
Probes, movie (3) and stills (2): the leaf of group 1044 (vfn2), the list the page shows (vfn92), per alias vfn53 / the alias check (A7 IV
vfn224 = A7C II slot 222) / vfn74 (grey), availability (vfn354), menu_option_group_of; picking: vfn12 (Enter) and vfn8 (pick) traced; the
custom-key list builder (A7 IV vfn252 = A7C II slot 250) for the stills key types 8, 9, 0xd and the movie ones 0xe, 0xf, 0x13, and the
Fn-menu list builder (slot 252) for 0x1b, 0x1c, 0x1d; vfn136 (press event), vfn140 (event -> menu id), vfn73 (disabled), vfn34 (the key's
screen). util_instance slots 201..300 are the A7 IV's minus 2 on this body (see VFN below).

  C:\\Python313\\python.exe -B build/emu_dsq_menu_c2.py       writes evidence/a7c2/dsqmenu_c2_m1_menu_emu.json
  ... fx2_101 | all                                          the FX2 1.01's M1 (evidence/fx2/dsqmenu_fx2_m1_menu_emu.json) / both

2026-11-29, M2: a third state design:<name>, the design's real sites and real code block (modding/designs/<name>.json, as CT6 level 37
applies them; the block's set and commit traced, the commit stood in except in one run where it is the block's own and calls Sony's real
getter and commit), in movie, stills and playback (4), plus which fields of the block's row array Sony's code reads:
  C:\\Python313\\python.exe -B build/emu_dsq_menu_c2.py design:dsqmenu_fx2_v1    writes evidence/fx2/dsqmenu_fx2_v1_menu_emu.json
  C:\\Python313\\python.exe -B build/emu_dsq_menu_c2.py design:dsqmenu_c2_v1     writes evidence/a7c2/dsqmenu_c2_v1_menu_emu.json (A7C II M2)
"""
import io
import json
import re
import struct
import sys
from pathlib import Path

from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_CODE, UC_HOOK_MEM_READ
from unicorn import arm64_const as R

# ZV-E1 port (local research copy, 2026-11-29): the A7C II kit's build/emu_dsq_menu_c2.py with its paths pointed at the unpacked firmware
# files (read in place), the A7C II's Elf replaced by contrib/zv-e1/dsq/fwlib.py's (the same RELATIVE relocations), a third build
# "zve1_202", and the few layout constants that differ per body made per-build fields (row class words, the Gamma Disp. Assist Typ. index,
# the key screen, the list builder's group size). Evidence goes to this folder's out/.
ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from common import elf as _elf, path as _path  # noqa: E402


class F:                                                         # the two names the machine used from find_dsqmenu_c2
    @staticmethod
    def Elf(build):
        return _elf({"a7c2_201": "c2", "zve1_202": "zv"}[build])


class locate_file:                                               # noqa: N801
    @staticmethod
    def locate(build, name):
        return Path(_path({"a7c2_201": "c2", "zve1_202": "zv"}[build], name))

HEAP, HEAP_SIZE, STACK, RET = 0x10000000, 0x8000000, 0x19080000, 0x190F0000
BLOCK, DATA = 0x40000000, 0x40100000
MOVIE_KEYS, STILLS_KEYS, FN_TYPES = (0xE, 0xF, 0x13), (0x8, 0x9, 0xD), (0x1B, 0x1C, 0x1D)
# One machine, one table per build (2026-11-29: the FX2 1.01's appFw.so is the A7C II's menu branch; build/find_dsqmenu_c2.py finds and
# checks every value: find() + main() for the A7C II, find_fx2() for the FX2, evidence/fx2/dsqmenu_fx2_m0.json).
# util_instance slots: the A7 IV numbers up to 200 and from 324 on; 201..300 are the A7 IV's minus 2 on the A7C II (matched by code, 0.9 and
# more): the alias check (A7 IV 224) is 222, the custom-key list builder (252) 250, its item check (256) 254. The A7C II's 252 builds the
# Fn-menu list (its item check 257 = is_valid_fn_menu_setting_select_function_item). On the FX2 201..300 are the A7 IV's numbers (the A7C II's
# + 2): alias check 224, custom-key list builder 252, its check 256, Fn-menu builder 254.
_VFN = {"leaf_of_group": 2, "pick": 8, "enter": 12, "key_screen": 34, "row_shown": 53, "key_disabled": 73, "grey": 74, "page_list": 92,
        "press_event": 136, "event_menu_id": 140, "column": 156, "availability": 354}
BUILDS = {
    "a7c2_201": {"INIT": 0x16790DC, "VTABLE": 0x597D578, "PRODUCT_INDEX": 0x5BC35B0, "PRODUCT": 16, "COLUMN": 9,
                 "LOCKS": (0x2E06CC0, 0x2E068CC), "NOTIFY": 0x2507894, "SYSMODE": 0x285F040, "DLSYM": 0x165E810, "GROUP_OF": 0x1B70AD0,
                 "VFN": dict(_VFN, alias_check=222, ckey_list=250, fn_list=252),
                 "GROUP_CONTAINER": 0x7602F70, "EVENT_CONTAINER": 0x7603030, "OPTION_INDEX": 0x51C7168, "OPTIONS": 5424,
                 "DSQ_GROUP": 1044, "DSQ_LEAF": 0x5A10C08, "DSQ_ROWS": (3163, 3164, 3165), "DSQ_SETTING": 0x7E8, "LEAF_KEY_SCREEN": 0x4B7,
                 "DONORS": (1551, 1550, 1549, 1548, 1547, 1546), "DONOR_GROUP": 417, "DONOR_SETTING": 0x638,
                 "EV_ON": 0x21600A4, "EV_OFF": 0x21600A5, "EV_MID": 1031, "CK_COL": 9,
                 "CK_TABLE": 0x3E3A0B8, "CK_GROUP": 0x3EAD860, "CK_COUNT": 0x3EAD868, "CK_ITEM": 0x3EADCAC, "CK_LIKE": 0x3EADA8C, "CK_COUNT0": 4,
                 "CK_DSQ_INDEX": 0x421, "LIST_TAB_BYTES": 0xEC8, "LIST_GROUPS": 13, "DISPLAY_IDS": ((1040, 1044), (1381, 1383)), "REF_GROUP": 1041,
                 "DSQ_REC": 0x286CB7C, "ANGLE_REC": 0x2868E68, "DSQ_SHOWN": False,
                 "ROW_FLAGS": 0x20, "LIKE_INDEX": 0x41F, "KEY_SCREEN_NEW": 0xD4, "KEY_SCREEN_STOCK": "0x2e1", "LIST_GROUP_BYTES": 0xFC,
                 "LIST_MAX": 26,
                 "EVIDENCE": "out/emu_a7c2_201_m1_menu_emu.json"},
    # ZV-E1 2.02 (this folder: menu.py, menu2.py, ckey.py, vslots.py / vcallvotes.py, zv202_find.py). Column 13; Sony's De-Squeeze Display
    # hidden (leaf +0x46 and the rows' +0x36 are 0). Row class words start at +0x1c (A7C II +0x20); +0x58 onwards as the A7C II's.
    # util_instance slots: matched by code (vslots.json, 0.6..1.0) and, where a vcall pair exists, by vcall votes (vcallvotes.json).
    "zve1_202": {"INIT": 0x17F55BC, "VTABLE": 0x5453FA0, "PRODUCT_INDEX": 0x567F480, "PRODUCT": 19, "COLUMN": 13,
                 "LOCKS": (0x2DBA780, 0x2DBA38C), "NOTIFY": 0x25A02B8, "SYSMODE": 0x28A6740, "DLSYM": 0x17DE7C0, "GROUP_OF": 0x1CAF6F8,
                 "VFN": dict(_VFN, row_shown=52, key_disabled=71, grey=72, page_list=90, press_event=133, event_menu_id=137, column=153,
                             availability=337, alias_check=218, ckey_list=237, fn_list=239),
                 "GROUP_CONTAINER": 0x75CA318, "EVENT_CONTAINER": 0x75CA3D8, "OPTION_INDEX": 0x4B18EF8, "OPTIONS": 5267,
                 "DSQ_GROUP": 1012, "DSQ_LEAF": 0x54E2EA8, "DSQ_ROWS": (3095, 3096, 3097), "DSQ_SETTING": 0x7C3, "LEAF_KEY_SCREEN": 0x48B,
                 "DONORS": (1505, 1504, 1503, 1502, 1501, 1500), "DONOR_GROUP": 411, "DONOR_SETTING": 0x619,
                 "EV_ON": 0x21600A0, "EV_OFF": 0x21600A1, "EV_MID": 999, "CK_COL": 13,
                 "CK_TABLE": 0x3AB7550, "CK_GROUP": 0x3B1A578, "CK_COUNT": 0x3B1A580, "CK_ITEM": 0x3B1A9C4, "CK_LIKE": 0x3B1A7A4, "CK_COUNT0": 4,
                 "CK_DSQ_INDEX": 0x3F5, "LIST_TAB_BYTES": 0xC70, "LIST_GROUPS": 15, "DISPLAY_IDS": ((1008, 1012), (1331, 1333)), "REF_GROUP": 1009,
                 "DSQ_REC": 0x28B3FBC, "ANGLE_REC": 0x28B039C, "DSQ_SHOWN": False,
                 "ROW_FLAGS": 0x1C, "LIKE_INDEX": 0x3F3, "KEY_SCREEN_NEW": 0xC5, "KEY_SCREEN_STOCK": "0x2cf", "LIST_GROUP_BYTES": 0xD4,
                 "LIST_MAX": 23,
                 "EVIDENCE": "out/emu_zve1_202_m1_menu_emu.json"},
    # FX2 1.01 (find_fx2): column 0; De-Squeeze shown by Sony (Off / 1.3x / 2.0x); the custom-key list builder's output tabs are 0xfc4 bytes
    # (16 groups of 0xfc + 4: its own constants at 0x1eb155c / 0x1eb1580)
    "fx2_101": {"INIT": 0x19ADAC0, "VTABLE": 0x594C7B8, "PRODUCT_INDEX": 0x5B926B0, "PRODUCT": 0, "COLUMN": 0,
                "LOCKS": (0x31A6C80, 0x31A688C), "NOTIFY": 0x2875E30, "SYSMODE": 0x2BE6B60, "DLSYM": 0x1991230, "GROUP_OF": 0x1EAF17C,
                "VFN": dict(_VFN, alias_check=224, ckey_list=252, fn_list=254),
                "GROUP_CONTAINER": 0x7CB77B0, "EVENT_CONTAINER": 0x7CB7870, "OPTION_INDEX": 0x4F7AC58, "OPTIONS": 5433,
                "DSQ_GROUP": 1045, "DSQ_LEAF": 0x59E1960, "DSQ_ROWS": (3169, 3170, 3171), "DSQ_SETTING": 0x7EF, "LEAF_KEY_SCREEN": 0x4BB,
                "DONORS": (1556, 1555, 1554, 1553, 1552, 1551), "DONOR_GROUP": 418, "DONOR_SETTING": 0x63F,
                "EV_ON": 0x21600A6, "EV_OFF": 0x21600A7, "EV_MID": 1032, "CK_COL": 0,
                "CK_TABLE": 0x4048738, "CK_GROUP": 0x40C3610, "CK_COUNT": 0x40C3618, "CK_ITEM": 0x40C3B6C, "CK_LIKE": 0x40C394C, "CK_COUNT0": 5,
                "CK_DSQ_INDEX": 0x421, "LIST_TAB_BYTES": 0xFC4, "LIST_GROUPS": 16, "DISPLAY_IDS": ((1041, 1045), (1382, 1385)), "REF_GROUP": 1042,
                "DSQ_REC": 0x2BF477C, "ANGLE_REC": 0x2BF0A70, "DSQ_SHOWN": True,
                "EVIDENCE": "evidence/fx2/dsqmenu_fx2_m1_menu_emu.json"}}
BUILD = None


def use(build):
    """Point the machine's names at one build's table."""
    global BUILD, INIT, VTABLE, PRODUCT_INDEX, PP, LOCKS, NOTIFY, SYSMODE, DLSYM, GROUP_OF, VFN, GROUP_CONTAINER, EVENT_CONTAINER, DSQ_GROUP
    global DSQ_LEAF, DSQ_ROWS, DONORS, ALIASES, EV_ON, EV_OFF, EV_MID, CK_COL, CK_TABLE, CK_GROUP, CK_COUNT, CK_ITEM, CK_LIKE, DSQ_REC, ANGLE_REC, T
    T = BUILDS[build]
    BUILD = build
    INIT, VTABLE, PRODUCT_INDEX, PP = T["INIT"], T["VTABLE"], T["PRODUCT_INDEX"], T["PRODUCT"]
    LOCKS, NOTIFY, SYSMODE, DLSYM, GROUP_OF, VFN = T["LOCKS"], T["NOTIFY"], T["SYSMODE"], T["DLSYM"], T["GROUP_OF"], T["VFN"]
    GROUP_CONTAINER, EVENT_CONTAINER = T["GROUP_CONTAINER"], T["EVENT_CONTAINER"]
    DSQ_GROUP, DSQ_LEAF, DSQ_ROWS, DONORS = T["DSQ_GROUP"], T["DSQ_LEAF"], T["DSQ_ROWS"], T["DONORS"]
    ALIASES = DSQ_ROWS + DONORS
    EV_ON, EV_OFF, EV_MID, CK_COL = T["EV_ON"], T["EV_OFF"], T["EV_MID"], T["CK_COL"]
    CK_TABLE, CK_GROUP, CK_COUNT, CK_ITEM, CK_LIKE = T["CK_TABLE"], T["CK_GROUP"], T["CK_COUNT"], T["CK_ITEM"], T["CK_LIKE"]
    DSQ_REC, ANGLE_REC = T["DSQ_REC"], T["ANGLE_REC"]


use("a7c2_201")


def loads(app):
    from elftools.elf.elffile import ELFFile
    e = ELFFile(io.BytesIO(app))
    segs = [(s["p_vaddr"], s["p_offset"], s["p_filesz"], s["p_memsz"]) for s in e.iter_segments() if s["p_type"] == "PT_LOAD"]
    plt, rel = e.get_section_by_name(".plt"), e.get_section_by_name(".rela.plt")
    syms = e.get_section(rel["sh_link"])
    names = {plt["sh_addr"] + 0x20 + 0x10 * k: syms.get_symbol(r["r_info_sym"]).name for k, r in enumerate(rel.iter_relocations())}
    return segs, (plt["sh_addr"], plt["sh_addr"] + plt["sh_size"]), names


KIND = {"_Znwm": "new", "_Znam": "new", "_ZdlPv": "delete", "_ZdaPv": "delete", "_ZdlPvm": "delete", "__cxa_atexit": "atexit",
        "memcpy": "memcpy", "memset": "memset", "memmove": "memmove", "__cxa_throw": "throw",
        "_ZSt29_Rb_tree_insert_and_rebalancebPSt18_Rb_tree_node_baseS0_RS_": "insert",
        "_ZSt18_Rb_tree_incrementPSt18_Rb_tree_node_base": "increment", "_ZSt18_Rb_tree_incrementPKSt18_Rb_tree_node_base": "increment",
        "_ZSt18_Rb_tree_decrementPSt18_Rb_tree_node_base": "decrement", "_ZSt18_Rb_tree_decrementPKSt18_Rb_tree_node_base": "decrement"}


class Machine:
    cache = {}

    def __init__(self, app):
        if BUILD not in Machine.cache:
            segs, pltr, names = loads(app)
            img = {}
            e = F.Elf(BUILD)
            for va, off, fsz, msz in segs:
                b = bytearray(app[off:off + fsz]) + bytes(msz - fsz)
                img[va] = b
            for slot, add in e.rel.items():                   # every RELATIVE relocation, applied
                for va, b in img.items():
                    if va <= slot < va + len(b) - 7:
                        struct.pack_into("<Q", b, slot - va, add & 0xFFFFFFFFFFFFFFFF)
                        break
            Machine.cache[BUILD] = (segs, pltr, names, {va: bytes(b) for va, b in img.items()})
        segs, self.pltr, self.names, img = Machine.cache[BUILD]
        self.uc = uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
        top = max(va + len(b) for va, b in img.items())
        uc.mem_map(0, (top + 0xFFFF) & ~0xFFFF)
        for va, b in img.items():
            uc.mem_write(va, b)
        uc.mem_map(HEAP, HEAP_SIZE)
        uc.mem_map(STACK - 0x80000, 0x100000)
        uc.mem_map(BLOCK, 0x4000)
        uc.mem_map(DATA, 0x1000)
        uc.reg_write(R.UC_ARM64_REG_CPACR_EL1, 3 << 20)
        self.brk = HEAP + 0x1000
        self.trace = []
        uc.hook_add(UC_HOOK_CODE, self.plt, begin=self.pltr[0], end=self.pltr[1])
        uc.hook_add(UC_HOOK_CODE, lambda u, a, s, _: u.emu_stop(), begin=RET, end=RET)
        for f in LOCKS + (NOTIFY,):
            uc.hook_add(UC_HOOK_CODE, lambda u, a, s, _: self.ret(), begin=f, end=f)

        def null_call(u, a, s, _):
            raise RuntimeError("call to address 0 (lr %#x)" % self.x(30))
        uc.hook_add(UC_HOOK_CODE, null_call, begin=0, end=3)

    def x(self, n):
        return self.uc.reg_read(getattr(R, "UC_ARM64_REG_X%d" % n))

    def q(self, a):
        return struct.unpack("<Q", self.uc.mem_read(a, 8))[0]

    def wq(self, a, v):
        self.uc.mem_write(a, struct.pack("<Q", v))

    def w32(self, a, v):
        self.uc.mem_write(a, struct.pack("<I", v & 0xFFFFFFFF))

    def r32(self, a):
        return struct.unpack("<I", self.uc.mem_read(a, 4))[0]

    def ret(self, v=None):
        if v is not None:
            self.uc.reg_write(R.UC_ARM64_REG_X0, v)
        self.uc.reg_write(R.UC_ARM64_REG_PC, self.x(30))

    def plt(self, u, addr, size, _):
        if (addr - self.pltr[0]) % 16 or addr < self.pltr[0] + 0x20:
            return
        name = self.names.get(addr, "")
        if addr == DLSYM or name == "dlsym":
            return self.ret(0)
        if re.fullmatch(r"__(float|trunc|extend|fix|mul|add|sub|div|lt|le|gt|ge|eq|ne|unord|cmp)\w*(tf|df|sf|di|si)\w*", name):
            return self.ret(0)
        if "_M_next_bkt" in name:
            return self.ret(13)
        if "_M_need_rehash" in name:
            u.reg_write(R.UC_ARM64_REG_X1, 0)
            return self.ret(0)
        k = KIND.get(name)
        if k is None and name.startswith("_ZSt") and "throw" in name:
            k = "throw"
        if k is None:
            raise RuntimeError("a call into the .plt that is not stood in for: %#x %s (lr %#x)" % (addr, name, self.x(30)))
        if k == "new":
            p = self.brk
            self.brk += (self.x(0) + 0x1F) & ~0xF
            return self.ret(p)
        if k in ("atexit", "delete"):
            return self.ret(0)
        if k == "throw":
            raise RuntimeError("the firmware threw an exception (lr %#x)" % self.x(30))
        if k in ("memcpy", "memmove"):
            if self.x(2):
                u.mem_write(self.x(0), bytes(u.mem_read(self.x(1), self.x(2))))
            return self.ret(self.x(0))
        if k == "memset":
            u.mem_write(self.x(0), bytes([self.x(1) & 0xFF]) * self.x(2))
            return self.ret(self.x(0))
        P, L, Rr = 8, 0x10, 0x18
        if k == "insert":
            left, n, p, h = self.x(0) & 1, self.x(1), self.x(2), self.x(3)
            u.mem_write(n, struct.pack("<I", 1))
            self.wq(n + P, p), self.wq(n + L, 0), self.wq(n + Rr, 0)
            if left:
                self.wq(p + L, n)
                if p == h:
                    self.wq(h + P, n), self.wq(h + Rr, n)
                elif p == self.q(h + L):
                    self.wq(h + L, n)
            else:
                self.wq(p + Rr, n)
                if p == self.q(h + Rr):
                    self.wq(h + Rr, n)
            return self.ret()
        n = self.x(0)
        if k == "increment":
            if self.q(n + Rr):
                n = self.q(n + Rr)
                while self.q(n + L):
                    n = self.q(n + L)
            else:
                y = self.q(n + P)
                while n == self.q(y + Rr):
                    n, y = y, self.q(y + P)
                if self.q(n + Rr) != y:
                    n = y
            return self.ret(n)
        if k == "decrement":
            color = struct.unpack("<I", u.mem_read(n, 4))[0]
            if color == 0 and self.q(self.q(n + P) + P) == n:
                n = self.q(n + Rr)
            elif self.q(n + L):
                y = self.q(n + L)
                while self.q(y + Rr):
                    y = self.q(y + Rr)
                n = y
            else:
                y = self.q(n + P)
                while n == self.q(y + L):
                    n, y = y, self.q(y + P)
                n = y
            return self.ret(n)

    def call(self, fn, *args, limit=500_000_000):
        for i, a in enumerate(args):
            self.uc.reg_write(getattr(R, "UC_ARM64_REG_X%d" % i), a)
        self.uc.reg_write(R.UC_ARM64_REG_SP, STACK)
        self.uc.reg_write(R.UC_ARM64_REG_X30, RET)
        self.uc.emu_start(fn, RET, count=limit)
        if self.uc.reg_read(R.UC_ARM64_REG_PC) != RET:
            raise RuntimeError("did not return: pc %#x" % self.uc.reg_read(R.UC_ARM64_REG_PC))
        return self.x(0)


def node_of(m, container, key):
    n = m.q(container + 0x10)
    for _ in range(100000):
        if not n:
            return 0
        k = struct.unpack("<i", m.uc.mem_read(n + 0x20, 4))[0]
        if k == key:
            return n
        n = m.q(n + (0x10 if key < k else 0x18))
    return 0


def nodes_of(m, container, key):
    """Every node of `key` in a multimap (in-order walk of the whole tree)."""
    out, stack, n = [], [], m.q(container + 0x10)
    while stack or n:
        while n:
            stack.append(n)
            n = m.q(n + 0x10)
        n = stack.pop()
        if struct.unpack("<i", m.uc.mem_read(n + 0x20, 4))[0] == key:
            out.append(n)
        n = m.q(n + 0x18)
    return out


# the stand-ins in our page (where M2's block will be): availability 0, condition 1, get (returns the staged / 0), set, commit
STUB = {"avail": 0x000, "cond": 0x010, "get": 0x020, "set": 0x030, "commit": 0x040}
CODE = {"avail": (0x52800000, 0xD65F03C0), "cond": (0x52800020, 0xD65F03C0), "get": (0x52800000, 0xD65F03C0),
        "set": (0x52800020, 0xD65F03C0), "commit": (0x52800020, 0xD65F03C0)}
ROWS_ARRAY = 0x400                                              # the nine rows, copied into our page (the leaf's +0x58)


def plan(m, rows):
    """M2's sites (modding/A7C2_PORT_DSQMENU.md, 'How the design's sites map'), written into emulated memory; returns the site list."""
    sites = []

    def put(what, va, data):
        sites.append((what, hex(va), bytes(m.uc.mem_read(va, len(data))).hex(), data.hex()))
        m.uc.mem_write(va, data)
    for k, (a, b) in CODE.items():
        m.uc.mem_write(BLOCK + STUB[k], struct.pack("<II", a, b))
    for i, o in enumerate(DONORS):                                 # donor rows: condition, value, setting
        p = rows[o]
        put("option %d +0x58 condition -> ours (returns 1)" % o, p + 0x58, struct.pack("<Q", BLOCK + STUB["cond"]))
        put("option %d +0x60 value -> %d" % (o, 3 + i), p + 0x60, struct.pack("<I", 3 + i))
        put("option %d +0x64 setting %#x -> %#x" % (o, T["DONOR_SETTING"], T["DSQ_SETTING"]), p + 0x64, struct.pack("<I", T["DSQ_SETTING"]))
    for o in ALIASES:                                              # the column-9 flag and the inhibit function of each of the nine rows
        p = rows[o]
        put("option %d +%#x column-%d flag on" % (o, T["ROW_FLAGS"] + 2 * CK_COL, CK_COL), p + T["ROW_FLAGS"] + 2 * CK_COL, struct.pack("<H", 1))
        put("option %d +0x98 inhibit -> ours (availability)" % o, p + 0x98, struct.pack("<Q", BLOCK + STUB["avail"]))
    arr = bytearray()
    for o in ALIASES:
        arr += bytes(m.uc.mem_read(rows[o], 0xB8))
    m.uc.mem_write(BLOCK + ROWS_ARRAY, bytes(arr))
    for o in DONORS:                                               # option -> the donor group -> De-Squeeze's
        n = node_of(m, GROUP_CONTAINER, o)
        assert n and m.r32(n + 0x24) == T["DONOR_GROUP"], (o, n)
        put("group tree: option %d %d -> %d" % (o, T["DONOR_GROUP"], DSQ_GROUP), n + 0x24, struct.pack("<i", DSQ_GROUP))
    for ev in (EV_ON, EV_OFF):
        ns = nodes_of(m, EVENT_CONTAINER, ev)
        assert len(ns) == 1 and m.r32(ns[0] + 0x24) == EV_MID, (hex(ev), ns)
        put("event tree: %#x %d -> %d" % (ev, EV_MID, DSQ_GROUP), ns[0] + 0x24, struct.pack("<i", DSQ_GROUP))
    L = DSQ_LEAF
    put("leaf +0x58 rows -> our nine-row array", L + 0x58, struct.pack("<Q", BLOCK + ROWS_ARRAY))
    for off, k in ((0x78, "get"), (0x80, "set"), (0x88, "commit"), (0xA8, "avail")):
        put("leaf +%#x -> ours (%s)" % (off, k), L + off, struct.pack("<Q", BLOCK + STUB[k]))
    put("leaf +0x18/+0x1c events -> Viewfinder Magnifi.'s", L + 0x18, struct.pack("<II", EV_ON, EV_OFF))
    put("leaf +0x24 key screen %#x -> %#x" % (T["LEAF_KEY_SCREEN"], T["KEY_SCREEN_NEW"]), L + 0x24, struct.pack("<I", T["KEY_SCREEN_NEW"]))
    if not T["DSQ_SHOWN"]:                                         # the FX2 shows the leaf already
        put("leaf +%#x column-%d flag on" % (0x2C + 2 * CK_COL, CK_COL), L + 0x2C + 2 * CK_COL, struct.pack("<H", 1))
    put("leaf +0x54 count 3 -> 9", L + 0x54, struct.pack("<I", 9))
    like = bytes(m.uc.mem_read(CK_LIKE + 4 + 14 * CK_COL, 14))
    assert m.r32(CK_LIKE) == T["LIKE_INDEX"] and like == bytes.fromhex("0101000000010101000000010000"), like.hex()
    n0 = T["CK_COUNT0"]
    assert m.r32(CK_ITEM) == 0 and m.r32(CK_COUNT) == n0
    put("custom key: Display Option slot %d = data index %#x" % (n0, T["CK_DSQ_INDEX"]), CK_ITEM, struct.pack("<I", T["CK_DSQ_INDEX"]))
    put("custom key: slot %d column-%d key types = Gamma Disp. Assist Typ.'s (stills 8, 9, 0xd; movie 0xe, 0xf, 0x13)" % (n0, CK_COL),
        CK_ITEM + 4 + 14 * CK_COL, like)
    put("custom key: Display Option count %d -> %d (last)" % (n0, n0 + 1), CK_COUNT, struct.pack("<I", n0 + 1))
    return sites


def apply_design(m, design):
    """M2's design as the helper applies it (CT6 levels 37: first-segment sites, tree values, the block with base 0 and the data page, the
    pointers -> the block, the data-segment sites; the label slots are the block's, at run time)."""
    for p in design["patches"]:
        if p["kind"] == "M-ckey":
            m.uc.mem_write(int(p["va"], 16), bytes.fromhex(p["new"]))
    for tv in design["trees"]:
        ns = nodes_of(m, int(tv["container"], 16), tv["key"])
        assert len(ns) == 1 and m.r32(ns[0] + 0x24) == tv["old"], tv
        m.uc.mem_write(ns[0] + 0x24, struct.pack("<i", tv["new"]))
    b = design["block"]
    img = bytearray(bytes.fromhex(b["image"]))
    struct.pack_into("<QQ", img, 8, 0, DATA)
    m.uc.mem_write(BLOCK, bytes(img))
    m.uc.mem_write(DATA, bytes(0x40))
    for p in design["pointers"]:
        va = int(p["va"], 16)
        assert m.q(va) == int(p["old_target"], 16), p
        m.wq(va, BLOCK + p["new"]["block"])
    for p in design["patches"]:
        if p["kind"] != "M-ckey":
            va = int(p["va"], 16)
            assert bytes(m.uc.mem_read(va, len(bytes.fromhex(p["old"])))) == bytes.fromhex(p["old"]), p
            m.uc.mem_write(va, bytes.fromhex(p["new"]))


def machine(app, state, mode, real_commit=False):
    m = Machine(app)
    m.call(INIT)
    sysvar = m.call(SYSMODE)
    oi = T["OPTION_INDEX"]
    rows = {k: m.q(oi + 16 * k + 8) for k in range(T["OPTIONS"])}
    sites = plan(m, rows) if state == "planned" else []
    design = None
    if state.startswith("design:"):
        design = json.loads((ROOT / ("modding/designs/%s.json" % state[7:])).read_text(encoding="utf8"))
        apply_design(m, design)
    dsq_rec, ang_rec = m.call(DSQ_REC), m.call(ANGLE_REC)
    for a in [dsq_rec + o for o in (0x14, 0x15, 0x16, 0x17)] + [ang_rec + o for o in range(0x2C, 0x32)]:
        m.uc.mem_write(a, b"\x01")
    obj = m.brk
    m.brk += 0x400
    m.wq(obj, VTABLE)
    m.w32(PRODUCT_INDEX, PP)
    m.w32(sysvar, mode)
    if state == "planned":
        for k in ("get", "set", "commit"):
            def hk(u, a, s, _, k=k):
                m.trace.append([k, m.x(0) & 0xFFFFFFFF])
            m.uc.hook_add(UC_HOOK_CODE, hk, begin=BLOCK + STUB[k], end=BLOCK + STUB[k])
    if design is not None:                                        # the real block; set and commit traced (commit stood in unless real_commit)
        ent = design["block"]["entries"]
        ra, rb = BLOCK + design["block"]["rows_off"], design["block"]["row_bytes"]

        def rd(u, access, addr, size, value, _):
            ROW_READS.add((addr - ra) % rb)
        m.uc.hook_add(UC_HOOK_MEM_READ, rd, begin=ra, end=ra + rb * len(design["aliases"]) - 1)
        for k in ("set", "commit"):
            def hk(u, a, s, _, k=k):
                m.trace.append([k, m.x(0) & 0xFFFFFFFF])
                if k == "commit" and not real_commit:
                    m.ret(1)
            m.uc.hook_add(UC_HOOK_CODE, hk, begin=BLOCK + ent[k], end=BLOCK + ent[k])
    return m, obj, rows, sites, (dsq_rec, ang_rec)


def vt(m, k):
    return m.q(VTABLE + 8 * VFN[k])


def parse_list(m, out):
    """The custom-key list builder's output: tab t at out + t*0xec8, group g at + g*0xfc (count at +0x14, menu ids at +0x18 + 8k)."""
    mids = []
    for t in range(6):
        for g in range(T["LIST_GROUPS"]):
            gb = out + t * T["LIST_TAB_BYTES"] + g * T["LIST_GROUP_BYTES"]
            n = m.r32(gb + 0x14)
            if 0 < n <= T["LIST_MAX"]:
                mids += [m.r32(gb + 0x18 + 8 * k) for k in range(n)]
    return mids


def run(app, state, mode):
    m, obj, rows, sites, recs = machine(app, state, mode)
    r = {"state": state, "system_mode": mode}
    r["column"] = m.call(vt(m, "column"), obj) & 0xFF
    r["leaf_of_group_%d" % DSQ_GROUP] = hex(m.call(vt(m, "leaf_of_group"), obj, DSQ_GROUP))
    out = m.brk
    m.brk += 0x200
    n = m.call(vt(m, "page_list"), obj, DSQ_GROUP, out, 0x4B) & 0xFFFFFFFF
    r["listed"] = list(struct.unpack("<%di" % n, m.uc.mem_read(out, 4 * n))) if n else []
    r["vfn53_shown"] = {o: m.call(vt(m, "row_shown"), obj, o) & 0xFF for o in ALIASES}
    r["vfn224"] = {o: m.call(vt(m, "alias_check"), obj, o) & 0xFF for o in ALIASES}
    r["vfn74_greyed"] = {o: m.call(vt(m, "grey"), obj, o) & 0xFF for o in ALIASES}
    r["group_of"] = {o: m.call(GROUP_OF, obj, o) & 0xFFFFFFFF for o in (DSQ_ROWS[0], DONORS[0], DONORS[-1])}
    r["vfn354_availability"] = m.call(vt(m, "availability"), obj, DSQ_GROUP) & 0xFF
    if state != "stock":
        r["enter_vfn12"], r["pick_vfn8"] = {}, {}
        for o in ALIASES:
            m.trace.clear()
            try:
                m.call(vt(m, "enter"), obj, o)
            except RuntimeError as ex:
                m.trace.append(("error", str(ex)[:120]))
            r["enter_vfn12"][o] = list(m.trace)
            m.trace.clear()
            try:
                m.call(vt(m, "pick"), obj, o)
            except RuntimeError as ex:
                m.trace.append(("error", str(ex)[:120]))
            r["pick_vfn8"][o] = list(m.trace)
    for name, fn, types in (("custom_key_lists", "ckey_list", STILLS_KEYS + MOVIE_KEYS), ("fn_menu_lists", "fn_list", FN_TYPES)):
        lists = {}
        for t in types:
            buf = m.brk
            m.brk += 0x40000
            m.uc.mem_write(buf, bytes(0x40000))
            try:
                m.call(vt(m, fn), obj, t, buf)
                mids = parse_list(m, buf)
                (a1, b1), (a2, b2) = T["DISPLAY_IDS"]
                lists[hex(t)] = {"has_%d" % DSQ_GROUP: DSQ_GROUP in mids, "n": len(mids),
                                 "display_option_ids": [x for x in mids if a1 <= x <= b1 or a2 <= x <= b2]}
            except RuntimeError as ex:
                lists[hex(t)] = {"error": str(ex)[:160]}
        r[name] = lists
    # the alias check on choices Sony shows anyway (Gamma Display Assist's rows, group 1041), for what its value means
    ref = [k for k in range(T["OPTIONS"]) if (m.call(GROUP_OF, obj, k) & 0xFFFFFFFF) == T["REF_GROUP"]] if state == "stock" and mode == 3 else []
    r["alias_check_reference_group_%d" % T["REF_GROUP"]] = {k: m.call(vt(m, "alias_check"), obj, k) & 0xFF for k in ref}
    r["vfn136_press_event"] = hex(m.call(vt(m, "press_event"), obj, DSQ_GROUP) & 0xFFFFFFFF)
    r["vfn140_menu_id"] = {hex(e): m.call(vt(m, "event_menu_id"), obj, e) & 0xFFFFFFFF for e in (EV_ON, EV_OFF)}
    r["vfn73_disabled"] = m.call(vt(m, "key_disabled"), obj, DSQ_GROUP) & 0xFF
    r["vfn34_screen"] = hex(m.call(vt(m, "key_screen"), obj, DSQ_GROUP) & 0xFFFFFFFF)
    r["records"] = [hex(x) for x in recs]
    if sites:
        r["sites"] = sites
    return r


def run_build(build):
    use(build)
    app = locate_file.locate(build, "appFw.so").read_bytes()
    res = []
    for state in ("stock", "planned"):
        for mode in (3, 2):
            r = run(app, state, mode)
            res.append(r)
            print(state, mode, json.dumps({k: v for k, v in r.items() if k not in ("sites",)})[:300])
    by = {(r["state"], r["system_mode"]): r for r in res}
    checks, fails = [], []

    def ok(cond, text):
        checks.append({"check": text, "ok": bool(cond)})
        print(("PASS  " if cond else "FAIL  ") + text)
        if not cond:
            fails.append(text)
    has = "has_%d" % DSQ_GROUP
    allk = lambda r, key: all(v.get(has) is key for v in r["custom_key_lists"].values())
    ref = "alias_check_reference_group_%d" % T["REF_GROUP"]
    if build in ("a7c2_201", "zve1_202"):
        C, G, KS, KN = T["COLUMN"], DSQ_GROUP, T["KEY_SCREEN_STOCK"], hex(T["KEY_SCREEN_NEW"])
        for mode, name in ((3, "movie"), (2, "stills")):
            s, p = by[("stock", mode)], by[("planned", mode)]
            ok(s["column"] == C and p["column"] == C, "%s: the menu column is %d (vfn156 / its ZV-E1 slot with the product index %d)" % (name, C, PP))
            ok(s["listed"] == [] and s["vfn354_availability"] == 1 and all(v == 0 for v in s["vfn53_shown"].values()) and allk(s, False)
               and s["vfn34_screen"] == KS and s["vfn73_disabled"] == 1,
               "%s, stock: De-Squeeze hidden (no row shown, page empty), greyed, in no custom-key list, its key screen the menu page %s" % (name, KS))
            ok(p["listed"] == list(ALIASES) and all(v == 1 for v in p["vfn53_shown"].values()), "%s, planned: the page lists the nine %s" % (name, list(ALIASES)))
            ok(all(v == 0 for v in p["vfn74_greyed"].values()), "%s, planned, the camera's inhibit bytes set: no choice greyed" % name)
            ok(all(v == 1 for v in p["vfn224"].values()) and p["group_of"] == {DSQ_ROWS[0]: G, DONORS[0]: G, DONORS[-1]: G} and p["vfn354_availability"] == 0,
               "%s, planned: the alias check passes for all nine (no modal bytes needed), the donors in group %d, the item available" % (name, G))
            ok(all(p["enter_vfn12"][o] == [["commit", o]] for o in ALIASES),
               "%s, planned: Enter on each of the nine calls commit(its alias)" % name)
            ok([p["pick_vfn8"][o] for o in ALIASES] == [[["set", k]] for k in range(9)], "%s, planned: pick sets 0..8 in order" % name)
            ok(allk(p, True) and all(v.get(has) is False for v in p["fn_menu_lists"].values()),
               "%s, planned: De-Squeeze in the stills (8, 9, 0xd) and movie (0xe, 0xf, 0x13) custom-key lists; the Fn menu unchanged" % name)
            ok(p["vfn136_press_event"] == hex(EV_ON) and p["vfn140_menu_id"] == {hex(EV_ON): DSQ_GROUP, hex(EV_OFF): DSQ_GROUP}
               and p["vfn73_disabled"] == 0 and p["vfn34_screen"] == KN,
               "%s, planned: the key's press event %#x, both events map back to %d, not disabled, the key opens screen %s" % (name, EV_ON, G, KN))
        ok(by[("stock", 3)][ref] and all(v == 1 for v in by[("stock", 3)][ref].values()),
           "reference: the alias check gives 1 for Gamma Display Assist's choices (group %d, shown on this body)" % T["REF_GROUP"])
    else:
        # FX2 1.01 (2026-11-29): Sony shows De-Squeeze Display here (three rows); the machine sets the per-value inhibit bytes as the A7 IV
        # camera had them (F1218), so stock reads greyed: the planned availability function is what has to undo that
        for mode, name in ((3, "movie"), (2, "stills")):
            s, p = by[("stock", mode)], by[("planned", mode)]
            g = DSQ_GROUP
            ok(s["column"] == 0 and p["column"] == 0, "%s: the FX2's menu column is 0 (vfn156 with product index 0: menu_item 25)" % name)
            ok(s["listed"] == list(DSQ_ROWS) and all(s["vfn53_shown"][o] == 1 for o in DSQ_ROWS) and allk(s, False)
               and all(v.get(has) is False for v in s["fn_menu_lists"].values()) and s["vfn34_screen"] == "0x2e1" and s["vfn136_press_event"] == "0x20000001",
               "%s, stock: Sony's De-Squeeze Display shown with its three rows %s, in no custom-key or Fn-menu list, its screen the menu page 0x2e1"
               % (name, list(DSQ_ROWS)))
            ok(p["listed"] == list(ALIASES) and all(v == 1 for v in p["vfn53_shown"].values()), "%s, planned: the page lists the nine %s" % (name, list(ALIASES)))
            ok(all(v == 0 for v in p["vfn74_greyed"].values()), "%s, planned, the camera's inhibit bytes set: no choice greyed" % name)
            ok(all(v == 1 for v in p["vfn224"].values()) and p["group_of"] == {DSQ_ROWS[0]: g, DONORS[0]: g, DONORS[-1]: g} and p["vfn354_availability"] == 0,
               "%s, planned: the alias check passes for all nine, the donors in group %d, the item available" % (name, g))
            ok(all(p["enter_vfn12"][o] == [["commit", o]] for o in ALIASES), "%s, planned: Enter on each of the nine calls commit(its alias)" % name)
            ok([p["pick_vfn8"][o] for o in ALIASES] == [[["set", k]] for k in range(9)], "%s, planned: pick sets 0..8 in order" % name)
            ok(allk(p, True) and all(v.get(has) is False for v in p["fn_menu_lists"].values()),
               "%s, planned: De-Squeeze in the stills (8, 9, 0xd) and movie (0xe, 0xf, 0x13) custom-key lists; the Fn menu unchanged" % name)
            ok(p["vfn136_press_event"] == hex(EV_ON) and p["vfn140_menu_id"] == {hex(EV_ON): g, hex(EV_OFF): g}
               and p["vfn73_disabled"] == 0 and p["vfn34_screen"] == hex(BUILDS[build]["KEY_SCREEN_NEW"]),
               "%s, planned: the key's press event %#x, both events map back to %d, not disabled, the key opens screen %s" % (name, EV_ON, g, hex(BUILDS[build]["KEY_SCREEN_NEW"])))
        ok(by[("stock", 3)][ref] and all(v == 1 for v in by[("stock", 3)][ref].values()),
           "reference: the alias check gives 1 for Gamma Display Assist's choices (group %d, shown on the FX2)" % T["REF_GROUP"])
    out = ROOT / T["EVIDENCE"]
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"about": __doc__.split("\n\n")[0], "runs": res, "checks": checks}, indent=1) + "\n", encoding="utf8")
    if fails:
        raise SystemExit("%s: %d check(s) failed" % (build, len(fails)))
    print("%s: all %d checks passed" % (build, len(checks)))


# the De-Squeeze model word Sony's getter reads (FX2 1.01: 0x2bf4768 returns 0x8645430 + 0x23158), and Sony's apply, the third call of its
# commit 0x1f671cc (0x29e3cf4(ctx, value)): its first call (0x3a24d7c, parameter 0x4210) needs the camera's run-time parameter object, which
# start-up code this machine does not run makes; it stops at 0x3a2157c (unmapped read). It is stood in here: value recorded, the word set.
# the model's De-Squeeze word (Sony's getter reads it) and Sony's apply (the commit's third call), per build (find_dsqmenu_c2.py: find_fx2,
# m2_a7c2)
NATIVE_WORD = {"zve1_202": (0x7E2B9E8 + 0x22AB8, 0x26F49B4), "fx2_101": (0x8645430 + 0x23158, 0x29E3CF4), "a7c2_201": (0x7E504D8 + 0x22E88, 0x266FFAC)}
EVIDENCE_DIR = {"zve1_202": "zve1", "fx2_101": "fx2", "a7c2_201": "a7c2"}
ROW_READS = set()                                                 # offsets in a row that Sony's code read from the block's row array


def run_design(build, name):
    """M2's design dsqmenu_*: the real sites and the real block in Sony's menu code, movie, stills and playback; then Enter with the real
    commit while Sony's own De-Squeeze is on (the block calls Sony's getter and commit inside the menu's own call)."""
    use(build)
    app = locate_file.locate(build, "appFw.so").read_bytes()
    state = "design:" + name
    design = json.loads((ROOT / ("modding/designs/%s.json" % name)).read_text(encoding="utf8"))
    al = design["aliases"]
    res = []
    for mode in (3, 2, 4):
        r = run(app, state, mode)
        res.append(r)
        print(state, mode, json.dumps({k: v for k, v in r.items() if k not in ("sites",)})[:300])
    by = {r["system_mode"]: r for r in res}
    checks, fails = [], []

    def ok(cond, text):
        checks.append({"check": text, "ok": bool(cond)})
        print(("PASS  " if cond else "FAIL  ") + text)
        if not cond:
            fails.append(text)
    g = DSQ_GROUP
    has = "has_%d" % g
    for mode, mname in ((3, "movie"), (2, "stills")):
        p = by[mode]
        ok(p["listed"] == al and all(p["vfn53_shown"][o] == 1 for o in al), "%s, %s: the page lists %s, each shown" % (name, mname, al))
        ok(all(v == 0 for v in p["vfn74_greyed"].values()) and p["vfn354_availability"] == 0,
           "%s, %s, the camera's inhibit bytes set: no choice greyed (the block's availability), the item available" % (name, mname))
        ok(all(v == 1 for v in p["vfn224"].values()) and p["group_of"] == {DSQ_ROWS[0]: g, DONORS[0]: g, DONORS[-1]: g},
           "%s, %s: the alias check passes for all nine, the donors in group %d" % (name, mname, g))
        ok(all(p["enter_vfn12"][o] == [["commit", o]] for o in al), "%s, %s: Enter on each of the nine calls the block's commit(its alias)" % (name, mname))
        ok([p["pick_vfn8"][o] for o in al] == [[["set", k]] for k in range(len(al))], "%s, %s: pick calls the block's set(0..8) in order" % (name, mname))
        ok(all(v.get(has) is True for v in p["custom_key_lists"].values()) and all(v.get(has) is False for v in p["fn_menu_lists"].values()),
           "%s, %s: in the stills (8, 9, 0xd) and movie (0xe, 0xf, 0x13) custom-key lists; the Fn menu unchanged" % (name, mname))
        ok(p["vfn136_press_event"] == hex(EV_ON) and p["vfn140_menu_id"] == {hex(EV_ON): g, hex(EV_OFF): g} and p["vfn73_disabled"] == 0
           and p["vfn34_screen"] == hex(BUILDS[build]["KEY_SCREEN_NEW"]), "%s, %s: the key's events map back to %d, not disabled, the key opens screen %s" % (name, mname, g, hex(BUILDS[build]["KEY_SCREEN_NEW"])))
    ok(ROW_READS <= {0, 4, 0x60}, "%s: Sony's menu code reads only +0x00, +0x04 and +0x60 of the leaf's row array (the block's copy, whose "
       "function pointers hold the file's unrelocated bytes): %s" % (name, sorted(hex(o) for o in ROW_READS)))
    q = by[4]
    ok(all(v == 1 for v in q["vfn74_greyed"].values()) and all(q["enter_vfn12"][o] == [] for o in al) and q["vfn73_disabled"] == 1
       and q["vfn354_availability"] == 1, "%s, playback (4): every choice greyed, Enter refused (the block's commit not called), the key function disabled" % name)
    # the real commit, Sony's De-Squeeze on: Enter on 1556 (2.39:1) in movie
    m, obj, rows, sites, recs = machine(app, state, 3, real_commit=True)
    nw, apply_fn = NATIVE_WORD[build]
    m.w32(nw, 1)
    seen = []
    f = design["native_desqueeze"]
    for nm, a in (("sony_get", int(f["getter"], 16)), ("sony_commit", int(f["commit"], 16))):
        m.uc.hook_add(UC_HOOK_CODE, lambda u, a_, s, _, nm=nm: seen.append([nm, m.x(0) & 0xFFFFFFFF]), begin=a, end=a)

    def apply_standin(u, a_, s, _):
        seen.append(["sony_apply (stood in)", m.x(1) & 0xFFFFFFFF])
        m.w32(nw, m.x(1))
        m.ret()
    m.uc.hook_add(UC_HOOK_CODE, apply_standin, begin=apply_fn, end=apply_fn)
    err = None
    try:
        m.call(vt(m, "enter"), obj, al[3])
    except Exception as ex:
        err = "%s %s (pc %#x)" % (type(ex).__name__, str(ex)[:160], m.uc.reg_read(R.UC_ARM64_REG_PC))
    dw = struct.unpack("<8I", m.uc.mem_read(DATA, 32))
    real = {"trace": m.trace, "sony_calls": seen, "error": err, "native_word_after": m.r32(nw), "data_page": list(dw)}
    print("real commit:", json.dumps(real))
    ok(err is None and m.trace == [["commit", al[3]]] and [c[0] for c in seen] == ["sony_get"] and m.r32(nw) == 1 and dw[6] == 1 and dw[2] == 1,
       "%s: Enter on %d with Sony's De-Squeeze on (its model word 1): the block's commit calls only Sony's read-only getter; Sony's commit and apply are NEVER "
       "called (the ZV-E1 rule: its native apply path may reach an unresolved import); Sony's setting is left as it was (word still 1); data page native 1, commits 1"
       % (name, al[3]))
    m, obj, rows, sites, recs = machine(app, state, 3, real_commit=True)
    seen2 = []
    for nm, a in (("sony_get", int(f["getter"], 16)), ("sony_commit", int(f["commit"], 16))):
        m.uc.hook_add(UC_HOOK_CODE, lambda u, a_, s, _, nm=nm: seen2.append(nm), begin=a, end=a)
    m.call(vt(m, "enter"), obj, al[5])
    dw2 = struct.unpack("<8I", m.uc.mem_read(DATA, 32))
    ok(seen2 == ["sony_get"] and dw2[6] == 0 and dw2[7] == 0, "%s: Enter with Sony's De-Squeeze already Off: only Sony's getter is called "
       "(native 0)" % name)
    real["already_off"] = {"sony_calls": seen2, "data_page": list(dw2)}
    out = ROOT / ("evidence/%s/%s_menu_emu.json" % (EVIDENCE_DIR[build], name))
    out.write_text(json.dumps({"about": "build/emu_dsq_menu_c2.py design:%s: the design's real sites and block in Sony's menu code (%s)" % (name, build),
                               "runs": res, "real_commit": real, "checks": checks}, indent=1) + "\n", encoding="utf8")
    if fails:
        raise SystemExit("%s: %d check(s) failed" % (name, len(fails)))
    print("%s on %s: all %d checks passed" % (name, build, len(checks)))


def main():
    """No argument: the A7C II (as before); fx2_101; all; or design:<name> (M2's design on its build)."""
    args = sys.argv[1:] or ["a7c2_201"]
    if args[0].startswith("design:"):
        name = args[0][7:]
        build = json.loads((ROOT / ("modding/designs/%s.json" % name)).read_text(encoding="utf8"))["build"]
        return run_design(build, name)
    for b in (list(BUILDS) if args == ["all"] else args):
        run_build(b)


if __name__ == "__main__":
    main()
