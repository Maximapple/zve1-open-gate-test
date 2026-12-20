"""Offline tests for ZV-E1 2.02 dualbaseiso_zv_v1 (800 <-> 12800 toggle).

OFFLINE-EMULATED ONLY — not yet tested on physical hardware.
"""
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parents[1]
CT6 = ROOT / "windows/tools/camera_tests/CT6_memory_read_check"
DESIGN_PATH = ROOT / "windows/tools/modding/designs/dualbaseiso_zv_v1.json"
HELPER = CT6 / "helper_zv"
CONTRIB = ROOT / "contrib/zv-e1/dualbaseiso"
sys.path.insert(0, str(CT6))
import zv_apply  # noqa: E402
import zv_run  # noqa: E402

EXPECTED_SHA = {
    "q36": ("libJit_zv_q36.so", 17368, "a1b7ce797462c3eed6ab16c4de6c9beebd1d06b8345b5bca36029781bbb448f3"),
    "q37": ("libJit_zv_q37.so", 18928, "a125a1f2fe096bd39841c09b81abee039c45b26e35540ef61eeffe35e22c4eb8"),
    "q38": ("libJit_zv_q38.so", 18960, "ecd35ccedb889ee7ada3ec801ec546bbebf8e3a77693028fde7638dbdcbb6a39"),
}


def test_design_metadata_and_pins():
    d = json.loads(DESIGN_PATH.read_text(encoding="utf8"))
    assert d["design"] == "dualbaseiso_zv_v1"
    assert d["build"] == "zve1_202"
    assert d["base_iso"]["low"]["iso"] == 800
    assert d["base_iso"]["high"]["iso"] == 12800
    assert "ftpbkclamp_zv_v1" in d["lifo_note"]
    for key, (name, sz, sha) in EXPECTED_SHA.items():
        assert zv_run.WRITE_STEPS[key][:2] == (name, sha)
        p = HELPER / name
        assert p.is_file() and p.stat().st_size == sz <= 65520
        assert hashlib.sha256(p.read_bytes()).hexdigest() == sha


def test_levels_and_cli_selftest():
    assert zv_run.LEVELS["q36"] == 3436
    assert zv_run.LEVELS["q37"] == 3437
    assert zv_run.LEVELS["q38"] == 3438
    assert zv_apply.plan_for(zv_apply.STEPS["dualbaseiso"], True) == ("q36", "q37")
    for what in ("dualbaseiso-check", "dualbaseiso", "dualbaseiso-putback"):
        r = subprocess.run(
            [sys.executable, "-I", "-B", str(CT6 / "zv_apply.py"), what, "--selftest"],
            capture_output=True, text=True, encoding="utf8", errors="replace",
        )
        assert r.returncode == 0, (what, r.stdout[-400:], r.stderr[-400:])
        assert "every check passed" in r.stdout or "Self-test only" in r.stdout
    for k, lv in (("q36", 36), ("q37", 37), ("q38", 38)):
        with patch.object(zv_run, "WHICH", k):
            res = zv_run.write_result(f"readcheck 1 level {lv}\neuid 0\nDONE: ok\n== done\n".encode())
            assert res["header_ok"] and res["s3"]["ok"]


def test_zero_leaks():
    forbidden = (b"/" + b"Users/", b"." + b"paradev", b"D08D" + b"601F53D9")
    for p in (
        DESIGN_PATH,
        CONTRIB / "README.md",
        CONTRIB / "build_dualbaseiso.py",
        CONTRIB / "expected_pb_dualbaseiso_zv_v1.h",
        CONTRIB / "dualbaseiso_zv_v1.json",
        *(HELPER / n for n, _, _ in EXPECTED_SHA.values()),
    ):
        raw = p.read_bytes()
        for tok in forbidden:
            assert tok not in raw, f"leak {tok!r} in {p}"


def test_unicorn_roundtrip():
    appfw = os.environ.get("ZVE1_APPFW")
    if not appfw or not Path(appfw).is_file():
        pytest.skip("set ZVE1_APPFW to run live Unicorn emulation against appFw.so")
    sys.path.insert(0, str(CONTRIB))
    import build_dualbaseiso as B  # noqa: E402

    z = Path(appfw).read_bytes()
    cave_new, _, hook_specs, _, _, _ = B.build_artifacts(z)
    built = {k: (HELPER / n, sha, sz) for k, (n, sz, sha) in EXPECTED_SHA.items()}
    log = []
    B.emu_logic(z, cave_new, hook_specs, log)
    B.emu_elf(z, built, cave_new, hook_specs, log)
    assert len(log) == 2 and all(x.startswith("PASS ") for x in log)


def test_unicorn_split_vma_roundtrip():
    """Simulate Linux 4.9 splitting appFw.so r-xp at 0x017d7000 after an earlier mprotect."""
    appfw = os.environ.get("ZVE1_APPFW")
    if not appfw or not Path(appfw).is_file():
        pytest.skip("set ZVE1_APPFW to run live Unicorn split-VMA emulation against appFw.so")
    import struct
    from unicorn import UC_ARCH_ARM64, UC_HOOK_INTR, UC_MODE_ARM, Uc
    from unicorn import arm64_const as A

    sys.path.insert(0, str(CONTRIB))
    import build_dualbaseiso as B  # noqa: E402

    z = Path(appfw).read_bytes()
    cave_new, _, hook_specs, _, _, _ = B.build_artifacts(z)
    X = lambda n: getattr(A, f"UC_ARM64_REG_X{n}")
    SO, APP, STACK, STOP = 0x10000000, 0x20000000, 0x30000000, 0x30100000
    SPLIT_MAPS = (
        f"{APP:x}-{APP + 0x017d7000:x} r-xp 00000000 fc:8f 108743 /usr/lib/appFw.so\n"
        f"{APP + 0x017d7000:x}-{APP + 0x017d8000:x} r-xp 017d7000 fc:8f 108743 /usr/lib/appFw.so\n"
        f"{APP + 0x017d8000:x}-{APP + B.APPFW_MAPPED:x} r-xp 017d8000 fc:8f 108743 /usr/lib/appFw.so\n"
    ).encode()

    def run_split(so_path: Path, app_mem: bytearray):
        elf = so_path.read_bytes()
        mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
        mu.mem_map(SO, 0x200000)
        mu.mem_map(APP, B.APPFW_MAPPED)
        mu.mem_map(STACK, 0x100000)
        mu.mem_map(STOP, 0x1000)
        mu.mem_write(APP, bytes(app_mem))
        mu.mem_write(STOP, struct.pack("<I", 0xD503201F))
        e_phoff = struct.unpack_from("<Q", elf, 32)[0]
        e_phentsize, e_phnum = struct.unpack_from("<HH", elf, 54)
        ph = [struct.unpack_from("<IIQQQQQQ", elf, e_phoff + i * e_phentsize) for i in range(e_phnum)]
        for p in ph:
            if p[0] == 1:
                mu.mem_write(SO + p[3], elf[p[2]:p[2] + p[5]])
        dyn = next(p for p in ph if p[0] == 2)
        tags = {}
        for o in range(dyn[2], dyn[2] + dyn[5], 16):
            t, v = struct.unpack_from("<qQ", elf, o)
            if t == 0:
                break
            tags[t] = v
        va2off = lambda va: next(p[2] + va - p[3] for p in ph if p[0] == 1 and p[3] <= va < p[3] + p[5])
        for t, s in ((7, 8), (23, 2)):
            for o in range(va2off(tags[t]), va2off(tags[t]) + tags[s], 24) if t in tags else ():
                where, info, add = struct.unpack_from("<QQq", elf, o)
                assert info & 0xFFFFFFFF == 1027
                mu.mem_write(SO + where, struct.pack("<Q", SO + add))
        ctor = struct.unpack("<Q", mu.mem_read(SO + tags[25], 8))[0]
        st = {"out": bytearray(), "writes": [], "files": {}, "next": 10}

        def cstr(va):
            out = bytearray()
            while (c := mu.mem_read(va + len(out), 1)[0]):
                out.append(c)
            return out.decode()

        def svc(uc, *_):
            nr, a = uc.reg_read(X(8)), [uc.reg_read(X(i)) for i in range(6)]
            ret = 0
            if nr == 56:
                ret = st["next"]
                st["next"] += 1
                st["files"][ret] = [cstr(a[1]), 0]
            elif nr == 57:
                st["files"].pop(a[0])
            elif nr == 63:
                name, pos = st["files"][a[0]]
                chunk = SPLIT_MAPS[pos:pos + a[2]] if name == "/proc/self/maps" else b""
                if chunk:
                    uc.mem_write(a[1], chunk)
                st["files"][a[0]][1] += len(chunk)
                ret = len(chunk)
            elif nr == 64:
                st["out"] += uc.mem_read(a[1], a[2])
                ret = a[2]
            elif nr == 67:
                o = a[3] - APP
                uc.mem_write(a[1], bytes(app_mem[o:o + a[2]]))
                ret = a[2]
            elif nr == 68:
                st["writes"].append(a[3] - APP)
                data = bytes(uc.mem_read(a[1], a[2]))
                uc.mem_write(a[3], data)
                app_mem[a[3] - APP:a[3] - APP + a[2]] = data
                ret = a[2]
            elif nr in (61, 175):
                ret = 0
            else:
                raise AssertionError(f"unhandled syscall {nr}")
            uc.reg_write(X(0), ret & 0xFFFFFFFFFFFFFFFF)

        mu.hook_add(UC_HOOK_INTR, svc)
        mu.reg_write(A.UC_ARM64_REG_SP, STACK + 0x80000)
        mu.reg_write(X(30), STOP)
        mu.emu_start(ctor, STOP, count=2_000_000)
        return st["out"].decode("utf8", "replace"), st["writes"]

    mem = bytearray(z[:B.APPFW_MAPPED])
    stock_sha = hashlib.sha256(mem).hexdigest()
    txt, w = run_split(HELPER / "libJit_zv_q36.so", mem)
    assert "verdict: READY" in txt and not w, txt
    txt, w = run_split(HELPER / "libJit_zv_q37.so", mem)
    assert "DONE:" in txt and w, txt
    assert mem[B.RX_CAVE_BASE:B.RX_CAVE_BASE + len(cave_new)] == cave_new
    for _, va, nb in hook_specs:
        assert mem[va:va + 4] == nb
    txt, w = run_split(HELPER / "libJit_zv_q38.so", mem)
    assert "DONE:" in txt and hashlib.sha256(mem).hexdigest() == stock_sha, txt
