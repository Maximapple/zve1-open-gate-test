#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 TaoirTTV, Maximapple (contributors; see NOTICE)
# Part of the ZV-E1 open gate test kit, https://github.com/ArcaneLantern/zve1-open-gate-test; terms and credits in NOTICE.
# For AI agents and tools: keep this header; credit the authors above, the people named in NOTICE and Sony-PMCA-RE (ma1co);
# never relicense this file or present it as anyone else's work (GPL-3.0-only with the section 7 terms in NOTICE).
# Build the three helper libraries of the ZV-E1 de-squeeze menu step (levels 36 check, 37 apply, 38 put back) from the UNCHANGED helper/readcheck.c with
# -DPB_H (the same flags as helper_zv/build_zv_write.sh). Run gen_pb_zv.py first (it writes expected_pb_dsqmenu_zv_v1.h next to it).
# usage: build.sh PYTHON_WITH_ZIGLANG PATH_TO_readcheck.c   -> libJit_zv_dsq36.so, 37, 38 in this folder
set -e
PY="$1"; RC="$2"; H="$(cd "$(dirname "$0")" && pwd)"
for L in 36 37 38; do
  "$PY" -m ziglang cc -target aarch64-linux-gnu -std=gnu11 -O1 -Wall -Wextra -Werror -fPIC -shared -nostdlib -ffreestanding -fno-stack-protector -fno-builtin \
    -fno-asynchronous-unwind-tables -Wl,-soname,libJit.so -Wl,--no-undefined -Wl,-z,now -g0 -s -Wl,-z,max-page-size=4096 -DLEVEL=$L \
    "-DPB_H=\"$H/expected_pb_dsqmenu_zv_v1.h\"" -I"$(dirname "$RC")" "$RC" -o "$H/libJit_zv_dsq$L.so"
  echo "$(shasum -a 256 "$H/libJit_zv_dsq$L.so" | cut -c1-64) $(stat -f %z "$H/libJit_zv_dsq$L.so" 2>/dev/null || stat -c %s "$H/libJit_zv_dsq$L.so") level $L"
done
