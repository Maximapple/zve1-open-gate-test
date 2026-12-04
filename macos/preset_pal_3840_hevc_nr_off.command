#!/bin/bash
# ZV-E1 (firmware 2.02): one-click preset — PAL 25p 3840x2560 Open Gate + HEVC 10-bit + NR Off.
# WRITES into the camera's memory (not firmware, not settings). A cold boot (battery out 10s) restores stock.
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply applypal25 --hevc --nr-off "$@"
