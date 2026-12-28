# Lens Distortion Compensation Unlock (`distcomp`, steps `o15`–`o17`, `o36`–`o38`)

**Status: OFFLINE-EMULATED ONLY — not yet tested on physical hardware.**

Unlocks the Lens Distortion Compensation menu and forces active compensation mode in volatile RAM only on Sony ZV-E1 (firmware 2.02).

## Why This Differs From External Mods (Safety Catch)

An external package writes `cpapp-b.bin` address `0x019967ef` (`0x01996738 + 0xb7`). That byte lies inside Sony's NVRAM-saved Backup block `0x01996738` (item `0x30072`), so a direct write survives a battery pull.

This implementation **never writes `0x019967ef`**. Instead:

- **`distcomp_cp_zv_v1` (`o15` check, `o16` apply, `o17` put back)** — patches only the **3 volatile Thumb-2 load instructions** (5 aligned 4-byte words) in `cpapp-b.bin` RAM, each returning constant `0x11` (both nibbles = `1`) purely in volatile RAM:
  - `0x4a16fe` (file `0x3996fe`, words `0x4a16fc`/`0x4a1700`): `ldrb.w r1, [r1, #0xb7]` -> `mov.w r1, #0x11`
  - `0x4a1c0c` (file `0x399c0c`, word `0x4a1c0c`): `ldrb.w r0, [r0, #0xb7]` -> `mov.w r0, #0x11`
  - `0x4a2aa6` (file `0x39aaa6`, words `0x4a2aa4`/`0x4a2aa8`): `ldrb.w r1, [r1, #0xb7]` -> `mov.w r1, #0x11`
  - Guarded by 6 x 16-byte flanking guards; applied/put back via `readcheck.c` level 16/17 with read-back and rollback.
- **`distcomp_ui_zv_v1` (`o36` check, `o37` apply, `o38` put back)** — freestanding `aarch64` helper (`DT_NEEDED=[]`, split-VMA safe) patching `appFw.so` RAM:
  - 11 x 16-byte guards + 2 code guards (`0x329ab8c`, `0x329ab98`)
  - 5 RELRO pointers (`0x555e3c0`, `0x5531aa0`, `0x5531b58` -> `0x1d830b0`; `0x4f2f150`, `0x4f2f158` -> `0x2850f18`); keeps `0x555e398 -> 0x1d31434` untouched
  - `0x329ab94`: `ldr w22, [x19, #0x88]` -> `mov w22, #1`
  - Best-effort runtime BSS inhibit clears on apply (`0x7e87be0=1`, `0x7e87be8=1`, `0x7e499a4..a6=0`, and safe `/proc/self/mem` read-checked clears at `[0x563e698]+0x39db/0x39f3`)

A cold boot (10-second battery pull) restores everything to stock.

## Usage

```bash
python windows/tools/camera_tests/CT6_memory_read_check/zv_apply.py distcomp-check
python windows/tools/camera_tests/CT6_memory_read_check/zv_apply.py distcomp
python windows/tools/camera_tests/CT6_memory_read_check/zv_apply.py distcomp-putback
# Or individually:
python windows/tools/camera_tests/CT6_memory_read_check/zv_apply.py distcomp-cp
python windows/tools/camera_tests/CT6_memory_read_check/zv_apply.py distcomp-ui
```

Launchers: `macos/distcomp_apply.command`, `macos/distcomp_putback.command`, `windows/distcomp_apply.cmd`, `windows/distcomp_putback.cmd`.

## Rebuild & Emulate

```bash
python -I -B contrib/zv-e1/distcomp/gen_distcomp_zv.py /path/to/cpapp-b.bin /path/to/appFw.so contrib/zv-e1/distcomp
python -I -B contrib/zv-e1/distcomp/build_distcomp.py /path/to/libsencore.so contrib/zv-e1/distcomp windows/tools/camera_tests/CT6_memory_read_check/helper_zv
python -I -B contrib/zv-e1/distcomp/emu_distcomp.py /path/to/cpapp-b.bin /path/to/appFw.so contrib/zv-e1/distcomp windows/tools/camera_tests/CT6_memory_read_check/helper_zv
```

## Verification

Offline Unicorn Thumb-2 + ARM64 emulation log: `emulation_result_distcomp.txt` (all checks passed, zero writes to `0x019967ef`, split-VMA safe, rollback verified). **Not yet tested on a physical ZV-E1.**
