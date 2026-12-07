#!/bin/bash
# ZV-E1 (firmware 2.02): read-only check of 3rd-Party Lens AF Compatibility Filter Bypass (lens_af_bypass_zv_v1, contrib/zv-e1/lens_af_bypass). OFFLINE-EMULATED ONLY.
# Writes nothing to camera memory, firmware, or settings.
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply lens-af-check "$@"
