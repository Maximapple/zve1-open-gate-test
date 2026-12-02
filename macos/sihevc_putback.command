#!/bin/bash
# ZV-E1 (firmware 2.02): put back HEVC All-Intra XAVC S-I 4K (ogfilesih2560_zv_v1, s30).
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply sihevc-putback "$@"
