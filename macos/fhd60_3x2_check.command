#!/bin/bash
# ZV-E1 (firmware 2.02): read-only check of 1920x1280 50p/59.94p 3:2 Open Gate (fhd60_3x2_zv_v1, contrib/zv-e1/fhd60_3x2). OFFLINE-EMULATED ONLY.
# Writes nothing to camera memory, firmware, or settings.
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply fhd60-3x2-check "$@"
