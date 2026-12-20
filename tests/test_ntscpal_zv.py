"""Offline tests for ZV-E1 2.02 ntscpal_zve1_v1 (warm-resume NTSC/PAL popup suppress).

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
DESIGN_PATH = ROOT / "windows/tools/modding/designs/ntscpal_zve1_v1.json"
HELPER = CT6 / "helper_zv"
CONTRIB = ROOT / "contrib/zv-e1/ntscpal"
sys.path.insert(0, str(CT6))
import zv_apply  # noqa: E402
import zv_run  # noqa: E402

EXPECTED_SHA = {
    "n36": ("libJit_zv_n36.so", 15384, "14a101af541793bce5909f6b9ea43214123673e22eb977e88abd85739bac845e"),
    "n37": ("libJit_zv_n37.so", 17328, "1809721527530940f996c8cd8029b1ec3c1e0fa82d83bb4ec902f3fb731dbb78"),
    "n38": ("libJit_zv_n38.so", 17112, "92098105e8c2a684fe04e20940261758ab8747b7f33727bccaa78c0720ca72a4"),
}


def test_design_metadata_and_pins():
    d = json.loads(DESIGN_PATH.read_text(encoding="utf8"))
    assert d["design"] == "ntscpal_zve1_v1"
    assert d["build"] == "zve1_202"
    assert len(d["patches"]) == 2
    assert len(d["guards"]) == 5
    for key, (name, sz, sha) in EXPECTED_SHA.items():
        assert zv_run.WRITE_STEPS[key][:2] == (name, sha)
        p = HELPER / name
        assert p.is_file() and p.stat().st_size == sz <= 65520
        assert hashlib.sha256(p.read_bytes()).hexdigest() == sha


def test_levels_and_cli_selftest():
    assert zv_run.LEVELS["n36"] == 3536
    assert zv_run.LEVELS["n37"] == 3537
    assert zv_run.LEVELS["n38"] == 3538
    assert zv_apply.plan_for(zv_apply.STEPS["ntscpal"], True) == ("n36", "n37")
    for what in ("ntscpal-check", "ntscpal", "ntscpal-putback"):
        r = subprocess.run(
            [sys.executable, "-I", "-B", str(CT6 / "zv_apply.py"), what, "--selftest"],
            capture_output=True, text=True, encoding="utf8", errors="replace",
        )
        assert r.returncode == 0, (what, r.stdout[-400:], r.stderr[-400:])
        assert "every check passed" in r.stdout or "Self-test only" in r.stdout
    for k, lv in (("n36", 36), ("n37", 37), ("n38", 38)):
        with patch.object(zv_run, "WHICH", k):
            res = zv_run.write_result(f"readcheck 1 level {lv}\neuid 0\nDONE: ok\n== done\n".encode())
            assert res["header_ok"] and res["s3"]["ok"]


def test_zero_leaks():
    forbidden = (b"/" + b"Users/", b"." + b"paradev", b"D08D" + b"601F53D9")
    for p in (
        DESIGN_PATH,
        CONTRIB / "README.md",
        CONTRIB / "build_ntscpal.py",
        CONTRIB / "expected_pb_ntscpal_zve1_v1.h",
        CONTRIB / "ntscpal_zve1_v1.json",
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
    import build_ntscpal as B  # noqa: E402

    z = Path(appfw).read_bytes()
    built = {k: (HELPER / n, sha, sz) for k, (n, sz, sha) in EXPECTED_SHA.items()}
    log = []
    B.emu_logic(z, log)
    B.emu_elf(z, built, log)
    assert len(log) == 2 and all(x.startswith("PASS ") for x in log)
