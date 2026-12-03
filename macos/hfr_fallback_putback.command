#!/bin/bash
# ZV-E1 (firmware 2.02): put back HFR 50p/60p/120p 16:9 auto-fallback (hfr_fallback_zv_v2: h38, j17, h17).
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply hfr-fallback-putback "$@"
