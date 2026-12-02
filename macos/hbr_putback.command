#!/bin/bash
# ZV-E1 (firmware 2.02): put back Higher Bitrates (hbr_zv_v1, e20).
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply hbr-putback "$@"
