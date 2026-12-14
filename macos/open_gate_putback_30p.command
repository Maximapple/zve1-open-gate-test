#!/bin/bash
# ZV-E1 (firmware 2.02): put back the 29.97p (30p) 3840x2560 Open Gate union state (press C2 until 3:2 first; pass --si / --no-meta if applied with it).
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" putback30 putback30 "$@"
