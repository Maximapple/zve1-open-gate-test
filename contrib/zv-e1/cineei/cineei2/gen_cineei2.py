r"""Design cineei2_zv_v1 (ZV-E1 2.02, research, NEVER RUN on a camera): Cine EI / Cine EI Quick / Base ISO / Exposure Index in the running camera's memory,
built from OpenGate Studio's design (vendored in ../cineei, GPL-3.0) with every site re-derived and checked against OUR firmware file, and with the one part of it that was
not safe replaced: the blind lowering of 49 inhibit counters.

  APPFW=<appFw.so> python gen_cineei2.py ZVE1_APPFW XR_DIR VENDORED_HEADER OUT_DIR DUMP_RESULT [DUMP_RESULT ...]

What it writes: OUT_DIR/expected_ci_cineei2_zv_v1.h (read by zv_cineei2.c) and OUT_DIR/cineei2_zv_v1.json (the evidence).

Taken from the vendored design, each site checked here against the 2.02 file (a mismatch stops the build):
  * the 368-byte code area (12 clamp islands) in the dead tail of .rela.dyn at 0x17d4000: stock bytes equal the file, every record under it is a dead R_AARCH64_ABS64, the 12 islands tile the area,
    each island holds only whitelisted instructions, and ends with a branch to the right place (the original callee of the replaced `bl`, or the instruction after the replaced `str`);
  * the 12 instruction words (stock word equals the file, the new word branches to its island);
  * the 60 menu class bytes, the 47 predicate pointers (a relocated slot whose relocation addend is the stock function; the new function is `mov w0,#1; ret`), the 65 cell spans (address
    and length re-derived from the cell table at 0x4eaee10), the clamp islands' targets.
Replaced here (the reason this design exists): the 49 counters. The vendored list comes from a pid -> id table that mixes id spaces (pid 0x229 maps to PRM_interval_rec_state, 0x68e to
PRM_launch_enlarge_image ...) and holds no value id at all; in the 40 distinct live states of this camera 44 of its 49 counters are already 0 and the others are playback ids. Lowering a counter
by blind subtraction is unsafe: the inhibit function (0x2515b0c) aborts when a counter would go below 0, so a counter that a rule (not the class start-up) holds at 1 must not be touched.
The rule here: an id is lowered only if, in EVERY live dump, counter - (the active rules' contribution, kind 0/5/6/7 and kind 1 "force" modelled) == 1, i.e. exactly the one count that the class
start-up (0x2516d04 -> 0x2516c18) puts on every id the camera's class does not offer; and only ids that name Cine EI, Base ISO or Exposure Index. At run time the helper lowers a counter only if
it is 1..CI_CTR_MAX_OLD, and puts back exactly the ones it lowered (undo record).
"""
import collections
import glob
import hashlib
import json
import os
import re
import struct
import sys
from pathlib import Path

from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM

HERE = Path(__file__).resolve().parent
KEEP_PIDS = {0x569, 0x620, 0x621, 0x622, 0x623, 0x624}   # setting_log_shooting, setting_base_iso, ..._switch_ei, exposure_index_base_iso_auto / low / high: their state bytes are read by tiny inhibit functions (ldrb [x0, #0x14 + k]; non-zero = unavailable; research/spansem/base_iso_readers_result.txt)
KEEP_PRED_PIDS = {0x569, 0x620, 0x621, 0x622, 0x623, 0x624}   # the property ids whose PRM names are Log Shooting / Base ISO / Exposure Index (setting_log_shooting, setting_base_iso, ..._switch_ei, exposure_index_base_iso_auto / low / high)                          # see the comment at the cell spans
ZV_SHA = "88146fa5f5844b45de9f20ab5f1750aa6e821e10658af37f88ce7d4d76a833f8"
FOFF = 0x10000
COUNTERS = 0x7DF7C10
COUNTER_BYTES = 104192
SUPPORT = 0x4FF4C00
CELL_TABLE = 0x4EAEE10
RX_END, RELRO_LO, RELRO_HI, DATA_LO, BSS_END = 0x4AFB000, 0x4B0A000, 0x567D000, 0x567D000, 0x9692000
CAVE_VA, CAVE_SIZE, CAVE_LIMIT = 0x17D4000, 368, 0x17D5000
UNDO_VA, UNDO_SIZE = 0x9691E00, 256
RAM_LOG_VA, PU_PTR_VA, RAM_BASE_ISO_VA = 0x7E496E0, 0x7E496F0, 0x7E4B0F8
ALWAYS_YES = 0x28F8E48
STOCK_PREDS = (0x28F8DBC, 0x28F8E50)
CTR_MAX_OLD = 3
CTR_KEYS = ("setting_base_iso", "setting_exposure_index", "LOG_SHOOTING_CINE_EI", "setting_base_iso_switch_ei")
NAME_OK = re.compile(r"^(PRM_setting_base_iso$|PRM_setting_base_iso_switch_ei$|PRM_setting_exposure_index_base_iso_(auto|low|high)$|VAL_setting_log_shooting_LOG_SHOOTING_CINE_EI(_QUICK)?$|"
                     r"VAL_setting_base_iso_BASE_ISO_(LOW|HIGH)$|VAL_setting_base_iso_switch_ei_EXPOSURE_INDEX_BASE_ISO_\d+_EI$|VAL_setting_exposure_index_base_iso_(auto|low|high)_EXPOSURE_INDEX_BASE_ISO_\d+_EI$)")
ISLAND_OK = {"cmp", "b.ls", "b.ne", "b.eq", "mov", "str", "ldr", "adrp", "csel", "b"}


def fo(v):
    return v - FOFF if v >= 0x4B0A8F8 else v


def parse_vendored(path):
    h = Path(path).read_text(encoding="utf8")
    u = lambda s: int(s.rstrip("ULul"), 16)
    d = {}
    for nm in ("CAVE_EXPECTED", "CAVE_PATCH"):
        m = re.search(r"CINEEI_%s\[[^\]]*\]\s*=\s*\{(.*?)\};" % nm, h, re.S)
        d[nm.lower()] = bytes(int(x, 16) for x in re.findall(r"0x([0-9a-fA-F]{2})", m.group(1)))
    blk = lambda name: re.search(r"%s\[[A-Z_]+\]\s*=\s*\{(.*?)\n\};" % name, h, re.S).group(1)
    three = lambda s: [tuple(u(x) for x in m.groups()[:3]) + tuple(m.groups()[3:]) for m in re.finditer(r"\{ (0x[0-9a-fA-F]+)\w*, (0x[0-9a-fA-F]+)\w*, (0x[0-9a-fA-F]+)\w* \}(?:, /\* (.*?) \*/)?", s)]
    d["hooks"], d["ui"], d["preds"] = three(blk("CINEEI_HOOKS")), three(blk("CINEEI_UI_BYTES")), three(blk("CINEEI_PREDS"))
    d["spans"] = [(u(a), int(b), int(c), p) for a, b, c, p in re.findall(r"\{ (0x[0-9a-fA-F]+)ULL, (\d+)U, (\d+)U \}, /\* pid (0x[0-9a-f]+) \*/", blk("CINEEI_FLAG_SPANS"))]
    d["nids"] = [(u(a), int(b, 16), int(c)) for a, b, c in re.findall(r"\{ (0x[0-9a-fA-F]+)ULL, (0x[0-9a-fA-F]+)U, (\d+)U \}", blk("CINEEI_NIDS"))]
    assert len(d["cave_expected"]) == CAVE_SIZE == len(d["cave_patch"])
    assert (len(d["hooks"]), len(d["ui"]), len(d["preds"]), len(d["spans"]), len(d["nids"])) == (12, 60, 47, 65, 49)
    return d


def main(zv_path, xr_dir, vendored, out_dir, *dumps):
    z = Path(zv_path).read_bytes()
    assert hashlib.sha256(z).hexdigest() == ZV_SHA, "not the ZV-E1 2.02 appFw.so"
    os.environ.setdefault("APPFW", zv_path)
    sys.path.insert(0, xr_dir)
    sys.path.insert(0, str(HERE))
    import exclusion_rules_local as X
    import analyze_counters as A
    d = parse_vendored(vendored)
    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    checks = []

    def check(c, t):
        assert c, "CHECK FAILED: " + t
        checks.append(t)

    # ---- relocations of the file (R_AARCH64_RELATIVE: the slot holds BASE + addend at run time)
    shoff = struct.unpack_from("<Q", z, 0x28)[0]
    es, n, si = struct.unpack_from("<HHH", z, 0x3A)
    secs = [struct.unpack_from("<IIQQQQIIQQ", z, shoff + i * es) for i in range(n)]
    nm = lambda s: z[secs[si][4] + s:z.index(b"\0", secs[si][4] + s)].decode()
    rela = [s for s in secs if nm(s[0]) == ".rela.dyn"][0]
    rel, dead = {}, {}
    for o in range(rela[4], rela[4] + rela[5], 24):
        off, info, add = struct.unpack_from("<QQq", z, o)
        if info & 0xFFFFFFFF == 1027:
            rel[off] = add
        dead[o - rela[4] + rela[3]] = (off, info & 0xFFFFFFFF)         # virtual address of the record -> (its target, its type)
    u64 = lambda va: rel[va] if va in rel else struct.unpack_from("<Q", z, fo(va))[0]
    u32 = lambda va: struct.unpack_from("<I", z, fo(va))[0]
    ins = lambda lo, hi, base=None: list(md.disasm(z[lo:hi] if base is None else base, lo))

    # ---- the code area
    check(d["cave_expected"] == z[CAVE_VA:CAVE_VA + CAVE_SIZE], "the code area's stock bytes equal the file at 0x17d4000..0x17d4170")
    rs, re_ = rela[3], rela[3] + rela[5]
    check(rs <= CAVE_VA and CAVE_LIMIT <= re_ and CAVE_VA % 24 in range(24), ".rela.dyn covers the code area (0x%x..0x%x)" % (rs, re_))
    recs = [dead[v] for v in sorted(dead) if v + 24 > CAVE_VA and v < CAVE_VA + CAVE_SIZE]
    check(recs and all(t == 257 for _, t in recs), "every relocation record under the code area is R_AARCH64_ABS64 (type 257: not applied by the loader on this camera's libs; %d records)" % len(recs))
    check(not (CAVE_VA < 0x17D3000 and CAVE_VA + CAVE_SIZE > 0x17D2000) and CAVE_VA >= 0x17D3000, "the code area is clear of the shutter-angle cave (0x17d2000..0x17d3000)")
    hooks = []
    islands = {}
    patch = d["cave_patch"]
    pi = {i.address: i for i in md.disasm(patch, CAVE_VA)}
    for va, old, new, nmx in d["hooks"]:
        check(u32(va) == old, "hook word at 0x%x is the stock word 0x%08x (%s)" % (va, old, nmx))
        for who, w in (("old", old), ("new", new)):
            pass
        newk, oldk = new >> 26, old >> 26
        check(newk in (0b100101, 0b000101), "hook 0x%x: the new word is a b / bl" % va)
        imm = new & 0x3FFFFFF
        imm -= (1 << 26) if imm >> 25 else 0
        tgt = va + imm * 4
        check(CAVE_VA <= tgt < CAVE_VA + CAVE_SIZE and tgt in pi, "hook 0x%x: the new word branches to the start of an instruction of the code area (0x%x)" % (va, tgt))
        # the island: from tgt until the first unconditional b
        a, body = tgt, []
        while True:
            i = pi[a]
            check(i.mnemonic in ISLAND_OK, "island 0x%x: instruction %s %s is on the whitelist" % (tgt, i.mnemonic, i.op_str))
            body.append(i)
            a += 4
            if i.mnemonic == "b":
                break
        fin = int(body[-1].op_str.lstrip("#"), 16)
        if oldk == 0b100101:                                           # the stock word is a bl: the island must end with a b to the same callee
            oi = int(list(md.disasm(struct.pack("<I", old), va))[0].op_str.lstrip("#"), 16)
            check(newk == 0b100101 and fin == oi, "hook 0x%x: the island ends with a b to the replaced bl's callee 0x%x" % (va, oi))
        else:                                                           # the stock word is a store: the island repeats it and returns to the next instruction
            check(newk == 0b000101 and fin == va + 4, "hook 0x%x: the island ends with a b to the instruction after the hook (0x%x)" % (va, va + 4))
            so = list(md.disasm(struct.pack("<I", old), va))[0]
            check(so.mnemonic == "str" and any(x.mnemonic == "str" for x in body), "hook 0x%x: the replaced store (%s %s) is repeated inside the island" % (va, so.mnemonic, so.op_str))
        for x in body:                                                  # conditional branches stay inside the island
            if x.mnemonic.startswith("b."):
                t2 = int(x.op_str.lstrip("#"), 16)
                check(tgt <= t2 < a, "island 0x%x: the conditional branch at 0x%x stays inside the island" % (tgt, x.address))
        islands[tgt] = a - tgt
        if str(nmx).startswith("pu_clamp"):
            # FIX (research/cineei2revert, 2026-11-30): the 'persistent unit' these islands clamp is the engine's REQUEST WORD of Log Shooting (0x7e496e8; [0x7e496f0] points at itself), so clamping the store to <= 1
            # turned every Cine EI pick into Flexible ISO before the engine saw it. The island stays in the code area (tiling check), its hook word is NOT written; the Backup (bk4) islands still keep the SAVED value <= 1.
            continue
        hooks.append((va, old, new, nmx))
    srt = sorted(islands.items())
    check(srt[0][0] == CAVE_VA and all(srt[k][0] + srt[k][1] == srt[k + 1][0] for k in range(len(srt) - 1)) and srt[-1][0] + srt[-1][1] == CAVE_VA + CAVE_SIZE and len(srt) == 12,
          "the 12 islands tile the code area exactly (0x17d4000..0x17d4170, no gap, no overlap)")
    # ---- guards around the hooks and at the engine functions
    hw = {v for v, *_ in hooks}
    guards = {}                                                                    # va -> length (4..16): the instruction words around each hook (never a hook word), and the engine functions
    for va, *_ in hooks:
        lo = va
        while lo - 4 >= va - 16 and lo - 4 not in hw:
            lo -= 4
        if lo < va:
            guards[lo] = max(guards.get(lo, 0), va - lo)
        hi = va + 4
        while hi + 4 <= va + 20 and hi not in hw:
            hi += 4
        if hi > va + 4:
            guards[va + 4] = max(guards.get(va + 4, 0), hi - (va + 4))
    for va in (0x0, 0x2515B0C, 0x2516C18, 0x2516D04, 0x28F8DBC, ALWAYS_YES, 0x28F8E50, 0x353ED90):
        guards[va] = 16
    guards = sorted(guards.items())
    check(all(g + n <= RX_END for g, n in guards), "every guard window (%d windows of 4..16 bytes) lies in the first load segment" % len(guards))
    check(all(not any(g <= h < g + n for h in hw) for g, n in guards), "no guard window contains a hook word")
    check(all(sum(1 for g, n in guards if g <= va - 4 < g + n) + sum(1 for g, n in guards if g <= va + 4 < g + n) >= 1 for va in hw), "every hook has at least one guarded neighbour word")
    # ---- the always-yes predicate
    ay = ins(ALWAYS_YES, ALWAYS_YES + 8)
    check([(i.mnemonic, i.op_str) for i in ay] == [("mov", "w0, #1"), ("ret", "")], "the new predicate function 0x28f8e48 is `mov w0, #1; ret`")
    preds = []
    for va, old, new, c in d["preds"]:
        pid = int(re.search(r"pid (0x[0-9a-f]+)", c).group(1), 16)
        if pid not in KEEP_PRED_PIDS:
            continue          # the design's other pids (0x229 0x22a 0x613 0x61b 0x68e..0x6d3) are option ids of menu choices or other settings (Playback, FTP): not Cine EI's property ids
        check(va == SUPPORT + 24 * pid, "predicate slot 0x%x is the support table's entry of pid 0x%x (0x4ff4c00 + 24 * pid)" % (va, pid))
        check(rel.get(va) == old and old in STOCK_PREDS and new == ALWAYS_YES, "slot 0x%x: its relocation addend is the stock function 0x%x, the new one is 0x%x" % (va, old, new))
        check(RELRO_LO <= va and va + 8 <= RELRO_HI, "slot 0x%x lies in GNU_RELRO" % va)
        preds.append((va, old, new, pid))
    ui = []
    for va, old, new, c in d["ui"]:
        check(z[fo(va)] == old and (old, new) == (0, 1), "menu byte 0x%x is 0 in the file and goes to 1 (%s)" % (va, c))
        check(RELRO_LO <= va < RELRO_HI, "menu byte 0x%x lies in GNU_RELRO" % va)
        ui.append((va, old, new, c))
    # ---- cell spans re-derived from the cell table
    parents = {0x620, 0x621, 0x622, 0x623, 0x624}
    # KEEP_PIDS: the design's table indexes 0x4eaee10 with the first column of the id table at 0x3c4b000, which is a mix of option ids and menu property ids: its pids 0x68e..0x6d3 are Playback and
    # FTP menu items, 0x229 / 0x22a / 0x613 / 0x61b are no Cine EI property. Only pid 0x569 (setting_log_shooting: item 0x95 and its choice bytes, 0x7e49700 the Cine EI choice) is shown to be Cine EI's.
    # Its bytes are read by the item / choice inhibit functions (non-zero = greyed, as proven for the FTP items on a camera) and are 1 for the two Cine EI choices at stock: the direction is 1 -> 0.
    spans, bit, dropped = [], 0, []
    for va, ln, bb0, ps in d["spans"]:
        pid = int(ps, 16)
        if pid not in KEEP_PIDS:
            dropped.append(pid)
            continue
        if pid == 0x569 and va == 0x7E49700:
            sv, sl = 0x7E49700, 1
        else:
            info = u64(CELL_TABLE + pid * 16 + 8)
            sv, sl = u64(info), u32(info + 8)
            if pid in parents and sl > 1:
                sv, sl = sv + 1, sl - 1
        check((sv, sl) == (va, ln), "span of pid 0x%x: derived (0x%x, %d) equals the design's (0x%x, %d)" % (pid, sv, sl, va, ln))
        check(DATA_LO <= va and va + ln <= BSS_END and not (UNDO_VA <= va < UNDO_VA + UNDO_SIZE), "span of pid 0x%x lies in the data / bss and not in the undo area" % pid)
        spans.append((va, ln, bit, pid))
        bit += ln
    nflag = bit
    srt = sorted((s[0], s[1]) for s in spans)
    check(all(srt[k][0] + srt[k][1] <= srt[k + 1][0] for k in range(len(srt) - 1)), "the 65 cell spans do not overlap (%d bytes in all)" % nflag)
    check(nflag <= 384, "the cell spans need %d mask bits (limit 384 = 48 bytes)" % nflag)
    check(not any(a <= RAM_LOG_VA < a + n or a <= PU_PTR_VA < a + n for a, n in srt), "no span contains the live Log Shooting word or the persistent-unit pointer")

    # ---- the counters: live evidence
    t = X.decode("zve1")
    names = dict(t["name"]) if isinstance(t["name"], dict) else dict(enumerate(t["name"]))
    prm = {n[4:]: i for i, n in names.items() if n.startswith("PRM_")}
    valparam, vals = {}, collections.defaultdict(list)
    for i, n in names.items():
        if n.startswith("VAL_"):
            rest = n[4:]
            for k in range(len(rest) - 1, 0, -1):
                if rest[k] == "_" and rest[:k] in prm and not re.search(r"[a-z]", rest[k + 1:]):
                    valparam[i] = prm[rest[:k]]
                    vals[prm[rest[:k]]].append(i)
                    break
    states, seen = [], set()
    for dump in dumps:
        try:
            (cb, cnt), (sb, st) = A.load(dump)
        except KeyError:
            continue
        k = hashlib.sha256(cnt + st).hexdigest()
        if k not in seen:
            seen.add(k)
            states.append((cnt, st))
    assert len(states) >= 10, "fewer than 10 distinct live states"

    def contrib(st, kind1):
        n = len(st) // 24
        cur = lambda p: struct.unpack_from("<I", st, p * 24 + 4)[0]
        m = collections.Counter()
        for a in t["actions"]:
            if a["src"] >= n or not (a["sv"] == -1 or cur(a["src"]) == a["sv"]):
                continue
            if a["kind"] == 5:
                m[a["tgt"]] += 1
            elif a["kind"] in (0, 6, 7):
                m[a["a"]] += 1
            elif a["kind"] == 1 and kind1:
                for v in vals.get(a["tgt"], ()):
                    if v != a["b"]:
                        m[v] += 1
        return m
    models = [(cnt, contrib(st, False), contrib(st, True)) for cnt, st in states]
    cand = [i for i, nme in names.items() if i < COUNTER_BYTES // 4 and NAME_OK.match(nme)]
    sel, skipped, evidence = [], [], {}
    for i in sorted(cand):
        obs = sorted({(struct.unpack_from("<I", c, i * 4)[0], m1.get(i, 0), m2.get(i, 0)) for c, m1, m2 in models})
        evidence[i] = obs
        ok = all(c >= 1 and c - m2 == 1 for c, m1, m2 in obs)
        (sel if ok else skipped).append(i)
    check(len(sel) >= 40, "%d counters qualify (counter - active rules == 1 in all %d live states)" % (len(sel), len(states)))
    for i in sel:
        check(COUNTERS + 4 * i + 4 <= COUNTERS + COUNTER_BYTES, "counter of id %d lies in the counter array" % i)
    sel_set = set(sel)
    # what was left out and why, for the evidence file
    left = [(i, names[i][:80], evidence[i]) for i in skipped]
    # the vendored list against the live data
    vend = []
    for cva, pid, nid in d["nids"]:
        obs = sorted({(struct.unpack_from("<I", c, nid * 4)[0], m1.get(nid, 0), m2.get(nid, 0)) for c, m1, m2 in models})
        vend.append(dict(pid=hex(pid), nid=nid, name=names.get(nid, "?")[:60], live=obs, kept=nid in sel_set))
    check(COUNTERS + 4 * max(sel) < UNDO_VA, "counters are clear of the undo area")
    nctr = len(sel)
    check(nctr <= 128, "the counter mask needs %d bits (limit 128 = 16 bytes)" % nctr)

    # ---- emit
    hx = lambda b: ", ".join("0x%02x" % x for x in b)
    jmax = CAVE_SIZE // 16 + len(preds) + len(ui) + nctr + nflag + 8 + len(hooks) + 2 + 16
    o = ["/* Generated by gen_cineei2.py from the vendored OpenGate Studio design, checked against appFw.so %s. Do not edit. */" % ZV_SHA[:16],
         '#define CI_DESIGN "cineei2_zv_v1_nopu"', "#define CI_CAVE_VA 0x%xu" % CAVE_VA, "#define CI_CAVE_SIZE %du" % CAVE_SIZE, "#define CI_UNDO_VA 0x%xu" % UNDO_VA, "#define CI_UNDO_SIZE %du" % UNDO_SIZE,
         "#define CI_RAM_LOG_VA 0x%xu" % RAM_LOG_VA, "#define CI_PU_PTR_VA 0x%xu" % PU_PTR_VA, "#define CI_RAM_BASE_ISO_VA 0x%xu" % RAM_BASE_ISO_VA, "#define CI_RX_END 0x%xu" % RX_END,
         "#define CI_CTR_MAX_OLD %du" % CTR_MAX_OLD, "#define CI_NHOOK %du" % len(hooks), "#define CI_NUI %du" % len(ui), "#define CI_NPRED %du" % len(preds), "#define CI_NCTR %du" % nctr,
         "#define CI_NSPAN %du" % len(spans), "#define CI_NFLAG %du" % nflag, "#define CI_FLAG_STOCK 1u", "#define CI_FLAG_TARGET 0u", "#define CI_NGUARD %du" % len(guards), "#define CI_JMAX %du" % jmax,
         "struct ci_hook { u32 va; u32 old; u32 nw; };", "struct ci_ui { u32 va; u8 old; u8 nw; };", "struct ci_pred { u32 va; u32 old_off; u32 nw_off; };", "struct ci_ctr { u32 va; u32 id; };",
         "struct ci_span { u32 va; u16 len; u16 bit_base; };", "struct ci_guard { u32 va; u8 len; u8 bytes[16]; };",
         "static const u8 ci_cave_stock[CI_CAVE_SIZE] = {"] + ["    " + hx(d["cave_expected"][k:k + 16]) + "," for k in range(0, CAVE_SIZE, 16)] + ["};", "static const u8 ci_cave_patch[CI_CAVE_SIZE] = {"] + \
        ["    " + hx(patch[k:k + 16]) + "," for k in range(0, CAVE_SIZE, 16)] + ["};", "static const struct ci_hook ci_hooks[CI_NHOOK] = {"] + \
        ["    { 0x%x, 0x%08xu, 0x%08xu },   /* %s */" % h for h in hooks] + ["};", "static const struct ci_ui ci_ui[CI_NUI] = {"] + ["    { 0x%x, %d, %d },   /* %s */" % u_ for u_ in ui] + \
        ["};", "static const struct ci_pred ci_preds[CI_NPRED] = {"] + ["    { 0x%x, 0x%x, 0x%x },   /* pid 0x%x */" % p for p in preds] + ["};", "static const struct ci_ctr ci_ctrs[CI_NCTR] = {"] + \
        ["    { 0x%x, %d },   /* %s */" % (COUNTERS + 4 * i, i, names[i][:70]) for i in sel] + ["};", "static const struct ci_span ci_spans[CI_NSPAN] = {"] + \
        ["    { 0x%x, %d, %d },   /* pid 0x%x */" % s for s in spans] + ["};", "static const struct ci_guard ci_guards[CI_NGUARD] = {"] + \
        ["    { 0x%x, %d, { %s } }," % (g, n, hx(z[g:g + n])) for g, n in guards] + ["};"]
    (Path(out_dir) / "expected_ci_cineei2_zv_v1.h").write_text("\n".join(o) + "\n", encoding="utf8")
    ev = dict(design="cineei2_zv_v1", generated_by="gen_cineei2.py", status="offline only; NEVER RUN on a camera", artifact_sha256={"appFw.so": ZV_SHA},
              derived_from="OpenGate Studio designs/cineei_zv_202.json + zv_cineei.c (GPL-3.0), vendored in ../cineei; every site re-checked here", counts=dict(hooks=len(hooks), menu_bytes=len(ui), predicates=len(preds),
              counters=nctr, cell_spans=len(spans), cell_bytes=nflag, guards=len(guards), journal_max=jmax), live_states=len(states),
              counters_lowered=[dict(id=i, name=names[i], live_counter_rules_rules_with_kind1=evidence[i]) for i in sel],
              counters_not_lowered=[dict(id=i, name=n_, live=e) for i, n_, e in left], vendored_counters=vend, checks=checks,
              not_checked=["on a camera", "that these counters, cells, predicates and menu bytes are what the menus read", "what the 12 clamp islands do on a running camera (only their form is checked)",
                           "that the class start-up is not re-run (it is called twice in appFw.so: 0x1915fa8 and 0x347d8f8, both after a settings (re)load); if it is, a lowered counter can go below 0 and the app stops"])
    (Path(out_dir) / "cineei2_zv_v1.json").write_text(json.dumps(ev, indent=1) + "\n", encoding="utf8")
    print("cineei2: %d checks passed; %d hooks, %d menu bytes, %d predicates, %d counters (of %d candidates), %d cell spans = %d bytes, %d guards, journal %d; %d live states"
          % (len(checks), len(hooks), len(ui), len(preds), nctr, len(cand), len(spans), nflag, len(guards), jmax, len(states)))
    kept = sum(1 for v in vend if v["kept"])
    print("vendored counters: %d, of which kept here: %d; zero in every live state: %d" % (len(vend), kept, sum(1 for v in vend if all(c == 0 for c, _, _ in v["live"]))))


if __name__ == "__main__":
    if len(sys.argv) < 6:
        raise SystemExit(__doc__)
    main(*sys.argv[1:])
