r"""Emulation of the three libraries of ceiiso_zv_v1 (zv_ceiiso.c: levels 40 check / 41 apply / 42 put back) in Unicorn against the simulated appFw.so process of contrib/zv-e1/dsq/builder/emu_pb_zv.py
(the real 2.02 file at the real load base 0x7f60c49000, the camera's own maps list, every relocation applied, /proc/self/mem as pread64 / pwrite64 inside mapped ranges only). Offline; nothing is sent anywhere.
  python -I -B emu_ceiiso.py LIB40 LIB41 LIB42 APPFW_SO MAPS_FILE [HEADER_H]
What is proved (each line printed PASS / FAIL):
  * only the system calls the kit's libraries make; level 40 opens /proc/self/mem read-only and writes nothing;
  * apply on stock: DONE, exactly ONE write of 8 bytes at 0x5a79920 (the SA class-map slot) and its value is (load base + 0x4c1ff60) = the live ALCIN_UUD pointer; the memory afterwards differs from the start
    only in that slot; apply again: NOTHING TO DO, no write; check: APPLIED; put back: DONE, the process equals the start bit for bit; put back at stock: NOTHING TO DO;
  * the pointer is NOT a constant of the library: the helper writes the 8 bytes it read from the live source slot after checking them against (load base + 0x4c1ff60); one load base is simulated here;
  * REFUSALS write nothing: every byte of each of the 7 guards (56 cases), a slot that holds anything but 0 (apply) / the source pointer (put back): zero-filled, the LAX pointer, a constant, a half pointer;
  * a write that FAILS or is ACCEPTED BUT NOT SEEN at the first write of apply / put back ends "NOT DONE ... put back" with the whole process equal to the state before the run; a write that is cut short
    (half, then the rest) still ends DONE; one whose rest fails ends NOT DONE with the half written slot restored; if the restore fails too: "UNDO INCOMPLETE";
  * a result file that already exists: the library does nothing at all; no appFw.so mapping, two mappings, /proc/self/mem not openable: nothing is written.
Not proved: that the camera behaves (research/ceiiso/emu_ceiiso_engine.py does the engine side on real engine code)."""
import hashlib
import re
import struct
import sys
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "dsq/builder"))
sys.dont_write_bytecode = True
import emu_pb_zv as E  # noqa: E402
ZV_SHA = "88146fa5f5844b45de9f20ab5f1750aa6e821e10658af37f88ce7d4d76a833f8"
BASE = E.BASE
SA, SRC, SRC_ADD = 0x5A79920, 0x5A79908, 0x4C1FF60


class S(set):
    __hash__ = None

    def __eq__(self, o):
        return o in self


def main(l40, l41, l42, appfw_path, maps_path, header=None):
    z = Path(appfw_path).read_bytes()
    assert hashlib.sha256(z).hexdigest() == ZV_SHA, "not the ZV-E1 2.02 appFw.so"
    h = Path(header or HERE / "built/expected_ce_ceiiso_zv_v1.h").read_text(encoding="utf8")
    guards = [(int(a, 16), int(k), int(v, 16)) for a, k, v in re.findall(r"\{ 0x([0-9a-f]+)u, (\d)u, 0x([0-9a-f]+)ull \}", h)]
    assert len(guards) == 7 and int(re.search(r"CE_DST_VA 0x([0-9a-f]+)u", h).group(1), 16) == SA and int(re.search(r"CE_SRC_VA 0x([0-9a-f]+)u", h).group(1), 16) == SRC
    maps = Path(maps_path).read_text()
    E.TREES.clear()
    base = E.Process(z, maps, {"trees": []})
    ok = [0, 0]

    def check(c, t):
        ok[0 if c else 1] += 1
        print(("PASS  " if c else "FAIL  ") + t, flush=True)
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
    want_ptr = struct.pack("<Q", BASE + SRC_ADD)
    check(rd(base, SA, 8) == bytes(8) and rd(base, SRC, 8) == want_ptr, "stock process: the SA slot is empty, the ALCIN_UUD slot holds load base + 0x4c1ff60 (relocation applied)")
    for va, kind, val in guards:
        check(rd(base, va, 8) == struct.pack("<Q", (BASE + val) if kind else val), "stock process: guard %#x as designed" % va)
    start = snap(base)
    # level 40 at stock
    p = base.clone(); r = run(l40, p)
    check("verdict: READY" in r.text and not r.writes and not diff(start, snap(p)), "check at stock: READY, no write, memory unchanged")
    check(getattr(r, "opened_mem_flags", None) == 0, "level 40 opened /proc/self/mem read-only (flags %r)" % getattr(r, "opened_mem_flags", None))
    # apply
    p = base.clone(); r = run(l41, p)
    d = diff(start, snap(p))
    check("DONE: every site holds the target bytes (apply)" in r.text, "apply on stock: DONE")
    check(len(r.writes) == 1 and r.writes[0][0] == BASE + SA and r.writes[0][1] == 8 and r.writes[0][2] == want_ptr, "apply: exactly one write of 8 bytes at the SA slot with the live pointer %s" % want_ptr.hex())
    check(d and all(BASE + SA <= a < BASE + SA + 8 for a in d) and rd(p, SA, 8) == want_ptr, "apply: the memory differs from the start only in the SA slot, which holds load base + 0x4c1ff60 (%d bytes differ)" % len(d))
    applied = p.clone()
    r = run(l40, p)
    check("verdict: APPLIED" in r.text and not r.writes, "check after apply: APPLIED, no write")
    r = run(l41, p)
    check("NOTHING TO DO" in r.text and not r.writes, "apply again: NOTHING TO DO, no write")
    r = run(l42, p)
    check("DONE: every site holds the target bytes (put back)" in r.text and len(r.writes) == 1 and r.writes[0][1:] == (8, bytes(8)), "put back: DONE, one write of 8 zero bytes")
    check(not diff(start, snap(p)), "put back: the process equals the start bit for bit")
    r = run(l42, p)
    check("NOTHING TO DO" in r.text and not r.writes, "put back at stock: NOTHING TO DO, no write")
    # refusals
    n_cases = 0
    for va, kind, val in guards:
        for k in range(8):
            p = base.clone()
            cur = bytearray(rd(p, va, 8)); cur[k] ^= 0x40
            assert p.write(BASE + va, bytes(cur))
            before = snap(p)
            r = run(l41, p)
            ok_ = (not r.writes) and "refused" in r.text and not diff(before, snap(p))
            if not ok_:
                check(False, "apply refuses a changed byte %d of guard %#x (writes %d)" % (k, va, len(r.writes)))
            n_cases += 1
    check(True, "apply refuses a changed byte in each of the 7 guards x 8 bytes (%d cases): refused, nothing written, memory unchanged (a FAIL line above would name an exception)" % n_cases)
    for tag, pat in (("a constant", struct.pack("<Q", 0x1234567890)), ("the LAX pointer", struct.pack("<Q", BASE + 0x4C17F60)), ("a half pointer", want_ptr[:4] + bytes(4)), ("all ones", b"\xff" * 8)):
        p = base.clone(); assert p.write(BASE + SA, pat); before = snap(p)
        r = run(l41, p)
        check(not r.writes and "refused" in r.text and not diff(before, snap(p)), "apply refuses a slot that holds %s" % tag)
        p = applied.clone(); assert p.write(BASE + SA, pat); before = snap(p)
        r = run(l42, p)
        check(not r.writes and "refused" in r.text and not diff(before, snap(p)), "put back refuses a slot that holds %s" % tag)
    for va, kind, val in guards:
        p = applied.clone(); cur = bytearray(rd(p, va, 8)); cur[3] ^= 0x01; assert p.write(BASE + va, bytes(cur)); before = snap(p)
        r = run(l42, p)
        check(not r.writes and "refused" in r.text and not diff(before, snap(p)), "put back refuses a changed guard %#x" % va)
    # failures
    for mode in ("fail_write", "unseen_write"):
        p = base.clone(); r = run(l41, p, **{mode: [1]})
        check("NOT DONE: a step failed" in r.text and not diff(start, snap(p)), "apply, write 1 %s: NOT DONE, the process equals the start" % mode)
        p = applied.clone(); before = snap(p); r = run(l42, p, **{mode: [1]})
        check("NOT DONE: a step failed" in r.text and not diff(before, snap(p)), "put back, write 1 %s: NOT DONE, the process equals the applied state" % mode)
    p = base.clone(); r = run(l41, p, short_write=[1])
    check("DONE: every site holds the target bytes (apply)" in r.text and rd(p, SA, 8) == want_ptr and not (diff(start, snap(p)) - {BASE + SA + k for k in range(8)}), "apply, write 1 cut short (half, then the rest in a second write): still DONE with the full pointer")
    p = applied.clone(); r = run(l42, p, short_write=[1])
    check("DONE: every site holds the target bytes (put back)" in r.text and not diff(start, snap(p)), "put back, write 1 cut short: still DONE, the process equals the start")
    p = base.clone(); r = run(l41, p, short_write=[1], fail_write=[2])
    check("NOT DONE: a step failed" in r.text and not diff(start, snap(p)), "apply, write 1 cut short and its rest fails: NOT DONE, the half pointer is restored, the process equals the start")
    p = applied.clone(); before = snap(p); r = run(l42, p, short_write=[1], fail_write=[2])
    check("NOT DONE: a step failed" in r.text and not diff(before, snap(p)), "put back, write 1 cut short and its rest fails: NOT DONE, the process equals the applied state")
    p = base.clone(); r = run(l41, p, short_write=[1], fail_write=[2, 3])
    check("UNDO INCOMPLETE" in r.text and diff(start, snap(p)), "apply: write 1 cut short, its rest fails, the restore fails: UNDO INCOMPLETE (the half-written slot stays; cold boot says the text)")
    p = applied.clone(); before = snap(p); r = run(l42, p, short_write=[1], fail_write=[2, 3])
    check("UNDO INCOMPLETE" in r.text and diff(before, snap(p)), "put back: write 1 cut short, its rest fails, the restore fails: UNDO INCOMPLETE")
    # environment
    p = base.clone(); r = run(l41, p, result_exists=True)
    check(not r.writes and not r.result and not diff(start, snap(p)), "a result file that already exists: nothing at all is done")
    nomap = "\n".join(ln for ln in maps.splitlines() if "appFw.so" not in ln) + "\n"
    p = base.clone(); r = run(l41, p, maps_override=nomap)
    check(not r.writes and "nothing is written" in r.text, "no appFw.so mapping in /proc/self/maps: nothing written")
    two = maps.rstrip("\n") + "\n" + next(ln for ln in maps.splitlines() if "appFw.so" in ln and " r-xp 00000000" in ln) + "\n"
    p = base.clone(); r = run(l41, p, maps_override=two)
    check(not r.writes and "nothing is written" in r.text, "two appFw.so mappings: nothing written")
    p = base.clone(); r = run(l41, p, fail_mem_open=True)
    check(not r.writes and "nothing is written" in r.text, "/proc/self/mem cannot be opened: nothing written")
    print("%d passed, %d failed" % tuple(ok))
    return ok[1] == 0


if __name__ == "__main__":
    if len(sys.argv) < 6:
        print(__doc__)
        raise SystemExit(1)
    raise SystemExit(0 if main(*sys.argv[1:7]) else 1)
