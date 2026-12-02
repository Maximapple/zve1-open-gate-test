"""Design bkclamp3_zv_v1 (ZV-E1 2.02, research, local, NEVER RUN on a camera): the third generation of the Backup-only clamp (research/bkw2 -> bkw3), built after the independent safety review (research/safetyreview, F1).
  python gen_bkw3_zv.py ZVE1_APPFW OUT_DIR   -> OUT_DIR/expected_pb_bkclamp3_zv_v1.h and bkclamp3_zv_v1.json
BEHAVIOUR is exactly that of bkclamp2 (research/bkw2/README.md): the island hooks the first word of the Backup_write PLT stub 0x17deab0 (replayed last, x14..x17 + flags, no stack, no call); when w1 is the BKID
0x02cf1018 / 0x02cf1019, x2 is not null, the LOW BYTE of the payload is 2 (Cine EI Quick) or 3 (Cine EI) AND the return address is one of the two known callers (appFw.so + 0x2faa864: the Backup request worker
through the wrapper; appFw.so + 0x3479270: the Backup thread), it copies the 8 payload bytes into a PRIVATE 8-byte slot with the low byte replaced by 1 and points x2 at the slot. The original buffer is NEVER written
(exactly one store in the island, into the slot, asserted below), so the live Cine EI cell, the engine request word and the mirror cannot change. Low bytes 0 / 1, other BKIDs and other callers pass unchanged.
WHAT IS NEW (the safety review's finding F1: bkclamp2's slots 0x9691f00 / 0x9691f08 lie in the page tail that eirec / monrec / pret / bkwrec* / ceitrace* / ftptrace / the shutter-angle state also write, so a
recorder applied at the same time could overwrite a slot between the island's store and the stub's read and the camera would SAVE an arbitrary Log Shooting byte):
  * the slots are NOT in the shared page tail: slot A 0x9691df0 (request worker), slot B 0x9691df8 (Backup thread) are the LAST 16 bytes of the 72-byte ring 0x9691db8..0x9691e00 of bkrec / ceitrace2 (the 4th ring
    entry; the ring header and the first three entries are not touched by anything of this design). There is NO free byte left in 0x9691db8..0x9692000 (everything is declared by some design: bkrec / ceitrace2 ring,
    cineei2's undo area that must stay zero beyond its record, the page tail 0xf00..0xfd0 of the recorders, ftptrace 0xfb0..0x1000, ceitrace / ceitrace2 0xf00..0x1000), so this is the least shared place.
    bkclamp3 is EXCLUSIVE with exactly two designs, bkrec and ceitrace2, and with nothing in the page tail: it runs together with cineei2 and with ANY of eirec / monrec / pret / ftptrace / shutter-angle.
  * RUN-TIME exclusion: the check / apply of the libraries carries GUARDS over the hook words of bkrec (0x353eda0) and ceitrace2 (0x3397128, 0x3397138, 0x2754d74, 0x275558c): they must hold the stock bytes, so the
    helper REFUSES (writes nothing) while bkrec or ceitrace2 is applied. The other direction (bkclamp3 applied first, then bkrec / ceitrace2) is not caught by their own guards: apply bkclamp3 LAST, or not together.
  * the slots lie inside the dumpm range ct2_ring (0x9691db8, 0x48): after a clamp the slot holds the 8 payload bytes with the low byte 1 (a verifiable footprint; report_bkw3.py reads it).
Both banks of the hook word: bkclamp3 shares ONLY the hook word 0x17deab0 with bkwrec / bkclamp / bkwrec2 / bkclamp2: alternatives (apply bkwrec2 first, put it back, then bkclamp3 alone).
"""
import hashlib
import json
import struct
import sys
from pathlib import Path
from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM
ZV_SHA = "88146fa5f5844b45de9f20ab5f1750aa6e821e10658af37f88ce7d4d76a833f8"
STUB = 0x17DEAB0                          # PLT stub of Backup_write
STUB_GOT = 0x567DD18
STUB_PAGE = 0x567D000
THREAD, THREAD_CALL, THREAD_TAIL = 0x34791BC, 0x347926C, 0x347925C
WRAPPER, WRAPPER_TAIL = 0x34792AC, 0x34792B8
BKID_A, BKID_B = 0x02CF1018, 0x02CF1019
DIRECT_SITES = (0x34796F0, 0x34798B4, 0x34798C8, 0x3479924, 0x3479980, 0x34799DC, 0x3479FB8, 0x347A0FC, 0x347AA30, 0x347AA44, 0x347AA58, 0x347AAA0, 0x347AAB4, 0x347B67C, 0x347BA4C)
PAGE, RING_OFF = 0x9691000, 0xF00
RING_N, ENTRY = 8, 16
RING_SIZE = 16 + ENTRY * RING_N           # 144
FW_BSS_END = 0x9691DB8
CINE_EI_UNDO = (0x9691E00, 0x9691F00)
TAKEN = {"shutter-angle": (0x17D2000, 0x17D2C00), "ftptrace/ceitrace": (0x17D2C18, 0x17D2D18), "ceitrace2": (0x17D2D20, 0x17D2F60), "bkrec": (0x17D2F60, 0x17D3000), "eirec": (0x17D3008, 0x17D3098),
         "pret": (0x17D3200, 0x17D32C0), "monrec": (0x17D3400, 0x17D34A8), "cineei2": (0x17D4000, 0x17D4170), "lcdcycle": (0x17D6000, 0x17D65B4)}
MODES = {"rec": dict(name="bkwrec_zv_v1", start=0x17D3600, size=120, words=23),
         "clamp": dict(name="bkclamp_zv_v1", start=0x17D3800, size=72, words=17)}
def u32(z, a):
    return struct.unpack_from("<I", z, a)[0]
def hx(b):
    return ", ".join("0x%02x" % x for x in b)
def adrp(rd, pc, page):
    assert page % 0x1000 == 0
    imm = (page >> 12) - (pc >> 12)
    assert -(1 << 20) <= imm < (1 << 20)
    return 0x90000000 | ((imm & 3) << 29) | (((imm >> 2) & 0x7FFFF) << 5) | rd
def adr(rd, pc, to):
    d = to - pc
    assert -(1 << 20) <= d < (1 << 20)
    return 0x10000000 | ((d & 3) << 29) | (((d >> 2) & 0x7FFFF) << 5) | rd
def b(pc, to):
    d = (to - pc) // 4
    assert (to - pc) % 4 == 0 and -(1 << 25) <= d < (1 << 25)
    return 0x14000000 | (d & 0x3FFFFFF)
def bcond(pc, to, cond):
    d = (to - pc) // 4
    assert (to - pc) % 4 == 0 and -(1 << 18) <= d < (1 << 18)
    return 0x54000000 | ((d & 0x7FFFF) << 5) | cond
def cbz(rt, pc, to):
    d = (to - pc) // 4
    assert (to - pc) % 4 == 0 and -(1 << 18) <= d < (1 << 18)
    return 0xB4000000 | ((d & 0x7FFFF) << 5) | rt
def ldr_w(rt, rn, off):
    assert off % 4 == 0 and 0 <= off < 0x4000
    return 0xB9400000 | ((off // 4) << 10) | (rn << 5) | rt
def str_w(rt, rn, off):
    assert off % 4 == 0 and 0 <= off < 0x4000
    return 0xB9000000 | ((off // 4) << 10) | (rn << 5) | rt
CC_HS = 2
MOVZ_W15 = 0x52800000 | (0x1018 << 5) | 15                   # mov  w15, #0x1018
MOVK_W15 = 0x72A00000 | (0x2CF << 5) | 15                    # movk w15, #0x2cf, lsl #16     -> w15 = 0x02cf1018
SUB_W14 = 0x4B000000 | (15 << 16) | (1 << 5) | 14            # sub  w14, w1, w15             -> 0 / 1 for the two banks
CMP_W14_2 = 0x71000800 | (14 << 5) | 31                      # cmp  w14, #2
SUB_W14_2 = 0x51000800 | (14 << 5) | 14                      # sub  w14, w14, #2

RING_N, ENTRY = 4, 32
RING_SIZE = 16 + ENTRY * RING_N           # 144
WORKER_RET, THREAD_RET = 0x2FAA864, 0x3479270
SLOT_A, SLOT_B = 0xDF0, 0xDF8
TAKEN = {"shutter-angle": (0x17D2000, 0x17D2C00), "ftptrace/ceitrace": (0x17D2C18, 0x17D2D18), "ceitrace2": (0x17D2D20, 0x17D2F60), "bkrec": (0x17D2F60, 0x17D3000), "eirec": (0x17D3008, 0x17D3098),
         "pret": (0x17D3200, 0x17D32C0), "monrec": (0x17D3400, 0x17D34A8), "bkwrec": (0x17D3600, 0x17D3678), "bkclamp": (0x17D3800, 0x17D3848), "bkwrec2": (0x17D3A00, 0x17D3A78), "bkclamp2": (0x17D3C00, 0x17D3C90), "cineei2": (0x17D4000, 0x17D4170), "lcdcycle": (0x17D6000, 0x17D65B4)}
MODES = {"clamp3": dict(name="bkclamp3_zv_v1", start=0x17D3E00, size=144, words=36)}
# hook words of the only two designs whose RAM overlaps the slots (bkrec / ceitrace2 ring): guards, so that the check refuses while they are applied (stock word, checked against the file)
EXCL = ((0x353EDA0, 0x910103A0, "bkrec"), (0x3397128, 0xF9400821, "ceitrace2"), (0x3397138, 0xF9400821, "ceitrace2"), (0x2754D74, 0xA9B77BFD, "ceitrace2"), (0x275558C, 0xA9B77BFD, "ceitrace2"))
def ldr_x(rt, rn, off):
    assert off % 8 == 0 and 0 <= off < 0x8000
    return 0xF9400000 | ((off // 8) << 10) | (rn << 5) | rt
def str_x(rt, rn, off):
    assert off % 8 == 0 and 0 <= off < 0x8000
    return 0xF9000000 | ((off // 8) << 10) | (rn << 5) | rt
def ldrb_w(rt, rn):
    return 0x39400000 | (rn << 5) | rt
def movz_w(rd, imm):
    assert 0 <= imm < 0x10000
    return 0x52800000 | (imm << 5) | rd
def movk_w16(rd, imm):
    assert 0 <= imm < 0x10000
    return 0x72A00000 | (imm << 5) | rd
CC_EQ, CC_NE = 0, 1
def island_clamp3(base):
    w, fix = [], {}
    pc = lambda: base + 4 * len(w)
    def br(name, cond, rt=None):
        fix[len(w)] = (name, cond, rt)
        w.append(0)
    w.append(MOVZ_W15)                                                       # 0  mov w15, #0x1018
    w.append(MOVK_W15)                                                       # 1  movk w15, #0x2cf, lsl #16
    w.append(SUB_W14)                                                        # 2  sub w14, w1, w15
    w.append(CMP_W14_2)                                                      # 3  cmp w14, #2
    br("END", CC_HS)                                                         # 4  b.hs END                       not BKID 0x02cf1018 / 0x02cf1019
    br("END", None, 2)                                                       # 5  cbz x2, END
    w.append(ldrb_w(14, 2))                                                  # 6  ldrb w14, [x2]                 the LOW BYTE of the payload (the value)
    w.append(SUB_W14_2)                                                      # 7  sub w14, w14, #2
    w.append(CMP_W14_2)                                                      # 8  cmp w14, #2
    br("END", CC_HS)                                                         # 9  b.hs END                       the low byte is not 2 (Cine EI Quick) or 3 (Cine EI): unchanged
    link = base + 4 * len(w)
    w.append(adr(15, pc(), pc()))                                            # 10 adr x15, .                     x15 = run-time address of this instruction
    w.append(movz_w(17, link & 0xFFFF))                                      # 11 mov w17, #(link & 0xffff)
    w.append(movk_w16(17, link >> 16))                                       # 12 movk w17, #(link >> 16), lsl #16
    w.append(0xCB000000 | (17 << 16) | (15 << 5) | 15)                       # 13 sub x15, x15, x17              x15 = the library base
    w.append(0xCB000000 | (15 << 16) | (30 << 5) | 14)                       # 14 sub x14, x30, x15              x14 = the return address as an offset in appFw.so
    w.append(movz_w(17, WORKER_RET & 0xFFFF))                                # 15
    w.append(movk_w16(17, WORKER_RET >> 16))                                 # 16 w17 = 0x2faa864
    w.append(0xEB00001F | (17 << 16) | (14 << 5))                            # 17 cmp x14, x17
    br("SLOTA", CC_EQ)                                                       # 18 b.eq SLOTA                     the request worker (through the wrapper)
    w.append(movz_w(17, THREAD_RET & 0xFFFF))                                # 19
    w.append(movk_w16(17, THREAD_RET >> 16))                                 # 20 w17 = 0x3479270
    w.append(0xEB00001F | (17 << 16) | (14 << 5))                            # 21 cmp x14, x17
    br("END", CC_NE)                                                         # 22 b.ne END                       any other caller: unchanged
    w.append(adrp(16, pc(), PAGE))                                           # 23 adrp x16, 0x9691000
    w.append(0x91000000 | (SLOT_B << 10) | (16 << 5) | 16)                   # 24 add x16, x16, #0xf08           slot B (the Backup thread)
    br("COPY", None)                                                         # 25 b COPY
    lab = {"SLOTA": len(w)}
    w.append(adrp(16, pc(), PAGE))                                           # 26 adrp x16, 0x9691000
    w.append(0x91000000 | (SLOT_A << 10) | (16 << 5) | 16)                   # 27 add x16, x16, #0xf00           slot A (the request worker)
    lab["COPY"] = len(w)
    w.append(ldr_x(14, 2, 0))                                                # 28 ldr x14, [x2]                  the 8 payload bytes
    w.append(0xD340FC00 | (8 << 16) | (14 << 5) | 14)                        # 29 lsr x14, x14, #8
    w.append(0xD3400000 | (56 << 16) | (55 << 10) | (14 << 5) | 14)          # 30 lsl x14, x14, #8               low byte cleared
    w.append(0xB2400000 | (14 << 5) | 14)                                    # 31 orr x14, x14, #1               ... and set to 1
    w.append(str_x(14, 16, 0))                                               # 32 str x14, [x16]                 the ONE store: the private slot
    w.append(0xAA1003E2)                                                     # 33 mov x2, x16                    the Backup receives the private copy
    lab["END"] = len(w)
    w.append(adrp(16, pc(), STUB_PAGE))                                      # 34 adrp x16, 0x567d000
    w.append(b(pc(), STUB + 4))                                              # 35 b 0x17deab4
    for k, (name, cond, rt) in fix.items():
        to = base + 4 * lab[name]
        if name == "COPY" and cond is None and rt is None:
            w[k] = b(base + 4 * k, to)
        elif rt is not None:
            w[k] = cbz(rt, base + 4 * k, to)
        else:
            w[k] = bcond(base + 4 * k, to, cond)
    assert len(w) == 36
    return w
WANT = {"clamp3": ["mov", "movk", "sub", "cmp", "b.hs", "cbz", "ldrb", "sub", "cmp", "b.hs", "adr", "mov", "movk", "sub", "sub", "mov", "movk", "cmp", "b.eq", "mov", "movk", "cmp", "b.ne", "adrp", "add", "b",
                   "adrp", "add", "ldr", "lsr", "lsl", "orr", "str", "mov", "adrp", "b"]}

def check_funnel(z):
    """Static facts the designs rely on, all asserted against the file."""
    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    W = lambda a: u32(z, a)
    assert W(STUB) == adrp(16, STUB, STUB_PAGE), "the stub's first word is not adrp x16, 0x567d000: %#x" % W(STUB)
    assert W(STUB + 4) == 0xF9400000 | ((0xD18 // 8) << 10) | (16 << 5) | 17 and W(STUB + 8) == 0x91000000 | (0xD18 << 10) | (16 << 5) | 16 and W(STUB + 12) == 0xD61F0220, "the stub is not adrp/ldr/add/br x17"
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
            off, info, add = struct.unpack_from("<QQq", z, r[4] + 24 * k)
            if off == STUB_GOT and (info & 0xFFFFFFFF) in (0x402, 0x401):
                p = dstr[4] + struct.unpack_from("<I", z, dsym[4] + (info >> 32) * 24)[0]
                slot_sym = z[p:z.index(b"\0", p)].decode()
    assert slot_sym == "Backup_write", "the GOT slot %#x resolves to %r, not Backup_write" % (STUB_GOT, slot_sym)
    # every direct call (bl) and tail call (b) of the stub in the whole text: the thread, the 15 direct sites, the wrapper's tail call and nothing else
    text = by[".text"]
    calls, tails = [], []
    for off in range(text[3], text[3] + text[5], 4):
        w = W(off)
        if w >> 26 in (0b100101, 0b000101) and off + ((((w & 0x3FFFFFF) ^ 0x2000000) - 0x2000000) * 4) == STUB:
            (calls if w >> 26 == 0b100101 else tails).append(off)
    assert calls == sorted((THREAD_CALL,) + DIRECT_SITES), "the `bl Backup_write` sites are %s" % [hex(a) for a in calls]
    assert tails == [WRAPPER_TAIL], "the `b Backup_write` sites are %s" % [hex(a) for a in tails]
    # the wrapper, word for word
    assert [W(WRAPPER + 4 * k) for k in range(4)] == [0xAA0103E2, 0x2A0003E1, 0x53107C00, b(WRAPPER_TAIL, STUB)], "the wrapper 0x34792ac is not mov x2,x1 / mov w1,w0 / lsr w0,w0,#16 / b stub"
    # the thread's tail: x2 = x29 + 0x38 = the payload inside its own stack copy of the request, w1 = the BKID (first request word), w0 = BKID >> 16
    tail = [W(THREAD_TAIL + 4 * k) for k in range(5)]
    assert tail == [0x910143A2, 0xB85E0C41, 0x91002042, 0x53107C20, b(THREAD_CALL, STUB) | 0x80000000], "the thread's tail is not add x2,x29,#0x50 / ldr w1,[x2,#-0x20]! / add x2,x2,#8 / lsr w0,w1,#16 / bl stub: %s" % [hex(x) for x in tail]
    # the request copy into the thread's own frame: ldp x4, x5, [x1] ; sub x2, x2, #0x10 ; stp x4, x5, [x29, #0x30]
    assert (W(0x3479220), W(0x3479224), W(0x3479228)) == (0xA9401424, 0xD1004042, 0xA90317A4), "the thread's copy of the request is not stp x4, x5, [x29, #0x30]"
    # the 15 direct sites: each passes a FIXED BKID (constants loaded into w1 / w20 just before) that is neither 0x02cf1018 nor 0x02cf1019
    for site in DIRECT_SITES:
        vals = {}
        for a in range(site - 40, site, 4):
            w = W(a)
            for reg in (1, 20):
                if (w & 0xFFE0001F) == 0x52800000 | reg:                              # movz w<reg>, #imm
                    vals[reg] = (w >> 5) & 0xFFFF
                elif (w & 0xFFE0001F) == 0x72A00000 | reg and reg in vals:           # movk w<reg>, #imm, lsl #16
                    vals[reg] = vals[reg] | (((w >> 5) & 0xFFFF) << 16)
        ids = [v for v in vals.values() if v > 0xFFFF]
        assert ids, "no BKID constant found before the direct call at %#x" % site
        assert not any(v in (BKID_A, BKID_B) for v in ids), "the direct call at %#x passes the Log Shooting BKID" % site
    return len(calls), len(tails)
def rela_info(z):
    shoff = struct.unpack_from("<Q", z, 0x28)[0]
    es, n, si = struct.unpack_from("<HHH", z, 0x3A)
    secs = [struct.unpack_from("<IIQQQQIIQQ", z, shoff + i * es) for i in range(n)]
    nm = lambda s: z[secs[si][4] + s:z.index(b"\0", secs[si][4] + s)].decode()
    return [s for s in secs if nm(s[0]) == ".rela.dyn"][0]

def build(z, mode, out_dir):
    cfg = MODES[mode]
    name = cfg["name"]
    start, size = cfg["start"], cfg["size"]
    cave = next(a for a in range(start, start + 0x100, 4) if (a - 0xF3E0) % 24 == 0)
    rela = rela_info(z)
    assert rela[3] <= cave and cave + size <= rela[3] + rela[5], ".rela.dyn does not cover the window"
    assert (cave - rela[3]) % 24 == 0 and (cave - 0xF3E0) % 24 == 0 and size % 24 == 0, "the window is not whole 24-byte records"
    assert all(u32(z, cave + 8 + 24 * k) == 0x101 and struct.unpack_from("<q", z, cave + 16 + 24 * k)[0] == 0 for k in range(size // 24)), "the window is not whole ABS64 relocation records"
    for tn, (tl, th) in TAKEN.items():
        assert not (cave < th and tl < cave + size), "the window %#x..%#x overlaps %s (%#x..%#x)" % (cave, cave + size, tn, tl, th)
    words = island_clamp3(cave)
    assert len(words) * 4 <= size and len(words) == cfg["words"]
    old = z[cave:cave + size]
    area = bytearray(old)
    for i, x in enumerate(words):
        area[4 * i:4 * i + 4] = struct.pack("<I", x)
    assert len(area) == size
    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    dis = list(md.disasm(bytes(area[:4 * len(words)]), cave))
    assert [d.mnemonic for d in dis] == WANT[mode], [d.mnemonic for d in dis]
    assert dis[-1].op_str == "#0x%x" % (STUB + 4), dis[-1].op_str
    assert dis[-2].op_str == "x16, #0x%x" % STUB_PAGE, dis[-2].op_str
    stores = [d for d in dis if d.mnemonic == "str"]
    for d in dis:                                   # every instruction that writes a register writes x14..x17 / w14..w17 (clamp3: and x2 by the one `mov x2, x16`); no call, no return, no system register, no stack
        if d.mnemonic not in ("str", "b", "b.hs", "b.eq", "b.ne", "cbz", "cmp"):
            allowed = ("x14", "w14", "x15", "w15", "x16", "w16", "x17", "w17") + (("x2",) if (mode == "clamp3" and d.mnemonic == "mov" and d.op_str == "x2, x16") else ())
            assert d.op_str.split(",")[0].strip() in allowed, "%#x %s %s" % (d.address, d.mnemonic, d.op_str)
        assert d.mnemonic not in ("bl", "blr", "br", "ret", "svc", "msr", "mrs", "stp", "ldp"), "%#x %s: no call, no stack in the island" % (d.address, d.mnemonic)
        if d.mnemonic in ("str", "ldr", "ldrb"):
            assert "sp" not in d.op_str, "%#x touches the stack" % d.address
    if mode == "clamp3":
        assert len(stores) == 1 and stores[0].op_str == "x14, [x16]", "the clamp island must contain exactly one store, into its private slot: %s" % [(s.address, s.op_str) for s in stores]
        assert not any(d.mnemonic in ("strb", "stur", "str") and d.op_str.endswith("[x2]") for d in dis), "the clamp must never write through x2"
    ram = (PAGE + SLOT_A, PAGE + SLOT_A + 16)
    assert ram == (0x9691DF0, 0x9691E00), ram
    assert ram[0] >= FW_BSS_END and ram[1] <= CINE_EI_UNDO[0], "the slots must lie in the ring 0x9691db8..0x9691e00 (above the firmware .bss, below the Cine EI undo area)"
    assert ram[0] >= 0x9691DB8 + 8 + 16 * 3, "the slots must be the 4th ring entry of bkrec / ceitrace2 (header and the first three entries untouched)"
    sites, patches = [], []
    for o in range(0, size, 16):
        n = min(16, size - o)
        s, cn = old[o:o + n], bytes(area[o:o + n])
        sites.append((cave + o, n, 1 if s != cn else 0, s, cn if s != cn else b""))
        if s != cn:
            patches.append(dict(binary="appFw.so", kind="S-cave", file_off=hex(cave + o), va=hex(cave + o), old=s.hex(), new=cn.hex(), code=True, note="%s chunk (dead .rela.dyn records)" % ("clamp")))
    hook_new = b(STUB, cave)
    so, sn = z[STUB:STUB + 4], struct.pack("<I", hook_new)
    sites.append((STUB, 4, 1, so, sn))
    patches.append(dict(binary="appFw.so", kind="S-hook", file_off=hex(STUB), va=hex(STUB), old=so.hex(), new=sn.hex(), code=True, note="hook_%s_backup_write_stub" % name.split("_")[0]))
    guards = [(0, 16, 0, z[0:16], b""), (STUB + 4, 12, 0, z[STUB + 4:STUB + 16], b""), (STUB + 16, 16, 0, z[STUB + 16:STUB + 32], b""), (THREAD_TAIL, 16, 0, z[THREAD_TAIL:THREAD_TAIL + 16], b""), (THREAD_CALL, 4, 0, z[THREAD_CALL:THREAD_CALL + 4], b""),
              (WRAPPER, 16, 0, z[WRAPPER:WRAPPER + 16], b"")]
    for gva, gn, _, _, _ in guards:
        assert not (gva <= STUB < gva + gn), "a guard %#x..%#x covers the hook word: the check after apply would say 'not applied'" % (gva, gva + gn)
    for ea, ew, en in EXCL:
        assert u32(z, ea) == ew, "%s hook word %#x holds %#x in the file, not the expected stock %#x" % (en, ea, u32(z, ea), ew)
        assert not (ea <= STUB < ea + 4)
        guards.append((ea, 4, 0, z[ea:ea + 4], b""))
    allsites = guards + sites
    assert len(allsites) <= 256, len(allsites)
    h = ["/* Generated by gen_bkw3_zv.py %s, every byte checked against appFw.so %s... (ZV-E1, 2.02). Do not edit. */" % (name, ZV_SHA[:16]),
         "/* kind 1: a site of the design; kind 0: a guard, bytes that must be as in the file. Guards first, chunks, the hook last. */",
         '#define PB_DESIGN "%s"' % name, '#define PB_LIB "appFw.so"', "#define PB_N_S0 %d" % len(allsites), "#define PB_N_DS 0", "#define PB_N_PTR 0", "#define PB_N_TREE 0", "#define PB_MAX 256",
         "static const struct pb_site pb_s0[%d] = {       /* the mapping with file offset 0: virtual address = file offset; apply order */" % len(allsites)]
    h += ["    { 0x%x, %d, %d, { %s }, { %s } }," % (v, n, k, hx(s), hx(cn)) for v, n, k, s, cn in allsites]
    h += ["};", "static const struct pb_site pb_ds[1] = { { 0, 0, 0, { 0 }, { 0 } } };", "static const volatile u32 pb_ds_foff[1] = { 0 };",
          "static const struct pb_ptr pb_ptr[1] = { { 0, 0, 0, 0 } };", "static const volatile struct pb_treev pb_trees[1] = { { 0, 0, 0, 0 } };",
          "#define PB_BLOCK_BYTES 8UL", "static const u8 pb_block[8] = { 0 };"]
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / ("expected_pb_%s.h" % name)).write_bytes(("\n".join(h) + "\n").encode("ascii"))
    title = "Backup-only clamp, third generation (research): a saved Log Shooting payload whose low byte is 2 or 3 is stored as 1 for the two known callers; the original buffer is never written, the live Cine EI state is untouched; private slots outside the shared page tail, refuses while bkrec / ceitrace2 are applied"
    des = dict(design=name, build="zve1_202", camera="ZV-E1, firmware 2.02", title=title, source="own design", artifact_sha256={"appFw.so": ZV_SHA}, hooks=[hex(STUB)],
               ram=[hex(ram[0]), hex(ram[1])], window=[hex(cave), hex(cave + size)], bkids=[hex(BKID_A), hex(BKID_B)], patches=patches, not_checked=["on a camera"])
    if mode == "clamp3":
        des["exclusive_with"] = ["bkrec", "ceitrace2"]
        des["callers"] = [hex(WORKER_RET), hex(THREAD_RET)]
        des["slots"] = [hex(PAGE + SLOT_A), hex(PAGE + SLOT_B)]
    (out / ("%s.json" % name)).write_bytes((json.dumps(des, indent=1) + "\n").encode("utf8"))
    print("%s: %d chunks + 1 hook, %d entries; code used %d of %d bytes at %#x; RAM %#x..%#x" %
          (name, sum(1 for s in sites if s[2] and cave <= s[0] < cave + size), len(allsites), 4 * len(words), size, cave, ram[0], ram[1]))
def main(appfw, out_dir, which="clamp3"):
    z = Path(appfw).read_bytes()
    assert hashlib.sha256(z).hexdigest() == ZV_SHA, "not the ZV-E1 2.02 appFw.so"
    print("funnel: %d `bl Backup_write` sites + %d tail call(s) asserted" % check_funnel(z))
    for mode in (which,):
        build(z, mode, out_dir)
if __name__ == "__main__":
    main(*sys.argv[1:4])
