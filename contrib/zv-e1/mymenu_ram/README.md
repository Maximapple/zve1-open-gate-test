# Volatile RAM-Only My Menu Research (`mymenu_ram`, read-only step `m36`)

**Status: OFFLINE-EMULATED ONLY — not yet tested on physical hardware.**

Research note and read-only inspector helper for Sony ZV-E1 (firmware 2.02) My Menu RAM table layout in `appFw.so`.

## Verified Findings (`appFw.so` 2.02)

| Item | Offset in `appFw.so` | Details |
|---|---|---|
| Live My Menu table | `0x7e842b0` (`.bss` `0x5f33870..0x9691db8`) | 6 pages x 7 slots, row stride `0x90`, 4-byte item ID per slot |
| Empty slot sentinels | `0x0` or `0x9b8` | Either value represents an unoccupied slot |
| Lock / unlock routine | `0x2dba38c` (unlock at `+0x3f4`) | Guarded (`fd7bb9a9 a1c30290 21e03691 fd030091`) |
| UI notify routine | `0x259fa14` | Guarded (`fd7bbca9 fd030091 f51300f9 b5030191`) |

Known menu item IDs observed in external injection logic:
- `0x3f4`, `0x3f5`, `0x3f6`, `0x3f7`, `0x3f9`, `0x3fa` (My Menu registration targets; page fill scans for empty `0x0` / `0x9b8` slots in slots `0..4`, matching existing `0x3f7`/`0x3f4` anchor pages).

## Why Write Support Is Deferred

Mutating live My Menu `.bss` entries requires calling the camera's internal lock/unlock (`0x2dba38c`) and slot-update routines from inside `appFw.so` safely across UI threads. Before designing any RAM-only writer, we ship the **read-only** inspector `m36` (`libJit_zv_m36.so`, zero `pwrite64` syscalls compiled in, `DT_NEEDED=[]`, split-VMA safe) to confirm real-camera table state on hardware first.

## Usage

```bash
python windows/tools/camera_tests/CT6_memory_read_check/zv_apply.py mymenu-inspect
```

Emulation log: `emulation_result_mymenu_ram.txt`. **Not yet tested on physical hardware.**
