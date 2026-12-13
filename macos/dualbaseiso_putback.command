#!/bin/bash
# ZV-E1 (firmware 2.02): Put back One-Button Dual Base ISO Toggle (q38).
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply dualbaseiso-putback "$@"
