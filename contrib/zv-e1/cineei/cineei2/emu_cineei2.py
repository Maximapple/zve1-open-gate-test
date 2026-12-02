r"""Emulation of the three libraries of the rewritten Cine EI step (zv_cineei2.c, levels 40 check / 41 apply / 42 put back) in Unicorn against the simulated appFw.so process of
contrib/zv-e1/dsq/builder/emu_pb_zv.py (the real 2.02 file at the real load base 0x7f60c49000, the camera's own maps list, every relocation applied, /proc/self/mem as pread64 / pwrite64
inside mapped ranges only). Offline; nothing is sent anywhere.

  python -I emu_cineei2.py LIB40 LIB41 LIB42 APPFW_SO MAPS_FILE [HEADER_H] [DESIGN_JSON]

What is proved (each line printed PASS / FAIL):
  * only the system calls the kit's libraries make (openat, close, read, write, pread64, pwrite64, geteuid); level 40 opens /proc/self/mem read-only and writes nothing;
  * apply on stock: DONE; every byte written lies on a site; the memory afterwards equals the design byte for byte (an INDEPENDENT Python model of the 12 groups, the undo record and
    its checksum); the writes come in the order code area, predicates, menu bytes, counters, cell bytes, undo record, the instruction words (6 since the pu_clamp fix) LAST;
  * apply again: NOTHING TO DO, no write; put back: DONE and the process equals the starting process bit for bit (also with counters at 0 / 1 / 2 / 3, cell bytes that were already 1,
    and a Log Shooting value of 3 and a persistent-unit value of 2 that put back clamps to 1 - the only bytes that differ from the start by design);
  * REFUSALS write nothing: every guard window (28), every hook word, menu byte, predicate pointer, every 7th code-area byte, a counter of 9, a cell byte of 2, a non-empty undo area;
    put back refuses a missing / damaged undo record and a changed hook word;
  * a write that FAILS or is ACCEPTED BUT NOT SEEN at EVERY position of apply and of put back ends "NOT DONE ... put back" with the whole process equal to the state before the run
    (and no instruction word live); a write that is cut short (half written, then the rest) still ends DONE; two failures (the second in the restore) end "UNDO INCOMPLETE" with every
    other byte restored and the not-restored ones named;
  * a result file that already exists: the library does nothing at all; no appFw.so mapping, two mappings, /proc/self/mem not openable: nothing is written.
Not proved: that the camera behaves; what the 12 clamp islands do when they run (their code is only compared byte for byte).
"""
import hashlib
import json
import re
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "dsq/builder"))
sys.dont_write_bytecode = True
import emu_pb_zv as E  # noqa: E402

ZV_SHA = "88146fa5f5844b45de9f20ab5f1750aa6e821e10658af37f88ce7d4d76a833f8"
BASE = E.BASE
UNDO_MAGIC, UNDO_BYTES, UNDO_MASK_AT = 0x32454943, 96, 32


class S(set):
    """A set that compares equal to every number in it: Run compares its write counter with fail_write / unseen_write / short_write."""
    __hash__ = None

    def __eq__(self, o):
        return o in self


def parse(h):
    d = {}
    byt = lambda s: bytes(int(x, 16) for x in re.findall(r"0x([0-9a-fA-F]{2})", s))
    for nm in ("stock", "patch"):
        d["cave_" + nm] = byt(re.search(r"ci_cave_%s\[CI_CAVE_SIZE\] = \{(.*?)\n\};" % nm, h, re.S).group(1))
    blk = lambda n: re.search(r"%s\[\w+\] = \{(.*?)\n\};" % n, h, re.S).group(1)
    x = lambda s: int(s, 16)
    d["hooks"] = [(x(a), x(b), x(c)) for a, b, c in re.findall(r"\{ 0x([0-9a-f]+), 0x([0-9a-f]+)u, 0x([0-9a-f]+)u \}", blk("ci_hooks"))]
    d["ui"] = [(x(a), int(b), int(c)) for a, b, c in re.findall(r"\{ 0x([0-9a-f]+), (\d+), (\d+) \}", blk("ci_ui"))]
    d["preds"] = [(x(a), x(b), x(c)) for a, b, c in re.findall(r"\{ 0x([0-9a-f]+), 0x([0-9a-f]+), 0x([0-9a-f]+) \}", blk("ci_preds"))]
    d["ctrs"] = [(x(a), int(b)) for a, b in re.findall(r"\{ 0x([0-9a-f]+), (\d+) \}", blk("ci_ctrs"))]
    d["spans"] = [(x(a), int(b), int(c)) for a, b, c in re.findall(r"\{ 0x([0-9a-f]+), (\d+), (\d+) \}", blk("ci_spans"))]
    d["guards"] = [(x(a), int(b), byt(c)[:int(b)]) for a, b, c in re.findall(r"\{ 0x([0-9a-f]+), (\d+), \{ ([^}]*) \}", blk("ci_guards"))]
    for k in ("CAVE_VA", "UNDO_VA", "RAM_LOG_VA", "PU_PTR_VA", "RX_END", "CTR_MAX_OLD", "UNDO_SIZE"):
        d[k] = int(re.search(r"#define CI_%s (0x[0-9a-f]+|\d+)u" % k, h).group(1), 0)
    assert (len(d["hooks"]), len(d["ui"]), len(d["preds"]), len(d["spans"])) == (6, 60, 6, 7)
    return d


def undo_sum(b):
    s = 0x5A5AA5A5
    for i in range(UNDO_BYTES):
        if i < 28 or i >= UNDO_MASK_AT:
            s = (((s << 5) | (s >> 27)) & 0xFFFFFFFF) ^ b[i] ^ ((i * 2654435761) & 0xFFFFFFFF)
    return s


def main(l40, l41, l42, appfw_path, maps_path, header=None, design=None):
    z = Path(appfw_path).read_bytes()
    assert hashlib.sha256(z).hexdigest() == ZV_SHA, "not the ZV-E1 2.02 appFw.so"
    d = parse(Path(header or HERE / "expected_ci_cineei2_zv_v1.h").read_text(encoding="utf8"))
    ev = json.loads(Path(design or HERE / "cineei2_zv_v1.json").read_text(encoding="utf8"))
    maps = Path(maps_path).read_text()
    nctr, nflag = len(d["ctrs"]), sum(n for _, n, _ in d["spans"])
    NH = len(d["hooks"])                                          # instruction words written last / restored first (6 since the pu_clamp fix, 12 before)
    _fa = UNDO_MASK_AT + ((((nctr + 7) // 8) + 15) // 16) * 16
    globals().update(UNDO_FLAG_AT=_fa, UNDO_BYTES=_fa + ((((nflag + 7) // 8) + 15) // 16) * 16)       # the helper's own layout rule
    E.TREES.clear()
    base = E.Process(z, maps, {"trees": []})
    ok = [0, 0]

    def check(c, t):
        ok[0 if c else 1] += 1
        print(("PASS  " if c else "FAIL  ") + t, flush=True)

    def setb(p, va, b):
        assert p.write(BASE + va, bytes(b)), hex(va)
    typical = {c["id"]: c["live_counter_rules_rules_with_kind1"][0][0] for c in ev["counters_lowered"]}
    for a_, n_, _ in d["spans"]:
        setb(base, a_, [1] * n_)                                       # stock: the item / choice 'unavailable' bytes of the two Cine EI choices read 1 (non-zero = greyed)
    for va, i in d["ctrs"]:
        setb(base, va, struct.pack("<I", typical[i]))                 # the live counters of this camera: 2 on the five parameters, 1 on the value ids
    rd = lambda p, va, n: p.read(BASE + va, n)
    snap = lambda p: {pa: bytes(x) for pa, x in p.pages.items()}

    def diff(a, b):
        out = set()
        for pa in set(a) | set(b):
            x, y = a.get(pa, bytes(E.PAGE)), b.get(pa, bytes(E.PAGE))
            if x != y:
                out |= {pa + k for k in range(E.PAGE) if x[k] != y[k]}
        return out

    def run(lib, p, **kw):
        for k in ("fail_write", "unseen_write", "short_write"):
            if isinstance(kw.get(k), (set, list, tuple)):
                kw[k] = S(kw[k])
        r = E.Run(lib, p, **kw).go()
        assert not r.bad, r.bad
        return r

    sites = {}                                                     # kind -> list of (va, n)
    sites["cave"] = [(d["CAVE_VA"] + 16 * u, 16) for u in range(23)]
    sites["pred"] = [(a, 8) for a, _, _ in d["preds"]]
    sites["ui"] = [(a, 1) for a, _, _ in d["ui"]]
    sites["ctr"] = [(a, 4) for a, _ in d["ctrs"]]
    sites["flag"] = [(a + j, 1) for a, n, _ in d["spans"] for j in range(n)]
    sites["undo"] = [(d["UNDO_VA"] + 16 * u, 16) for u in range(UNDO_BYTES // 16)]
    sites["hook"] = [(a, 4) for a, _, _ in d["hooks"]]
    sites["clamp"] = [(d["RAM_LOG_VA"], 4)]
    kind_of = {}
    for k, l in sites.items():
        for a, n in l:
            for j in range(n):
                kind_of[BASE + a + j] = k
    on_site = lambda a, n: all((a + j) in kind_of for j in range(n))
    stock_t = lambda p: {kind: [bytes(rd(p, a, n)) for a, n in l] for kind, l in sites.items()}

    # ---- the stock model
    check(rd(base, d["CAVE_VA"], 368) == d["cave_stock"] and all(rd(base, a, 4) == struct.pack("<I", o) for a, o, _ in d["hooks"]) and all(rd(base, a, 1) == bytes([o]) for a, o, _ in d["ui"])
          and all(rd(base, a, 8) == struct.pack("<Q", BASE + o) for a, o, _ in d["preds"]) and all(rd(base, a, n) == g for a, n, g in d["guards"]),
          "model: the stock process equals the header's stock values (code area, 12 hook words, 60 menu bytes, %d predicate pointers, %d guard windows)" % (len(d["preds"]), len(d["guards"])))
    check(all(rd(base, a, n) == bytes([1]) * n for a, n, _ in d["spans"]) and rd(base, d["UNDO_VA"], 256) == bytes(256), "model: the %d cell bytes are 1 (greyed) and the undo area is 0" % nflag)

    def model_apply(p, ram_log=0):
        """An independent model of what apply must leave: returns the expected process."""
        m = p.clone()
        setb(m, d["CAVE_VA"], d["cave_patch"])
        for a, _, n in d["hooks"]:
            setb(m, a, struct.pack("<I", n))
        for a, _, n in d["ui"]:
            setb(m, a, [n])
        for a, _, n in d["preds"]:
            setb(m, a, struct.pack("<Q", BASE + n))
        cm, fm = bytearray(16), bytearray(48)
        for i, (a, _) in enumerate(d["ctrs"]):
            v = struct.unpack("<I", rd(p, a, 4))[0]
            if 1 <= v <= d["CTR_MAX_OLD"]:
                setb(m, a, struct.pack("<I", v - 1))
                cm[i >> 3] |= 1 << (i & 7)
        for a, n, bb in d["spans"]:
            for j in range(n):
                if rd(p, a + j, 1)[0] == 1:
                    setb(m, a + j, [0])
                    fm[(bb + j) >> 3] |= 1 << ((bb + j) & 7)
        rec = bytearray(256)
        struct.pack_into("<IIIIII", rec, 0, UNDO_MAGIC, 1, 1, ram_log, nctr, nflag)
        rec[UNDO_MASK_AT:UNDO_MASK_AT + 10] = cm[:10]
        rec[UNDO_FLAG_AT:UNDO_FLAG_AT + (nflag + 7) // 8] = fm[:(nflag + 7) // 8]
        struct.pack_into("<I", rec, 28, undo_sum(rec))
        setb(m, d["UNDO_VA"], rec)
        return m

    # ---- level 40
    s0 = snap(base)
    p = base.clone()
    r = run(l40, p)
    check(not r.writes and not diff(s0, snap(p)) and r.opened_mem_flags == 0 and "verdict: READY" in r.text and r.text.startswith("readcheck 1 level 40\n") and "== done" in r.text.splitlines()[-1],
          "level 40 on stock: opens /proc/self/mem read-only, writes nothing, verdict READY, the kit's header and '== done' line")
    check(set(n for n, *_ in r.log) <= {"openat", "close", "read", "write", "pread64", "pwrite64", "syscall_175"}, "level 40: only the system calls the kit's libraries make")

    # ---- level 41 on stock
    p = base.clone()
    r = run(l41, p)
    exp = model_apply(base)
    after = snap(p)
    changed = diff(s0, after)
    written = set()
    for a, n, _ in r.writes:
        written |= set(range(a, a + n))
    n_low = sum(1 for _, i in d["ctrs"] if 1 <= typical[i] <= d["CTR_MAX_OLD"])
    n_apply = len(r.writes)
    check("DONE: every site holds the target bytes (apply)" in r.text and written <= set(kind_of) and changed <= set(kind_of),
          "level 41 on stock: DONE; every byte written (%d writes) and every byte changed lies on a site" % n_apply)
    check(not diff(snap(exp), after), "level 41: the memory afterwards equals the independent model of the design byte for byte (%d bytes changed)" % len(changed))
    check(n_apply == 23 + len(d["preds"]) + 60 + n_low + nflag + UNDO_BYTES // 16 + NH, "level 41: %d writes = 23 code units + %d predicates + 60 menu bytes + %d counters + %d cell bytes + %d undo units + %d words" % (n_apply, len(d["preds"]), n_low, nflag, UNDO_BYTES // 16, NH))
    rank = {"cave": 0, "pred": 1, "ui": 2, "ctr": 3, "flag": 4, "undo": 5, "hook": 6}
    ranks = [rank[kind_of[a]] for a, _, _ in r.writes]
    check(ranks == sorted(ranks) and ranks[-NH:] == [6] * NH and ranks.count(6) == NH, "level 41: the order is code area, predicates, menu bytes, counters, cell bytes, undo record, and the %d instruction words LAST" % NH)
    undo_writes = [a - BASE for a, _, _ in r.writes if kind_of[a] == "undo"]
    check(undo_writes[-1] == d["UNDO_VA"] and sorted(undo_writes[:-1]) == undo_writes[:-1], "level 41: the undo unit with the magic is written last of the record (a cut-short record is not valid)")
    r1 = run(l40, p)
    check("verdict: APPLIED" in r1.text and not r1.writes, "level 40 after apply: APPLIED")
    r2 = run(l41, p)
    check("NOTHING TO DO" in r2.text and not r2.writes and not diff(after, snap(p)), "level 41 again: NOTHING TO DO, nothing written")
    r3 = run(l42, p)
    check("DONE: every site holds the target bytes (put back)" in r3.text and not diff(s0, snap(p)), "level 42: DONE, the process equals the starting process bit for bit (%d writes)" % len(r3.writes))
    n_put = len(r3.writes)
    r4 = run(l42, p)
    check("NOTHING TO DO" in r4.text and not r4.writes, "level 42 again: NOTHING TO DO, nothing written")
    order = [kind_of[a] for a, _, _ in r3.writes]
    rank2 = {"clamp": 0, "hook": 1, "flag": 2, "ctr": 3, "ui": 4, "pred": 4, "cave": 5, "undo": 6}
    check([rank2[k] for k in order] == sorted(rank2[k] for k in order) and order[:NH] == ["hook"] * NH, "level 42: the order is the %d instruction words FIRST, cell bytes, counters, menu bytes / predicates, code area, undo record" % NH)

    # ---- another live state: counters 0 / 1 / 2 / 3, some cell bytes already 0
    q = base.clone()
    for k, (a, i) in enumerate(d["ctrs"]):
        setb(q, a, struct.pack("<I", (0, 1, 2, 3)[k % 4]))
    pre1 = set()
    for a, n, bb in d["spans"][::3]:
        setb(q, a, [0])
        pre1.add(a)
    sq = snap(q)
    r = run(l41, q)
    qm = base.clone()
    qm.pages = {pa: bytearray(x) for pa, x in sq.items()}
    exp = model_apply(qm)
    check("DONE: every site holds the target bytes (apply)" in r.text and not diff(snap(exp), snap(q)),
          "level 41 with counters 0 / 1 / 2 / 3 and %d cell spans already partly 0: DONE and equal to the model (0 stays 0, 1..3 go down by one, a cell byte that was 0 is not touched)" % len(pre1))
    r = run(l42, q)
    check("DONE: every site holds the target bytes (put back)" in r.text and not diff(sq, snap(q)), "level 42 there: the process equals the one before apply bit for bit (the cell bytes that were already 0 stay 0)")

    # ---- put back clamps Log Shooting and the persistent unit
    q = base.clone()
    sq = snap(q)
    run(l41, q)
    setb(q, d["RAM_LOG_VA"], struct.pack("<I", 3))
    anon = q.mmap(0x1000, 3)
    q.write(anon + 8, struct.pack("<I", 2))
    setb(q, d["PU_PTR_VA"], struct.pack("<Q", anon + 8))
    sa = snap(q)
    r = run(l42, q)
    dd = diff(sq, snap(q))
    want = {BASE + d["RAM_LOG_VA"] + j for j in range(4)} | {BASE + d["PU_PTR_VA"] + j for j in range(8)} | {anon + 8 + j for j in range(4)}
    check("DONE: every site holds the target bytes (put back)" in r.text and rd(q, d["RAM_LOG_VA"], 4) == struct.pack("<I", 1) and q.read(anon + 8, 4) == struct.pack("<I", 1)
          and dd <= want | {anon + 8 + j for j in range(4)}, "level 42 with Log Shooting 3 and the persistent unit at 2: both are clamped to 1, everything else is back bit for bit")

    # ---- refusals
    stock_snap = snap(base)

    def refuses(lib, p, what):
        s = snap(p)
        r = run(lib, p)
        good = not r.writes and not diff(s, snap(p)) and ("nothing is written" in r.text) and "DONE" not in r.text
        if not good:
            print("   refusal failed:", what, r.text[-300:].replace("\n", " | "))
        return good
    bad = 0
    for a, n, g in d["guards"]:
        pp = base.clone()
        setb(pp, a, [g[0] ^ 1])
        bad += not refuses(l41, pp, "guard %x" % a)
    check(bad == 0, "guards: one flipped byte in any of the %d guard windows -> apply refuses, nothing written" % len(d["guards"]))
    cases = []
    for a, o, _ in d["hooks"]:
        cases.append(("hook %x" % a, a, struct.pack("<I", o ^ 0x100)))
    for a, o, _ in d["ui"]:
        cases.append(("ui %x" % a, a, bytes([5])))
    for a, o, _ in d["preds"]:
        cases.append(("pred %x" % a, a, struct.pack("<Q", BASE + o + 8)))
    for k in range(0, 368, 7):
        cases.append(("cave %d" % k, d["CAVE_VA"] + k, bytes([d["cave_stock"][k] ^ 0x55])))
    cases += [("counter 9", d["ctrs"][0][0], struct.pack("<I", 9)), ("counter 4", d["ctrs"][30][0], struct.pack("<I", 4)), ("cell byte 2", d["spans"][1][0], bytes([2])), ("undo byte", d["UNDO_VA"] + 77, bytes([1])),
              ("undo magic only", d["UNDO_VA"], struct.pack("<I", UNDO_MAGIC))]
    bad = 0
    for what, a, b in cases:
        pp = base.clone()
        setb(pp, a, b)
        bad += not refuses(l41, pp, what)
    check(bad == 0, "sites: one changed hook word / menu byte / predicate pointer / code-area byte (every 7th), a counter of 9 or 4, a cell byte of 2, a non-empty undo area -> apply refuses, nothing written (%d cases)" % len(cases))
    pp = base.clone()
    setb(pp, d["CAVE_VA"] + 3, [d["cave_stock"][3] ^ 1])
    r = run(l40, pp)
    check("verdict: NOT READY" in r.text and not r.writes, "level 40 with a changed byte: NOT READY, nothing written")
    applied = base.clone()
    run(l41, applied)
    bad = 0
    for what, a, b in [("hook word", d["hooks"][3][0], struct.pack("<I", 0x12345678)), ("undo checksum", d["UNDO_VA"] + 28, bytes([1])), ("undo cleared", d["UNDO_VA"], bytes(16)),
                       ("counter 7", d["ctrs"][0][0], struct.pack("<I", 7)), ("cell byte 5", d["spans"][0][0], bytes([5])), ("pred", d["preds"][0][0], struct.pack("<Q", BASE + 0x1234))]:
        pp = applied.clone()
        setb(pp, a, b)
        bad += not refuses(l42, pp, what)
    check(bad == 0, "level 42 refuses (nothing written) on a changed hook word, a damaged or missing undo record, a counter of 7, a cell byte of 5, a foreign predicate pointer")
    pp = base.clone()
    sp_ = snap(pp)
    r = run(l41, pp, result_exists=True)
    check(not r.writes and not r.result and not diff(sp_, snap(pp)), "a result file that already exists: the library does nothing at all (no write, no output)")
    nomap = "\n".join(ln for ln in maps.splitlines() if "appFw.so" not in ln) + "\n"
    r = run(l41, base.clone(), maps_override=nomap)
    check(not r.writes and "nothing is written" in r.text, "no appFw.so mapping in /proc/self/maps: nothing written")
    two = maps.rstrip("\n") + "\n" + next(ln for ln in maps.splitlines() if "appFw.so" in ln and " r-xp 00000000" in ln) + "\n"
    r = run(l41, base.clone(), maps_override=two)
    check(not r.writes and "nothing is written" in r.text, "two r-xp mappings of appFw.so at offset 0: nothing written")
    r = run(l41, base.clone(), fail_mem_open=True)
    check(not r.writes and "nothing is written" in r.text, "/proc/self/mem cannot be opened: nothing written")

    # ---- a write that fails, is not seen, or is cut short, at EVERY position
    def inject(lib, start, n, label, ranks_fn=None):
        bad = []
        for how in ("fail_write", "unseen_write"):
            for k in range(1, n + 1):
                pp = start.clone()
                s = snap(pp)
                rr = run(lib, pp, **{how: {k}})
                left = diff(s, snap(pp))
                if "NOT DONE: a step failed; every site this run touched was put back" not in rr.text or left or "DONE: every" in rr.text:
                    bad.append((how, k, len(left), rr.text[-160:].replace("\n", " | ")))
        return bad
    bad = inject(l41, base, n_apply, "apply")
    check(not bad, "apply: a write that FAILS or is ACCEPTED BUT NOT SEEN at each of its %d positions (%d runs) -> NOT DONE, the whole process equal to the state before the run%s" % (n_apply, 2 * n_apply, ("  " + str(bad[:2])) if bad else ""))
    hookfree = True
    for k in range(1, n_apply + 1):                                     # no instruction word may stay live after a failed apply
        pp = base.clone()
        run(l41, pp, fail_write={k})
        hookfree &= all(rd(pp, a, 4) == struct.pack("<I", o) for a, o, _ in d["hooks"])
    check(hookfree, "apply: after a failure at any position all %d instruction words are the stock words" % NH)
    bad = inject(l42, applied, n_put, "put back")
    check(not bad, "put back: a write that FAILS or is ACCEPTED BUT NOT SEEN at each of its %d positions (%d runs) -> NOT DONE, the process equal to the applied state%s" % (n_put, 2 * n_put, ("  " + str(bad[:2])) if bad else ""))
    bad, exp0, multi = [], snap(model_apply(base)), 0
    sizes = [n for _, n, _ in run(l41, base.clone()).writes]
    for k in range(1, n_apply + 1):
        if sizes[k - 1] < 2:
            continue                                                    # a one-byte write cannot be cut short
        multi += 1
        pp = base.clone()
        rr = run(l41, pp, short_write={k})
        if "DONE: every site holds the target bytes (apply)" not in rr.text or diff(exp0, snap(pp)):
            bad.append(k)
    check(not bad, "apply: a write of 4..16 bytes that is cut short (half written, the rest by the next call) at each of %d positions still ends DONE with the designed memory%s" % (multi, ("  " + str(bad[:5])) if bad else ""))
    # two failures: the second in the restore
    incomplete = []
    for k in list(range(2, n_apply + 1, max(1, n_apply // 40))):
        pp = base.clone()
        s = snap(pp)
        rr = run(l41, pp, fail_write={k, k + 1})
        left = diff(s, snap(pp))
        named = {int(m, 16) for m in re.findall(r"!! undo (0x[0-9a-f]+): NOT put back", rr.text)}
        covered = all(any(BASE + v <= a < BASE + v + 16 for v in named) for a in left)
        if not ("UNDO INCOMPLETE" in rr.text and named and covered):
            incomplete.append((k, rr.text[-120:].replace("\n", " | ")))
    check(not incomplete, "apply with a second failure in the restore (every ~%d-th position): UNDO INCOMPLETE, the not-restored addresses are named, every other byte is restored%s" % (max(1, n_apply // 40), ("  " + str(incomplete[:2])) if incomplete else ""))
    incomplete = []
    for k in list(range(2, n_put + 1, max(1, n_put // 30))):
        pp = applied.clone()
        s = snap(pp)
        rr = run(l42, pp, fail_write={k, k + 1})
        left = diff(s, snap(pp))
        named = {int(m, 16) for m in re.findall(r"!! undo (0x[0-9a-f]+): NOT put back", rr.text)}
        covered = all(any(BASE + v <= a < BASE + v + 16 for v in named) for a in left)
        if not ("UNDO INCOMPLETE" in rr.text and named and covered):
            incomplete.append((k, rr.text[-120:].replace("\n", " | ")))
    check(not incomplete, "put back with a second failure in the restore: UNDO INCOMPLETE, named, every other byte restored%s" % (("  " + str(incomplete[:2])) if incomplete else ""))
    check(all(on_site(a, n) for a, n, _ in r3.writes), "every write of level 42 lies on a site")
    print("\n%d passed, %d failed" % tuple(ok))
    return ok[1]


if __name__ == "__main__":
    if len(sys.argv) < 6:
        raise SystemExit(__doc__)
    raise SystemExit(1 if main(*sys.argv[1:]) else 0)
