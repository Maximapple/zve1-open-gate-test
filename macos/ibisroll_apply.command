#!/bin/bash
# ZV-E1 (firmware 2.02): 4-Axis Anamorphic IBIS Roll Lock (r16: disable Roll axis compensation, preserve Pitch/Yaw/X/Y).
# Offline-emulated only, not yet tested on physical hardware.
# WRITES into the camera's memory (not firmware, not settings). A cold boot (battery out for 10 seconds) returns it to stock.
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply ibisroll "$@"
