# helper_zv/sdboot: ZV-E1 (firmware 2.02) start-up loader, build `zvboot_v1`

> **STATUS: OFFLINE-EMULATED ONLY — NOT YET RUN ON RAM-ONLY OR PHYSICAL HARDWARE (REQUIRES §5.6 RAM-ONLY RUN + §5.7 EXPLICIT OWNER GO-AHEAD).**
>
> Do **not** install onto any camera's flash (`/etc/zvboot`, `/etc/ld.so.preload`) until §5.6 (RAM-only run from `/tmp_wbshd/zvboot` via `W1..W26`, plan `W50..W63`, `W30`) has run on a real ZV-E1 2.02 and the owner gives explicit approval (§5.7) for that install.

## What is in this directory

| File | Role |
|---|---|
| `zvboot_hook.c` / `zvboot_hook.so` | Preload hook named in `/etc/ld.so.preload`. Freestanding AArch64 shared object (zero `DT_NEEDED`, zero imports). Reads `/sys/kernel/debug/suspend_stats`, atomically claims `/tmp_wbshd/zvboot.g<n>` via `O_CREAT \| O_EXCL`, double-forks, closes inherited fds, verifies every payload file in `/etc/zvboot` against its compiled-in SHA-256 manifest, and execs `zvboot_helper`. |
| `zvboot_helper.c` / `zvboot_helper` | Freestanding static AArch64 ELF (no `PT_INTERP`, no `PT_DYNAMIC`, so `/etc/ld.so.preload` is never loaded into it). Enforces `AGENTS.md` Rules A, B, C, D, and E before any step runs; reads `ZVE1BOOT.TXT` directly from `/dev/mmcb1` or `/dev/mmcb` (`O_RDONLY`, no `mount`); runs pinned step libraries; monitors `im.elf` for 60 s after the last step before clearing Rule B's attempt counter. |
| `zvboot_cp.c` / `zvboot_cp.so` | Coprocessor IPC shim (`soname libsencore.so`) providing `_Z9dmm_allocjPj`, `_Z8dmm_freej`, and `sen_dma_transfer` via ZV-E1 2.02 `libosal_uipc.so` queues (`0x0061003c`, `0x928a0770`) and `/dev/pcidma` ioctl `0x40185001`. |
| `zvboot_mp_gen.c` | Generated from `helper/readcheck.c` with `MP_EDITS`: levels 18–20 (`X18`–`X20`, `X22`–`X29`) operating on `im.elf` via `/proc/<pid>/maps` and `/proc/<pid>/mem`. |
| `zvboot_read_out_gen.c` | Generated from `helper_zv/zvread.c` with `OUT_EDITS`: `X21` read-only check reading `im.elf` maps and memory. |
| `zvboot_put.c` | Kit staging step (`W1`–`W26`): writes payload chunks to `/tmp_wbshd/zvboot/<name>.part`, reads back, compares, and renames atomically. RAM only. |
| `zvboot_ctl.c` | Kit control steps: `W30` (RAM-only run now), `W40` (flash install), `W41` (flash uninstall, unlinks `/etc/ld.so.preload` first), `W42` (read-only status), `W50`–`W57` / `W60`–`W63` (RAM plan selection), `W58` / `W59` (create/remove `/etc/zvboot/off`). |
| `zvboot_sys.h`, `zvboot_out.h` | Freestanding AArch64 Linux syscall wrappers, SHA-256 implementation, and kit result framing. |
| `zvboot_manifest.h`, `zvboot_hookfile.h`, `zvboot_plans.h`, `zvboot_pins.json` | Build-generated manifest, hook record, compiled-in plan allowlist, and SHA-256 pins. |
| `libJit_zv_L13/L5/P5/L16/N16/H5/A5/B5/Q5/K16/S16.so` | Copied byte-for-byte from `helper_zv/` and verified against `zv_run.py` pinned SHA-256s. |
| `libJit_zv_X18..X29.so`, `libJit_zv_W1..W63.so` | Built outside-`im.elf` step libraries and loader management steps. |
| `build_zvboot.py`, `update_runner.py`, `pins_for_runner.py` | Build script, `zv_run.py` pin updater, and pin/manifest verifier. |
| `emu/prepare_emu.py`, `emu/emu_zvboot.py`, `emu/emu_zvcp_diff.py`, `emu/emu_zvread_out.py` | Offline Unicorn AArch64 full-stack emulation harness covering `AGENTS.md` §5.1–§5.5. |
| `emu/RESULT_emu_zvboot.txt` | Recorded output of `emu_zvboot.py --save-result` (`OFFLINE-EMULATED ONLY`). |

## Plans

All boot-time plans come strictly from `ZVE1BOOT.TXT` (max 64 bytes, matched against the compiled-in allowlist in `zvboot_plans.h`; unrecognized or oversized files behave as absent):

- `check`: `X21` (read-only)
- `og2560`: `L13 L5 L16 X19 S16 X24` (put-back: `X25 X20`)
- `og2560pal`: `L13 P5 L16 X19 S16 X24` (put-back: `X25 X20`)
- `og2560si`: `L13 L5 L16 X19 X28 S16 X24` (put-back: `X25 X29 X20`)
- `og2560palsi`: `L13 P5 L16 X19 X28 S16 X24` (put-back: `X25 X29 X20`)
- `og4224`: `L13 N16 H5 K16 X22 S16 X24` (put-back: `X25 X23`)
- `og4224pal`: `L13 N16 A5 K16 X22 S16 X24` (put-back: `X25 X23`)
- `og4224active`: `L13 N16 B5 K16 X22 S16 X24` (put-back: `X25 X23`)
- `og4224r300`: `L13 N16 H5 K16 X26 S16 X24` (put-back: `X25 X27`)
- `og4224palr300`: `L13 N16 A5 K16 X26 S16 X24` (put-back: `X25 X27`)
- `realrows`: `L13 H5 L16 X19 S16 X24` (put-back: `X25 X20`)
- `realrowspal`: `L13 Q5 L16 X19 S16 X24` (put-back: `X25 X20`)

## Offline Build and Verification

Point `ZVE1_DEV` at the unpacked ZV-E1 2.02 firmware `0700_part_image/dev` tree:

```sh
ZVE1_DEV=/path/to/0700_part_image/dev python3 -B build_zvboot.py
python3 -B pins_for_runner.py --check
ZVE1_DEV=/path/to/0700_part_image/dev python3 -B emu/prepare_emu.py
ZVE1_DEV=/path/to/0700_part_image/dev python3 -B emu/emu_zvboot.py --save-result
ZVE1_DEV=/path/to/0700_part_image/dev python3 -B emu/emu_zvcp_diff.py
ZVE1_DEV=/path/to/0700_part_image/dev python3 -B emu/emu_zvread_out.py
```

Again: **OFFLINE-EMULATED ONLY — NOT YET RUN ON RAM-ONLY OR PHYSICAL HARDWARE (REQUIRES §5.6 RAM-ONLY RUN + §5.7 EXPLICIT OWNER GO-AHEAD).**
