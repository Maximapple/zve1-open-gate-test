# De-Squeeze AF/Tracking Box Fix (`d43`–`d45`) & 1.7x/1.8x Anamorphic Ratios (`d46`–`d48`), ZV-E1 2.02

> **Status: Offline-emulated only, not yet tested on physical hardware.**
> **100% volatile RAM-only:** zero flash or NVRAM writes. A cold boot (battery out for 10 seconds) returns the camera to stock.

## Overview

Two composable coprocessor (`cpapp-b.bin`) volatile RAM steps for ZV-E1 firmware `2.02`, designed to compose alongside `dsqmenu` (`d36`–`d38`) and all open-gate states via `--desqueeze-af` and `--anamorphic-17-18x` in `zv_apply.py`:

| Design | Steps | Cave (`cpapp-b.bin`) | Sites | Guards | Purpose |
|---|---|---|---|---|---|
| `desqueeze_af_zv_v1` | `d43` check (RO), `d44` apply, `d45` putback | `0xc0fc98..0xc0fdf0` (344 B) | 88 ordered 32-bit words (86 cave + 2 hook BLs) | 5 | Rescales `cpActAfWindow` (`0x128628`) & `cpActTrackingFrame` (`0x1295b4`) into 640×480 coordinate space and adds the HDMI `r0 == 2` rect gate |
| `anamorphic_17_18x_zv_v1` | `d46` check (RO), `d47` apply, `d48` putback | `0xc0fdf0..0xc0ff08` (280 B) | 73 ordered 32-bit words (70 cave + 3 sites) | 6 | Enables codes `3` (`1.7x`) and `4` (`1.8x`) in `SetDeSqueeze` (`0x6b6298`) alongside `1.3x` / `2.0x` and hooks `desqueeze_ratio` (`0x6ba824`) & `hdmi_desqueeze_ratio` (`0x1f6264`) |

- **Cave allocation:** `0xc0fc98..0xc0ff08` inside executable `.text` tail (`< 0xc10000`), leaving `0xc0ff30..0xc10000` (`ddxbase`) clear; mutually exclusive with `h16`/`m46` (enforced by zero-cave checks).
- **Ordered writes (`WORDS_ORDERED`):** apply (`d44` / `d47`) writes all 4B-aligned cave words before hooking branches; putback (`d45` / `d48`) restores all hook branches before zeroing the cave. Read-only check steps (`d43` / `d46`) map `/dev/mem` `O_RDONLY | O_SYNC` (`PROT_READ`) and omit all write transfers at compile time.

## NVRAM AF-Lock Read-Only Check (`BKID 0x02cf1744` in `appFw.so`)

Clean-room read-only inspection of ZV-E1 2.02 `appFw.so` (`sha256: 88146fa5f5844b45de9f20ab5f1750aa6e821e10658af37f88ce7d4d76a833f8`) confirms:

- **`BKID 0x02cf1744`** (paired with setting ID `0x7c3` in backup property tables at file offsets `0x45d5d80`, `0x45fc318`, `0x4610978`, `0x50d1988`) gates Sony's native **De-Squeeze Display** backup sync (`0x2e7fec0` -> `0x2e71be0`) and NVRAM Backup commit (`0x2f64700` -> `0x2dbfd54`), backing `dsq_word` (`0x28b3fa8` -> `0x7e4e4a0`) and `DSQ_REC` (`0x28b3fbc`).
- **Why NVRAM / `BKID 0x02cf1744` must NEVER be written:**
  1. Writing `BKID 0x02cf1744` or setting `0x7c3` through Backup/NVRAM persists across power cycles (violating the volatile RAM-only safety rule).
  2. When Sony's native De-Squeeze Display (`0x7c3` / slot `0x778`) is non-zero in stock firmware, `cpapp-b.bin` routes layout through `0x6cf0f0` -> `0x6ba80a` while stock `cpActAfWindow` (`0x128628`) and `cpActTrackingFrame` (`0x1295b4`) reject rescaled LCD / HDMI `r0 == 2` AF and tracking rectangles — locking out AF/Tracking boxes.
- **Safe volatile workflow:** `dsqmenu` (`d36`–`d38`) leaves `BKID 0x02cf1744` untouched and only calls Sony's getter (`0x1ce1584`) read-only; `desqueeze_af_zv_v1` (`d43`–`d45`) and `anamorphic_17_18x_zv_v1` (`d46`–`d48`) operate 100% in volatile coprocessor RAM with **zero flash or NVRAM writes**.

## Usage (CLI & Launchers)

- Standalone:
  - `zv_apply.py desqueeze-af` (`--dry-run`, `--selftest`, `--anamorphic-17-18x`) / `desqueeze-af-putback` / `desqueeze-af-check`
  - `zv_apply.py anamorphic-17-18x` (`--dry-run`, `--selftest`, `--desqueeze-af`) / `anamorphic-17-18x-putback` / `anamorphic-17-18x-check`
- Composed with `dsqmenu` or any open-gate state (`apply`, `applypal25`, `apply4224`, `apply4224pal25`, `screen`, etc.):
  - `zv_apply.py dsqmenu --desqueeze-af --anamorphic-17-18x`
  - `zv_apply.py apply --desqueeze-af --anamorphic-17-18x`
  - `zv_apply.py putback --desqueeze-af --anamorphic-17-18x`
- Launchers: `macos/desqueeze_af_{apply,putback}.command`, `macos/anamorphic_17_18x_{apply,putback}.command`, and matching `windows/*.cmd`.

## Verification Scope

- Generator: `windows/tools/modding/zve1/gen_zv_desqueeze_osd.py`
- Offline tests (`tests/test_desqueeze_osd_zv.py`):
  - AArch64 Unicorn emulation of `libJit_zv_d43.so`–`libJit_zv_d48.so` against `cpapp-b.bin` RAM (check READY/APPLIED, apply, re-apply NOTHING TO DO, ordered write/putback, bit-exact putback, guard refusal, write-failure rollback).
  - ARM32 Thumb-2 + VFP Unicorn emulation on `cpapp-b.bin` proving `cpActAfWindow` & `cpActTrackingFrame` rescaling + HDMI `r0 == 2` rect gate, `SetDeSqueeze` codes `3`/`4` acceptance (`>= 5` rejection), and `1.7x`/`1.8x` ratio tables alongside `1.3x`/`2.0x`.
- **Not yet tested on physical ZV-E1 hardware.**
