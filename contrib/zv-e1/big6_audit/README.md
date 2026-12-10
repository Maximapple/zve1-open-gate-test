# ZV-E1 `2.02` `Big 6` Audit (`N/A` / Already Stock-Native)

> **Status: OFFLINE-EMULATED ONLY — not yet tested on physical hardware** (negative binary audit on unpacked ZV-E1 `2.02` firmware).

## Conclusion

**Do NOT build a `big6_zv_v1` patch step for ZV-E1 `2.02`.**

Unlike A7 IV / A7C II bodies where a hidden `"Big 6"` / `Main1` (`screen 6`) display and `data_index 1418` (`0x58a`) movie custom-key entry were gated behind product-column flags and `BKID_APP_HOME_SCREEN_STATE` (`0x1c8e`), ZV-E1 `2.02`:

1. **Already ships `HOME` (`scr7286_0001`) natively enabled** for all shooting modes and movie custom keys in stock firmware.
2. **Has no `data_index 1418` custom-key slot** in the product-enablement matrix.
3. **Has no `BKID_APP_HOME_SCREEN_STATE` (`0x02cf1c8e`) BKID**, so the `a7iv#32` NVRAM persistence hazard (`Backup_write` on `0x1c8e`) does not exist on ZV-E1 `2.02`.

## Verified ZV-E1 `2.02` Binary Proof

Target images:
- `appFw.so` SHA-256: `88146fa5f5844b45de9f20ab5f1750aa6e821e10658af37f88ce7d4d76a833f8` (`99,762,272` bytes, `PT_LOAD[1]` RW delta `+0x10000` above file offset `0x4afa8f8`)
- `string_english_f.uxc` SHA-256: `2a30284f26d29c42ee11dda03135f7edc5e75ad0a988573af29c192567680dbc`

### 1. Stock `HOME` (`scr7286_0001`) is already enabled

- `string_english_f.uxc` contains `"HOME"` (`+0x20828`) and `"Displays the Home screen."` (`+0x20778`), with `0` hits for `"Big 6"`.
- `appFw.so` leaf descriptor at file offset `0x54b1b80` (`VA 0x54c1b80`):
  - `VA 0x54c1b98` (`+0x18`): `0x021c6df7` (`HOME`)
  - `VA 0x54c1ba4` (`+0x24`): `0x021c6dee` (`Displays the Home screen...`)
  - `VA 0x54c1bb0` (`+0x30`): events `0x021d000a`, `0x021d000b`
  - `VA 0x54c1bb8` (`+0x38`): key specs `(0x048b, 0x048b)`
  - `VA 0x54c1bc0` (`+0x40`): product column flags already enabled (`01 01 00 00 01 00 01 00 ...`, ZV-E1 column `13` = `0x0001`)
- `.rodata` event map `0x3a762a8..0x3a762b8` maps `(0x021d000a, 1316=0x524)` and `(0x021d000b, 1316=0x524)`.
- Custom-key matrix slot `0x3b10f6c` (`data_index = 1316 = 0x524`) already has `01 01 00 00 00 01 01 01 00 00 00 01 00 00` across all 19 product columns (`col 0..18`, including ZV-E1 `col 13`).
- Native screen `scr7286_0001` (`0x3b740ed`, event `0x520c140`) and `SHOOTING_SCREEN_SWIPE_DOWN_OPEN_HOME_SCREEN` (`0x49a1175`) are built-in stock ZV-E1 functionality.

### 2. A7 IV / A7C II `Big 6` markers are absent

- `data_index 1418` (`0x0000058a`): `0` hits in `0x3b0f000..0x3b20000` (custom-key product matrix).
- `BKID_APP_HOME_SCREEN_STATE` (`0x02cf1c8e` LE): `0` hits anywhere in `appFw.so`.
- Strings `"BKID_APP_HOME"`, `"BIG6"`, and `"Main1"`: `0` hits anywhere in `appFw.so`.
