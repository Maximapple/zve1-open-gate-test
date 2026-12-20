"""Offline tests for ZV-E1 2.02 ARRI LogC4/AWG4 & RED Log3G10/RWG curves.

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
DESIGNS = ROOT / "windows/tools/modding/designs"
HELPER = CT6 / "helper_zv"
CONTRIB = ROOT / "contrib/zv-e1/arrired"
sys.path.insert(0, str(CT6))
import zv_apply  # noqa: E402
import zv_run  # noqa: E402

EXPECTED_SHA = {
    "a46": ("libJit_zv_a46.so", 27072, "042d2cd23845f547d2dc1971345975e1439a2d6b9ef0eae5d293c6e1b653bc89"),
    "a47": ("libJit_zv_a47.so", 27088, "56c69d0ece2c442413b37d4c16f7276eb8e1f262e63cadc32dd77012a157b16f"),
    "a56": ("libJit_zv_a56.so", 16720, "4d7fe70d1f9140016195c61e73a55cec3850c74532f8f75eea183d7004c73689"),
    "a57": ("libJit_zv_a57.so", 16720, "05680dfbe7b9b40be233997d9aa772e76c086c466d4278346779a3d502fe71f5"),
    "r46": ("libJit_zv_r46.so", 27072, "58140175f3ec61b7ffdcb0a95e11be47e826645d36d834a30d4691dd4f65c839"),
    "r47": ("libJit_zv_r47.so", 27088, "73ede1af649eb061a807cc42addb29153a9ae440aee62badf24e70bced2320b2"),
    "r56": ("libJit_zv_r56.so", 16720, "4689fe37803e5d4f379e66aef51c6e86ddde91119098fcd18f1138a055775806"),
    "r57": ("libJit_zv_r57.so", 16720, "29e741513a7806ba96f8311d77e35de625f7c35949794d13a07777b31731a5a2"),
}


def test_designs_pins_and_hazard_defaults():
    for name, count, is_gamut in (
        ("arri_zv_v1", 903, False),
        ("arri_gamut_zv_v1", 39, True),
        ("red_zv_v1", 903, False),
        ("red_gamut_zv_v1", 39, True),
    ):
        d = json.loads((DESIGNS / f"{name}.json").read_text(encoding="utf8"))
        assert d["word_count"] == count
        assert bool(d["hazard"]) is is_gamut
        if is_gamut:
            assert "0x02a4000d" in d["hazard"]

    for key, (name, sz, sha) in EXPECTED_SHA.items():
        assert zv_run.WRITE_STEPS[key][:2] == (name, sha)
        p = HELPER / name
        assert p.is_file() and p.stat().st_size == sz <= 65520
        assert hashlib.sha256(p.read_bytes()).hexdigest() == sha

    # Default commands exclude Table A backup-block RAM!
    assert zv_apply.STEPS["arri"] == ("a46",)
    assert zv_apply.STEPS["arri-putback"] == ("a47",)
    assert zv_apply.STEPS["red"] == ("r46",)
    assert zv_apply.STEPS["red-putback"] == ("r47",)
    assert zv_apply.plan_for(("a46",), True) == ("a46",)
    assert zv_apply.plan_for(("r46",), True) == ("r46",)


def test_levels_header_ok_and_cli_selftest():
    vals = [zv_run.LEVELS[k] for k in EXPECTED_SHA]
    assert len(set(vals)) == len(vals)
    for k, lv in (("a46", 16), ("a47", 17), ("a56", 16), ("a57", 17), ("r46", 16), ("r47", 17), ("r56", 16), ("r57", 17)):
        with patch.object(zv_run, "WHICH", k):
            res = zv_run.write_result(f"readcheck 1 level {lv}\neuid 0\nDONE: ok\n== done\n".encode())
            assert res["header_ok"] and res["s3"]["ok"]

    for args in (
        ("arri", "--selftest"),
        ("arri-putback", "--selftest"),
        ("arri", "--include-gamut", "--selftest"),
        ("red", "--selftest"),
        ("red-putback", "--selftest"),
        ("red", "--include-gamut", "--selftest"),
    ):
        r = subprocess.run(
            [sys.executable, "-I", "-B", str(CT6 / "zv_apply.py"), *args],
            capture_output=True, text=True, encoding="utf8", errors="replace",
        )
        assert r.returncode == 0, (args, r.stdout[-400:], r.stderr[-400:])
        assert "Self-test only" in r.stdout
        if "--include-gamut" in args:
            assert "0x02a4000d" in r.stdout


def test_zero_leaks():
    forbidden = (b"/" + b"Users/", b"." + b"paradev", b"D08D" + b"601F53D9")
    for p in (
        CONTRIB / "README.md",
        CONTRIB / "build_arrired.py",
        *(DESIGNS / f"{n}.json" for n in ("arri_zv_v1", "arri_gamut_zv_v1", "red_zv_v1", "red_gamut_zv_v1")),
        *(HELPER / n for n, _, _ in EXPECTED_SHA.values()),
    ):
        raw = p.read_bytes()
        for tok in forbidden:
            assert tok not in raw, f"leak {tok!r} in {p}"
