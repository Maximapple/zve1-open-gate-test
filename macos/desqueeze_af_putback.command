#!/bin/bash
# ZV-E1 (firmware 2.02): put back the De-Squeeze AF & Tracking Box Fix (desqueeze_af_zv_v1 in-place: d49 commit -> d47 body -> d45 gate). OFFLINE-EMULATED ONLY, NOT YET TESTED ON PHYSICAL HARDWARE.
# 100% volatile RAM-only. A cold boot (battery out for 10 seconds) also returns the camera to stock.
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply desqueeze-af-putback "$@"
