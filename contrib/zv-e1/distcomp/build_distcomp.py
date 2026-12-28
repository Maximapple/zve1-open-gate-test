# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# Copyright (C) 2026 Maximapple (contributor; see NOTICE)
"""Build libJit_zv_{o15,o16,o17,o36,o37,o38}.so for ZV-E1 2.02 distcomp unlock.

Usage:
  python build_distcomp.py /path/to/libsencore.so SRC_DIR OUT_DIR
"""
import hashlib
import struct
import subprocess
import sys
from pathlib import Path

BASE_FLAGS = [
    "-target", "aarch64-linux-gnu", "-std=gnu11", "-O1", "-Wall", "-Wextra", "-Werror",
    "-fPIC", "-shared", "-nostdlib", "-ffreestanding", "-fno-stack-protector", "-fno-builtin",
    "-fno-asynchronous-unwind-tables", "-Wl,-soname,libJit.so", "-Wl,--no-undefined",
    "-Wl,-z,now", "-g0", "-s", "-Wl,-z,max-page-size=4096",
]


def dt_needed(b):
    e_shoff = struct.unpack_from("<Q", b, 0x28)[0]
    e_shentsize, e_shnum, e_shstrndx = struct.unpack_from("<HHH", b, 0x3a)
    secs = [struct.unpack_from("<IIQQQQIIQQ", b, e_shoff + i * e_shentsize) for i in range(e_shnum)]
    shstr = secs[e_shstrndx][4]
    def nm(o): return b[shstr + o:b.index(b"\0", shstr + o)].decode()
    by = {nm(s[0]): s for s in secs}
    dyn, dstr = by[".dynamic"], by[".dynstr"]
    out = []
    for k in range(0, dyn[5], 16):
        tag, val = struct.unpack_from("<QQ", b, dyn[4] + k)
        if tag == 0: break
        if tag == 1: out.append(b[dstr[4] + val:b.index(b"\0", dstr[4] + val)].decode())
    return out


def main():
    if len(sys.argv) != 4:
        raise SystemExit("usage: build_distcomp.py libsencore.so SRC_DIR OUT_DIR")
    sen = Path(sys.argv[1]).resolve()
    src = Path(sys.argv[2]).resolve()
    out = Path(sys.argv[3]).resolve()
    out.mkdir(parents=True, exist_ok=True)
    root = Path(__file__).resolve().parents[3]
    rc = root / "windows/tools/camera_tests/CT6_memory_read_check/helper/readcheck.c"
    cc = [sys.executable, "-m", "ziglang", "cc"] + BASE_FLAGS

    jobs = [
        ("o15", [str(src / "distcomp_cp_check.c"), str(sen)], ["-I" + str(src)], ["libsencore.so"]),
        ("o16", [str(rc), str(sen)], ["-DLEVEL=16", "-I" + str(src), '-DWORDS_H="expected_words_distcomp_cp_zv_v1.h"'], ["libsencore.so"]),
        ("o17", [str(rc), str(sen)], ["-DLEVEL=17", "-I" + str(src), '-DWORDS_H="expected_words_distcomp_cp_zv_v1.h"'], ["libsencore.so"]),
        ("o36", [str(src / "distcomp_ui.c")], ["-DLEVEL=36", "-I" + str(src)], []),
        ("o37", [str(src / "distcomp_ui.c")], ["-DLEVEL=37", "-I" + str(src)], []),
        ("o38", [str(src / "distcomp_ui.c")], ["-DLEVEL=38", "-I" + str(src)], []),
    ]
    pins = []
    for step, inputs, defs, want_needed in jobs:
        dst = out / ("libJit_zv_%s.so" % step)
        cmd = cc + defs + inputs + ["-o", str(dst)]
        subprocess.run(cmd, check=True)
        b = dst.read_bytes()
        assert len(b) <= 65520, "%s exceeds 65520 B: %d" % (dst.name, len(b))
        got = dt_needed(b)
        assert got == want_needed, "%s DT_NEEDED=%s != %s" % (dst.name, got, want_needed)
        sha = hashlib.sha256(b).hexdigest()
        print("%s  %d  %s  DT_NEEDED=%s" % (sha, len(b), dst.name, got))
        pins.append("%s %s %d" % (step, sha, len(b)))
    (out / "pins_distcomp.txt").write_text("\n".join(pins) + "\n")


if __name__ == "__main__":
    main()
