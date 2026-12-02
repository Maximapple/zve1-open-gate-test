#!/bin/bash
# ZV-E1 (firmware 2.02): Shutter Angle (shutterangle3_zv_v1, u36/u37). WRITES into the camera's memory (not firmware, not settings).
# Press top C1 in Movie mode (M / S / Flex-Exp Manual-Tv) to toggle Shutter Angle ON/OFF with centered '180°' display and automatic FPS sync.
# Put back with shutterangle3_putback or a 10-second battery pull.
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply shutterangle3 "$@"
