# FX2-Style AWB Priority Tuning (`awb_fx2_zv_v1`)

> **OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE.**

Ports `Erlla` Method 10 (FX2-style AWB Priority Tuning) to **ZV-E1 firmware 2.02** (`cpapp-b.bin`).

## Scope & Mechanism
- **100% volatile `cpapp-b.bin` RAM-only:** zero flash writes, zero `Backup_write` / BK4 writes, zero cave bytes (`0 B` cave). A battery pull (10 s) or `awb-putback` restores stock behavior.
- **Patched sites (`cpapp-b.bin` `0x253dec..0x253df8`):**
  - `0x253dec` + `0x253df0` (White priority `fp == 2`): replaces `ldrb.w r1, [r6, #0x930]` with `mov.w r1, #0x61` (`+97` signed offset fed to `sxtab r0, r0, r1`).
  - `0x253df8` (Ambience priority `fp == 1`): replaces `ldrb.w r1, [r6, #0x931]` with `mov.w r1, #0xff` (`-1` signed offset fed to `sxtab r0, r0, r1`).
  - Standard priority (`fp != 1 && fp != 2`) and secondary channel (`r3` / `+0x932`/`+0x933`) remain untouched.
- **Ordering (`WORDS_ORDERED=1`):** applies `0x253df0` before `0x253dec` (and reverses on putback/undo) so `0x253dee` never holds a transient `mov.w sb, #0x300030`.
- **Steps (`LEVELS` base `8000`):** `awb43` (read-only check), `awb16` (apply), `awb17` (put back).
