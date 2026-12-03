"""Run the apply / put back libraries of ftpbytes_zv_v1 in Unicorn against the simulated camera process of emu_ftpscreens.py (real 2.02 appFw.so, the camera's own maps, /dev/mem guards,
/proc/self/mem with pwrite64 only in mapped pages). The cells start with the values of the live dump (probe dumpi). Offline.

  python -B emu_ftpbytes.py APPLY.so PUTBACK.so ZVE1_APPFW AV_CAM_BIN DUMPI_RESULT CAMERA_MAPS EXPECTED_MP_HEADER
"""
import hashlib, multiprocessing as mp, re, sys
from pathlib import Path
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import emu_ftpscreens as E  # noqa

CELL_LO, CELL_HI = 0x7E42000, 0x821E000
E.CLASS_LO, E.CLASS_HI = CELL_LO, CELL_HI
E.CODE_PAGES = [0x0, 0x1CEB000, 0x28B1000, 0x28B2000]
G = {}


def parse(text):
    pat = re.compile(r"\{ (0x[0-9a-f]+), (\d+), (\d), \{ ([^}]*) \}, \{ ([^}]*) \} \}")
    def blk(name):
        return re.search(r"static const struct mp_site %s\[\] = \{[^\n]*\n(.*?)\n\};" % name, text, re.S).group(1)
    mk = lambda m: (int(m.group(1), 16), int(m.group(2)), int(m.group(3)), bytes(int(x, 16) for x in m.group(4).split(","))[:int(m.group(2))], bytes(int(x, 16) for x in m.group(5).split(","))[:int(m.group(2))])
    return [mk(m) for m in pat.finditer(blk("mp_ld"))], [mk(m) for m in pat.finditer(blk("mp_lm"))]


def run(lib, patch=None, maps_text=None, **kw):
    p = dict(G["live"]); p.update(patch or {})
    return E.Run(lib, G["img"], G["avm"], G["maps"], patch=p, maps_text=maps_text, **kw).go()


def refusal(arg):
    kind, va, v = arg
    rr = run(G["a"], patch={va: v})
    exp = bytearray(G["start"])
    if kind == "c":
        exp[va - CELL_LO] = v[0]
    return arg[:2], E.outcome(rr.text) == "refused" and not rr.writes and not rr.bad and rr.class_bytes() == bytes(exp)


def roll(arg):
    which, n, mode = arg
    lib = G["a"] if which == "apply" else G["p"]
    rr = run(lib, patch={} if which == "apply" else G["applied_patch"], **({"fail_write": n} if mode == "fail" else {"unseen_write": n}))
    want = G["start"] if which == "apply" else G["applied"]
    return arg, E.outcome(rr.text) == "rolled back" and rr.class_bytes() == want and not rr.bad


def main():
    a, p, zve1, avp, dump, maps_file, header = sys.argv[1:8]
    z, av = Path(zve1).read_bytes(), Path(avp).read_bytes()
    assert hashlib.sha256(z).hexdigest() == "88146fa5f5844b45de9f20ab5f1750aa6e821e10658af37f88ce7d4d76a833f8"
    ld, lm = parse(Path(header).read_text(encoding="utf8"))
    ch = []
    for l in Path(dump).read_text(errors="replace").splitlines():
        if l.startswith(("appdata state_cells", "appdata item_b0_state")):
            q = l.split(); ch.append((int(q[2], 16), bytes.fromhex(q[3])))
    ch.sort(); assert ch[0][0] == CELL_LO
    cells = bytearray(ch[-1][0] + len(ch[-1][1]) - CELL_LO)
    for va, b in ch:
        cells[va - CELL_LO:va - CELL_LO + len(b)] = b
    for va, n, k, st, chg in ld:
        cells[va - CELL_LO] = 1
    G.update(a=a, p=p, z=z, av=av, img=E.Image(z), avm=E.Av(av), maps=Path(maps_file).read_text(), live={CELL_LO: bytes(cells)})
    ok = [0, 0]
    def check(c, t):
        ok[0 if c else 1] += 1; print(("PASS  " if c else "FAIL  ") + t, flush=True)
    sites = [(va, st[:1], chg[:1]) for va, n, k, st, chg in ld]
    N = len(sites)
    check(all(n == 1 and k == 4 for _, n, k, *_ in ld), "design: %d single-byte sites, all kind 4" % N)
    check(all(cells[va - CELL_LO] == st[0] == 1 and chg[0] == 0 for va, st, chg in sites), "model: every site's stock byte (1) equals the live state, its target is 0")
    G["start"] = base = E.Run(a, G["img"], G["avm"], G["maps"], patch=dict(G["live"])).class_bytes()
    exp = bytearray(base)
    for va, st, chg in sites:
        exp[va - CELL_LO] = 0
    G["applied"] = bytes(exp); G["applied_patch"] = {va: b"\0" for va, st, chg in sites}
    r = run(a)
    check(not r.bad and E.outcome(r.text) == "done", "apply: DONE, no forbidden call, no fault %s" % (r.bad[:2] if r.bad else ""))
    check(r.class_bytes() == G["applied"], "apply: range equals live range with exactly the %d bytes cleared (bit exact, %d bytes)" % (N, len(base)))
    check(len(r.writes) == N and all(w[1] == 1 for w in r.writes) and sorted((w[0], w[2]) for w in r.writes) == sorted((va, b"\0") for va, _, _ in sites), "apply: exactly one 1-byte pwrite64 per site")
    r2 = run(a, patch=G["applied_patch"])
    check(E.outcome(r2.text) == "nothing to do" and not r2.writes, "re-apply: NOTHING TO DO")
    r3 = run(p, patch=G["applied_patch"])
    check(E.outcome(r3.text) == "done" and r3.class_bytes() == base and len(r3.writes) == N, "put back: DONE, range back to the live range bit for bit")
    r4 = run(p)
    check(E.outcome(r4.text) == "nothing to do" and not r4.writes, "put back at start state: NOTHING TO DO")
    cases = [("c", va, b"\2") for va, _, _ in sites]
    for va, n, k, s, c in lm:
        for j in range(n):
            cases.append(("g", va + j, bytes([z[va + j] ^ 1])))
    with mp.get_context("fork").Pool() as pool:
        res = pool.map(refusal, cases, chunksize=4)
    bad = [c for c, g in res if not g]
    check(not bad, "refusal: %d cases (a cell holding neither 0 nor 1; every code guard byte flipped) all refused, no write, memory unchanged %s" % (len(cases), bad[:3]))
    lines = G["maps"].splitlines()
    anon = next(i for i, l in enumerate(lines) if "/appFw.so" not in l and l.startswith("7f66b7d000-"))
    for label, f in (("anonymous mapping read-only", lambda L: L.__setitem__(anon, L[anon].replace("rw-p", "r--p"))), ("no anonymous mapping", lambda L: L.pop(anon))):
        L = list(lines); f(L)
        rr = run(a, maps_text="\n".join(L) + "\n")
        check(E.outcome(rr.text) == "refused" and not rr.writes and rr.class_bytes() == base, "refusal: %s" % label)
    jobs = [(w, n, m) for w in ("apply", "put") for n in range(1, N + 1) for m in ("fail", "unseen")]
    with mp.get_context("fork").Pool() as pool:
        res = pool.map(roll, jobs, chunksize=4)
    bad = [x for x, g in res if not g]
    check(not bad, "rollback: %d cases (every write fails or is accepted but not seen, apply and put back) all end NOT DONE with the range back to its start %s" % (len(jobs), bad[:3]))
    check({w[0] for w in r.writes} | {w[0] for w in r3.writes} <= {va for va, _, _ in sites}, "every write lies on a site")
    print("\n%d passed, %d failed" % tuple(ok)); sys.exit(1 if ok[1] else 0)


if __name__ == "__main__":
    main()
