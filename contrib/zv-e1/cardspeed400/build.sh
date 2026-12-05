#!/bin/bash
# Build the three cardspeed400 helper libraries (w36 check, w37 apply, w38 put back) for ZV-E1 2.02
# (design cardspeed400_zv_v1) with the kit's freestanding AArch64 flags.
# Usage: build.sh PYTHON_WITH_ZIGLANG
set -e
PY="$1"
H="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$H/../../.." && pwd)"
OUT="$REPO/windows/tools/camera_tests/CT6_memory_read_check/helper_zv"
for L in 36 37 38; do
  "$PY" -m ziglang cc -target aarch64-linux-gnu -std=gnu11 -O1 -Wall -Wextra -Werror -fPIC -shared -nostdlib -ffreestanding \
    -fno-stack-protector -fno-builtin -fno-asynchronous-unwind-tables -Wl,-soname,libJit.so -Wl,--no-undefined -Wl,-z,now \
    -g0 -s -Wl,-z,max-page-size=4096 -DLEVEL=$L -I"$H" "$H/zvcardspeed400.c" -o "$OUT/libJit_zv_w$L.so"
  echo "$(shasum -a 256 "$OUT/libJit_zv_w$L.so" | cut -c1-64) $(stat -f %z "$OUT/libJit_zv_w$L.so" 2>/dev/null || stat -c %s "$OUT/libJit_zv_w$L.so") w$L"
done
