"""Build the camid_zv_v1 (D19 / D20) and camid_bkclamp_zv_v1 (C36 / C37 / C38) libraries with the kit's flags:
  python build_camid.py OUTPUT_DIR  (needs ziglang)
Prints SHA-256 and size for each built shared library."""
import hashlib
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
HELPER = HERE.parents[2] / "windows/tools/camera_tests/CT6_memory_read_check/helper"
FLAGS = [
    "-target", "aarch64-linux-gnu", "-std=gnu11", "-O1", "-Wall", "-Wextra", "-Werror", "-fPIC", "-shared",
    "-nostdlib", "-ffreestanding", "-fno-stack-protector", "-fno-builtin", "-fno-asynchronous-unwind-tables",
    "-Wl,-soname,libJit.so", "-Wl,--no-undefined", "-Wl,-z,now", "-g0", "-s", "-Wl,-z,max-page-size=4096",
]
out = Path(sys.argv[1])
for lv in (19, 20):
    so = out / ("libJit_zv_D%d.so" % lv)
    subprocess.run([sys.executable, "-m", "ziglang", "cc", *FLAGS, "-DLEVEL=%d" % lv,
                    '-DMP_H="expected_mp_camid_zv_v1.h"', "-DAVCAM_PHYS=0x401000000UL",
                    "-I", str(HELPER), str(HELPER / "readcheck.c"), "-o", str(so)], check=True, capture_output=True)
    print(hashlib.sha256(so.read_bytes()).hexdigest(), so.stat().st_size, so.name)
for lv in (36, 37, 38):
    so = out / ("libJit_zv_C%d.so" % lv)
    subprocess.run([sys.executable, "-m", "ziglang", "cc", *FLAGS, "-DLEVEL=%d" % lv,
                    '-DPB_H="expected_pb_camid_bkclamp_zv_v1.h"',
                    "-I", str(HELPER), str(HELPER / "readcheck.c"), "-o", str(so)], check=True, capture_output=True)
    print(hashlib.sha256(so.read_bytes()).hexdigest(), so.stat().st_size, so.name)
