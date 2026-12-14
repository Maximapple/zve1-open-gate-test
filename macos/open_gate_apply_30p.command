#!/bin/bash
# ZV-E1 (firmware 2.02): OFFLINE-EMULATED ONLY — NOT YET TESTED ON A PHYSICAL ZV-E1.
# Apply the 29.97p (30p) 3840x2560 Open Gate union state (23.98p + 29.97p NTSC, normal + SteadyShot Active; Long-GOP + optional --si / --no-meta).
# WRITES into the camera's memory (not firmware, not settings). A cold boot (battery out for 10 seconds) returns it to stock.
# Extra options are passed on, e.g.  --si  --no-meta  --dry-run. Cold boot with the battery out before running, and set Proxy Recording to Off.
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply30 apply30 "$@"
