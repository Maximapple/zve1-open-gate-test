#!/bin/bash
# ZV-E1 (firmware 2.02): one-click preset — PAL 25p 4224x2816 Open Gate + 300 Mbps + NR Off.
# WRITES into the camera's memory (not firmware, not settings). A cold boot (battery out 10s) restores stock.
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply apply4224pal25 --rate300 --nr-off "$@"
