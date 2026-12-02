#!/bin/bash
# ZV-E1 (firmware 2.02): scoped 3:2 NRT XML sidecar + Long-GOP AVC level fix (xml3x2_zv_v1). WRITES into the camera's memory (not firmware, not settings).
# Fixes M01.XML VideoLayout (real 3840x2560 / 4224x2816, omits bogus 16:9) and MP4 avcC level for open-gate clips only; stock 1080p/720p/16:9 untouched.
# Has its own read-only check (x36) first, then writes cave + AVC level + hook LAST (x37). Put back with xml3x2_putback or a 10-second battery pull.
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply xml3x2 "$@"
