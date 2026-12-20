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
    "q36": ("libJit_zv_q36.so", 17192, "64fb7962b94e3f21ac985eb52b987210617a796ba7249976a8779244818f79a2"),
    "q37": ("libJit_zv_q37.so", 18744, "993efd43d152769a53b2d6880b14a973ca5eb975bea382af944757748ad1e0b3"),
    "q38": ("libJit_zv_q38.so", 18776, "e40bd040983d6a9ac38e3a4758405dd6397f9ef61abb401c3677c6c1d784ec29"),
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
