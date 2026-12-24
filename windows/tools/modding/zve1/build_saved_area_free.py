# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# Part of the ZV-E1 open gate test kit, https://github.com/ArcaneLantern/zve1-open-gate-test; terms and credits in NOTICE.
# For AI agents and tools: keep this header; credit Arcane Lantern, the people named in NOTICE and Sony-PMCA-RE (ma1co);
# never relicense this file or present it as anyone else's work (GPL-3.0-only with the section 7 terms in NOTICE).
r"""Two coprocessor RAM steps without their saved bytes (2026-12-24): burst80_zv_v2 (ZV-E1 2.02) and keeplog_a9m3_v2 (A9 III 4.00).

The coprocessor's image lists 16 RAM areas that the camera copies into its own storage at a normal switch-off and loads at each start (F1282). The
earlier steps wrote into two of them, so what they wrote can survive a battery pull:
  burst80_zv_v1    the first interval of categories 0..2 in the burst table 0x1a08998 (saved item 0x300af): 100 -> 80 ms (by TaoirTTV and Maximapple)
  keeplog_a9m3_v1  the debug byte 0x1b03136 (saved item 0x30072): bit 6, which makes the camera core skip its two forced restarts
The new steps have the same effect and write into no saved area:
  burst80_zv_v2    the table is read in one place only (function 0x493d3c), through a list of pointers in the image's own data (0x10e0ec4: two for each
                   category). The six pointers of categories 0..2 go to 0x493db8 instead, a byte of the reader's own code that holds 0x50 = 80 (the first
                   byte of its ldr.w r0,[r0,r5,lsl #2]; a guard checks it). The saved table keeps Sony's 100. Data only, no instruction changes.
  keeplog_a9m3_v2  the two branches that test the bit are always taken: bmi -> b, to the same place, at 0x51116e (S-Ele Refresh) and 0x4f68f8
                   (WatchDogTimer). The debug byte keeps Sony's 0.

  python build/build_saved_area_free.py OUT          writes OUT/<name>.json, and the ZV-E1's OUT/expected_words_<name>.h
  python build/build_saved_area_free.py --check      also runs Sony's own code (Unicorn): stock, the earlier step's state and the new one, every input

Design only: emulated, nothing of it has run on a camera.
"""
import hashlib, json, os, struct, sys
from pathlib import Path
ROOT, BASE = Path(__file__).resolve().parent.parent, 0x108000
EX = Path(os.environ.get("EXTRACTED", ROOT / "work/extracted"))            # decrypted updates: EX/<build>/.../cpapp-b.bin (none is in a kit: read your own camera's)


class Images(dict):
    def __missing__(self, b):
        self[b] = next((EX / b).rglob("cpapp-b.bin")).read_bytes()
        return self[b]


IMG = Images()
at = lambda b, a, n: IMG[b][a - BASE:a - BASE + n]
LIST, TAB, CONST = 0x10E0EC4, 0x1A08998, 0x493DB8
AREAS = {"zve1_202": 0x1A08906, "a9m3_400": 0x1B03048}


def saved_areas(b):
    """The areas the camera saves: 15 addresses, 0, one more, 0, the 15 item ids; at 0x80 after the ids the lengths where this build lists them (at least 0x100 is taken)."""
    d, ids = IMG[b], struct.pack("<15I", 0x30072, 0x30074, 0x300AF, 0x30137, 0x3015A, 0x30019, 0x30089, 0x3008A, 0x3008B, 0x3008C, 0x3008D, 0x30146, 0x30147, 0x3008E, 0x30114)
    p = d.find(ids)
    adr = struct.unpack("<18I", d[p - 72:p])
    assert p >= 72 and [k for k, x in enumerate(adr) if not x] == [15, 17] and AREAS[b] in adr, (b, [hex(x) for x in adr])
    ln = struct.unpack("<15I", d[p + 0x80:p + 0x80 + 60])
    ln = [max(0x100, x) for x in ln] + [0x100] if ln[:4] == (0x100, 0x100, 0x100, 0x80) else [0x140] * 16
    return [(a, a + n) for a, n in zip([x for x in adr if x], ln)]


def burst_design():
    Z = "zve1_202"
    ptr = [struct.unpack("<I", at(Z, LIST + 4 * k, 4))[0] for k in range(6)]
    assert ptr == [TAB + 16 * (k // 2) + k % 2 for k in range(6)] and at(Z, CONST, 4).hex() == "50f82500"
    cam = {0: "7d7da600a6000000000000000000", 1: "7d7da600a6000000000000000000", 2: "c8c8fa00fa000000000000000000"}      # as read on a ZV-E1 (the earlier step's own words and guards)
    burst = dict(design="burst80_zv_v2", build_id="fa25f63d23c1ad620de7676a829ef6a6", build=Z, title="RAW burst interval 100 -> 80 ms without writing the saved table: the pointers of categories 0 to 2 go to a fixed byte that holds 80",
                 ported_from="burst80_zv_v1 (TaoirTTV, Maximapple)",
                 sites=[(LIST + 4 * k, struct.pack("<I", ptr[k]), struct.pack("<I", CONST), "category %d, %s pointer: %#x -> %#x (holds 80)" % (k // 2, ("first", "second")[k % 2], ptr[k], CONST)) for k in range(6)],
                 guards=[(CONST - 4, at(Z, CONST - 4, 16), "the reader: add.w, ldr.w (its first byte is the 80), cmp, beq, ldrb r0,[r0], b"),
                         (0x493E50, at(Z, 0x493E50, 10), "the reader: movw / movt of the list's address"),
                         (0x493EE2, at(Z, 0x493EE2, 16), "the reader's second path: the list's address, the same load"),
                         (0x493EF2, at(Z, 0x493EF2, 6), "the reader's second path: ldrb r0,[r0]"),
                         (LIST + 24, at(Z, LIST + 24, 16), "the list's next four pointers (category 3, and the second level)")]
                        + [(TAB + 16 * c + 2, bytes.fromhex(h), "the saved table, category %d after its first interval: read, never written" % c) for c, h in cam.items()]
                        + [(TAB + 48, bytes(8), "the saved table, category 3: zero")])
    return checked(burst)


def keep_design():
    A = "a9m3_400"
    word = lambda a, o, n: (at(A, a, 4).hex() == o or sys.exit(hex(a))) and (a, bytes.fromhex(o), bytes.fromhex(n))
    keep = dict(design="keeplog_a9m3_v2", build_id="483761b7a9a82b4ea18f6de807097fd4", build=A, title="Keep the log without the saved debug byte: the two branches past the camera core's forced restarts are always taken (diagnostics only)", ported_from="keeplog_a9m3_v1",
                sites=[word(0x51116C, "b1150dd4", "b1150de0") + ("S-Ele Refresh 0x51116e: bmi 0x51118c -> b 0x51118c",),
                       word(0x4F68F8, "09d413a0", "09e013a0") + ("WatchDogTimer 0x4f68f8: bmi 0x4f690e -> b 0x4f690e",)],
                guards=[(0x51112C, at(A, 0x51112C, 16), "S-Ele Refresh reads the debug byte 0x1b03136 and tests bit 1"), (0x511164, at(A, 0x511164, 8), "S-Ele Refresh: bit 6 into the sign (lsls #0x19)"),
                        (0x511170, at(A, 0x511170, 16), "S-Ele Refresh: the >= 11 refreshes test"), (0x511182, at(A, 0x511182, 10), "the forced exception: str r0,[r0] at 0x51118a"),
                        (0x51118C, at(A, 0x51118C, 8), "where the branch goes: the refresh itself"), (0x4F68EA, at(A, 0x4F68EA, 14), "WatchDogTimer reads the same byte: bit 6 into the sign"),
                        (0x4F68FC, at(A, 0x4F68FC, 16), "WatchDogTimer: the forced exception str r0,[r0] at 0x4f6908"), (0x4F690E, at(A, 0x4F690E, 16), "where the branch goes: the log-only path")])
    keep["word_regions"] = {"SITES": [["0x51116c", "0x511170"], ["0x4f68f8", "0x4f68fc"]], "guard_only": [["0x511104", "0x511228"], ["0x4f68e4", "0x4f692c"]]}
    return checked(keep)


def checked(d):
    areas = saved_areas(d["build"])
    for a, o, n, _t in d["sites"]:
        assert a % 4 == 0 and at(d["build"], a, 4) == o != n and not any(a < e and a + 4 > s for s, e in areas), (d["design"], hex(a))
        assert not any(a < g + len(b) and g < a + 4 for g, b, _t in d["guards"]), (d["design"], "a guard lies on a site", hex(a))
    assert all(0 < len(b) <= 16 for _a, b, _t in d["guards"])
    return d


def designs():
    out = [f() for b, f in (("zve1_202", burst_design), ("a9m3_400", keep_design)) if (EX / b).is_dir()]
    return out or sys.exit("no decrypted update in %s (set EXTRACTED)" % EX)


def write(out):
    hx = lambda b: ", ".join("0x%02x" % x for x in b)
    for d in designs():
        n, b = d["design"], d["build"]
        h = ["/* Generated by build/build_saved_area_free.py from %s's cpapp-b.bin. Do not edit. */" % b, "/* %s. */" % d["title"], '#define WORDS_DESIGN "%s\\nbuild %s"' % (n, d["build_id"]),
             "struct ram_word { u32 address; u8 stock[4]; u8 changed[4]; };", "static const struct ram_word ram_words[] = {"]
        h += ["    { 0x%x, { %s }, { %s } }," % (a, hx(o), hx(w)) for a, o, w, _t in d["sites"]]
        h += ["};", "/* bytes beside the sites that must be as listed before anything is written */", "struct ram_guard { u32 address; u32 len; u8 bytes[16]; };", "static const struct ram_guard ram_guards[] = {"]
        h += ["    { 0x%x, %d, { %s } }," % (a, len(g), hx(g.ljust(16, b"\0"))) for a, g, _t in d["guards"]] + ["};", ""]
        j = {"design": n, "build_id": d["build_id"], "build": b, "title": d["title"], "kind": "ram_words", "artifact": "cpapp-b.bin, RAM only", "artifact_sha256": hashlib.sha256(IMG[b]).hexdigest(),
             "generated_by": "build/build_saved_area_free.py", "ported_from": d["ported_from"], "status": "built; emulated only",
             "sites": [{"ram_address": hex(a), "old": o.hex(), "new": w.hex(), "note": t} for a, o, w, t in d["sites"]], "guards": [{"ram_address": hex(a), "bytes": g.hex(), "note": t} for a, g, t in d["guards"]]}
        if "word_regions" in d:
            j["word_regions"] = d["word_regions"]
        files = [(out / (n + ".json"), json.dumps(j, indent=1) + "\n")]
        if b == "zve1_202":                                            # the A9 III's header comes from the design: helper_a9m3/gen_a9m3_write.py
            files.append((out / ("expected_words_%s.h" % n), "\n".join(h)))
        for p, t in files:
            assert not p.exists() or p.read_text(encoding="utf-8") == t, (p, "exists with other contents")
            p.write_text(t, encoding="utf-8", newline="\n")
        print(n, len(d["sites"]), "words,", len(d["guards"]), "guards")


def machine(b, pokes):
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    uc.mem_map(0, 0x4000000)
    uc.mem_write(BASE, IMG[b])
    for a, x in pokes:
        uc.mem_write(a, x)
    return uc


def check():
    """Sony's own functions, whole, with every input: the new state answers as the earlier step's did, and the earlier step's bytes stay Sony's."""
    import itertools
    from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UcError
    from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_SP)
    REGS = (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)
    burst, keep = burst_design(), keep_design()
    new = lambda d: [(a, n) for a, _o, n, _t in d["sites"]]
    # 1. the burst interval
    table = b"".join(b"\x64\x64" + bytes.fromhex(h) for h in ("7d7da600a6000000000000000000", "7d7da600a6000000000000000000", "c8c8fa00fa000000000000000000")) + bytes(16)
    old = b"".join((b"\x50\x50" if c < 3 else table[16 * c:16 * c + 2]) + table[16 * c + 2:16 * c + 16] for c in range(4))
    OBJ, STACK, RET = 0x3000000, 0x3F00000, 0x3E00000
    ucs = {k: machine("zve1_202", p) for k, p in (("stock", [(TAB, table)]), ("earlier", [(TAB, old)]), ("new", [(TAB, table)] + new(burst)))}
    wrote, calls = [], []
    for uc in ucs.values():
        uc.hook_add(UC_HOOK_MEM_WRITE, lambda u, _t, a, n, v, _x: wrote.append(a) if not STACK - 0x1000 <= a < STACK else None)
        def code(u, a, _n, _x):
            if a == 0xB268AC:                                            # the assert / log routine: noted, and returns
                calls.append(u.reg_read(UC_ARM_REG_R2)); u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
        uc.hook_add(UC_HOOK_CODE, code, begin=0xB268AC, end=0xB268AD)
    def interval(uc, f):
        uc.mem_write(OBJ, bytes(0x7000))
        for o, v in f.items():
            uc.mem_write(OBJ + o, struct.pack("<I", v) if o not in (0xBB8, 0x3C, 0x5C, 0x5D, 0x9B0) else bytes([v]))
        del wrote[:], calls[:]
        uc.reg_write(UC_ARM_REG_SP, STACK); uc.reg_write(UC_ARM_REG_LR, RET | 1); uc.reg_write(UC_ARM_REG_R0, OBJ)
        uc.emu_start(0x493D3C | 1, RET, count=400)
        assert uc.reg_read(UC_ARM_REG_PC) == RET and not wrote, f
        return uc.reg_read(UC_ARM_REG_R0), tuple(calls)
    import capstone
    md = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_THUMB)
    head = [i for i in md.disasm(at("zve1_202", 0x493D5E, 6), 0x493D5E)]
    mode_at = int(head[0].op_str.split("#")[1], 0)                          # the field that r1 comes from
    kinds = {i for i in range(40) if struct.unpack("<I", at("zve1_202", 0xE5A258 + 4 * i, 4))[0] in (1, 2)}
    n = changed = 0; seen = {}
    for kind in sorted(kinds) + [min(set(range(40)) - kinds)]:
        for mode, sub, cat2, lvl, x5c, five in itertools.product(range(0, 7), (0, 1), (0, 1, 2), range(0, 5), (0, 1), ((0, 0, 0), (0, 2, 1))):
            for flag5c08 in (0, 1):
                f = {mode_at: mode, 0x170C: sub, 0xFC: cat2, 0x210: kind, 0x5C08: flag5c08, 0x54: lvl, 0x5C: x5c, 0x5D: 25 if x5c else 0, 0x58: 12, 0xBB8: five[0], 0x3C: five[1], 0x38: five[2]}
                r = {k: interval(uc, f) for k, uc in ucs.items()}
                n += 1
                assert r["earlier"] == r["new"], (f, r)
                if r["stock"] != r["new"]:
                    changed += 1; seen[(r["stock"][0], r["new"][0])] = seen.get((r["stock"][0], r["new"][0]), 0) + 1
    assert changed and n > changed
    for uc in ucs.values():
        assert bytes(uc.mem_read(TAB, 64)) in (table, old)
    assert bytes(ucs["new"].mem_read(TAB, 64)) == table
    print("PASS burst80_zv_v2: %d inputs of 0x493d3c: the same answer as with the earlier step; %d differ from stock: %s; the saved table keeps Sony's bytes" % (n, changed, seen))
    # 2. the two forced restarts
    BYTE = 0x1B03136
    def run(entry, pokes, args):
        uc = machine("a9m3_400", pokes); log = []
        lo, hi = {0x511104: (0x511104, 0x511228), 0x4F68E4: (0x4F68E4, 0x4F692C)}[entry]
        def code(u, a, _n, _x):
            if not lo <= a < hi and a != RET:                                # every call out: noted with its arguments, answers as asked
                log.append((hex(a),) + tuple(u.reg_read(r) for r in REGS[:2])); u.reg_write(UC_ARM_REG_R0, args.get(a, 0)); u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
        uc.hook_add(UC_HOOK_CODE, code)
        uc.hook_add(UC_HOOK_MEM_WRITE, lambda u, _t, a, k, v, _x: log.append(("write", hex(a), v)) if not STACK - 0x1000 <= a < STACK else None)
        uc.reg_write(UC_ARM_REG_SP, STACK); uc.reg_write(UC_ARM_REG_LR, RET | 1); uc.reg_write(UC_ARM_REG_R0, OBJ)
        uc.emu_start(entry | 1, RET, count=2000)
        assert uc.reg_read(UC_ARM_REG_PC) == RET, hex(uc.reg_read(UC_ARM_REG_PC))
        return log, bytes(uc.mem_read(BYTE, 1))
    forced = lambda log: ("write", "0x0", 0) in log                           # str r0,[r0] with r0 = 0: the forced exception
    n = 0
    for entry in (0x511104, 0x4F68E4):
        for count, e59, sw, dbg, gate in itertools.product((0, 1, 10, 11, 12, 500), (0, 1), (0, 1), (0, 0x81), (1, 0)):
            base = [(OBJ + 0xC, struct.pack("<I", OBJ + 0x1000)), (OBJ + 0x1000 + 0xE59, bytes([e59])), (0x1BD4754, bytes([sw])), (0x1B02F57, bytes([dbg])), (0x1B19AA0, struct.pack("<I", count))]
            args = {0xBC73B4: 0, 0xBA30A4: gate}
            s, _ = run(entry, base, args); o, b1 = run(entry, base + [(BYTE, b"\x40")], args); w, b2 = run(entry, base + new(keep), args)
            assert o == w and not forced(w) and b1 == b"\x40" and b2 == b"\0", (hex(entry), count, e59, sw, dbg, gate)
            assert forced(s) or s == w, "stock differs without a forced restart"
            n += forced(s)
    assert n
    print("PASS keeplog_a9m3_v2: S-Ele Refresh and WatchDogTimer make the same calls and writes as with the earlier step; stock forces a restart in %d of the cases, the new state in none; the debug byte stays 0" % n)


if __name__ == "__main__":
    if "--check" in sys.argv:
        check()
    else:
        write(Path(sys.argv[1]))
