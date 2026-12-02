#!/bin/bash
# ZV-E1 (firmware 2.02): put back the scoped 3:2 XML sidecar + AVC level fix (xml3x2_zv_v1). Restores hook first, then AVC level and cave (x38).
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply xml3x2-putback "$@"
