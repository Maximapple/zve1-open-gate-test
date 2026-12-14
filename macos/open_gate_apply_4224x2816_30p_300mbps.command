#!/bin/bash
# ZV-E1 (firmware 2.02): OFFLINE-EMULATED ONLY — NOT YET TESTED ON A PHYSICAL ZV-E1.
# Apply the 29.97p (30p) 4224x2816 Open Gate union state at 300 Mbps on >=100M settings (V60/V90 card).
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply4224-30 apply4224-30 --rate300 "$@"
