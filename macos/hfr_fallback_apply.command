#!/bin/bash
# ZV-E1 (firmware 2.02): HFR 50p/60p/120p 16:9 auto-fallback (hfr_fallback_zv_v2). OFFLINE-EMULATED ONLY (NOT YET RUN ON A CAMERA).
# Run hfr_probe.command first to verify live 0x17f2728. WRITES into camera memory (not firmware, not settings).
# Replaces L16/S16/xml3x2/hdmi32v2. Put back with hfr_fallback_putback.command or a 10-second battery pull.
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply hfr-fallback "$@"
