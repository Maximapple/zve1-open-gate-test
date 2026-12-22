r"""Emulation of the three libraries of cineei_hud_zv_v1 (zv_cineei_hud.c: levels 40 check / 41 apply / 42 put back) in Unicorn
against the simulated appFw.so process of contrib/zv-e1/dsq/builder/emu_pb_zv.py (real ZV-E1 2.02 appFw.so at load base 0x7f60c49000,
the camera's own maps list, every relocation applied, /proc/self/mem as pread64 / pwrite64 inside mapped ranges only). Offline; nothing sent.

  python -I -B emu_cineei_hud.py LIB40 LIB41 LIB42 APPFW_SO MAPS_FILE [HEADER_H]
"""
import hashlib
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "dsq/builder"))
sys.dont_write_bytecode = True
import emu_pb_zv as E  # noqa: E402

ZV_SHA = "88146fa5f5844b45de9f20ab5f1750aa6e821e10658af37f88ce7d4d76a833f8"
BASE = E.BASE
PATCH_VA = 0x2496990
G1_VA = 0x2496980
G2_VA = 0x2496994
OLD_B = bytes.fromhex("e1179f1a")
NEW_B = bytes.fromhex("01008052")


class S(set):
    __hash__ = None

    def __eq__(self, o):
        return o in self


def parse_c_array(text, name):
    m = re.search(r"%s\[\w+\]\s*=\s*\{([^}]+)\}" % name, text)
    assert m, name
    return bytes(int(x, 16) for x in re.findall(r"0x([0-9a-fA-F]+)", m.group(1)))


def main(l40, l41, l42, appfw_path, maps_path, header=None):
    z = Path(appfw_path).read_bytes()
    assert hashlib.sha256(z).hexdigest() == ZV_SHA, "not the ZV-E1 2.02 appFw.so"
    h = Path(header or HERE / "expected_ch_cineei_hud_zv_v1.h").read_text(encoding="utf8")
    g1_b = parse_c_array(h, "ch_g1")
    g2_b = parse_c_array(h, "ch_g2")
    assert parse_c_array(h, "ch_old") == OLD_B and parse_c_array(h, "ch_new") == NEW_B
    assert int(re.search(r"CH_PATCH_VA 0x([0-9a-f]+)u", h).group(1), 16) == PATCH_VA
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

    check(rd(base, PATCH_VA, 4) == OLD_B, "stock process: 0x2496990 holds e1179f1a (cset w1, eq)")
    check(rd(base, G1_VA, len(g1_b)) == g1_b and rd(base, G2_VA, len(g2_b)) == g2_b, "stock process: both 16-byte guards match")
    start = snap(base)

    # level 40 at stock
    p = base.clone(); r = run(l40, p)
    check("verdict: READY" in r.text and not r.writes and not diff(start, snap(p)), "check at stock: READY, no write, memory unchanged")
    check(getattr(r, "opened_mem_flags", None) == 0, "level 40 opened /proc/self/mem read-only (flags %r)" % getattr(r, "opened_mem_flags", None))

    # apply
    p = base.clone(); r = run(l41, p)
    d = diff(start, snap(p))
    check("DONE: every site holds the target bytes (apply)" in r.text, "apply on stock: DONE")
    check(len(r.writes) == 1 and r.writes[0][0] == BASE + PATCH_VA and r.writes[0][1] == 4 and r.writes[0][2] == NEW_B,
          "apply: exactly one write of 4 bytes at 0x2496990 = 01008052")
    check(d and all(BASE + PATCH_VA <= a < BASE + PATCH_VA + 4 for a in d) and rd(p, PATCH_VA, 4) == NEW_B,
          "apply: memory differs only in 0x2496990..0x2496993 (%d bytes differ)" % len(d))
    applied = p.clone()

    # check after apply + idempotency + put back
    r = run(l40, p)
    check("verdict: APPLIED" in r.text and not r.writes, "check after apply: APPLIED, no write")
    r = run(l41, p)
    check("NOTHING TO DO" in r.text and not r.writes, "apply again: NOTHING TO DO, no write")
    r = run(l42, p)
    check("DONE: every site holds the target bytes (put back)" in r.text and len(r.writes) == 1 and r.writes[0][1:] == (4, OLD_B),
          "put back: DONE, one write of 4 bytes = e1179f1a")
    check(not diff(start, snap(p)), "put back: process equals stock bit for bit")
    r = run(l42, p)
    check("NOTHING TO DO" in r.text and not r.writes, "put back at stock: NOTHING TO DO, no write")

    # refusals: every byte of both 16-byte guards (32 cases)
    n_cases = 0
    for gva, gb in ((G1_VA, g1_b), (G2_VA, g2_b)):
        for k in range(len(gb)):
            p = base.clone()
            cur = bytearray(rd(p, gva, len(gb))); cur[k] ^= 0x40
            assert p.write(BASE + gva, bytes(cur))
            before = snap(p)
            r = run(l41, p)
            if r.writes or "refused" not in r.text or diff(before, snap(p)):
                check(False, "apply refuses changed byte %d of guard %#x" % (k, gva))
            n_cases += 1
    check(True, "apply refuses a changed byte in both guards (%d cases): refused, nothing written" % n_cases)

    for tag, pat in (("NOP", bytes.fromhex("1f2003d5")), ("partial", NEW_B[:2] + OLD_B[2:]), ("all ones", b"\xff" * 4)):
        p = base.clone(); assert p.write(BASE + PATCH_VA, pat); before = snap(p)
        r = run(l41, p)
        check(not r.writes and "refused" in r.text and not diff(before, snap(p)), "apply refuses site holding %s" % tag)
        p = applied.clone(); assert p.write(BASE + PATCH_VA, pat); before = snap(p)
        r = run(l42, p)
        check(not r.writes and "refused" in r.text and not diff(before, snap(p)), "put back refuses site holding %s" % tag)

    for gva, gb in ((G1_VA, g1_b), (G2_VA, g2_b)):
        p = applied.clone(); cur = bytearray(rd(p, gva, len(gb))); cur[3] ^= 0x01
        assert p.write(BASE + gva, bytes(cur)); before = snap(p)
        r = run(l42, p)
        check(not r.writes and "refused" in r.text and not diff(before, snap(p)), "put back refuses changed guard %#x" % gva)

    # failure / rollback
    for mode in ("fail_write", "unseen_write"):
        p = base.clone(); r = run(l41, p, **{mode: [1]})
        check("NOT DONE: a step failed" in r.text and not diff(start, snap(p)), "apply, write 1 %s: NOT DONE, restored" % mode)
        p = applied.clone(); before = snap(p); r = run(l42, p, **{mode: [1]})
        check("NOT DONE: a step failed" in r.text and not diff(before, snap(p)), "put back, write 1 %s: NOT DONE, restored" % mode)

    p = base.clone(); r = run(l41, p, short_write=[1])
    check("DONE: every site holds the target bytes (apply)" in r.text and rd(p, PATCH_VA, 4) == NEW_B,
          "apply, short write completed in second write: DONE")
    p = applied.clone(); r = run(l42, p, short_write=[1])
    check("DONE: every site holds the target bytes (put back)" in r.text and not diff(start, snap(p)),
          "put back, short write completed in second write: DONE")
    p = base.clone(); r = run(l41, p, short_write=[1], fail_write=[2])
    check("NOT DONE: a step failed" in r.text and not diff(start, snap(p)),
          "apply, short write + rest fails: NOT DONE, restored to stock")
    p = applied.clone(); before = snap(p); r = run(l42, p, short_write=[1], fail_write=[2])
    check("NOT DONE: a step failed" in r.text and not diff(before, snap(p)),
          "put back, short write + rest fails: NOT DONE, restored to applied")
    p = base.clone(); r = run(l41, p, short_write=[1], fail_write=[2, 3])
    check("UNDO INCOMPLETE" in r.text and diff(start, snap(p)),
          "apply, short write + rest fails + restore fails: UNDO INCOMPLETE")
    p = applied.clone(); before = snap(p); r = run(l42, p, short_write=[1], fail_write=[2, 3])
    check("UNDO INCOMPLETE" in r.text and diff(before, snap(p)),
          "put back, short write + rest fails + restore fails: UNDO INCOMPLETE")

    # environment checks
    p = base.clone(); r = run(l41, p, result_exists=True)
    check(not r.writes and not r.result and not diff(start, snap(p)), "result file already exists: nothing done")
    nomap = "\n".join(ln for ln in maps.splitlines() if "appFw.so" not in ln) + "\n"
    p = base.clone(); r = run(l41, p, maps_override=nomap)
    check(not r.writes and "nothing is written" in r.text, "no appFw.so mapping: nothing written")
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
