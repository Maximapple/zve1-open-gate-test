"""Build the two camid_zv_v1 libraries with the kit's flags: python build_camid.py OUTPUT_DIR  (needs ziglang). Names libJit_zv_D19.so (apply) and libJit_zv_D20.so (put back):
D19 / D20 are the only letter + level pair of the kit's naming that does not collide, case-insensitively, with an existing library. Prints SHA-256 and size."""
import hashlib
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
HELPER = HERE.parents[2] / "windows/tools/camera_tests/CT6_memory_read_check/helper"
out = Path(sys.argv[1])
for lv in (19, 20):
    so = out / ("libJit_zv_D%d.so" % lv)
    subprocess.run([sys.executable, "-m", "ziglang", "cc", "-target", "aarch64-linux-gnu", "-std=gnu11", "-O1", "-Wall", "-Wextra", "-Werror", "-fPIC", "-shared", "-nostdlib", "-ffreestanding",
                    "-fno-stack-protector", "-fno-builtin", "-fno-asynchronous-unwind-tables", "-Wl,-soname,libJit.so", "-Wl,--no-undefined", "-Wl,-z,now", "-g0", "-s", "-Wl,-z,max-page-size=4096",
                    "-DLEVEL=%d" % lv, '-DMP_H="expected_mp_camid_zv_v1.h"', "-DAVCAM_PHYS=0x401000000UL", "-I", str(HELPER), str(HELPER / "readcheck.c"), "-o", str(so)], check=True, capture_output=True)
    print(hashlib.sha256(so.read_bytes()).hexdigest(), so.stat().st_size, so.name)
