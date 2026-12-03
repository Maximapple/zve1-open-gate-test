"""Run o19.so (apply) and o20.so (put back) of ftpinhibit4_zv_v1 in Unicorn against a simulated camera process, and prove what they do.
Offline; nothing is sent anywhere. Reuses the simulated process of emu_ftpscreens.py (the real 2.02 appFw.so at the load base the camera reported, the camera's own
/proc/self/maps, /dev/mem for the av-cam.bin guards, /proc/self/mem with pwrite64 only inside mapped pages). The inhibit counters (.bss, anonymous mapping) start with the
values the live dump holds.

  python -B emu_ftpinhibit4.py o19.so o20.so ZVE1_APPFW AV_CAM_BIN LIVE_DUMPX_RESULT CAMERA_MAPS EXPECTED_MP_HEADER

Checks: apply writes exactly the 42 pure FTP/server/FTPES/SFTP counters (4 bytes each, live value - 1) and nothing else (leaving ID 23097 and ID 16620 untouched);
re-apply, put back and put back at stock; refusal when any counter holds neither its live value nor value - 1, when a code guard differs, when the mapping is not the
anonymous read-write mapping that directly follows appFw.so's data mapping; rollback at every write index (write fails / write accepted but not seen) for apply and put back.
"""
import hashlib
import multiprocessing as mp
import re
import struct
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import emu_ftpscreens as E          # noqa: E402

COUNTERS = 0x7DF7C10
DATA_LO, DATA_HI = 0x7DF7000, 0x7E12000
E.CLASS_LO, E.CLASS_HI = DATA_LO, DATA_HI
E.CODE_PAGES = [0x0, 0x1914000, 0x2515000, 0x2516000]
BASE, PAGE = E.BASE, E.PAGE
G = {}


def parse_header(text):
    ld = re.search(r"static const struct mp_site mp_ld\[\] = \{[^\n]*\n(.*?)\n\};", text, re.S).group(1)
    lm = re.search(r"static const struct mp_site mp_lm\[\] = \{[^\n]*\n(.*?)\n\};", text, re.S).group(1)
    pat = re.compile(r"\{ (0x[0-9a-f]+), (\d+), (\d), \{ ([^}]*) \}, \{ ([^}]*) \} \}")
    mk = lambda m: (int(m.group(1), 16), int(m.group(2)), int(m.group(3)), bytes(int(x, 16) for x in m.group(4).split(","))[:int(m.group(2))], bytes(int(x, 16) for x in m.group(5).split(","))[:int(m.group(2))])
    return [mk(m) for m in pat.finditer(ld)], [mk(m) for m in pat.finditer(lm)]


def run(lib, **kw):
    maps = kw.pop("maps_text", None)
    patch = dict(G["live"])
    patch.update(kw.pop("patch", None) or {})
    return E.Run(lib, G["img"], G["avm"], G["maps"], patch=patch, maps_text=maps, **kw).go()


def refusal_case(arg):
    """arg: ('c', va, new bytes) a counter changed, ('g', va, xor) a code byte flipped -> (label, ok)"""
    kind, va, v = arg
    if kind == "c":
        rr = run(G["lib19"], patch={va: v})
        exp = bytearray(G["live_range"])
        exp[va - DATA_LO:va - DATA_LO + 4] = v
    else:
        rr = run(G["lib19"], patch={va: bytes([G["z"][va] ^ v])})
        exp = bytearray(G["live_range"])
    ok = E.outcome(rr.text) == "refused" and not rr.writes and not rr.bad and rr.class_bytes() == bytes(exp)
    return (kind, hex(va), v), ok


def roll_case(arg):
    which, n, mode = arg
    lib = G["lib19"] if which == "apply" else G["lib20"]
    start = {} if which == "apply" else G["applied_patch"]
    rr = run(lib, patch=start, **({"fail_write": n} if mode == "fail" else {"unseen_write": n}))
    want = G["live_range"] if which == "apply" else G["applied_range"]
    return arg, E.outcome(rr.text) == "rolled back" and rr.class_bytes() == want and not rr.bad


def main():
    lib19, lib20, zve1, avp, dump, maps_file, header = sys.argv[1:8]
    z, av = Path(zve1).read_bytes(), Path(avp).read_bytes()
    assert hashlib.sha256(z).hexdigest() == "88146fa5f5844b45de9f20ab5f1750aa6e821e10658af37f88ce7d4d76a833f8"
    ld, lm = parse_header(Path(header).read_text(encoding="utf8"))
    rng, live_base = [], None
    for line in Path(dump).read_text(errors="replace").splitlines():
        if line.strip().startswith("appfw base"):
            live_base = int(line.split()[2], 16)
        if line.startswith("appdata inhibit_counters"):
            p = line.split()
            rng.append((int(p[2], 16), bytes.fromhex(p[3])))
    assert live_base == BASE
    rng.sort()
    cnt = bytearray(rng[-1][0] + len(rng[-1][1]) - rng[0][0])
    for va, b in rng:
        cnt[va - rng[0][0]:va - rng[0][0] + len(b)] = b
    assert rng[0][0] == COUNTERS
    G.update(lib19=lib19, lib20=lib20, z=z, av=av, img=E.Image(z), avm=E.Av(av), maps=Path(maps_file).read_text(), live={COUNTERS: bytes(cnt)})
    ok = [0, 0]

    def check(cond, text):
        ok[0 if cond else 1] += 1
        print(("PASS  " if cond else "FAIL  ") + text, flush=True)

    sites = [(va, st, ch) for va, n, kind, st, ch in ld]
    site_set = {va for va, _, _ in sites}
    N = len(sites)
    check(N == 42 and all(n == 4 and k == 4 for _, n, k, *_ in ld), "design: %d sites of 4 bytes, all kind 4 (anonymous .bss words)" % N)
    check(0x7E0E4F4 not in site_set and 0x7E07FC0 not in site_set, "design: rule-held ID 23097 (0x7e0e4f4) and unrelated ID 16620 (0x7e07fc0) excluded")
    check(all(bytes(cnt[va - COUNTERS:va - COUNTERS + 4]) == st and struct.unpack("<I", st)[0] >= 1 and struct.unpack("<I", ch)[0] == struct.unpack("<I", st)[0] - 1 for va, st, ch in sites),
          "model: every site's stock bytes equal the live dump, its target is the live counter minus 1")
    base_run = E.Run(lib19, G["img"], G["avm"], G["maps"], patch=dict(G["live"]))
    G["live_range"] = live_range = base_run.class_bytes()
    check(live_range[COUNTERS - DATA_LO:COUNTERS - DATA_LO + len(cnt)] == bytes(cnt), "simulated memory holds the live counters before any library runs")
    applied = bytearray(live_range)
    for va, old, new in sites:
        applied[va - DATA_LO:va - DATA_LO + 4] = new
    G["applied_range"] = bytes(applied)
    G["applied_patch"] = {va: new for va, old, new in sites}

    r = run(lib19)
    check(not r.bad and E.outcome(r.text) == "done" and "DONE: every site holds the target bytes (apply)" in r.text, "apply: DONE, no forbidden system call, no fault %s" % (r.bad[:2] if r.bad else ""))
    check(r.class_bytes() == bytes(applied), "apply: the range equals the live range with exactly the 42 counters minus 1 (bit exact, %d bytes compared)" % len(live_range))
    check(len(r.writes) == N and all(w[1] == 4 for w in r.writes) and sorted((w[0], w[2]) for w in r.writes) == sorted((va, new) for va, old, new in sites), "apply: exactly one pwrite64 of 4 bytes per site, at the sites, with the new values")
    check(not [w for w in r.writes if w[0] not in site_set], "apply: no write outside the sites")
    r2 = run(lib19, patch=G["applied_patch"])
    check(E.outcome(r2.text) == "nothing to do" and not r2.writes and r2.class_bytes() == bytes(applied), "re-apply: NOTHING TO DO, no write")
    r3 = run(lib20, patch=G["applied_patch"])
    check(E.outcome(r3.text) == "done" and "(put back)" in r3.text and r3.class_bytes() == live_range and not r3.bad, "put back after apply: DONE, the range equals the live range bit for bit")
    check(sorted((w[0], w[2]) for w in r3.writes) == sorted((va, old) for va, old, new in sites), "put back: exactly one pwrite64 per site, with the old values")
    r4 = run(lib20)
    check(E.outcome(r4.text) == "nothing to do" and not r4.writes and r4.class_bytes() == live_range, "put back at live state: NOTHING TO DO, no write")
    r5 = run(lib19, result_exists=True)
    check(not r5.writes and r5.class_bytes() == live_range and not r5.result, "result file already present: nothing written")
    first = sites[0]
    rm = run(lib19, patch={first[0]: first[2]})
    check(E.outcome(rm.text) == "done" and len(rm.writes) == N - 1 and rm.class_bytes() == bytes(applied), "one counter already at its target: the others are written, DONE")

    # refusals (parallel): each counter holds something that is neither value; each code guard byte differs
    cases = []
    for va, st, ch in sites:
        o = struct.unpack("<I", st)[0]
        cases.append(("c", va, struct.pack("<I", o + 1)))
        cases.append(("c", va, struct.pack("<I", o + 7 if o + 7 != o - 1 else 0)))
    for va, n, kind, st, ch in lm:
        for j in range(n):
            cases.append(("g", va + j, 0x01))
    with mp.get_context("fork").Pool() as pool:
        res = pool.map(refusal_case, cases, chunksize=4)
    bad = [c for c, good in res if not good]
    check(not bad, "refusal: %d cases (a counter that holds neither value: 2 per site; every byte of the %d code guards flipped) are all refused with no write and the memory unchanged %s" % (len(cases), sum(n for _, n, *_ in lm), bad[:3]))

    # the mapping checks of kind 4
    maps = G["maps"]
    lines = maps.splitlines()
    anon = next(i for i, l in enumerate(lines) if "/appFw.so" not in l and l.startswith("7f66b7d000-"))
    variants = {
        "the anonymous mapping is read-only": lambda L: L.__setitem__(anon, L[anon].replace("rw-p", "r--p")),
        "the anonymous mapping is shared": lambda L: L.__setitem__(anon, L[anon].replace("rw-p", "rw-s")),
        "the mapping has a name": lambda L: L.__setitem__(anon, L[anon].rstrip() + "                       [heap]"),
        "the mapping has a path": lambda L: L.__setitem__(anon, L[anon].rstrip() + "                       /usr/lib/libx.so"),
        "the mapping has a file offset": lambda L: L.__setitem__(anon, L[anon].replace(" 00000000 ", " 00001000 ")),
        "a gap between the data mapping and the anonymous mapping": lambda L: L.__setitem__(anon, L[anon].replace("7f66b7d000-", "7f66b7e000-")),
        "the anonymous mapping ends before the sites": lambda L: L.__setitem__(anon, re.sub(r"-7f6a2db000", "-7f68a40000", L[anon])),
        "no anonymous mapping follows": lambda L: L.pop(anon),
        "the data mapping of appFw.so is read-only": lambda L: L.__setitem__(anon - 1, L[anon - 1].replace("rw-p", "r--p")),
    }
    for label, f in variants.items():
        L = list(lines)
        f(L)
        rr = run(lib19, maps_text="\n".join(L) + "\n")
        check(E.outcome(rr.text) == "refused" and not rr.writes and rr.class_bytes() == live_range and "anonymous read-write mapping" in rr.text, "refusal: %s" % label)
    rr = run(lib19, maps_text="\n".join(l for l in lines if "/appFw.so" not in l) + "\n")
    check(not rr.writes and rr.class_bytes() == live_range and "not in this process's list of mappings" in rr.text, "refusal: appFw.so is not mapped in the process")

    # rollback at every write index
    jobs = [(w, n, m) for w in ("apply", "put") for n in range(1, N + 1) for m in ("fail", "unseen")]
    with mp.get_context("fork").Pool() as pool:
        res = pool.map(roll_case, jobs, chunksize=4)
    bad = [a for a, good in res if not good]
    check(not bad, "rollback: %d cases (apply and put back, every write fails or is accepted but not seen): every run ends NOT DONE with the range back to its start bit for bit %s" % (len(jobs), bad[:3]))
    allw = {w[0] for rr in (r, r3) for w in rr.writes}
    check(allw <= site_set, "every pwrite64 of apply and put back lies on a site")
    print("\n%d passed, %d failed" % tuple(ok))
    sys.exit(1 if ok[1] else 0)


if __name__ == "__main__":
    main()
