"""Build the three libraries of bkclamp3_zv_v1 (letter i) with the kit's flags: python build_bkw3.py HEADER_DIR OUTPUT_DIR  (needs ziglang). Output names libJit_zv_i36 (check, read only), 37 (apply), 38 (put back); pins in OUTPUT_DIR/pins_bkclamp3.txt.
The letter 'i' is a NEW lower-case level letter (base 5700 in zv_run.py): no i36..i38 / I36..I38 file exists (the upper-case I files are I19 / I20: other numbers, so no case-insensitive collision; tests/test_kit_states.py guards that)."""
import hashlib
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
HELPER = HERE.parents[3] / "windows/tools/camera_tests/CT6_memory_read_check/helper"
hdr, out = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
design = "bkclamp3"
letter = "i"
out.mkdir(parents=True, exist_ok=True)
lines = []
for lv in (36, 37, 38):
    so = out / ("libJit_zv_%s%d.so" % (letter, lv))
    subprocess.run([sys.executable, "-m", "ziglang", "cc", "-target", "aarch64-linux-gnu", "-std=gnu11", "-O1", "-Wall", "-Wextra", "-Werror", "-fPIC", "-shared", "-nostdlib", "-ffreestanding",
                    "-fno-stack-protector", "-fno-builtin", "-fno-asynchronous-unwind-tables", "-Wl,-soname,libJit.so", "-Wl,--no-undefined", "-Wl,-z,now", "-g0", "-s", "-Wl,-z,max-page-size=4096",
                    "-DLEVEL=%d" % lv, '-DPB_H="%s"' % (hdr / ("expected_pb_%s_zv_v1.h" % design)), "-I", str(HELPER), str(HELPER / "readcheck.c"), "-o", str(so)], check=True, capture_output=True, text=True)
    lines.append("%s  %d  %s" % (hashlib.sha256(so.read_bytes()).hexdigest(), so.stat().st_size, so.name))
    print(lines[-1])
(out / ("pins_%s.txt" % design)).write_text("\n".join(lines) + "\n")
