r"""Run the three card-speed helper libraries of the ZV-E1 (levels 18 check, 19 apply, 20 put back; design cardspeed_off_zv_v1) in Unicorn against a simulated
camera process, and prove what they do. Offline; nothing is sent anywhere.

  python -B emu_cs_zv.py DESIGN_JSON LIB18 LIB19 LIB20 LIBMPR CAMERA_MAPS EMU_PB_ZV_DIR

The process model is the de-squeeze helper emulator's (emu_pb_zv.py in this folder, a copy of the de-squeeze step's helper emulator: the camera's real /proc/self/maps, /proc/self/mem as
pread64 / pwrite64 inside mapped regions only, -EIO elsewhere, the kit's system-call whitelist), with the real ZV-E1 2.02 libmpr.so mapped at the base
the real camera reported. The expectations come from the design JSON. Checks per scenario: only the two site words change (compared page by page), exactly
the writes the design names, a refusal writes nothing, a write that fails / is cut short / does not land rolls everything back.
"""
import json
import struct
import sys
from pathlib import Path

sys.dont_write_bytecode = True
M = None


def load(dirpath):
    global M
    sys.path.insert(0, dirpath)
    import emu_pb_zv as m
    M = m


class MprProcess:
    """The simulated process: libmpr.so as the maps list shows it (text r-xp from file offset 0), the file's bytes (the text has no relocations)."""

    def __init__(self, libmpr, maps_text):
        self.z, self.maps_text = libmpr, maps_text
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



def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    load(args[6])
    # reuse the generic page-wise read / write of the de-squeeze process model
    for name in ("read", "write", "munmap", "mmap"):
        setattr(MprProcess, name, getattr(M.Process, name))
    design = json.loads(Path(args[0]).read_text(encoding="utf8"))
    libs = {18: args[1], 19: args[2], 20: args[3]}
    mpr = Path(args[4]).read_bytes()
    maps_text = Path(args[5]).read_text()
    fails, n = [], [0]

    def check(cond, text):
        n[0] += 1
        print(("PASS  " if cond else "FAIL  ") + text)
        if not cond:
            fails.append(text)

    template = MprProcess(mpr, maps_text)
    BASE = template.base
    sites = [(int(s["va"], 16), bytes.fromhex(s["stock"]), bytes.fromhex(s["new"])) for s in design["sites"]]
    g_va, g_len = int(design["guard"]["va"], 16), design["guard"]["len"]
    guard = bytes.fromhex(design["guard"]["stock"])
    assert mpr[g_va:g_va + g_len] == guard

    def fresh():
        return template.clone()

    def run(level, proc, **kw):
        # Run uses proc.maps_text and proc.read/write/mmap/munmap
        return M.Run(libs[level], proc, **kw).go()

    def memory_is(proc, applied_sites):
        """Every written page equals the file with the named sites applied."""
        want = {}
        for pa in proc.written:
            want[pa] = bytearray(fresh().page(pa))
        for va, old, new in sites:
            if va in applied_sites:
                a = BASE + va
                pa = a & ~(M.PAGE - 1)
                want.setdefault(pa, bytearray(fresh().page(pa)))[a - pa:a - pa + 4] = new
        for pa in set(proc.written) | set(want):
            ref = want.get(pa, bytearray(fresh().page(pa)))
            if bytes(proc.page(pa)) != bytes(ref):
                return False
        return True

    SV = {va for va, o, nw in sites}
    # 1. check on stock
    p = fresh()
    r = run(18, p)
    check(r.fault is None and not r.bad and M.outcome(r.text) == "ready" and not r.writes and not p.written, "check (18) on stock: READY, no write, only the kit's system calls")
    check(getattr(r, "opened_mem_flags", None) == 0, "check opens /proc/self/mem read-only")
    # 2. apply
    p = fresh()
    r = run(19, p)
    check(r.fault is None and not r.bad and M.outcome(r.text) == "done", "apply (19) on stock: DONE")
    check(r.opened_mem_flags == M.O_RDWR, "apply opens /proc/self/mem read-write")
    check(len(r.writes) == len(sites) and all(w[0] - BASE == s[0] and w[2] == s[2] and w[1] == 4 for w, s in zip(r.writes, sites)),
          "apply makes exactly %d writes of 4 bytes, to the design's sites, in order, with the design's instruction (NOP)" % len(sites))
    check(memory_is(p, SV), "after apply every written page equals the file with exactly the two sites NOPed (nothing else changed)")
    r = run(18, p)
    check(M.outcome(r.text) == "applied" and not r.writes, "check on the applied state: APPLIED")
    r = run(19, p)
    check(M.outcome(r.text) == "nothing to do" and not r.writes, "apply again: NOTHING TO DO")
    r = run(20, p)
    check(r.fault is None and not r.bad and M.outcome(r.text) == "done" and len(r.writes) == len(sites) and
          [w[0] - BASE for w in r.writes] == [s[0] for s in reversed(sites)], "put back (20): DONE, the sites in reverse order")
    check(memory_is(p, set()), "after put back every written page equals the file")
    r = run(20, p)
    check(M.outcome(r.text) == "nothing to do" and not r.writes, "put back again: NOTHING TO DO")
    # 3. refusal: every byte of the guard range and of the ELF header mutated, one at a time
    elf = bytes.fromhex(design["elf_header"]["stock"])
    site_bytes = {va + k for va, o, nw in sites for k in range(4)}
    bad_list = []
    count = 0
    for what, base_off, ln in (("guard", g_va, g_len), ("ELF header", 0, 64)):
        for k in range(ln):
            off = base_off + k
            if off in site_bytes:
                continue
            p = fresh()
            a = BASE + off
            cur = p.read(a, 1)
            p.write(a, bytes([cur[0] ^ 0x10]))
            before = {pa: bytes(p.page(pa)) for pa in p.written}
            for lvl in (19, 20):
                r = run(lvl, p)
                count += 1
                if not (r.fault is None and not r.bad and not r.writes and "nothing is written" in r.text and
                        before == {pa: bytes(p.page(pa)) for pa in p.written}):
                    bad_list.append((what, hex(off), lvl))
    check(not bad_list, "apply and put back refuse when any ONE byte of the %d-byte guard range or of the 64-byte ELF header differs (%d runs): nothing written %s" % (g_len, count, bad_list[:3]))
    for k, (va, old, new) in enumerate(sites):
        p = fresh()
        p.write(BASE + va, bytes.fromhex("deadbeef"))
        r = run(19, p)
        r2 = run(20, p)
        check(not r.writes and not r2.writes and "holds neither instruction" in r.text, "site %d (%#x) holding another instruction: apply and put back write nothing" % (k, va))
    # 4. write failures: each write, three ways, apply and put back
    ok = True
    for mode in ("fail_write", "unseen_write", "short_write"):
        for k in range(1, len(sites) + 1):
            p = fresh()
            r = run(19, p, **{mode: k})
            if not (r.fault is None and not r.bad and M.outcome(r.text) == "rolled back" and memory_is(p, set())):
                ok = False
                print("   apply %s at write %d -> %s" % (mode, k, M.outcome(r.text)))
            p = fresh()
            run(19, p)
            r = run(20, p, **{mode: k})
            if not (r.fault is None and not r.bad and M.outcome(r.text) == "rolled back" and memory_is(p, SV)):
                ok = False
                print("   put back %s at write %d -> %s" % (mode, k, M.outcome(r.text)))
    check(ok, "a write that fails, is cut short or does not land (each write, 3 ways, apply and put back) ends NOT DONE with the sites as they were")
    # 5. partial states
    for k, (va, old, new) in enumerate(sites):
        p = fresh()
        p.write(BASE + va, new)
        r = run(18, p)
        check(M.outcome(r.text) == "not ready" and not r.writes, "check with only site %d applied: NOT READY (mixed), no write" % k)
        r = run(19, p)
        check(M.outcome(r.text) == "done" and memory_is(p, SV), "apply completes a state with only site %d applied" % k)
        p = fresh()
        p.write(BASE + va, new)
        r = run(20, p)
        check(M.outcome(r.text) == "done" and memory_is(p, set()), "put back returns a state with only site %d applied" % k)
    # 6. environment
    p = fresh()
    r = run(19, p, fail_mem_open=True)
    check(not r.writes and not r.bad, "/proc/self/mem cannot be opened: nothing written")
    no_lib = "\n".join(l for l in maps_text.splitlines() if "libmpr.so" not in l) + "\n"
    r = run(19, fresh(), maps_override=no_lib)
    check(not r.writes and "not mapped" in r.text, "libmpr.so not in the maps list: nothing written")
    moved = "\n".join(l.replace(" 00000000 ", " 00001000 ", 1) if "libmpr.so" in l and " r-xp " in l else l for l in maps_text.splitlines()) + "\n"
    r = run(19, fresh(), maps_override=moved)
    check(not r.writes, "libmpr.so's text mapped from another file offset: nothing written")
    r = run(19, fresh(), result_exists=True)
    check(not r.writes and not r.text, "a result file that already exists: the library does nothing at all")
    print("%s: %d checks, %d failed" % (design["design"], n[0], len(fails)))
    if fails:
        raise SystemExit(1)
    print("%s: all %d checks passed" % (design["design"], n[0]))


if __name__ == "__main__":
    main()
