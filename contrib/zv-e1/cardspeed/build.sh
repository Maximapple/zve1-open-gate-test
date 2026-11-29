#!/bin/bash
# Build the three card-speed helper libraries (levels 18 check, 19 apply, 20 put back) for the ZV-E1 2.02 (design cardspeed_off_zv_v1), with the kit's flags.
# usage: build.sh PYTHON_WITH_ZIGLANG  -> libJit_zv_f18.so, f19, f20 next to this file. Run gen_cardspeed_zv.py first (it writes expected_cardspeed_zv_v1.h).
set -e
PY="$1"; H="$(cd "$(dirname "$0")" && pwd)"
for L in 18 19 20; do
  "$PY" -m ziglang cc -target aarch64-linux-gnu -std=gnu11 -O1 -Wall -Wextra -Werror -fPIC -shared -nostdlib -ffreestanding -fno-stack-protector -fno-builtin \
    -fno-asynchronous-unwind-tables -Wl,-soname,libJit.so -Wl,--no-undefined -Wl,-z,now -g0 -s -Wl,-z,max-page-size=4096 -DLEVEL=$L -I"$H" "$H/zvcardspeed.c" -o "$H/libJit_zv_f$L.so"
  echo "$(shasum -a 256 "$H/libJit_zv_f$L.so" | cut -c1-64) $(stat -f %z "$H/libJit_zv_f$L.so" 2>/dev/null || stat -c %s "$H/libJit_zv_f$L.so") f$L"
done
