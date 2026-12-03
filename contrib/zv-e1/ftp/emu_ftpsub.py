"""Run X19.so (apply) and X20.so (put back) of ftpsub_zv_v1 in Unicorn against a simulated camera process, and prove what they do.
Offline; nothing is sent anywhere. Reuses the simulated process of emu_ftpscreens.py (the real 2.02 appFw.so at the load base the camera reported, the camera's own
/proc/self/maps, /dev/mem for the av-cam.bin guards, /proc/self/mem with pwrite64 only inside appFw.so's mappings).

  python -B emu_ftpsub.py V19.so V20.so ZVE1_APPFW AV_CAM_BIN LIVE_DUMPF_RESULT CAMERA_MAPS EXPECTED_MP_HEADER

Checks: the model equals the live dump on every entry; apply writes exactly the 31 words (2 bytes each) and nothing else; re-apply, put back and put back at stock; refusal when
any guarded byte of the spans, any relocated pointer word, any code guard or any av-cam.bin guard differs; a site that is neither stock nor target; a state with one site already
at its target; wrong mapping / process; rollback at every write index (write fails, write accepted but not seen) for apply and put back; only the sites are ever written.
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

DATA_LO, DATA_HI = 0x552B000, 0x55B5000
E.CLASS_LO, E.CLASS_HI = DATA_LO, DATA_HI
E.CODE_PAGES = [0x0, 0x1914000, 0x1CA1000, 0x1CAE000, 0x1CB4000, 0x1D6C000, 0x3A64000]
BASE, PAGE = E.BASE, E.PAGE
G = {}


def parse_header(text):
    ld = re.search(r"static const struct mp_site mp_ld\[\] = \{[^\n]*\n(.*?)\n\};", text, re.S).group(1)
    lm = re.search(r"static const struct mp_site mp_lm\[\] = \{[^\n]*\n(.*?)\n\};", text, re.S).group(1)
    pat = re.compile(r"\{ (0x[0-9a-f]+), (\d+), (\d), \{ ([^}]*) \}, \{ ([^}]*) \} \}")
    mk = lambda m: (int(m.group(1), 16), int(m.group(2)), int(m.group(3)), bytes(int(x, 16) for x in m.group(4).split(","))[:int(m.group(2))], bytes(int(x, 16) for x in m.group(5).split(","))[:int(m.group(2))])
    return [mk(m) for m in pat.finditer(ld)], [mk(m) for m in pat.finditer(lm)]


def setup(lib19, lib20, zve1, avp, maps_file, header):
    z, av = Path(zve1).read_bytes(), Path(avp).read_bytes()
    assert hashlib.sha256(z).hexdigest() == "88146fa5f5844b45de9f20ab5f1750aa6e821e10658af37f88ce7d4d76a833f8"
    G.update(lib19=lib19, lib20=lib20, z=z, av=av, img=E.Image(z), avm=E.Av(av), maps=Path(maps_file).read_text())
    G["ld"], G["lm"] = parse_header(Path(header).read_text(encoding="utf8"))


def run19(**kw):
    return E.Run(G["lib19"], G["img"], G["avm"], G["maps"], **kw).go()


def run20(**kw):
    return E.Run(G["lib20"], G["img"], G["avm"], G["maps"], **kw).go()


def refusal_case(arg):
    """arg: (va, xor) -> (va, refused?, wrote?, memory unchanged?)"""
    va, xor = arg
    base_byte = G["stock"][va - DATA_LO] if DATA_LO <= va < DATA_HI else G["z"][va]
    rr = run19(patch={va: (base_byte ^ xor) & 0xFF})
    after = rr.class_bytes()
    exp = bytearray(G["stock"])
    if DATA_LO <= va < DATA_HI:
        exp[va - DATA_LO] = (exp[va - DATA_LO] ^ xor) & 0xFF
    ok = E.outcome(rr.text) == "refused" and not rr.writes and not rr.bad and (after == bytes(exp) or va < DATA_LO)
    return va, ok, bool(rr.writes), after == bytes(exp) or va < DATA_LO


def main():
    lib19, lib20, zve1, avp, dump, maps_file, header = sys.argv[1:8]
    setup(lib19, lib20, zve1, avp, maps_file, header)
    img, av, maps = G["img"], G["av"], G["maps"]
    ld, lm = G["ld"], G["lm"]
    ok = [0, 0]

    def check(cond, text):
        ok[0 if cond else 1] += 1
        print(("PASS  " if cond else "FAIL  ") + text, flush=True)

    # ---- the model against the live camera: every entry equals the live dump (relocated words: load base + addend)
    live_base, rng = None, []
    for line in Path(dump).read_text(errors="replace").splitlines():
        if line.strip().startswith("appfw base"):
            live_base = int(line.split()[2], 16)
        if line.startswith("appdata "):
            p = line.split()
            rng.append((int(p[2], 16), bytes.fromhex(p[3])))
    assert live_base == BASE
    stock = E.Run(G["lib19"], img, G["avm"], maps).class_bytes()          # the memory before any library ran
    G["stock"] = stock
    mism = 0
    for va, n, kind, st, ch in ld:
        hit = [(a, b) for a, b in rng if a <= va and va + n <= a + len(b)]
        live = hit[0][1][va - hit[0][0]:va - hit[0][0] + n]
        model = stock[va - DATA_LO:va - DATA_LO + n]
        mism += live != model
    check(mism == 0, "model: all %d data entries (%d relocated words) equal the live camera dump (differing: %d)" % (len(ld), sum(1 for e in ld if e[2] == 2), mism))
    sites = [(va, st, ch) for va, n, kind, st, ch in ld if kind == 1]
    check(len(sites) == 31 and all(n == 2 for _, n, k, *_ in ld if k == 1), "design: 31 sites of 2 bytes")
    expected_applied = bytearray(stock)
    for va, old, new in sites:
        expected_applied[va - DATA_LO:va - DATA_LO + 2] = new
    applied_patch = {va: new for va, old, new in sites}
    site_set = {va for va, _, _ in sites}

    # ---- 1. apply
    r = run19()
    t = r.text
    check(not r.bad and E.outcome(t) == "done" and "DONE: every site holds the target bytes (apply)" in t, "apply: DONE, no forbidden system call, no fault %s" % (r.bad[:2] if r.bad else ""))
    check(r.class_bytes() == bytes(expected_applied), "apply: the range equals stock with exactly the 31 words changed (bit exact, %d bytes compared)" % len(stock))
    check(len(r.writes) == 31 and all(w[1] == 2 for w in r.writes) and {w[0] for w in r.writes} == site_set and
          sorted((w[0], w[2]) for w in r.writes) == sorted((va, new) for va, old, new in sites), "apply: exactly 31 pwrite64 of 2 bytes to /proc/self/mem, at the 31 sites, with the target bytes")
    # ---- 2. re-apply
    r2 = run19(patch=applied_patch)
    check(E.outcome(r2.text) == "nothing to do" and not r2.writes and r2.class_bytes() == bytes(expected_applied), "re-apply: NOTHING TO DO, no write, memory unchanged")
    # ---- 3. put back
    r3 = run20(patch=applied_patch)
    check(E.outcome(r3.text) == "done" and "(put back)" in r3.text and r3.class_bytes() == stock and not r3.bad, "put back after apply: DONE, the range equals stock bit for bit")
    check(sorted((w[0], w[2]) for w in r3.writes) == sorted((va, old) for va, old, new in sites), "put back: exactly 31 pwrite64, with the stock bytes")
    r4 = run20()
    check(E.outcome(r4.text) == "nothing to do" and not r4.writes and r4.class_bytes() == stock, "put back at stock: NOTHING TO DO, no write")
    r5 = run19(result_exists=True)
    check(not r5.writes and r5.class_bytes() == stock and not r5.result, "result file already present: nothing written, nothing happens")
    # ---- 3b. a state with one site already at its target: the other 30 are written, the run is DONE
    first = sites[0]
    rm = run19(patch={first[0]: first[2]})
    check(E.outcome(rm.text) == "done" and len(rm.writes) == 30 and rm.class_bytes() == bytes(expected_applied), "one site already at its target: the other 30 are written, DONE, final range == applied state")

    # ---- 4. refusal when a guarded byte differs (parallel)
    cases = []
    for va, n, kind, st, ch in ld:
        for j in range(n):
            if kind == 1:
                cases.append((va + j, 2))                       # bit 1: neither the stock nor the target word
            else:
                cases.append((va + j, 1))
    code_cases = []
    for va, n, kind, st, ch in lm:
        for j in range(n):
            code_cases.append((va + j, 1))
    av_offs = [0x38D83C + j for j in range(16)] + [0x38F868 + j for j in range(16)]
    ctx = mp.get_context("fork")
    with ctx.Pool(12) as pool:
        res = pool.map(refusal_case, cases, chunksize=8)
        code_res = pool.map(refusal_case, code_cases, chunksize=8)
        av_res = pool.map(av_case, av_offs)
    plain_n = sum(1 for e in ld if e[2] == 0 for _ in range(e[1]))
    reloc_n = sum(8 for e in ld if e[2] == 2)
    site_n = sum(2 for e in ld if e[2] == 1)
    byk = {0: [], 2: [], 1: []}
    for (va, ok_, wrote, same), (cva, xor) in zip(res, cases):
        k = [e[2] for e in ld if e[0] <= cva < e[0] + e[1]][0]
        byk[k].append((cva, ok_))
    check(all(o for _, o in byk[0]) and len(byk[0]) == plain_n, "refusal: a one-bit change of any of %d guarded plain bytes (leaf descriptor head and class words, the 14 condition objects' word arrays) writes nothing (%d refused)" %
          (plain_n, sum(o for _, o in byk[0])))
    check(all(o for _, o in byk[2]) and len(byk[2]) == reloc_n, "refusal: a one-bit change of any of %d bytes of the %d relocated pointer words writes nothing (%d refused)" % (reloc_n, reloc_n // 8, sum(o for _, o in byk[2])))
    check(all(o for _, o in byk[1]) and len(byk[1]) == site_n, "refusal: a site byte that makes the word neither stock nor target (%d cases) writes nothing (%d refused)" % (site_n, sum(o for _, o in byk[1])))
    check(all(o for _, o, _, _ in code_res) and len(code_res) == sum(e[1] for e in lm), "refusal: a one-bit change of any of %d code / constant guard bytes (ELF header, menu_item getter, menu list builder, class column function, descriptor validity function, class column map, FTP wrapper) writes nothing (%d refused)" %
          (len(code_res), sum(o for _, o, _, _ in code_res)))
    check(all(av_res), "refusal: a one-bit change of any of the %d av-cam.bin guard bytes writes nothing (%d refused)" % (len(av_res), sum(av_res)))
    for bad in [c for c in res + code_res if not c[1]][:4]:
        print("   not refused:", hex(bad[0]), "wrote" if bad[2] else "", flush=True)
    # relocated pointer words that are plausible but wrong
    reloc_ent = [e for e in ld if e[2] == 2]
    for pw in reloc_ent[:1]:                  # this design has no relocated words
        for label, val in (("zero", 0), ("another address inside the image", BASE + 0x1234567), ("outside the image", 0x1000), ("the file's addend without the load base", struct.unpack("<Q", pw[3])[0])):
            rr = run19(patch={pw[0]: struct.pack("<Q", val)})
            check(E.outcome(rr.text) == "refused" and "load base plus the file's pointer value" in rr.text and not rr.writes, "refusal: the relocated word at %#x set to %s" % (pw[0], label))
    pb = dict(applied_patch)
    g0 = [e for e in ld if e[2] == 0][0]
    pb[g0[0]] = g0[3][0] ^ 1
    rr = run20(patch=pb)
    check(E.outcome(rr.text) == "refused" and not rr.writes, "put back: refused when a guarded byte differs")
    # ---- 5. wrong mapping / process
    wrong_foff = maps.replace("7f65753000-7f662c6000 r--p 04afa000", "7f65753000-7f662c6000 r--p 04afb000")
    rr = run19(maps_text=wrong_foff)
    check(E.outcome(rr.text) == "refused" and "readable mapping" in rr.text and not rr.writes, "refusal: the data mapping's file offset is not the site's file offset")
    no_data = "\n".join(l for l in maps.split("\n") if not ("appFw.so" in l and "r--p" in l)) + "\n"
    rr = run19(maps_text=no_data)
    check(E.outcome(rr.text) == "refused" and not rr.writes, "refusal: no readable data mapping of appFw.so")
    no_lib = "\n".join(l for l in maps.split("\n") if "appFw.so" not in l) + "\n"
    rr = run19(maps_text=no_lib)
    check(not rr.writes and rr.class_bytes() == stock and "not in this process's list of mappings" in rr.text, "refusal: appFw.so is not mapped in the process")
    # ---- 6. rollback at every write index (parallel)
    jobs = [("apply_fail", n) for n in range(1, len(sites) + 1)] + [("put_fail", n) for n in range(1, len(sites) + 1)] + [("apply_unseen", n) for n in range(1, len(sites) + 1)]
    with ctx.Pool(12) as pool:
        rb = pool.map(rollback_case, [(k, n, bytes(expected_applied)) for k, n in jobs])
    for (k, n), (good, nwrites) in zip(jobs, rb):
        check(good, {"apply_fail": "apply, write #%d fails: NOT DONE, every touched site put back, range == stock bit for bit (writes: %d)",
                     "put_fail": "put back, write #%d fails: NOT DONE, range == applied state bit for bit (writes: %d)",
                     "apply_unseen": "apply, write #%d is accepted but not seen: NOT DONE, range == stock (writes: %d)"}[k] % (n, nwrites))
    # ---- 7. only the sites are ever written
    allw = {w[0] for rr in (r, r3) for w in rr.writes}
    check(allw <= site_set, "every pwrite64 of apply and put back lies on one of the 31 sites")
    print("\n%d checks passed, %d failed" % (ok[0], ok[1]))
    sys.exit(1 if ok[1] else 0)


def av_case(o):
    rr = run19(av_patch={o: G["av"][o] ^ 1})
    return E.outcome(rr.text) == "refused" and not rr.writes


def rollback_case(arg):
    kind, n, expected_applied = arg
    stock = G["stock"]
    ap = {va: new for va, _, new in [(e[0], e[3], e[4]) for e in G["ld"] if e[2] == 1]}
    if kind == "apply_fail":
        rr = run19(fail_write=n)
        return E.outcome(rr.text) == "rolled back" and rr.class_bytes() == stock, len(rr.writes)
    if kind == "put_fail":
        rr = run20(patch=ap, fail_write=n)
        return E.outcome(rr.text) == "rolled back" and rr.class_bytes() == expected_applied, len(rr.writes)
    rr = run19(unseen_write=n)
    return E.outcome(rr.text) == "rolled back" and rr.class_bytes() == stock, len(rr.writes)


if __name__ == "__main__":
    main()
