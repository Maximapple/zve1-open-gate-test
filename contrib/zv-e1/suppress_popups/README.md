# ZV-E1 (`ZV-E1`, firmware 2.02) — Erlla Method 13 (`suppress_popups`)

**STATUS: OFFLINE-EMULATED ONLY — not yet tested on physical hardware.**

100% volatile RAM-only `appFw.so` patches (zero flash, NAND, `Backup.bin`, or `sdboot-loader` writes; a cold boot removes everything):

- **`hs10bit_zve1_v1`** (levels `HS36` check / `HS37` apply / `HS38` put back; 26 sites, 104 bytes, caution `0x42a -> 0x48b` `CAUTION_ID_NO_CAUTION_DISPLAY`):
  - 13 `.text` (`seg0`) sites (File Format `0xbc..0xd2` branch at `0x01bf0b80` + 12 caution getters `0x01d69c18..0x01d6a13c`) + 13 `.data.rel.ro` (`seg1`) option rows (`va 0x05584e6c..0x055b820c`).
  - **Takes effect immediately in RAM.**
- **`ntscpal_zve1_v1`** (levels `NP36` check / `NP37` apply / `NP38` put back; 2 sites, 8 bytes, cautions `0x353` "Running on NTSC." / `0x35b` "Running on PAL."):
  - Patches `cbz w21` -> `b` at `0x02145cfc` and `0x021461d8` in `rep_boot_controller::init`.
  - **Applies to warm standby/resume cycles only (not cold boot).**

Rebuild & compile (requires unpacked ZV-E1 2.02 `appFw.so` SHA-256 `88146fa5f5844b45de9f20ab5f1750aa6e821e10658af37f88ce7d4d76a833f8`):

```bash
python contrib/zv-e1/suppress_popups/build_suppress_popups_zve1.py --appfw /path/to/appFw.so --compile
```
