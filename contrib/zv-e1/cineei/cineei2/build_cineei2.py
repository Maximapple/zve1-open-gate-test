"""Build the three libraries of the rewritten Cine EI step with the kit's flags: python build_cineei2.py OUTPUT_DIR  (needs ziglang). Prints SHA-256, size, name.

Levels of zv_cineei2.c: 40 check (read only), 41 apply, 42 put back. Kit names libJit_zv_c40.so (check), c41 (apply), c42 (put back). Lower-case 'c' with 40..42: the upper-case C19 / C20 are in the kit and on a case-insensitive disk c19 / c20 would
overwrite them (tests/test_kit_states.py guards that); no C40..C42 exist. Not 'i': the vendored helper (../cineei) has i36..i38 and zv_run.py treats every key starting with 'i' as its text.
"""
import hashlib
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
out = Path(sys.argv[1])
for lv in (40, 41, 42):
    so = out / ("libJit_zv_c%d.so" % lv)
    subprocess.run([sys.executable, "-m", "ziglang", "cc", "-target", "aarch64-linux-gnu", "-std=gnu11", "-O1", "-Wall", "-Wextra", "-Werror", "-fPIC", "-shared", "-nostdlib", "-ffreestanding",
                    "-fno-stack-protector", "-fno-builtin", "-fno-asynchronous-unwind-tables", "-Wl,-soname,libJit.so", "-Wl,--no-undefined", "-Wl,-z,now", "-g0", "-s", "-Wl,-z,max-page-size=4096",
                    "-DLEVEL=%d" % lv, "-I", str(HERE), str(HERE / "zv_cineei2.c"), "-o", str(so)], check=True, capture_output=True)
    print(hashlib.sha256(so.read_bytes()).hexdigest(), so.stat().st_size, so.name)
