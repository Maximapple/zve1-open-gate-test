#!/bin/bash
# Sony ZV-E1 (firmware 2.02): unlock 16:9 Aspect Marker (val=15) for full 16-ratio parity (AB37 clamp + AS37).
# Variable Shutter (HIGH_RES_SS) is already 100% enabled in stock ZV-E1 2.02 firmware.
# OFFLINE-EMULATED ONLY — not yet tested on physical hardware.
# 100% volatile RAM-only appFw.so patch (zero flash, NAND, Backup.bin, or sdboot-loader writes).
echo "==== ZV-E1 Aspect Markers Apply (16 ratios, RAM-only) ===="
echo "OFFLINE-EMULATED ONLY — not yet tested on physical hardware."
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply aspect-markers "$@"
