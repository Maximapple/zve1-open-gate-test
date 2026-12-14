#!/bin/bash
# ZV-E1 (firmware 2.02): OFFLINE-EMULATED ONLY — NOT YET TESTED ON A PHYSICAL ZV-E1.
# Apply the 29.97p (30p) 4224x2816 Open Gate union state (23.98p + 29.97p NTSC, normal + SteadyShot Active; pass --rate300 or --no-meta as needed).
# WRITES into the camera's memory (not firmware, not settings). A cold boot (battery out for 10 seconds) returns it to stock.
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply4224-30 apply4224-30 "$@"
