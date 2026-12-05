"""Run the three cardspeed400 helper libraries (w36 check, w37 apply, w38 put back; design cardspeed400_zv_v1)
in Unicorn against a simulated ZV-E1 process, and (when LIBMPR.so is supplied) execute RateCheck::GetMediaTransferRateInh
directly on the memory state produced by w37 (apply) and w38 (put back).

Offline emulation only; nothing is sent anywhere.
  python -B emu_cs400_zv.py DESIGN_JSON LIB36 LIB37 LIB38 [LIBMPR_SO]
"""
import json
import struct
import sys
from pathlib import Path

sys.dont_write_bytecode = True

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
DSQ_BUILDER = REPO / "contrib/zv-e1/dsq/builder"
if str(DSQ_BUILDER) not in sys.path:
    sys.path.insert(0, str(DSQ_BUILDER))
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import emu_pb_zv as M  # noqa: E402

LOAD_BASE = 0x7F60000000
DATA_DELTA = 0x10000

DEFAULT_MAPS = "\n".join([
    f"{LOAD_BASE:x}-{LOAD_BASE + 0x2c8000:x} r-xp 00000000 fd:00 42 /usr/lib/libmpr.so",
    f"{LOAD_BASE + 0x2d8000:x}-{LOAD_BASE + 0x2e1000:x} r--p 002c8000 fd:00 42 /usr/lib/libmpr.so",
    f"{LOAD_BASE + 0x2e1000:x}-{LOAD_BASE + 0x340000:x} rw-p 002d1000 fd:00 42 /usr/lib/libmpr.so",
]) + "\n"


def sparse_libmpr_from_design(design):
    """Build a minimal sparse libmpr.so byte image from design JSON when the firmware file is absent."""
    img = bytearray(0x340000)
    elf = bytes.fromhex(design["elf_header"]["stock"])
    img[0:len(elf)] = elf
    g_fo = int(design["guard"]["file_off"], 16)
    g_bytes = bytes.fromhex(design["guard"]["stock"])
    img[g_fo:g_fo + len(g_bytes)] = g_bytes
    for dg in design["data_guards"]:
        fo = int(dg["file_off"], 16)
        b = bytes.fromhex(dg["stock"])
        img[fo:fo + len(b)] = b
    return bytes(img)


class MprProcess:
    """Simulated ZV-E1 process with multi-segment /usr/lib/libmpr.so mappings."""

    def __init__(self, libmpr, maps_text=DEFAULT_MAPS):
        self.z = libmpr
        self.maps_text = maps_text
        self.regions = []
        for line in maps_text.splitlines():
            if not line.strip():
                continue
            p = line.split(None, 5)
            lo, hi = (int(x, 16) for x in p[0].split("-"))
            self.regions.append([lo, hi, p[1], int(p[2], 16), p[5].strip() if len(p) > 5 else ""])
        base = [r for r in self.regions if r[4].endswith("/libmpr.so") and r[3] == 0]
        assert len(base) == 1
        self.base = base[0][0]
        self.pages, self.written, self.anon, self.next_anon = {}, set(), [], 0

    def clone(self):
        c = object.__new__(MprProcess)
        c.__dict__.update(self.__dict__)
        c.pages = {pa: bytearray(d) for pa, d in self.pages.items()}
        c.written = set()
        return c

    def region_of(self, addr):
        for r in self.regions:
            if r[0] <= addr < r[1] and r[2] != "---p":
                return r
        return None

    def page(self, pa):
        if pa not in self.pages:
            r = self.region_of(pa)
            data = bytearray(M.PAGE)
            if r and r[4].endswith("/libmpr.so"):
                fo = r[3] + (pa - r[0])
                chunk = self.z[fo:fo + M.PAGE]
                data[:len(chunk)] = chunk
            self.pages[pa] = data
        return self.pages[pa]


for _fn in ("read", "write", "munmap", "mmap"):
    setattr(MprProcess, _fn, getattr(M.Process, _fn))


def run_elf_suite(design, libs, mpr_bytes, maps_text=DEFAULT_MAPS):
    fails, n = [], [0]

    def check(cond, text):
        n[0] += 1
        print(("PASS  " if cond else "FAIL  ") + text)
        if not cond:
            fails.append(text)

    template = MprProcess(mpr_bytes, maps_text)
    BASE = template.base
    code_sites = [(int(s["va"], 16), bytes.fromhex(s["stock"]), bytes.fromhex(s["new"])) for s in design["sites"]]
    data_sites = [(int(s["va"], 16), bytes.fromhex(s["stock"]), bytes.fromhex(s["new"])) for s in design["data_sites"]]
    all_sites = code_sites + data_sites
    g_va, g_len = int(design["guard"]["va"], 16), design["guard"]["len"]
    dguards = [(int(dg["va"], 16), dg["len"]) for dg in design["data_guards"]]

    def fresh():
        return template.clone()

    def run(level, proc, **kw):
        return M.Run(libs[level], proc, **kw).go()

    def memory_is(proc, applied_vas):
        want = {}
        for pa in proc.written:
            want[pa] = bytearray(fresh().page(pa))
        for va, old, new in all_sites:
            if va in applied_vas:
                a = BASE + va
                pa = a & ~(M.PAGE - 1)
                want.setdefault(pa, bytearray(fresh().page(pa)))[a - pa:a - pa + len(new)] = new
        for pa in set(proc.written) | set(want):
            ref = want.get(pa, bytearray(fresh().page(pa)))
            if bytes(proc.page(pa)) != bytes(ref):
                return False
        return True

    ALL_VA = {va for va, _, _ in all_sites}

    # 1. check (36) on stock
    p = fresh()
    r = run(36, p)
    check(r.fault is None and not r.bad and M.outcome(r.text) == "ready" and not r.writes and not p.written,
          "check (w36) on stock: READY, no writes, only kit syscalls")
    check(getattr(r, "opened_mem_flags", None) == 0, "check opens /proc/self/mem read-only")

    # 2. apply (37) on stock
    p = fresh()
    r = run(37, p)
    check(r.fault is None and not r.bad and M.outcome(r.text) == "done", "apply (w37) on stock: DONE")
    check(r.opened_mem_flags == M.O_RDWR, "apply opens /proc/self/mem read-write")
    check(
        len(r.writes) == len(all_sites)
        and all(w[0] - BASE == s[0] and w[2] == s[2] and w[1] == len(s[2]) for w, s in zip(r.writes, all_sites)),
        "apply writes all 10 sites (2 code 4B, then 8 data 1B) in order",
    )
    check(memory_is(p, ALL_VA), "after apply every written page equals stock plus only the 10 sites")

    # 3. check (36) on applied + idempotent re-apply
    r = run(36, p)
    check(M.outcome(r.text) == "applied" and not r.writes, "check (w36) on applied: APPLIED, no writes")
    r = run(37, p)
    check(M.outcome(r.text) == "nothing to do" and not r.writes, "apply (w37) again: NOTHING TO DO")

    # 4. put back (38) + idempotent re-putback
    r = run(38, p)
    check(
        r.fault is None and not r.bad and M.outcome(r.text) == "done"
        and len(r.writes) == len(all_sites)
        and [w[0] - BASE for w in r.writes] == [s[0] for s in reversed(all_sites)],
        "put back (w38): DONE, all 10 sites written in reverse order (data first, then code)",
    )
    check(memory_is(p, set()), "after put back every written page equals stock")
    r = run(38, p)
    check(M.outcome(r.text) == "nothing to do" and not r.writes, "put back (w38) again: NOTHING TO DO")

    # 5. every single non-site byte in ELF header, code guard, and both data guards refused (both w37 and w38)
    site_bytes = {va + k for va, _, new in all_sites for k in range(len(new))}
    bad_list = []
    guard_runs = 0
    guard_ranges = [("ELF header", 0, 64), ("code guard", g_va, g_len)] + [
        (f"data guard {idx}", dva, dlen) for idx, (dva, dlen) in enumerate(dguards)
    ]
    for what, base_off, ln in guard_ranges:
        for k in range(ln):
            off = base_off + k
            if off in site_bytes:
                continue
            p_mut = fresh()
            a = BASE + off
            cur = p_mut.read(a, 1)
            p_mut.write(a, bytes([cur[0] ^ 0x10]))
            before = {pa: bytes(p_mut.page(pa)) for pa in p_mut.written}
            for lvl in (37, 38):
                r_mut = run(lvl, p_mut)
                guard_runs += 1
                if not (
                    r_mut.fault is None
                    and not r_mut.bad
                    and not r_mut.writes
                    and "nothing is written" in r_mut.text
                    and before == {pa: bytes(p_mut.page(pa)) for pa in p_mut.written}
                ):
                    bad_list.append((what, hex(off), lvl))
    check(
        not bad_list,
        f"apply and put back refuse when ANY 1 byte of ELF header, code guard, or data guards differs ({guard_runs} runs): {bad_list[:3]}",
    )

    # 6. PR #32 cardspeed conflict check (0xf20d8 or 0xf2178 already NOPed)
    for pr32_va in (0xF20D8, 0xF2178):
        p_pr32 = fresh()
        p_pr32.write(BASE + pr32_va, bytes.fromhex("1f2003d5"))
        r36 = run(36, p_pr32)
        r37 = run(37, p_pr32)
        check(
            M.outcome(r36.text) == "not ready" and not r37.writes and "nothing is written" in r37.text,
            f"PR #32 site {pr32_va:#x} NOPed -> w36 NOT READY and w37 refuses with 0 writes",
        )

    # 7. corrupted site refusal for all 10 sites
    for k, (va, old, new) in enumerate(all_sites):
        p_bad = fresh()
        p_bad.write(BASE + va, b"\xff" * len(new))
        r37 = run(37, p_bad)
        r38 = run(38, p_bad)
        check(not r37.writes and not r38.writes and "holds neither" in r37.text,
              f"site {k} ({va:#x}) holding unexpected bytes: apply & put back write nothing")

    # 8. write failures (fail_write, unseen_write, short_write) for every single write x apply & put back
    rb_ok = True
    for mode in ("fail_write", "unseen_write", "short_write"):
        for k in range(1, len(all_sites) + 1):
            p_rb = fresh()
            r_rb = run(37, p_rb, **{mode: k})
            if not (r_rb.fault is None and not r_rb.bad and M.outcome(r_rb.text) == "rolled back" and memory_is(p_rb, set())):
                rb_ok = False
                print(f"   apply {mode} at write {k} -> {M.outcome(r_rb.text)}")
            p_rb = fresh()
            run(37, p_rb)
            r_rb = run(38, p_rb, **{mode: k})
            if not (r_rb.fault is None and not r_rb.bad and M.outcome(r_rb.text) == "rolled back" and memory_is(p_rb, ALL_VA)):
                rb_ok = False
                print(f"   put back {mode} at write {k} -> {M.outcome(r_rb.text)}")
    check(rb_ok, "write failures (fail/unseen/short x 10 writes x apply & put back = 60 runs) all roll back cleanly")

    # 9. partial states for all 10 sites
    part_ok = True
    for va, old, new in all_sites:
        p_pt = fresh()
        p_pt.write(BASE + va, new)
        if M.outcome(run(36, p_pt).text) != "not ready":
            part_ok = False
        if M.outcome(run(37, p_pt).text) != "done" or not memory_is(p_pt, ALL_VA):
            part_ok = False
        p_pt = fresh()
        p_pt.write(BASE + va, new)
        if M.outcome(run(38, p_pt).text) != "done" or not memory_is(p_pt, set()):
            part_ok = False
    check(part_ok, "partial states across all 10 sites: w36 -> NOT READY, w37 completes, w38 restores stock")

    # 10. environment refusals
    p_env = fresh()
    r_env = run(37, p_env, fail_mem_open=True)
    check(not r_env.writes and not r_env.bad, "/proc/self/mem cannot be opened: nothing written")
    no_lib = "\n".join(l for l in maps_text.splitlines() if "libmpr.so" not in l) + "\n"
    r_env = run(37, fresh(), maps_override=no_lib)
    check(not r_env.writes and "not mapped" in r_env.text, "libmpr.so missing from maps: nothing written")
    moved_rx = "\n".join(l.replace(" 00000000 ", " 00001000 ", 1) if "libmpr.so" in l and " r-xp " in l else l for l in maps_text.splitlines()) + "\n"
    r_env = run(37, fresh(), maps_override=moved_rx)
    check(not r_env.writes, "libmpr.so text mapped at wrong file offset: nothing written")
    moved_rw = "\n".join(l.replace(" 002d1000 ", " 002d2000 ", 1) if "libmpr.so" in l and " rw-p " in l else l for l in maps_text.splitlines()) + "\n"
    r_env = run(37, fresh(), maps_override=moved_rw)
    check(not r_env.writes, "libmpr.so data mapped at wrong file offset: nothing written")
    no_rw = "\n".join(l for l in maps_text.splitlines() if not ("libmpr.so" in l and " rw-p " in l)) + "\n"
    r_env = run(37, fresh(), maps_override=no_rw)
    check(not r_env.writes, "libmpr.so data mapping missing: nothing written")
    r_env = run(37, fresh(), result_exists=True)
    check(not r_env.writes and not r_env.text, "result file already exists: library does nothing at all")

    return n[0], fails, p


def verify_applied_process_in_unicorn(mpr_path, libs):
    """Apply w37 in MprProcess, extract the exact modified libmpr.so bytes from MprProcess pages,
    execute RateCheck::GetMediaTransferRateInh in Unicorn, then put back with w38 and verify stock restored."""
    from elftools.elf.elffile import ELFFile
    import build_cardspeed400_zv as B

    raw = bytearray(mpr_path.read_bytes())
    elf = ELFFile(mpr_path.open("rb"))
    design = json.loads((HERE / "cardspeed400_zv_v1.json").read_text(encoding="utf8"))

    proc = MprProcess(bytes(raw), DEFAULT_MAPS)
    r37 = M.Run(libs[37], proc).go()
    assert M.outcome(r37.text) == "done"

    # Extract modified bytes back from MprProcess pages at their exact file offsets
    patched_raw = bytearray(raw)
    for region_lo, region_hi, perms, foff, path in proc.regions:
        if not path.endswith("/libmpr.so"):
            continue
        for pa in range(region_lo, region_hi, M.PAGE):
            if pa in proc.pages:
                fo = foff + (pa - region_lo)
                chunk = bytes(proc.pages[pa])
                take = min(len(chunk), len(patched_raw) - fo)
                if take > 0:
                    patched_raw[fo:fo + take] = chunk[:take]

    # Run RateCheck::GetMediaTransferRateInh on the memory image produced by libJit_zv_w37.so
    mu_p, img_p, fsys_p, mc_p = B.load_libmpr_into_unicorn(bytes(patched_raw), elf, patched=False)
    checks = [
        # (card_rate, card_type, cap, codec, vq, fps, dual, snq_fps, expected_inh)
        (240, 3, 0, 0, 46, 9, 0, 6, 0),       # V30 + XAVC S 4K 120p 280M -> ALLOWED
        (240, 3, 0, 5, 46, 9, 0, 6, 0),       # V30 + XAVC HS 4K 120p 280M -> ALLOWED
        (240, 3, 0, 10, 51, 7, 0, 6, 0),      # V30 + XAVC S-I HD 60p 222M -> ALLOWED
        (240, 3, 0, 9, 15, 1, 0, 6, 0),       # V30 + XAVC S-I 4K 24p 240M -> ALLOWED
        (240, 3, 0, 9, 20, 2, 0, 6, 0),       # V30 + XAVC S-I 4K 25p 250M -> ALLOWED
        (240, 3, 0, 9, 16, 3, 0, 6, 0),       # V30 + XAVC S-I 4K 30p 300M -> ALLOWED
        (480, 4, 0, 9, 16, 3, 0, 6, 0),       # V60 + XAVC S-I 4K 30p 300M -> ALLOWED
        (80, 3, 0, 9, 15, 1, 0, 6, 0x2000),   # Class 10 + XAVC S-I 4K 24p 240M -> BLOCKED
        (240, 3, 0, 9, 19, 5, 0, 6, 0x4000),  # V30 + XAVC S-I 4K 50p 500M -> BLOCKED
        (480, 4, 0, 9, 19, 5, 0, 6, 0x4000),  # V60 + XAVC S-I 4K 50p 500M -> BLOCKED
        (480, 4, 0, 9, 17, 7, 0, 6, 0x4000),  # V60 + XAVC S-I 4K 60p 600M -> BLOCKED
        (480, 4, 1, 9, 15, 1, 0, 120, 0x8000),  # V60 + S&Q 4K 120p S-I (1200M) -> BLOCKED
        (720, 4, 0, 9, 17, 7, 0, 6, 0),       # V90 + XAVC S-I 4K 60p 600M -> ALLOWED
    ]
    for crate, ctype, cap, codec, vq, fps, dual, snq_fps, want in checks:
        got, _ = B.eval_rate_check(mu_p, img_p, fsys_p, mc_p, crate, ctype, cap, codec, vq, fps, dual, snq_fps)
        assert got == want, f"w37-applied libmpr.so (rate={crate}, codec={codec}, vq={vq}): got {got:#x}, want {want:#x}"

    # Now put back with w38 and verify stock behavior is restored
    r38 = M.Run(libs[38], proc).go()
    assert M.outcome(r38.text) == "done"
    restored_raw = bytearray(raw)
    for region_lo, region_hi, perms, foff, path in proc.regions:
        if not path.endswith("/libmpr.so"):
            continue
        for pa in range(region_lo, region_hi, M.PAGE):
            if pa in proc.pages:
                fo = foff + (pa - region_lo)
                chunk = bytes(proc.pages[pa])
                take = min(len(chunk), len(restored_raw) - fo)
                if take > 0:
                    restored_raw[fo:fo + take] = chunk[:take]
    assert bytes(restored_raw) == bytes(raw), "w38 did not restore exact stock libmpr.so bytes"
    mu_r, img_r, fsys_r, mc_r = B.load_libmpr_into_unicorn(bytes(restored_raw), elf, patched=False)
    for vq, fps in ((15, 1), (16, 3), (20, 2)):
        got, _ = B.eval_rate_check(mu_r, img_r, fsys_r, mc_r, 480, 4, 0, 9, vq, fps, 0, 6)
        assert got == 0x4000, f"restored stock vq={vq} on V60: got {got:#x}, want 0x4000"
    print(f"PASS  w37-applied and w38-restored libmpr.so verified end-to-end in Unicorn ({len(checks)} functional cases + exact byte restore)")


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if len(args) < 4:
        raise SystemExit("usage: emu_cs400_zv.py DESIGN_JSON LIB36 LIB37 LIB38 [LIBMPR_SO]")
    design = json.loads(Path(args[0]).read_text(encoding="utf8"))
    libs = {36: args[1], 37: args[2], 38: args[3]}
    mpr_path = Path(args[4]) if len(args) >= 5 else None
    mpr_bytes = mpr_path.read_bytes() if mpr_path else sparse_libmpr_from_design(design)
    n_checks, fails, _ = run_elf_suite(design, libs, mpr_bytes)
    print(f"{design['design']}: {n_checks} ELF checks, {len(fails)} failed")
    if fails:
        raise SystemExit(1)
    if mpr_path:
        verify_applied_process_in_unicorn(mpr_path, libs)
    print(f"{design['design']}: all checks passed (OFFLINE-EMULATED ONLY)")


if __name__ == "__main__":
    main()
