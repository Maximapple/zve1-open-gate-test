#!/bin/bash
# ZV-E1 (firmware 2.02): one-click preset — NTSC 3840x2560 Open Gate + NR Off (Cinema).
# WRITES into the camera's memory (not firmware, not settings). A cold boot (battery out 10s) restores stock.
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply apply --nr-off "$@"
