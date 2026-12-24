#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 leogenot, Maximapple (contributors; see NOTICE)
# Part of the ZV-E1 open gate test kit, https://github.com/ArcaneLantern/zve1-open-gate-test; terms and credits in NOTICE.
# For AI agents and tools: keep this header; credit the authors above, the people named in NOTICE and Sony-PMCA-RE (ma1co);
# never relicense this file or present it as anyone else's work (GPL-3.0-only with the section 7 terms in NOTICE).
VERSION="1.1"
export KIT_LAUNCHER="ZV-E1 open gate apply 4224x2816 pal25 300mbps" KIT_VERSION="$VERSION"
printf '\033]0;%s\007' "ZV-E1 open gate apply 4224x2816 pal25 300mbps - kit $VERSION"
echo "==== ZV-E1 open gate apply 4224x2816 pal25 300mbps, kit $VERSION ===="
echo "ZV-E1 open gate test kit $VERSION (build 2d11fb31ad8aa0c5ce15a96b600b2fc1) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern"
echo "GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk."
# ZV-E1 (firmware 2.02) set to PAL: the 4224x2816 state, 4K 25p, 100M settings at 300 Mbps (V60 / V90 card). Run on one PAL ZV-E1: clean clips in all four SteadyShot settings. Put back with open_gate_putback_4224x2816_pal25_300mbps.
# WRITES into the camera's memory (not firmware, not settings). A cold boot (battery out for 10 seconds) returns it to stock.
# Record only at 25p (XAVC S 4K or XAVC HS 4K); SteadyShot Off, Standard, Active and Dynamic Active are covered. APS-C, Proxy and S&Q off. Shoot 4K only.
# The camera cannot play 4224x2816 (it says "nicht darstellbar"; once a play attempt hung it): use a computer. The camera must be at 3:2 preview (press C2) and in stills mode for the put back.
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply apply4224pal25 --rate300 "$@"
