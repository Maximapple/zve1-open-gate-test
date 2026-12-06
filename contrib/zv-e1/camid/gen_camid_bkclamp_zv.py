"""Design camid_bkclamp_zv_v1 (ZV-E1 2.02, offline-emulated only, NEVER tested on physical hardware):
Backup-only clamp for Cam ID + Reel# flash persistence safety.

  python gen_camid_bkclamp_zv.py ZVE1_APPFW OUT_DIR

Hooks appFw.so's Backup_write PLT stub (0x17deab0) via RX cave 0x17d4208..0x17d42c8 (8 dead .rela.dyn ABS64 records,
strictly disjoint from all other caves including bkclamp3 0x17d3e00..0x17d3e90, cineei2 0x17d4000..0x17d4170,
and lcdcycle 0x17d6000..0x17d65b4) and uses private 8-byte .bss slots 0x9691df0 (WORKER_RET 0x2faa864) and
0x9691df8 (THREAD_RET 0x3479270), mutually excluded via stock guards against bkrec / ceitrace2 / bkclamp3.

When Backup_write is called with x2 != NULL from one of the two known Backup callers:
  * BKID 0x02cf1728 (BKID_APP_UPDATE_REQUIRED_XAVCS_FILE_NAME_REEL_NUMBER, attr=0x0040):
    if low byte < 2 (0x00 UNSETTLED or 0x01 RUNNING), copy 8-byte payload into the private slot with low byte = 2 (OFF)
    and point x2 at the slot; values >= 2 (0x02 OFF, 0x03 ON) pass unchanged.
  * BKID 0x02cf02a3 (BKID_APP_XAVCS_AUTO_NAMING, attr=0x0040):
    if low byte != 0 (0x01 REEL, etc.), copy 8-byte payload into the private slot with low byte = 0 (STANDARD)
    and point x2 at the slot; value 0 passes unchanged.

The original RAM buffer pointed to by x2 is NEVER written (exactly one `str` instruction in the island, into [x17]).
Other BKIDs, other callers, and NULL payloads pass unchanged.
"""
from __future__ import annotations

import hashlib
import json
import struct
import sys
from pathlib import Path
from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM

ZV_SHA = "88146fa5f5844b45de9f20ab5f1750aa6e821e10658af37f88ce7d4d76a833f8"
STUB = 0x17DEAB0
STUB_GOT = 0x567DD18
STUB_PAGE = 0x567D000
THREAD, THREAD_CALL, THREAD_TAIL = 0x34791BC, 0x347926C, 0x347925C
WRAPPER, WRAPPER_TAIL = 0x34792AC, 0x34792B8
DIRECT_SITES = (
    0x34796F0, 0x34798B4, 0x34798C8, 0x3479924, 0x3479980, 0x34799DC, 0x3479FB8, 0x347A0FC,
    0x347AA30, 0x347AA44, 0x347AA58, 0x347AAA0, 0x347AAB4, 0x347B67C, 0x347BA4C,
)

BKID_REEL = 0x02CF1728
BKID_NAMING = 0x02CF02A3

PAGE = 0x9691000
FW_BSS_END = 0x9691DB8
CINE_EI_UNDO = (0x9691E00, 0x9691F00)
SLOT_A, SLOT_B = 0xDF0, 0xDF8
WORKER_RET, THREAD_RET = 0x2FAA864, 0x3479270

TAKEN = {
    "shutter-angle": (0x17D2000, 0x17D2C00),
    "ftptrace/ceitrace": (0x17D2C18, 0x17D2D18),
    "ceitrace2": (0x17D2D20, 0x17D2F60),
    "bkrec": (0x17D2F60, 0x17D3000),
    "eirec": (0x17D3008, 0x17D3098),
    "pret": (0x17D3200, 0x17D32C0),
    "monrec": (0x17D3400, 0x17D34A8),
    "bkwrec": (0x17D3600, 0x17D3678),
    "bkclamp": (0x17D3800, 0x17D3848),
    "bkwrec2": (0x17D3A00, 0x17D3A78),
    "bkclamp2": (0x17D3C00, 0x17D3C90),
    "bkclamp3": (0x17D3E00, 0x17D3E90),
    "cineei2": (0x17D4000, 0x17D4170),
    "lcdcycle": (0x17D6000, 0x17D65B4),
}
EXCL = (
    (0x353EDA0, 0x910103A0, "bkrec"),
    (0x3397128, 0xF9400821, "ceitrace2"),
    (0x3397138, 0xF9400821, "ceitrace2"),
    (0x2754D74, 0xA9B77BFD, "ceitrace2"),
    (0x275558C, 0xA9B77BFD, "ceitrace2"),
)

CAVE_START = 0x17D4200
CAVE_SIZE = 192  # 8 * 24-byte dead .rela.dyn ABS64 records (48 instruction cap; uses 43 instructions = 172B)


def u32(z: bytes, a: int) -> int:
    return struct.unpack_from("<I", z, a)[0]


def hx(b: bytes) -> str:
    return ", ".join(f"0x{x:02x}" for x in b)


def adrp(rd: int, pc: int, page: int) -> int:
    assert page % 0x1000 == 0
    imm = (page >> 12) - (pc >> 12)
    assert -(1 << 20) <= imm < (1 << 20)
    return 0x90000000 | ((imm & 3) << 29) | (((imm >> 2) & 0x7FFFF) << 5) | rd


def adr(rd: int, pc: int, to: int) -> int:
    d = to - pc
    assert -(1 << 20) <= d < (1 << 20)
    return 0x10000000 | ((d & 3) << 29) | (((d >> 2) & 0x7FFFF) << 5) | rd


def b(pc: int, to: int) -> int:
    d = (to - pc) // 4
    assert (to - pc) % 4 == 0 and -(1 << 25) <= d < (1 << 25)
    return 0x14000000 | (d & 0x3FFFFFF)


def bcond(pc: int, to: int, cond: int) -> int:
    d = (to - pc) // 4
    assert (to - pc) % 4 == 0 and -(1 << 18) <= d < (1 << 18)
    return 0x54000000 | ((d & 0x7FFFF) << 5) | cond


def cbz(rt: int, pc: int, to: int) -> int:
    d = (to - pc) // 4
    assert (to - pc) % 4 == 0 and -(1 << 18) <= d < (1 << 18)
    return 0xB4000000 | ((d & 0x7FFFF) << 5) | rt


def movz_w(rd: int, imm: int) -> int:
    assert 0 <= imm < 0x10000
    return 0x52800000 | (imm << 5) | rd


def movk_w16(rd: int, imm: int) -> int:
    assert 0 <= imm < 0x10000
    return 0x72A00000 | (imm << 5) | rd


def island_camid_bkclamp(base: int) -> list[int]:
    CC_EQ, CC_NE, CC_HS = 0, 1, 2
    w: list[int] = []
    fix: list[tuple[int, str, int | None, int | None]] = []
    lab: dict[str, int] = {}

    def pc() -> int:
        return base + 4 * len(w)

    def br(name: str, cond: int | None, rt: int | None = None) -> None:
        fix.append((len(w), name, cond, rt))
        w.append(0)

    # Guard NULL x2 first
    br("END", None, 2)                                            # cbz x2, END

    # Branch 1: w1 == 0x02cf1728 (BKID_REEL) -> if low byte < 2, clamp to 2 (OFF)
    w.append(movz_w(15, BKID_REEL & 0xFFFF))                      # mov w15, #0x1728
    w.append(movk_w16(15, BKID_REEL >> 16))                       # movk w15, #0x2cf, lsl #16
    w.append(0x6B00001F | (15 << 16) | (1 << 5))                  # cmp w1, w15
    br("CHECK_02A3", CC_NE)                                       # b.ne CHECK_02A3
    w.append(0x39400000 | (2 << 5) | 14)                          # ldrb w14, [x2]
    w.append(0x71000800 | (14 << 5) | 31)                         # cmp w14, #2
    br("END", CC_HS)                                              # b.hs END (2=OFF, 3=ON unchanged)
    w.append(movz_w(16, 2))                                       # mov w16, #2
    br("CHECK_CALLER", None)                                      # b CHECK_CALLER

    # Branch 2: w1 == 0x02cf02a3 (BKID_NAMING) -> if low byte != 0, clamp to 0 (STANDARD)
    lab["CHECK_02A3"] = len(w)
    w.append(movz_w(15, BKID_NAMING & 0xFFFF))                    # mov w15, #0x02a3
    w.append(movk_w16(15, BKID_NAMING >> 16))                     # movk w15, #0x2cf, lsl #16
    w.append(0x6B00001F | (15 << 16) | (1 << 5))                  # cmp w1, w15
    br("END", CC_NE)                                              # b.ne END
    w.append(0x39400000 | (2 << 5) | 14)                          # ldrb w14, [x2]
    br("END", None, 14)                                           # cbz w14, END (0=STANDARD unchanged)
    w.append(movz_w(16, 0))                                       # mov w16, #0

    # Caller offset verification using adr x15, .
    lab["CHECK_CALLER"] = len(w)
    link = base + 4 * len(w)
    w.append(adr(15, pc(), pc()))                                 # adr x15, .
    w.append(movz_w(17, link & 0xFFFF))                           # mov w17, #(link & 0xffff)
    w.append(movk_w16(17, link >> 16))                            # movk w17, #(link >> 16), lsl #16
    w.append(0xCB000000 | (17 << 16) | (15 << 5) | 15)            # sub x15, x15, x17  (x15 = appFw base)
    w.append(0xCB000000 | (15 << 16) | (30 << 5) | 14)            # sub x14, x30, x15  (x14 = ret_off)
    w.append(movz_w(17, WORKER_RET & 0xFFFF))                     # mov w17, #(WORKER_RET & 0xffff)
    w.append(movk_w16(17, WORKER_RET >> 16))                      # movk w17, #(WORKER_RET >> 16), lsl #16
    w.append(0xEB00001F | (17 << 16) | (14 << 5))                 # cmp x14, x17
    br("SLOTA", CC_EQ)                                            # b.eq SLOTA
    w.append(movz_w(17, THREAD_RET & 0xFFFF))                     # mov w17, #(THREAD_RET & 0xffff)
    w.append(movk_w16(17, THREAD_RET >> 16))                      # movk w17, #(THREAD_RET >> 16), lsl #16
    w.append(0xEB00001F | (17 << 16) | (14 << 5))                 # cmp x14, x17
    br("END", CC_NE)                                              # b.ne END
    w.append(adrp(17, pc(), PAGE))                                # adrp x17, 0x9691000
    w.append(0x91000000 | (SLOT_B << 10) | (17 << 5) | 17)        # add x17, x17, #0xdf8 (slot B)
    br("COPY", None)                                              # b COPY

    lab["SLOTA"] = len(w)
    w.append(adrp(17, pc(), PAGE))                                # adrp x17, 0x9691000
    w.append(0x91000000 | (SLOT_A << 10) | (17 << 5) | 17)        # add x17, x17, #0xdf0 (slot A)

    # Copy 8 bytes into private slot [x17] with clamped low byte (x16), pass x2 = x17
    lab["COPY"] = len(w)
    w.append(0xF9400000 | (2 << 5) | 14)                          # ldr x14, [x2]
    w.append(0xD340FC00 | (8 << 16) | (14 << 5) | 14)             # lsr x14, x14, #8
    w.append(0xD3400000 | (56 << 16) | (55 << 10) | (14 << 5) | 14)  # lsl x14, x14, #8
    w.append(0xAA000000 | (16 << 16) | (14 << 5) | 14)            # orr x14, x14, x16
    w.append(0xF9000000 | (17 << 5) | 14)                         # str x14, [x17]
    w.append(0xAA1103E2)                                          # mov x2, x17

    lab["END"] = len(w)
    w.append(adrp(16, pc(), STUB_PAGE))                           # adrp x16, 0x567d000
    w.append(b(pc(), STUB + 4))                                   # b 0x17deab4

    for k, name, cond, rt in fix:
        to = base + 4 * lab[name]
        if cond is None and rt is not None:
            w[k] = cbz(rt, base + 4 * k, to)
        elif cond is None:
            w[k] = b(base + 4 * k, to)
        else:
            w[k] = bcond(base + 4 * k, to, cond)
    assert len(w) == 43
    return w


WANT = [
    "cbz",
    "mov", "movk", "cmp", "b.ne", "ldrb", "cmp", "b.hs", "mov", "b",
    "mov", "movk", "cmp", "b.ne", "ldrb", "cbz", "mov",
    "adr", "mov", "movk", "sub", "sub",
    "mov", "movk", "cmp", "b.eq",
    "mov", "movk", "cmp", "b.ne",
    "adrp", "add", "b",
    "adrp", "add",
    "ldr", "lsr", "lsl", "orr", "str", "mov",
    "adrp", "b",
]


def rela_info(z: bytes):
    shoff = struct.unpack_from("<Q", z, 0x28)[0]
    es, n, si = struct.unpack_from("<HHH", z, 0x3A)
    secs = [struct.unpack_from("<IIQQQQIIQQ", z, shoff + i * es) for i in range(n)]
    nm = lambda s: z[secs[si][4] + s:z.index(b"\0", secs[si][4] + s)].decode()
    return [s for s in secs if nm(s[0]) == ".rela.dyn"][0]


def check_funnel(z: bytes) -> tuple[int, int]:
    W = lambda a: u32(z, a)
    assert W(STUB) == adrp(16, STUB, STUB_PAGE)
    assert (
        W(STUB + 4) == 0xF9400000 | ((0xD18 // 8) << 10) | (16 << 5) | 17
        and W(STUB + 8) == 0x91000000 | (0xD18 << 10) | (16 << 5) | 16
        and W(STUB + 12) == 0xD61F0220
    )
    shoff = struct.unpack_from("<Q", z, 0x28)[0]
    es, n, si = struct.unpack_from("<HHH", z, 0x3A)
    secs = [struct.unpack_from("<IIQQQQIIQQ", z, shoff + i * es) for i in range(n)]
    nm = lambda s: z[secs[si][4] + s:z.index(b"\0", secs[si][4] + s)].decode()
    by = {nm(s[0]): s for s in secs}
    dsym, dstr = by[".dynsym"], by[".dynstr"]
    slot_sym = None
    for rn in (".rela.plt", ".rela.dyn"):
        r = by[rn]
        for k in range(r[5] // 24):
            off, info, _ = struct.unpack_from("<QQq", z, r[4] + 24 * k)
            if off == STUB_GOT and (info & 0xFFFFFFFF) in (0x402, 0x401):
                p = dstr[4] + struct.unpack_from("<I", z, dsym[4] + (info >> 32) * 24)[0]
                slot_sym = z[p:z.index(b"\0", p)].decode()
    assert slot_sym == "Backup_write", f"GOT slot {STUB_GOT:#x} resolves to {slot_sym!r}"
    text = by[".text"]
    calls, tails = [], []
    for off in range(text[3], text[3] + text[5], 4):
        w = W(off)
        if w >> 26 in (0b100101, 0b000101) and off + ((((w & 0x3FFFFFF) ^ 0x2000000) - 0x2000000) * 4) == STUB:
            (calls if w >> 26 == 0b100101 else tails).append(off)
    assert calls == sorted((THREAD_CALL,) + DIRECT_SITES)
    assert tails == [WRAPPER_TAIL]
    assert [W(WRAPPER + 4 * k) for k in range(4)] == [0xAA0103E2, 0x2A0003E1, 0x53107C00, b(WRAPPER_TAIL, STUB)]
    tail = [W(THREAD_TAIL + 4 * k) for k in range(5)]
    assert tail == [0x910143A2, 0xB85E0C41, 0x91002042, 0x53107C20, b(THREAD_CALL, STUB) | 0x80000000]
    assert (W(0x3479220), W(0x3479224), W(0x3479228)) == (0xA9401424, 0xD1004042, 0xA90317A4)
    return len(calls), len(tails)


def build(z: bytes, hdr_dir: Path, design_dir: Path) -> None:
    name = "camid_bkclamp_zv_v1"
    cave = next(a for a in range(CAVE_START, CAVE_START + 0x100, 4) if (a - 0xF3E0) % 24 == 0)
    size = CAVE_SIZE
    rela = rela_info(z)
    assert rela[3] <= cave and cave + size <= rela[3] + rela[5]
    assert (cave - rela[3]) % 24 == 0 and (cave - 0xF3E0) % 24 == 0 and size % 24 == 0
    assert all(u32(z, cave + 8 + 24 * k) == 0x101 and struct.unpack_from("<q", z, cave + 16 + 24 * k)[0] == 0 for k in range(size // 24))
    for tn, (tl, th) in TAKEN.items():
        assert not (cave < th and tl < cave + size), f"cave {cave:#x}..{cave+size:#x} overlaps {tn}"

    words = island_camid_bkclamp(cave)
    assert len(words) * 4 <= size
    old = z[cave:cave + size]
    area = bytearray(old)
    for i, x in enumerate(words):
        area[4 * i:4 * i + 4] = struct.pack("<I", x)

    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    dis = list(md.disasm(bytes(area[:4 * len(words)]), cave))
    assert [d.mnemonic for d in dis] == WANT, [d.mnemonic for d in dis]
    assert dis[-1].op_str == f"#0x{STUB + 4:x}"
    assert dis[-2].op_str == f"x16, #0x{STUB_PAGE:x}"
    stores = [d for d in dis if d.mnemonic == "str"]
    assert len(stores) == 1 and stores[0].op_str == "x14, [x17]", [s.op_str for s in stores]
    assert not any(d.mnemonic.startswith("st") and "[x2]" in d.op_str for d in dis)
    for d in dis:
        if d.mnemonic not in ("str", "b", "b.hs", "b.eq", "b.ne", "cbz", "cmp"):
            allowed = ("x14", "w14", "x15", "w15", "x16", "w16", "x17", "w17")
            if d.mnemonic == "mov" and d.op_str == "x2, x17":
                pass
            else:
                assert d.op_str.split(",")[0].strip() in allowed, f"{d.address:#x} {d.mnemonic} {d.op_str}"
        assert d.mnemonic not in ("bl", "blr", "br", "ret", "svc", "msr", "mrs", "stp", "ldp")
        if d.mnemonic in ("str", "ldr", "ldrb"):
            assert "sp" not in d.op_str

    ram = (PAGE + SLOT_A, PAGE + SLOT_B + 8)
    assert ram == (0x9691DF0, 0x9691E00)
    assert ram[0] >= FW_BSS_END and ram[1] <= CINE_EI_UNDO[0]

    sites, patches = [], []
    for o in range(0, size, 16):
        n = min(16, size - o)
        s, cn = old[o:o + n], bytes(area[o:o + n])
        sites.append((cave + o, n, 1 if s != cn else 0, s, cn if s != cn else b""))
        if s != cn:
            patches.append(dict(
                binary="appFw.so", kind="S-cave", file_off=hex(cave + o), va=hex(cave + o),
                old=s.hex(), new=cn.hex(), code=True, note="camid_bkclamp chunk (dead .rela.dyn ABS64 records)",
            ))
    hook_new = b(STUB, cave)
    so, sn = z[STUB:STUB + 4], struct.pack("<I", hook_new)
    sites.append((STUB, 4, 1, so, sn))
    patches.append(dict(
        binary="appFw.so", kind="S-hook", file_off=hex(STUB), va=hex(STUB),
        old=so.hex(), new=sn.hex(), code=True, note="hook_camid_bkclamp_backup_write_stub",
    ))

    guards = [
        (0, 16, 0, z[0:16], b""),
        (STUB + 4, 12, 0, z[STUB + 4:STUB + 16], b""),
        (STUB + 16, 16, 0, z[STUB + 16:STUB + 32], b""),
        (THREAD_TAIL, 16, 0, z[THREAD_TAIL:THREAD_TAIL + 16], b""),
        (THREAD_CALL, 4, 0, z[THREAD_CALL:THREAD_CALL + 4], b""),
        (WRAPPER, 16, 0, z[WRAPPER:WRAPPER + 16], b""),
    ]
    for gva, gn, _, _, _ in guards:
        assert not (gva <= STUB < gva + gn)
    for ea, ew, en in EXCL:
        assert u32(z, ea) == ew, f"{en} guard {ea:#x} != {ew:#x}"
        assert not (ea <= STUB < ea + 4)
        guards.append((ea, 4, 0, z[ea:ea + 4], b""))

    allsites = guards + sites
    assert len(allsites) <= 256

    h = [
        f"/* Generated by gen_camid_bkclamp_zv.py {name}, every byte checked against appFw.so {ZV_SHA[:16]}... (ZV-E1, 2.02). Do not edit. */",
        "/* kind 1: a site of the design; kind 0: a guard, bytes that must be as in the file. Guards first, chunks, the hook last. */",
        f'#define PB_DESIGN "{name}"',
        '#define PB_LIB "appFw.so"',
        f"#define PB_N_S0 {len(allsites)}",
        "#define PB_N_DS 0",
        "#define PB_N_PTR 0",
        "#define PB_N_TREE 0",
        "#define PB_MAX 256",
        f"static const struct pb_site pb_s0[{len(allsites)}] = {{",
    ]
    h += [f"    {{ 0x{v:x}, {n}, {k}, {{ {hx(s)} }}, {{ {hx(cn)} }} }}," for v, n, k, s, cn in allsites]
    h += [
        "};",
        "static const struct pb_site pb_ds[1] = { { 0, 0, 0, { 0 }, { 0 } } };",
        "static const volatile u32 pb_ds_foff[1] = { 0 };",
        "static const struct pb_ptr pb_ptr[1] = { { 0, 0, 0, 0 } };",
        "static const volatile struct pb_treev pb_trees[1] = { { 0, 0, 0, 0 } };",
        "#define PB_BLOCK_BYTES 8UL",
        "static const u8 pb_block[8] = { 0 };",
    ]
    hdr_dir.mkdir(parents=True, exist_ok=True)
    design_dir.mkdir(parents=True, exist_ok=True)
    (hdr_dir / f"expected_pb_{name}.h").write_text("\n".join(h) + "\n", encoding="ascii")

    des = {
        "design": name,
        "build": "zve1_202",
        "camera": "ZV-E1, firmware 2.02",
        "title": "Backup-only clamp for Cam ID + Reel# (offline-emulated only, NOT tested on a camera): clamps BKID 0x02cf1728 (0/1 -> 2 OFF) and BKID 0x02cf02a3 (1+ -> 0 Standard) for the two known callers while leaving live RAM untouched; mutually excluded with bkrec / ceitrace2 / bkclamp3",
        "source": "own design (after bkclamp3)",
        "artifact_sha256": {"appFw.so": ZV_SHA},
        "hooks": [hex(STUB)],
        "ram": [hex(ram[0]), hex(ram[1])],
        "window": [hex(cave), hex(cave + size)],
        "bkids": [hex(BKID_REEL), hex(BKID_NAMING)],
        "exclusive_with": ["bkrec", "ceitrace2", "bkclamp3"],
        "callers": [hex(WORKER_RET), hex(THREAD_RET)],
        "slots": [hex(PAGE + SLOT_A), hex(PAGE + SLOT_B)],
        "patches": patches,
        "not_checked": ["on a camera"],
    }
    (design_dir / f"{name}.json").write_text(json.dumps(des, indent=1) + "\n", encoding="utf8")
    n_chunks = sum(1 for s in sites if s[2] and cave <= s[0] < cave + size)
    print(f"{name}: {n_chunks} chunks + 1 hook, {len(allsites)} entries; code used {4 * len(words)} of {size} bytes at {cave:#x}; RAM {ram[0]:#x}..{ram[1]:#x}")


def main() -> int:
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    appfw = Path(sys.argv[1])
    root = Path(__file__).resolve().parents[3]
    hdr_dir = Path(sys.argv[2]) if len(sys.argv) > 2 else root / "windows/tools/camera_tests/CT6_memory_read_check/helper"
    design_dir = Path(sys.argv[3]) if len(sys.argv) > 3 else root / "windows/tools/modding/designs"
    z = appfw.read_bytes()
    assert hashlib.sha256(z).hexdigest() == ZV_SHA, "not the ZV-E1 2.02 appFw.so"
    calls, tails = check_funnel(z)
    print(f"funnel: {calls} `bl Backup_write` sites + {tails} tail call(s) asserted")
    build(z, hdr_dir, design_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
