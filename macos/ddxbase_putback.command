#!/bin/bash
# ZV-E1 (firmware 2.02): put back the open-gate dead/hot-pixel fix (ddxbase_zv_v1, Issue #30). Restores the commit word first (b17), then zeroes the cave (a17).
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply ddxbase-putback "$@"
