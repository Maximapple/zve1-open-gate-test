#!/bin/bash
# ZV-E1 (firmware 2.02): put FX2-style AWB Priority Tuning (awb_apply) back to stock. WRITES into the camera's volatile memory (not firmware, not settings).
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply awb-putback "$@"
