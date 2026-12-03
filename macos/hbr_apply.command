#!/bin/bash
# ZV-E1 (firmware 2.02): Higher Bitrates (hbr_zv_v1, e19). WRITES into the camera's memory (not firmware, not settings).
# Raises all 40 4K Long-GOP movie profiles (23.98p, 25p, 29.97p) to 200 / 300 Mbps (160 av-cam.bin data sites, 0 code sites). Works standalone or on top of 3840x2560 open gate (M19).
# Put back with hbr_putback or a 10-second battery pull.
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply hbr "$@"
