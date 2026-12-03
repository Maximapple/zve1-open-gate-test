#!/bin/bash
# ZV-E1 (firmware 2.02): READ-ONLY probe_17f2728 (h15) for HFR auto-fallback. Zero memory writes.
# Dumps *(uint16_t*)0x17f2728 and surrounding Imager/core_log words plus checks cpapp-b.bin guards/sites.
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply hfr-probe "$@"
