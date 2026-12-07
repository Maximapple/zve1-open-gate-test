#!/bin/bash
# ZV-E1 (firmware 2.02): read-only check of FX2-style AWB Priority Tuning (awb_fx2_zv_v1, contrib/zv-e1/awb_fx2). OFFLINE-EMULATED ONLY.
# Writes nothing to camera memory, firmware, or settings.
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply awb-check "$@"
