#!/bin/bash
# ZV-E1 (firmware 2.02): put back the 29.97p (30p) 4224x2816 300 Mbps Open Gate union state (press C2 until 3:2 first).
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" putback4224-30 putback4224-30 --rate300 "$@"
