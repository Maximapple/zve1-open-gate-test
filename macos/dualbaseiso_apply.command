#!/bin/bash
# ZV-E1 (firmware 2.02): One-Button Dual Base ISO Toggle (dualbaseiso_zv_v1, q36/q37).
# OFFLINE-EMULATED ONLY -- not yet tested on physical hardware.
# WRITES into the camera's RAM only (not firmware, not NVRAM settings).
# Press Trash/Delete or Switch Base ISO custom key in Movie mode (non-Cine-EI) to toggle 800 <-> 12800.
# Put back with dualbaseiso_putback or a 10-second battery pull.
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply dualbaseiso "$@"
