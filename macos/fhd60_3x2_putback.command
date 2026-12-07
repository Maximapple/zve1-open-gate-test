#!/bin/bash
# ZV-E1 (firmware 2.02): put 1920x1280 50p/59.94p 3:2 Open Gate (fhd60_3x2_apply) back to stock. WRITES into the camera's volatile memory (not firmware, not settings).
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply fhd60-3x2-putback "$@"
