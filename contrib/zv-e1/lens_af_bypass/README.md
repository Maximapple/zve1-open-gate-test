# 3rd-Party Lens AF Compatibility Filter Bypass (`lens_af_bypass_zv_v1`)

> **OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE.**

Ports `Erlla` Method 05 (scoped 34-byte Thumb-2 compatibility getter helper + 5 `BL` call sites) to **ZV-E1 firmware 2.02** (`cpapp-b.bin`).

## Scope & Mechanism
- **100% volatile `cpapp-b.bin` RAM-only:** zero flash writes, zero `Backup_write` / BK4 writes. Cold boot (10 s battery pull) or `lens-af-putback` restores stock.
- **Scoped 34 B helper in free `.text` cave `0xc44480..0xc444a4` (36 B padded):**
  - Strictly disjoint from `desqueeze_osd` (`0xc43ed0..0xc44380`), `hdmi32_pro` (`0xc44390..0xc44478` / `0xc0fca8..0xc0fd50`), `hfr_fallback` (`0xc0fd80..0xc0fe84`), `ddxbase` (`0xc0ff40..0xc0ffdc`), and `fhd60_3x2` (`0xc44500..0xc445e0`).
  - Preserves `r1`/`r2`/`sp`/`lr`; returns `0` only when `[0x1a59d0a] == 1` and `[0x11d7300 + 0x17] == 0` (leaving debug/override and manual/unrecognized categories untouched).
- **5 `BL` sites hooked (`WORDS_ORDERED=1`, cave written first on apply and zeroed last on putback):**
  - `0x3ff9d0` (`info7` filter caller)
  - `0x3fecfe` (`info8` filter caller)
  - `0x3fef8a` (`info3D` filter caller)
  - `0xa73fbc` (`info3D` capability publication bits 12/15/21)
  - `0xa74130` (`info3D` capability publication bits 28/29)
- **Steps (`LEVELS` base `8100`):** `laf43` (read-only check), `laf16` (apply), `laf17` (put back).
