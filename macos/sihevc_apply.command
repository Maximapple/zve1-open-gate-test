#!/bin/bash
# ZV-E1 (firmware 2.02): HEVC All-Intra XAVC S-I 4K at 3840x2560 (ogfilesih2560_zv_v1, s29). WRITES into the camera's memory (not firmware, not settings).
# Turns XAVC S-I 4K (23.98p/25p) into HEVC 4:2:2 10-bit All-Intra at 3840x2560 (30 data sites, 0 code sites). Apply on top of 3840x2560 open gate (M19), instead of AVC --si.
# Put back with sihevc_putback or a 10-second battery pull.
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply sihevc "$@"
