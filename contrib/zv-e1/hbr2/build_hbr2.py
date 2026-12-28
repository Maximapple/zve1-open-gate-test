# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# Copyright (C) 2026 Maximapple (contributor; see NOTICE)
"""Build libJit_zv_{e18,e19,e20}.so for ZV-E1 2.02 High Bitrate v2 (og_highbitrate2_zv_v1)."""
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
    if len(sys.argv) != 3:
        raise SystemExit("usage: build_hbr2.py SRC_DIR OUT_DIR")
    src = Path(sys.argv[1]).resolve()
    out = Path(sys.argv[2]).resolve()
    out.mkdir(parents=True, exist_ok=True)
    cc = [sys.executable, "-m", "ziglang", "cc"] + BASE_FLAGS
    pins = []
    for step, lvl in (("e18", 18), ("e19", 19), ("e20", 20)):
        dst = out / ("libJit_zv_%s.so" % step)
        subprocess.run(cc + ["-DLEVEL=%d" % lvl, "-DAVCAM_PHYS=0x401000000UL", "-I" + str(src), str(src / "zv_hbr2.c"), "-o", str(dst)], check=True)
        b = dst.read_bytes()
        assert len(b) <= 65520, "%s too big: %d" % (dst.name, len(b))
        got = dt_needed(b)
        assert got == [], "%s DT_NEEDED=%s" % (dst.name, got)
        sha = hashlib.sha256(b).hexdigest()
        print("%s  %d  %s  DT_NEEDED=%s" % (sha, len(b), dst.name, got))
        pins.append("%s %s %d" % (step, sha, len(b)))
    (out / "pins_hbr2.txt").write_text("\n".join(pins) + "\n")


if __name__ == "__main__":
    main()
