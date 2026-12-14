#!/bin/bash
# ZV-E1 (firmware 2.02): put back the 29.97p (30p) 4224x2816 Open Gate union state (press C2 until 3:2 first; pass --rate300 / --no-meta if applied with it).
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" putback4224-30 putback4224-30 "$@"
