"""Run the apply and put back libraries of camid_zv_v1 in Unicorn against a simulated camera process, and prove what they do. Offline; nothing is sent anywhere.

  python -B emu_camid.py APPLY.so PUTBACK.so ZVE1_APPFW AV_CAM_BIN CAMERA_MAPS EXPECTED_MP_HEADER

The simulated process is the one of contrib/zv-e1/ftp/emu_ftpscreens.py (the real 2.02 appFw.so at the load base the camera reported, the camera's own /proc/self/maps, /dev/mem for the av-cam.bin
guards, /proc/self/mem with pwrite64 only inside the pages listed), extended here by the three pages this design touches outside the menu data: the code page of the support array (0x4567000),
of its lookup function (0x28f8000) and the page of the support table entry (0x4ff4c00 + 24 * 0x590 = 0x4ffd180).

Checks: model equals the file; apply writes exactly the 36 sites (1 byte in the code mapping, 34 words in the data segment and 1 state byte) and nothing else, with the target bytes; re-apply, put back, put back at
stock; result file present; partial states (the code byte alone, all words but not the byte); refusal when any guarded byte (data guards, relocated pointer words, code / lookup / support-array
guards, av-cam.bin guards) or any site (neither stock nor target) differs, nothing written; wrong mappings; rollback at every write index (write fails, accepted but not seen) for apply and put back;
only the sites are ever written. Not checked: the camera.
"""
import hashlib
import multiprocessing as mp
import struct
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ftp"))
import emu_pageunhide as P          # noqa: E402

E, G = P.E, P.G
BASE, PAGE = E.BASE, E.PAGE
EXTRA = [0x327E000, 0x3283000, 0x3284000, 0x4567000, 0x28F8000, 0x4FFD000, 0x7E49000]
E.CODE_PAGES = sorted(set(E.CODE_PAGES + EXTRA))
SKIP_1, SKIP_2, SITE = 0x327E1E8, 0x3283BA8, 0x45670B1
STATE = 0x7E49C26        # the bss byte of File Name Format's choice 1: 1 (greyed) at stock, 0 at the target
_orig19, _orig20 = P.run19, P.run20


def _with_state(kw):
    kw = dict(kw)
    kw["patch"] = {STATE: 1, **(kw.get("patch") or {})}
    return kw


P.run19 = lambda **kw: _orig19(**_with_state(kw))
P.run20 = lambda **kw: _orig20(**_with_state(kw))


def snap(run):
    """The watched memory: the class range and the three extra pages."""
    return bytes(run.class_bytes()) + b"".join(bytes(run.mu.mem_read(BASE + p, PAGE)) for p in EXTRA)


def off(va):
    """Offset of a virtual address in a snap: the class range, or one of the extra pages."""
    if P.DATA_LO <= va < P.DATA_HI:
        return va - P.DATA_LO
    pg = va & ~(PAGE - 1)
    return (P.DATA_HI - P.DATA_LO) + EXTRA.index(pg) * PAGE + (va - pg)


def with_sites(base, ld_sites, lm_sites, which):
    """`base` (a snap) with every site's `which` bytes ('stock' index 3 or 'changed' 4) written, built from the tables, not from a library."""
    b = bytearray(base)
    for va, n, kind, st, ch in ld_sites:
        b[off(va):off(va) + n] = (st if which == "stock" else ch)[:n]
    for va, n, kind, st, ch in lm_sites:
        b[off(va):off(va) + n] = (st if which == "stock" else ch)[:n]
    return bytes(b)


def refusal(arg):
    va, xor = arg
    try:
        base = G["stock_snap"][off(va)]
    except ValueError:
        base = G["img"].page(va & ~(PAGE - 1))[va & (PAGE - 1)]
    rr = P.run19(patch={va: (base ^ xor) & 0xFF})
    return va, E.outcome(rr.text) == "refused" and not rr.writes and not rr.bad


def rollback(arg):
    kind, n = arg
    st, ap = G["stock_snap"], G["applied_snap"]
    if kind == "apply_fail":
        rr = P.run19(fail_write=n)
        return E.outcome(rr.text) == "rolled back" and snap(rr) == st, len(rr.writes)
    if kind == "apply_unseen":
        rr = P.run19(unseen_write=n)
        return E.outcome(rr.text) == "rolled back" and snap(rr) == st, len(rr.writes)
    rr = P.run20(patch=G["applied_patch"], fail_write=n)
    return E.outcome(rr.text) == "rolled back" and snap(rr) == ap, len(rr.writes)


def main():
    lib19, lib20, zve1, avp, maps_file, header = sys.argv[1:7]
    P.setup(lib19, lib20, zve1, avp, maps_file, header)
    img, maps, zfile = G["img"], G["maps"], G["z"]
    ld, lm = G["ld"], G["lm"]
    ok = [0, 0]

    def check(cond, text):
        ok[0 if cond else 1] += 1
        print(("PASS  " if cond else "FAIL  ") + text, flush=True)

    # ---- model against the file
    fresh = E.Run(G["lib19"], img, G["avm"], maps, patch={STATE: 1})
    stock = snap(fresh)
    G["stock_snap"] = stock
    mism = sum(1 for va, n, kind, st, ch in ld if kind not in (2, 4) and zfile[va - 0x10000:va - 0x10000 + n] != stock[off(va):off(va) + n])
    mism += sum(1 for va, n, kind, st, ch in ld if kind == 2 and struct.unpack("<Q", st[:8])[0] + BASE != struct.unpack_from("<Q", stock, off(va))[0])
    mism += sum(1 for va, n, kind, st, ch in ld if kind == 4 and stock[off(va):off(va) + n] != st[:n])
    mism += sum(1 for va, n, kind, st, ch in lm if zfile[va:va + n] != st[:n])
    check(mism == 0, "model: all %d data entries and %d code entries equal the firmware file (relocated words = load base + addend); differing: %d" % (len(ld), len(lm), mism))
    ld_sites = [e for e in ld if e[2] in (1, 4)]
    lm_sites = [e for e in lm if e[2] == 1]
    NS = len(ld_sites) + len(lm_sites)
    check(len(ld_sites) == 35 and len(lm_sites) == 3 and sorted(v for v, *_ in lm_sites) == [SKIP_1, SKIP_2, SITE]
          and all(n == 2 for _, n, k, *_ in ld_sites if k == 1)
          and [(va, n, st, ch[:1]) for va, n, k, st, ch in ld_sites if k == 4] == [(STATE, 1, bytes([1]), bytes([0]))],
          "design: 34 sites of 2 bytes in data segment, 1 plain bss byte at %#x, 2 skip branches (%#x, %#x) + 1 support byte at %#x (%d sites)" % (STATE, SKIP_1, SKIP_2, SITE, NS))
    applied = with_sites(stock, ld_sites, lm_sites, "changed")
    G["applied_snap"] = applied
    applied_patch = {va: ch[:n] for va, n, k, st, ch in ld_sites + lm_sites}
    G["applied_patch"] = applied_patch
    site_set = {va for va, *_ in ld_sites + lm_sites}
    # the array before and after, from the memory itself
    arr_stock = bytes(fresh.mu.mem_read(BASE + 0x45670B0, 5))
    check(arr_stock == bytes([1, 0, 1, 1, 1]), "model: the support array of property 0x590 is { 1, 0, 1, 1, 1 } in the simulated memory")

    # ---- 1. apply
    r = P.run19()
    t = r.text
    check(not r.bad and E.outcome(t) == "done" and "DONE: every site holds the target bytes (apply)" in t, "apply: DONE, no forbidden system call, no fault %s" % (r.bad[:2] if r.bad else ""))
    check(snap(r) == applied, "apply: the watched memory (%d bytes) equals stock with exactly the %d sites changed (bit exact)" % (len(stock), NS))
    check(len(r.writes) == NS and {w[0] for w in r.writes} == site_set and sorted((w[0], w[2]) for w in r.writes) == sorted((va, ch[:n]) for va, n, k, st, ch in ld_sites + lm_sites)
          and all(w[1] == len(w[2]) for w in r.writes), "apply: exactly %d pwrite64 to /proc/self/mem, at the sites, with the target bytes" % NS)
    first = r.writes[0]
    check(first[0] == SKIP_1, "apply: code mapping writes start first (order: code table, then data table); first 3: %s" % ", ".join("%#x" % w[0] for w in r.writes[:3]))
    # ---- execute both patched skip branches in Unicorn to prove 0x30fe=0 UNSETTLED path is bypassed
    from unicorn import Uc as _Uc, UC_ARCH_ARM64 as _A64, UC_MODE_ARM as _ARM
    from unicorn import arm64_const as _AC
    for label, pc_start, pc_skip, pc_setter, init_regs in (
        ("handler1_327e1d4", 0x327E1D4, 0x327E214, 0x327E824, {_AC.UC_ARM64_REG_X19: 0x30010000, _AC.UC_ARM64_REG_X29: 0x30020000, _AC.UC_ARM64_REG_X26: 1, _AC.UC_ARM64_REG_W27: 0xC5}),
        ("handler2_3283ba0", 0x3283BA0, 0x3283BE0, 0x328434C, {_AC.UC_ARM64_REG_X28: 0x30010000}),
    ):
        u = _Uc(_A64, _ARM)
        u.mem_map(0x327E000, 0x1000)
        u.mem_map(0x3283000, 0x2000)
        u.mem_map(0x30010000, 0x20000)
        u.mem_write(0x327E000, bytes(r.mu.mem_read(BASE + 0x327E000, 0x1000)))
        u.mem_write(0x3283000, bytes(r.mu.mem_read(BASE + 0x3283000, 0x2000)))
        u.mem_write(0x30010000 + 0x3C, struct.pack("<I", 0))  # condition w0 != 1 that previously triggered UNSETTLED setter!
        u.mem_write(0x30010000 + 0x15DC, struct.pack("<I", 0))
        u.mem_write(0x30020000 + 0x78, struct.pack("<I", 99))
        for reg, val in init_regs.items():
            u.reg_write(reg, val)
        u.emu_start(pc_start, pc_skip, count=32)
        end_pc = u.reg_read(_AC.UC_ARM64_REG_PC)
        check(end_pc == pc_skip, "behavior: %s jumps directly to %#x (never reaches %#x)" % (label, pc_skip, pc_setter))
    arr = bytes(r.mu.mem_read(BASE + 0x45670B0, 5))
    check(arr == bytes([1, 1, 1, 1, 1]), "apply: the support array is now { 1, 1, 1, 1, 1 }")
    # ---- 2. re-apply
    r2 = P.run19(patch=applied_patch)
    check(E.outcome(r2.text) == "nothing to do" and not r2.writes and snap(r2) == applied, "re-apply: NOTHING TO DO, no write, memory unchanged")
    # ---- 3. put back
    r3 = P.run20(patch=applied_patch)
    check(E.outcome(r3.text) == "done" and "(put back)" in r3.text and snap(r3) == stock and not r3.bad, "put back after apply: DONE, the watched memory equals stock bit for bit")
    check(sorted((w[0], w[2]) for w in r3.writes) == sorted((va, st[:n]) for va, n, k, st, ch in ld_sites + lm_sites), "put back: exactly %d pwrite64, with the stock bytes" % NS)
    r4 = P.run20()
    check(E.outcome(r4.text) == "nothing to do" and not r4.writes and snap(r4) == stock, "put back at stock: NOTHING TO DO, no write")
    r5 = P.run19(result_exists=True)
    check(not r5.writes and snap(r5) == stock and not r5.result, "result file already present: nothing written, nothing happens")
    # ---- 3b. partial states
    rm = P.run19(patch={SITE: 1})
    check(E.outcome(rm.text) == "done" and len(rm.writes) == NS - 1 and snap(rm) == applied, "the support byte already at its target: the other %d sites are written, DONE, final memory == applied state" % (NS - 1))
    rd = P.run19(patch={va: ch[:n] for va, n, k, st, ch in ld_sites})
    check(E.outcome(rd.text) == "done" and len(rd.writes) == 3 and {w[0] for w in rd.writes} == {SKIP_1, SKIP_2, SITE} and snap(rd) == applied, "all data words already at their target: only the 3 code sites are written, DONE")
    rp = P.run20(patch={SITE: 1})
    check(E.outcome(rp.text) == "done" and len(rp.writes) == 1 and snap(rp) == stock, "put back with only the code support byte applied: that byte alone is put back, DONE")

    # ---- 4. refusal when a guarded byte or a site differs (parallel)
    cases, kinds = [], []
    for va, n, kind, st, ch in ld:
        for j in range(n):
            cases.append((va + j, 2 if kind in (1, 4) else 1)); kinds.append(("ld", kind))
    for va, n, kind, st, ch in lm:
        for j in range(n):
            cases.append((va + j, 2 if kind == 1 else 1)); kinds.append(("lm", kind))
    av_offs = [0x38D83C + j for j in range(16)] + [0x38F868 + j for j in range(16)]
    ctx = mp.get_context("fork")
    with ctx.Pool(12) as pool:
        res = pool.map(refusal, cases, chunksize=8)
        av_res = pool.map(P.av_case, av_offs)
    by = {}
    for (va, o), k in zip(res, kinds):
        by.setdefault(k, []).append(o)
    label = {("ld", 0): "data guard bytes", ("ld", 2): "bytes of the relocated pointer words", ("ld", 1): "data site bytes (a value that is neither stock nor target)", ("ld", 4): "state byte (a value that is neither 1 nor 0)",
             ("lm", 0): "code / lookup function / support array guard bytes", ("lm", 1): "code site byte (a value that is neither stock nor target)"}
    for k in sorted(by):
        check(all(by[k]) and len(by[k]) > 0, "refusal: a one-bit change of any of %d %s writes nothing (%d refused)" % (len(by[k]), label[k], sum(by[k])))
    check(all(av_res), "refusal: a one-bit change of any of the %d av-cam.bin guard bytes writes nothing (%d refused)" % (len(av_res), sum(av_res)))
    for bad in [c for c in res if not c[1]][:4]:
        print("   not refused:", hex(bad[0]), flush=True)
    sup = [e for e in ld if e[0] in (0x4FFD180, 0x4FFD188)]
    check(len(sup) == 2 and all(e[2] == 2 for e in sup), "design: the support table entry of property 0x590 is guarded (function and array pointer as relocated words, the count as plain bytes)")
    for pw in sup[:1]:
        for lab, val in (("zero", 0), ("another address inside the image", BASE + 0x1234567), ("outside the image", 0x1000), ("the file's addend without the load base", struct.unpack("<Q", pw[3][:8])[0])):
            rr = P.run19(patch={pw[0]: struct.pack("<Q", val)})
            check(E.outcome(rr.text) == "refused" and "load base plus the file's pointer value" in rr.text and not rr.writes, "refusal: the support entry's function pointer at %#x set to %s" % (pw[0], lab))
    g0 = [e for e in ld if e[2] == 0][0]
    pb = dict(applied_patch)
    pb[g0[0]] = g0[3][0] ^ 1
    rr = P.run20(patch=pb)
    check(E.outcome(rr.text) == "refused" and not rr.writes, "put back: refused when a guarded byte differs")
    pb = dict(applied_patch)
    pb[SITE] = 2
    rr = P.run20(patch=pb)
    check(E.outcome(rr.text) == "refused" and not rr.writes, "put back: refused when the code byte is neither stock nor target")
    # ---- 5. wrong mapping / process
    wrong_foff = maps.replace("7f65753000-7f662c6000 r--p 04afa000", "7f65753000-7f662c6000 r--p 04afb000")
    rr = P.run19(maps_text=wrong_foff)
    check(E.outcome(rr.text) == "refused" and "readable mapping" in rr.text and not rr.writes, "refusal: the data mapping's file offset is not the site's file offset")
    no_data = "\n".join(l for l in maps.split("\n") if not ("appFw.so" in l and "r--p" in l)) + "\n"
    rr = P.run19(maps_text=no_data)
    check(E.outcome(rr.text) == "refused" and not rr.writes, "refusal: no readable data mapping of appFw.so")
    no_code = "\n".join(l for l in maps.split("\n") if not ("appFw.so" in l and "r-xp" in l)) + "\n"
    rr = P.run19(maps_text=no_code)
    check(not rr.writes and snap(rr) == stock and "DONE: every site" not in rr.text, "refusal: no r-xp mapping of appFw.so (the code mapping): nothing written")
    no_lib = "\n".join(l for l in maps.split("\n") if "appFw.so" not in l) + "\n"
    rr = P.run19(maps_text=no_lib)
    check(not rr.writes and snap(rr) == stock and "not in this process's list of mappings" in rr.text, "refusal: appFw.so is not mapped in the process")
    # ---- 5b. Linux 4.9 split VMA (r--p + r-xp) across the code mapping
    split_maps = maps.replace(
        "7f60c49000-7f65744000 r-xp 00000000 fc:8f 108743                         /usr/lib/appFw.so",
        "7f60c49000-7f62420000 r--p 00000000 fc:8f 108743                         /usr/lib/appFw.so\n"
        "7f62420000-7f62421000 r-xp 017d7000 fc:8f 108743                         /usr/lib/appFw.so\n"
        "7f62421000-7f65744000 r-xp 017d8000 fc:8f 108743                         /usr/lib/appFw.so",
    )
    rs = P.run19(maps_text=split_maps)
    check(not rs.bad and E.outcome(rs.text) == "done" and snap(rs) == applied and len(rs.writes) == NS,
          "split-VMA apply: DONE with r--p + r-xp split appFw.so mapping (%d writes)" % len(rs.writes))
    rs_pb = P.run20(patch=applied_patch, maps_text=split_maps)
    check(not rs_pb.bad and E.outcome(rs_pb.text) == "done" and snap(rs_pb) == stock and len(rs_pb.writes) == NS,
          "split-VMA put back: DONE with r--p + r-xp split appFw.so mapping (%d writes)" % len(rs_pb.writes))
    # ---- 6. rollback at every write index (parallel)
    jobs = [("apply_fail", n) for n in range(1, NS + 1)] + [("put_fail", n) for n in range(1, NS + 1)] + [("apply_unseen", n) for n in range(1, NS + 1)]
    with ctx.Pool(12) as pool:
        rb = pool.map(rollback, jobs)
    for (k, n), (good, nw) in zip(jobs, rb):
        check(good, {"apply_fail": "apply, write #%d fails: NOT DONE, every touched site put back, memory == stock bit for bit (writes: %d)",
                     "put_fail": "put back, write #%d fails: NOT DONE, memory == applied state bit for bit (writes: %d)",
                     "apply_unseen": "apply, write #%d is accepted but not seen: NOT DONE, memory == stock (writes: %d)"}[k] % (n, nw))
    # ---- 7. only the sites are ever written
    allw = {w[0] for rr in (r, r3) for w in rr.writes}
    check(allw <= site_set, "every pwrite64 of apply and put back lies on one of the %d sites" % NS)
    print("\n%d checks passed, %d failed" % (ok[0], ok[1]))
    sys.exit(1 if ok[1] else 0)


if __name__ == "__main__":
    main()
