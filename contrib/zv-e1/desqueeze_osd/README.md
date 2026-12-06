# De-Squeeze AF/Tracking Box Fix (`d43`–`d49`, In-Place), ZV-E1 2.02

> **Status: OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE.**
> **100% volatile RAM-only:** zero flash or NVRAM writes. A cold boot (battery out for 10 seconds) returns the camera to stock.

## Overview

In-place composable coprocessor (`cpapp-b.bin`) volatile RAM steps for ZV-E1 firmware `2.02`, designed to compose alongside `dsqmenu` (`d36`–`d38`) and all open-gate states via `--desqueeze-af` in `zv_apply.py`:

| Design | Steps | Location (`cpapp-b.bin`) | Sites | Guards | Purpose |
|---|---|---|---|---|---|
| `desqueeze_af_zv_v1` (check) | `d43` (`LEVEL=43`, RO) | `0x128628..0x1286e8` & `0x1295b4..0x12964c` | 86 aligned 32-bit words | 4 | Read-only verification (`O_RDONLY \| O_SYNC`, `PROT_READ`, 0 writes) |
| `desqueeze_af_zv_gate_v1` | `d44` apply, `d45` putback | `0x128628`, `0x1295b4` (in-place) | 2 aligned 32-bit words | 4 | Atomic bypass gates (`0x128628 -> b.w 0x128700`, `0x1295b4 -> b.w 0x129686`) |
| `desqueeze_af_zv_body_v1` | `d46` apply, `d47` putback | `0x12862c..0x1286e8` (188 B) & `0x1295b8..0x12964c` (148 B) | 84 aligned 32-bit words | 6 | In-place Thumb-2/VFP rescaling + HDMI `r0 == 2` rect gate (guarded by active bypass gates) |
| `desqueeze_af_zv_commit_v1` | `d48` apply, `d49` putback | `0x128628`, `0x1295b4` (in-place) | 2 aligned 32-bit words | 4 | Atomic commit (`0x128628 -> b.w 0x12862c`, `0x1295b4 -> b.w 0x1295b8`) |

- **Zero `.text`-tail bytes & MMU `XN=0` compliance:**
  - Startup MMU initialization (`0x108398..0x108780`, table `0x12812c`) maps `.text` `[0x128000..0xc10000)` as RWX (`XN=0`) and `.rodata` `[0xc10000..0x1097000)` as RO (`XN=1`, Execute-Never).
  - Relocating `desqueeze_af_zv_v1` strictly in-place inside `cpActAfWindow` and `cpActTrackingFrame` uses **0 `.text`-tail bytes**, staying completely disjoint from `hdmi32_pro_zv_v1` (`0xc0fca8..0xc0fd70`), `hfr-fallback` (`0xc0fd70..0xc0fe90`), and `ddxbase` (`0xc0ff30..0xc0ffec`).
  - **Note on `anamorphic_17_18x_zv_v1`:** omitted from this branch because even after tightening, the dual LCD/HDMI 1.7x/1.8x ratio dispatch requires `>= 216 B`, which exceeds the remaining `136 B` `.text`-tail window (`0xc0fea0..0xc0ff28`, `<= 128 B` with guard) between `hfr-fallback` (`0xc0fe90`) and `ddxbase` (`0xc0ff30`) and cannot execute from `XN=1` `.rodata`.

## NVRAM AF-Lock Read-Only Check (`BKID 0x02cf1744` in `appFw.so`)

Clean-room read-only inspection of ZV-E1 2.02 `appFw.so` (`sha256: 88146fa5f5844b45de9f20ab5f1750aa6e821e10658af37f88ce7d4d76a833f8`) confirms:

- **`BKID 0x02cf1744`** (paired with setting ID `0x7c3` in backup property tables at file offsets `0x45d5d80`, `0x45fc318`, `0x4610978`, `0x50d1988`) gates Sony's native **De-Squeeze Display** backup sync (`0x2e7fec0` -> `0x2e71be0`) and NVRAM Backup commit (`0x2f64700` -> `0x2dbfd54`), backing `dsq_word` (`0x28b3fa8` -> `0x7e4e4a0`) and `DSQ_REC` (`0x28b3fbc`).
- **Safe volatile workflow:** `dsqmenu` (`d36`–`d38`) leaves `BKID 0x02cf1744` untouched and only calls Sony's getter (`0x1ce1584`) read-only; `desqueeze_af_zv_v1` (`d43`–`d49`) operates 100% in volatile coprocessor RAM with **zero flash or NVRAM writes**.

## Usage (CLI & Launchers)

- Standalone:
  - `zv_apply.py desqueeze-af` (`--dry-run`, `--selftest`) / `desqueeze-af-putback` / `desqueeze-af-check`
- Composed with `dsqmenu` or any open-gate state (`apply`, `applypal25`, `apply4224`, `apply4224pal25`, `screen`, etc.):
  - `zv_apply.py dsqmenu --desqueeze-af`
  - `zv_apply.py apply --desqueeze-af`
  - `zv_apply.py putback --desqueeze-af`
- Launchers: `macos/desqueeze_af_{apply,putback}.command`, `windows/desqueeze_af_{apply,putback}.cmd`.

## Verification Scope

- Generator: `windows/tools/modding/zve1/gen_zv_desqueeze_osd.py`
- Offline tests (`tests/test_desqueeze_osd_zv.py`):
  - AArch64 Unicorn emulation of `libJit_zv_d43.so`–`libJit_zv_d49.so` against `cpapp-b.bin` RAM (read-only check READY/APPLIED, atomic gate -> body -> commit apply, idempotency, reverse commit -> body -> gate putback restoring bit-exact stock, out-of-order body refusal without active gates, guard refusal, and mid-write failure rollback).
  - ARM32 Thumb-2 + VFP Unicorn emulation with `UC_PROT_READ` (`XN=1`) enforced on `.rodata >= 0xc10000` (proving `UC_ERR_FETCH_PROT` on `.rodata` execution, plus full `cpActAfWindow` & `cpActTrackingFrame` rescaling, HDMI `r0 == 2` rect gate, and gated bypass execution).
- **Not yet tested on physical ZV-E1 hardware.**
