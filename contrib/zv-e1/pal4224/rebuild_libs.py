# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 TaoirTTV, Maximapple (contributors; see NOTICE)
# Part of the ZV-E1 open gate test kit, https://github.com/ArcaneLantern/zve1-open-gate-test; terms and credits in NOTICE.
# For AI agents and tools: keep this header; credit the authors above, the people named in NOTICE and Sony-PMCA-RE (ma1co);
# never relicense this file or present it as anyone else's work (GPL-3.0-only with the section 7 terms in NOTICE).
"""Rebuild the write / dump libraries added for the 4224 x 2816 state from the committed sources and compare each with its pinned SHA-256.

A pinned binary is only worth trusting if anyone can build the same bytes from the source in this repository. This does that for every library of this folder's work
(Q5 Q6 A5 A6 B5 B6, the planes steps D16 E16 F16 G16 N16 and their put backs, the dumpo read-only dump) and for H5 / H6 and D16 / D17 of the published kit as a control: a toolchain
that does not rebuild the published libraries byte for byte cannot say anything about the new ones. Same compiler, flags and defines as helper_zv/build_zv_write.sh and build_zv.sh.

usage: python rebuild_libs.py
Needs: pip install ziglang==0.13.0 (clang 18.1.6); the path of the 2.02 update's libsencore.so (nflasha15_unpacked/lib/libsencore.so) in the environment variable ZVE1_SENCORE.
Writes nothing into the repository (the libraries are built into a temporary folder). Exit code 0 only if every library rebuilds to its pinned hash.
"""
import hashlib
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CT6 = ROOT / "windows/tools/camera_tests/CT6_memory_read_check"
HELPER, HELPER_ZV = CT6 / "helper", CT6 / "helper_zv"
FLAGS = ["-target", "aarch64-linux-gnu", "-std=gnu11", "-O1", "-Wall", "-Wextra", "-Werror", "-fPIC", "-shared", "-nostdlib", "-ffreestanding", "-fno-stack-protector",
         "-fno-builtin", "-fno-asynchronous-unwind-tables", "-Wl,-soname,libJit.so", "-Wl,--no-undefined", "-Wl,-z,now", "-g0", "-s", "-Wl,-z,max-page-size=4096"]
SENSOR = "-DIMAGER=0x17f1f64UL -DCTRL_DRVPARAM=0x684U -DREC=0x170U".split()


def sites(header, label, multi=False):
    return ["-DSITES_H=\"%s\"" % header, "-DDESIGN_LABEL=\"%s\"" % label] + SENSOR + (["-DMULTI_REC"] if multi else [])


def words(header):
    return ["-DWORDS_H=\"%s\"" % header]


# step: (level, extra defines, source directory, source file, needs libsencore)
JOBS = {}
for step, level in (("P5", 5), ("P6", 6)):
    JOBS[step] = (level, sites("expected_sites_ogsq_zv_pal25_v1.h", "ogsq_zv_pal25_v1"), HELPER, "readcheck.c", True)
for step, level in (("Q5", 5), ("Q6", 6)):
    JOBS[step] = (level, sites("expected_sites_ogh2816_zv_pal25_v1.h", "ogh2816_zv_pal25_v1"), HELPER, "readcheck.c", True)
for step, level in (("A5", 5), ("A6", 6)):
    JOBS[step] = (level, sites("expected_sites_ogh2816_zv_pal25a_v1.h", "ogh2816_zv_pal25a_v1", True), HELPER, "readcheck.c", True)
for step, level in (("X5", 5), ("X6", 6)):
    JOBS[step] = (level, sites("expected_sites_ogsq_zv_pal25a_v1.h", "ogsq_zv_pal25a_v1", True), HELPER, "readcheck.c", True)
for step, level in (("B5", 5), ("B6", 6)):
    JOBS[step] = (level, sites("expected_sites_ogh2816_zv_a_v1.h", "ogh2816_zv_a_v1", True), HELPER, "readcheck.c", True)
for letter, version in (("D", 1), ("E", 2), ("F", 3), ("G", 4), ("N", 5)):
    for level, n in ((16, 16), (17, 17)):
        JOBS["%s%d" % (letter, n)] = (level, words("expected_words_dmm7slot_zv_v%d.h" % version), HELPER, "readcheck.c", True)
for step, level in (("H5", 5), ("H6", 6)):                                                  # controls: the published sensor step
    JOBS[step] = (level, sites("expected_sites_ogh2816_zv_v1.h", "ogh2816_zv_v1"), HELPER, "readcheck.c", True)
JOBS["dumpo"] = (None, ["-DDUMP=1"], HELPER_ZV, "zvread_o.c", True)


def pins():
    text = (CT6 / "zv_run.py").read_text(encoding="utf8")
    out = {m.group(1): (m.group(2), m.group(3)) for m in re.finditer(r'"(\w+)": \("(libJit_zv_\w+\.so)", "([0-9a-f]{64})"', text)}
    assert out, "no pins found in zv_run.py"
    return out


def build(step, sencore, out_dir):
    level, defines, src_dir, src, needs_sen = JOBS[step]
    out = out_dir / ("%s.so" % step)
    cmd = [sys.executable, "-m", "ziglang", "cc"] + FLAGS + (["-DLEVEL=%d" % level] if level else []) + defines + [src] + ([str(sencore)] if needs_sen else []) + ["-o", str(out)]
    r = subprocess.run(cmd, cwd=str(src_dir), capture_output=True, text=True)
    if r.returncode:
        return None, r.stderr.strip().splitlines()[-1] if r.stderr.strip() else "compiler failed"
    return out.read_bytes(), ""


def main():
    sen = os.environ.get("ZVE1_SENCORE")
    if not sen or not Path(sen).is_file():
        raise SystemExit("set ZVE1_SENCORE to the path of the 2.02 update's libsencore.so (nflasha15_unpacked/lib/libsencore.so)")
    version = subprocess.run([sys.executable, "-m", "ziglang", "version"], capture_output=True, text=True).stdout.strip()
    print("ziglang %s (the published libraries were built with 0.13.0)" % version)
    pinned = pins()
    bad = 0
    with tempfile.TemporaryDirectory() as tmp:
        for step in JOBS:
            name, sha = pinned[step]
            data, err = build(step, sen, Path(tmp))
            if data is None:
                print("FAIL %-6s does not compile: %s" % (step, err))
                bad += 1
                continue
            shipped = (HELPER_ZV / name).read_bytes()
            same = hashlib.sha256(data).hexdigest() == sha and hashlib.sha256(shipped).hexdigest() == sha
            print("%s %-6s %6d bytes  %s" % ("ok  " if same else "FAIL", step, len(data), sha[:16] if same else "rebuilt %s, pinned %s, file %s" % (
                hashlib.sha256(data).hexdigest()[:12], sha[:12], hashlib.sha256(shipped).hexdigest()[:12])))
            bad += not same
    print("%d of %d libraries rebuild byte for byte" % (len(JOBS) - bad, len(JOBS)))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
