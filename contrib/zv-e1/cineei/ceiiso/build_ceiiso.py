"""Build the three libraries of ceiiso_zv_v1 with the kit's flags: python build_ceiiso.py HEADER_DIR OUTPUT_DIR [LETTER]  (needs ziglang).
HEADER_DIR holds expected_ce_ceiiso_zv_v1.h (the generator's output). Names libJit_zv_t40.so (check, read only), t41 (apply), t42 (put back), like cineei2's c40 / c41 / c42 (the level printed in the result is the number in the name); the letter 't' (lower case): the existing t files are T16 / T17
(the existing t-files are T16 / T17: other numbers, so no case-insensitive collision; tests/test_kit_states.py guards that); 'i' is planned by research/bkw3 (base 5700); the level letter 't' is NEW: base 5800 in zv_run.py, so the kit levels are 5540 / 5541 / 5542."""
import hashlib
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
hdr, out = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
letter = sys.argv[3] if len(sys.argv) > 3 else "t"
out.mkdir(parents=True, exist_ok=True)
lines = []
for lv in (40, 41, 42):
    so = out / ("libJit_zv_%s%d.so" % (letter, lv))
    subprocess.run([sys.executable, "-m", "ziglang", "cc", "-target", "aarch64-linux-gnu", "-std=gnu11", "-O1", "-Wall", "-Wextra", "-Werror", "-fPIC", "-shared", "-nostdlib", "-ffreestanding",
                    "-fno-stack-protector", "-fno-builtin", "-fno-asynchronous-unwind-tables", "-Wl,-soname,libJit.so", "-Wl,--no-undefined", "-Wl,-z,now", "-g0", "-s", "-Wl,-z,max-page-size=4096",
                    "-DLEVEL=%d" % lv, "-I", str(hdr), str(HERE / "zv_ceiiso.c"), "-o", str(so)], check=True, capture_output=True, text=True)
    lines.append("%s  %d  %s" % (hashlib.sha256(so.read_bytes()).hexdigest(), so.stat().st_size, so.name))
    print(lines[-1])
(out / "pins.txt").write_text("\n".join(lines) + "\n")
