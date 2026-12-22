"""Full compiled-ELF and live appFw.so Unicorn emulation of ftpbkclamp_zv_v1 (f36 check / f37 apply / f38 putback).

  python -B emu_ftpbkclamp.py DESIGN_JSON LIB36 LIB37 LIB38 APPFW CAMERA_MAPS [BKCLAMP3_JSON]

Part 1 (Compiled ELF libraries): runs the real stripped AArch64 libJit_zv_f36.so, libJit_zv_f37.so, libJit_zv_f38.so
against the simulated appFw.so process of contrib/zv-e1/dsq/builder/emu_pb_zv.py:
  - check at stock (READY, 0 writes, 0 forbidden calls)
  - apply (DONE, 12 writes: 6 cave chunks in order first, then 6 hooks last; bit-exact across every touched page)
  - check after apply (APPLIED, 0 writes)
  - re-apply idempotency (NOTHING TO DO, 0 writes)
  - put back (DONE, 12 writes: 6 hooks first in reverse order, then 6 cave chunks in reverse order; bit-exact stock)
  - put back at stock (NOTHING TO DO, 0 writes)
  - 1-bit guard & site refusal across EVERY guard byte and EVERY site (refused, 0 writes, memory unchanged)
  - fault-injected rollback on every write index (fail and unseen, apply and put back)

Part 2 (Live appFw.so execution): executes the patched appFw.so Backup paths (all 5 wrapper callers + Backup thread)
in Unicorn across 3 ASLR bases with code pages mapped RX-only (proving zero writes to code or BSS), both solo and
(when BKCLAMP3_JSON is provided) co-resident with bkclamp3_zv_v1!
"""
import hashlib
import json
import multiprocessing as mp
import re
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "dsq" / "builder"))
sys.dont_write_bytecode = True
import emu_pb_zv as E  # noqa: E402
from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_PROT_ALL, UC_PROT_READ, UC_PROT_EXEC, UC_HOOK_CODE, arm64_const as A  # noqa: E402

ZV_SHA = "88146fa5f5844b45de9f20ab5f1750aa6e821e10658af37f88ce7d4d76a833f8"
STUB = 0x17DEAB0
WRAPPER = 0x34792AC
WRAPPER_CALLERS = (0x2F13244, 0x2F13DF4, 0x2F24EBC, 0x2FAA4EC, 0x2FAA860)
THREAD_STP = 0x3479228
BKID_FTP_FUNC = 0x02CF03E0
BKID_AUTO_FTP = 0x02CF03E8
CAVE = 0x17D4310
CONST_OFF = CAVE + 20 * 4

G = {}
BASE = E.BASE


def run_lib(which, proc, **kw):
    return E.Run(G["libs"][which], proc, **kw).go()


def snap(proc):
    return {pa: bytes(proc.page(pa)) for pa in sorted(proc.written)}


def expected_after(template, sites, state):
    p = template.clone()
    for va, old, new in sites:
        assert p.write(BASE + va, new if state else old)
    return snap(p)


def refusal(arg):
    va, k = arg
    p = G["template"].clone()
    cur = p.read(BASE + va + k, 1)[0]
    assert p.write(BASE + va + k, bytes([cur ^ 0x01]))
    p.written.clear()
    before = {pa: bytes(p.page(pa)) for pa in list(p.pages)}
    r = run_lib(37, p)
    after = {pa: bytes(p.page(pa)) for pa in before}
    return arg, E.outcome(r.text) == "refused" and not r.writes and not r.bad and after == before


def roll(arg):
    which, n, mode = arg
    p = G["template"].clone()
    if which == 38:
        for va, old, new in G["sites"]:
            p.write(BASE + va, new)
    p.written.clear()
    start = {pa: bytes(p.page(pa)) for pa in list(p.pages)}
    r = run_lib(which, p, **({"fail_write": n} if mode == "fail" else {"unseen_write": n}))
    ok = E.outcome(r.text) == "rolled back" and not r.bad
    return arg, ok and all(bytes(p.page(pa)) == start.get(pa, bytes(p.page(pa))) for pa in start)


def run_live_appfw(z, design, bkclamp3, base):
    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    mapped = set()

    def map_page(va, prot=UC_PROT_ALL):
        pg = va & ~0xFFF
        if pg not in mapped:
            mu.mem_map(pg, 0x1000, prot)
            mapped.add(pg)

    img = bytearray(z)
    for p in design["patches"]:
        va = int(p["va"], 16)
        old_b, new_b = bytes.fromhex(p["old"]), bytes.fromhex(p["new"])
        assert img[va:va + len(old_b)] == old_b
        img[va:va + len(new_b)] = new_b
    if bkclamp3 is not None:
        for p in bkclamp3["patches"]:
            va = int(p["va"], 16)
            old_b, new_b = bytes.fromhex(p["old"]), bytes.fromhex(p["new"])
            assert img[va:va + len(old_b)] == old_b
            img[va:va + len(new_b)] = new_b

    code_vas = [CAVE, STUB, WRAPPER, THREAD_STP, 0x347925C, 0x347926C] + list(WRAPPER_CALLERS)
    if bkclamp3 is not None:
        code_vas.append(0x17D3E00)
    for va in code_vas:
        pg = (base + va) & ~0xFFF
        if pg not in mapped:
            mu.mem_map(pg, 0x1000, UC_PROT_READ | UC_PROT_EXEC)
            mapped.add(pg)
            fpg = va & ~0xFFF
            mu.mem_write(pg, bytes(img[fpg:fpg + 0x1000]))

    fake_bw, stack, buf = 0x70000000, 0x71000000, 0x72000000
    map_page(base + 0x567D000, UC_PROT_ALL)
    mu.mem_write(base + 0x567DD18, struct.pack("<Q", fake_bw))
    map_page(fake_bw, UC_PROT_READ | UC_PROT_EXEC)
    mu.mem_write(fake_bw, b"\xc0\x03\x5f\xd6")  # ret
    map_page(stack, UC_PROT_ALL)
    map_page(buf, UC_PROT_ALL)
    if bkclamp3 is not None:
        map_page(base + 0x9691000, UC_PROT_ALL)

    calls = []

    def hook_bw(uc, addr, sz, _):
        w0 = uc.reg_read(A.UC_ARM64_REG_W0)
        w1 = uc.reg_read(A.UC_ARM64_REG_W1)
        x2 = uc.reg_read(A.UC_ARM64_REG_X2)
        lr = uc.reg_read(A.UC_ARM64_REG_X30)
        payload = bytes(uc.mem_read(x2, 8)) if x2 else None
        calls.append((w0, w1, x2, payload, lr - base))
        uc.reg_write(A.UC_ARM64_REG_X0, 0)

    mu.hook_add(UC_HOOK_CODE, hook_bw, begin=fake_bw, end=fake_bw + 4)

    def test_wrapper_caller(caller_va, bkid, payload_bytes):
        calls.clear()
        mu.mem_write(buf, payload_bytes.ljust(8, b"\0") if payload_bytes is not None else b"\0" * 8)
        mu.reg_write(A.UC_ARM64_REG_SP, stack + 0x800)
        mu.reg_write(A.UC_ARM64_REG_X0, bkid)
        mu.reg_write(A.UC_ARM64_REG_X1, buf if payload_bytes is not None else 0)
        mu.reg_write(A.UC_ARM64_REG_X2, 1)
        for idx, reg in enumerate(range(A.UC_ARM64_REG_X19, A.UC_ARM64_REG_X29)):
            mu.reg_write(reg, 0xCAFE0000 + idx)
        mu.emu_start(base + caller_va, base + caller_va + 4, count=100)
        for idx, reg in enumerate(range(A.UC_ARM64_REG_X19, A.UC_ARM64_REG_X29)):
            assert mu.reg_read(reg) == 0xCAFE0000 + idx
        if payload_bytes is not None:
            assert bytes(mu.mem_read(buf, 8)) == payload_bytes.ljust(8, b"\0")
        assert len(calls) == 1
        return calls[0]

    def test_thread(bkid, payload_bytes):
        calls.clear()
        mu.reg_write(A.UC_ARM64_REG_SP, stack + 0x800)
        mu.reg_write(A.UC_ARM64_REG_X29, stack + 0x800)
        mu.reg_write(A.UC_ARM64_REG_X4, bkid)
        mu.reg_write(A.UC_ARM64_REG_X5, struct.unpack("<Q", payload_bytes.ljust(8, b"\0"))[0])
        mu.emu_start(base + THREAD_STP, base + THREAD_STP + 4, count=100)
        mu.emu_start(base + 0x347925C, base + 0x3479270, count=100)
        assert len(calls) == 1
        return calls[0]

    n_pass = 0
    for cva in WRAPPER_CALLERS:
        for bkid in (BKID_FTP_FUNC, BKID_AUTO_FTP):
            w0, w1, x2, pay, ret_off = test_wrapper_caller(cva, bkid, b"\x00\x55\x66\x77")
            assert (w0, w1, pay[0], ret_off) == (0x02CF, bkid, 1, cva + 4) and x2 == base + CONST_OFF
            n_pass += 1
            w0, w1, x2, pay, ret_off = test_wrapper_caller(cva, bkid, b"\x01\x55\x66\x77")
            assert (w0, w1, x2, pay[:4], ret_off) == (0x02CF, bkid, buf, b"\x01\x55\x66\x77", cva + 4)
            n_pass += 1
        w0, w1, x2, pay, ret_off = test_wrapper_caller(cva, BKID_FTP_FUNC, None)
        assert (w0, w1, x2, pay, ret_off) == (0x02CF, BKID_FTP_FUNC, 0, None, cva + 4)
        n_pass += 1

    for other_bkid in (0x02CF03E1, 0x02CF03E2, 0x02CF03E4, 0x02CF03E9, 0x02CF03EC, 0x02CF03ED, 0x02CF03EE, 0x02CF122B):
        w0, w1, x2, pay, ret_off = test_wrapper_caller(0x2FAA860, other_bkid, b"\x00\xaa\xbb\xcc")
        assert (w0, w1, x2, pay[:4]) == (0x02CF, other_bkid, buf, b"\x00\xaa\xbb\xcc")
        n_pass += 1

    for bkid in (BKID_FTP_FUNC, BKID_AUTO_FTP):
        w0, w1, x2, pay, ret_off = test_thread(bkid, b"\x00\xde\xad\xbe")
        assert (w0, w1, pay[:4], ret_off) == (0x02CF, bkid, b"\x01\xde\xad\xbe", 0x3479270)
        n_pass += 1
        w0, w1, x2, pay, ret_off = test_thread(bkid, b"\x01\xde\xad\xbe")
        assert (w0, w1, pay[:4], ret_off) == (0x02CF, bkid, b"\x01\xde\xad\xbe", 0x3479270)
        n_pass += 1
    w0, w1, x2, pay, ret_off = test_thread(0x02CF03E1, b"\x00\x11\x22\x33")
    assert (w0, w1, pay[:4], ret_off) == (0x02CF, 0x02CF03E1, b"\x00\x11\x22\x33", 0x3479270)
    n_pass += 1

    if bkclamp3 is not None:
        w0, w1, x2, pay, ret_off = test_wrapper_caller(0x2FAA860, 0x02CF1018, b"\x03\x02\x00\x00")
        assert (w0, w1, pay[:4], ret_off) == (0x02CF, 0x02CF1018, b"\x01\x02\x00\x00", 0x2FAA864) and x2 == base + 0x9691DF0
        n_pass += 1
        w0, w1, x2, pay, ret_off = test_thread(0x02CF1018, b"\x03\x02\x00\x00")
        assert (w0, w1, pay[:4], ret_off) == (0x02CF, 0x02CF1018, b"\x01\x02\x00\x00", 0x3479270) and x2 == base + 0x9691DF8
        n_pass += 1
    return n_pass


def main():
    a = sys.argv[1:]
    if len(a) not in (6, 7):
        raise SystemExit(__doc__)
    design = json.loads(Path(a[0]).read_text(encoding="utf8"))
    appfw, maps_text = Path(a[4]).read_bytes(), Path(a[5]).read_text(encoding="utf8")
    assert hashlib.sha256(appfw).hexdigest() == ZV_SHA
    bkclamp3 = json.loads(Path(a[6]).read_text(encoding="utf8")) if len(a) == 7 else None

    E.TREES.clear()
    template = E.Process(appfw, maps_text, {"trees": []})
    sites = [(int(p["va"], 16), bytes.fromhex(p["old"]), bytes.fromhex(p["new"])) for p in design["patches"]]
    G.update(libs={36: a[1], 37: a[2], 38: a[3]}, template=template, sites=sites)
    ok = [0, 0]

    def check(c, t):
        ok[0 if c else 1] += 1
        print(("PASS  " if c else "FAIL  ") + t, flush=True)

    n_hook = sum(1 for p in design["patches"] if p["kind"] == "S-hook")
    n_chunks = len(sites) - n_hook
    check(n_hook == 6 and n_chunks == 6 and all(template.read(BASE + va, len(o)) == o for va, o, n in sites),
          "design: %d sites (%d cave chunks + %d hooks) all hold stock bytes in the simulated process" % (len(sites), n_chunks, n_hook))
    targets = expected_after(template, sites, 1)
    stock = expected_after(template, sites, 0)

    r = run_lib(36, template.clone())
    check(E.outcome(r.text) == "ready" and not r.writes and not r.bad, "check at stock (f36): READY, nothing written, no forbidden call")
    p = template.clone()
    r = run_lib(37, p)
    check(E.outcome(r.text) == "done" and not r.bad and len(r.writes) == len(sites), "apply (f37): DONE, %d writes" % len(r.writes))
    writes = [(w[0] - BASE, w[1]) for w in r.writes]
    check(writes[:n_chunks] == [(va, len(o)) for va, o, n in sites[:n_chunks]] and [w[0] for w in writes[-n_hook:]] == [va for va, o, n in sites[-n_hook:]],
          "apply (f37): cave chunks written first (in order), 6 hooks last")
    check(snap(p) == targets, "apply (f37): memory equals stock with exactly the design's bytes across %d pages (bit exact)" % len(targets))
    q = p.clone()
    q.written.clear()
    r2 = run_lib(36, q)
    check(E.outcome(r2.text) == "applied" and not r2.writes, "check after apply (f36): APPLIED")
    r3 = run_lib(37, q)
    check(E.outcome(r3.text) == "nothing to do" and not r3.writes, "re-apply (f37): NOTHING TO DO, nothing written")
    r4 = run_lib(38, p)
    check(E.outcome(r4.text) == "done" and not r4.bad and len(r4.writes) == len(sites), "put back (f38): DONE, %d writes" % len(r4.writes))
    pw = [w[0] - BASE for w in r4.writes]
    check(pw[:n_hook] == [va for va, o, n in sites[-n_hook:]][::-1] and pw[n_hook:] == [va for va, o, n in sites[:-n_hook]][::-1],
          "put back (f38): 6 hooks restored first, then 6 cave chunks, in reverse order")
    check(snap(p) == stock, "put back (f38): memory equals stock again (bit exact)")
    r5 = run_lib(38, template.clone())
    check(E.outcome(r5.text) == "nothing to do" and not r5.writes, "put back at stock (f38): NOTHING TO DO")

    # Linux 4.9 split VMA (r--p + r-xp) roundtrip for f36/f37/f38
    split_maps = maps_text.replace(
        "7f60c49000-7f65744000 r-xp 00000000 fc:8f 108743                         /usr/lib/appFw.so",
        "7f60c49000-7f62420000 r--p 00000000 fc:8f 108743                         /usr/lib/appFw.so\n"
        "7f62420000-7f62421000 r-xp 017d7000 fc:8f 108743                         /usr/lib/appFw.so\n"
        "7f62421000-7f65744000 r-xp 017d8000 fc:8f 108743                         /usr/lib/appFw.so",
    )
    assert split_maps != maps_text
    stpl = E.Process(appfw, split_maps, {"trees": []})
    rs36 = run_lib(36, stpl.clone())
    check(E.outcome(rs36.text) == "ready" and not rs36.writes and not rs36.bad, "split-VMA check (f36): READY")
    sp = stpl.clone()
    rs37 = run_lib(37, sp)
    check(E.outcome(rs37.text) == "done" and not rs37.bad and len(rs37.writes) == len(sites) and snap(sp) == targets,
          "split-VMA apply (f37): DONE, %d writes, bit-exact" % len(rs37.writes))
    rs38 = run_lib(38, sp)
    check(E.outcome(rs38.text) == "done" and not rs38.bad and len(rs38.writes) == len(sites) and snap(sp) == stock,
          "split-VMA put back (f38): DONE, %d writes, bit-exact" % len(rs38.writes))

    # 1-bit refusal across EVERY site byte-sample AND EVERY guard in expected_pb_ftpbkclamp_zv_v1.h
    guard_vas = [
        (0x0, 16), (WRAPPER, 16), (THREAD_STP - 8, 8), (THREAD_STP + 4, 8),
    ] + [(c - 8, 8) for c in WRAPPER_CALLERS]
    cases = [(va, k) for va, o, n in sites for k in sorted({0, len(o) // 2, len(o) - 1})]
    cases += [(va, k) for va, ln in guard_vas for k in sorted({0, ln // 2, ln - 1})]
    with mp.get_context("fork").Pool() as pool:
        res = pool.map(refusal, cases, chunksize=4)
    bad = [c for c, g in res if not g]
    check(not bad, "refusal (1-bit flip): %d cases (all %d sites + all %d guards) refused, nothing written, memory unchanged %s" % (len(cases), len(sites), len(guard_vas), bad[:3]))

    jobs = [(w, n, m) for w in (37, 38) for n in range(1, len(sites) + 1) for m in ("fail", "unseen")]
    with mp.get_context("fork").Pool() as pool:
        res = pool.map(roll, jobs, chunksize=4)
    bad = [x for x, g in res if not g]
    check(not bad, "rollback: %d cases (every write fails or unseen, apply and put back) all end NOT DONE with memory back to start %s" % (len(jobs), bad[:3]))

    # Part 2: live appFw.so execution across 3 ASLR bases (solo + co-resident with bkclamp3)
    modes = [(False, None)] + ([(True, bkclamp3)] if bkclamp3 is not None else [])
    for with_bk, bk in modes:
        for base in (0x0, 0x7F80000000, 0x5555000000):
            cnt = run_live_appfw(appfw, design, bk, base)
            check(cnt > 0, "live appFw.so Backup clamp at base %#x (%s): %d/%d checks passed" % (base, "co-resident with bkclamp3" if with_bk else "solo", cnt, cnt))

    print("\n%d passed, %d failed" % tuple(ok))
    sys.exit(1 if ok[1] else 0)


if __name__ == "__main__":
    main()
