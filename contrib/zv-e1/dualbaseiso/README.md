# ZV-E1 2.02 One-Button Dual Base ISO Toggle (`dualbaseiso_zv_v1`)

> **Status: OFFLINE-EMULATED ONLY — not yet tested on physical hardware. ZV-E1 `2.02` only.**

Volatile RAM-only patch for Sony ZV-E1 firmware `2.02` (`appFw.so`, SHA-256 `88146fa5f5844b45de9f20ab5f1750aa6e821e10658af37f88ce7d4d76a833f8`). No flash, NAND, `Backup.bin`, or bootloader files are modified; a 10-second battery pull (cold boot) or putback (`q38`) restores stock behavior bit-for-bit.

## Behavior

- **Active mode**: Movie mode (`*appfw_system_mode() == 3`) when Cine EI is **not** active (`*get_log_shooting() not in (2, 3)`).
- **Triggers**:
  - Physical **Trash / Delete** button (`0x02030000` ON / OFF / REPEAT), or
  - Any Custom Key remapped to **Switch Base ISO** (`EVENT_FUNC_CUSTOM_BASE_ISO_SELECT_ON` `0x021A0058` / `_OFF` `0x021A0059`).
- **Toggle rule**: Reads current Movie/shared ISO property. If at Low Base ISO (`800`, enum `0x0E`), switches to High Base ISO (`12800`, enum `0x1A`); otherwise switches to `800` (`0x0E`). Swallows trigger events with `KEY_NONE` (`0x20000001`).
- **Pass-through**: Stills (`mode == 2`), Playback (`mode == 4`), and active Cine EI (`log_shooting in (2, 3)`) pass straight through untouched.
- **Zero-NVRAM guarantee**:
  - Skips `write_backup_shadow` (`0x01D39FE8` at `0x02693078` and `0x026930B8`) while `state.in_toggle == 1`.
  - Hooks `Backup_write` thread/wrapper call sites (`0x0347926C` / `0x034792B8`) to return `0` without writing `BKID_ISO` (`0x02CF0332`) or `BKID_MOVIE_ISO` (`0x02CF1098`) once toggled (`state.active == 1`).
- **Cave, RW state, and sibling compatibility**:
  - RX cave: `0x017D5000..0x017D5800` (664 B used; dead `.rela.dyn` `R_AARCH64_RELATIVE` `0x101` records). Disjoint from `cineei2` (`0x017D4000`), `camid_bkclamp` (`0x017D4208`), `ftpbkclamp` (`0x017D4310`), and `lcdcycle` (`0x017D6000`).
  - RW state: `0x09691F80..0x09691FC0` (64 B inside `PT_LOAD[1]` zero-BSS).
  - **Strict LIFO ordering with `ftpbkclamp_zv_v1`:** `ftpbkclamp_zv_v1` carries a read-only `kind=0` guard over `0x034792AC..0x034792BC` (16 B), which overlaps `dualbaseiso_zv_v1`'s `hook_bk_wr` at `0x034792B8`. Apply **`ftpbkclamp` first, then `dualbaseiso` (`q37`)**; put back **`dualbaseiso` (`q38`) first, then `ftpbkclamp-putback`**.
  - Disjoint from `bkclamp3_zv_v1` (`0x017DEAB0`) and `camid_bkclamp_zv_v1` (`0x017DEAB4`) PLT hooks.
- **Pinned steps**: `libJit_zv_q36.so` (check), `libJit_zv_q37.so` (apply), `libJit_zv_q38.so` (putback).

## Verify

```sh
ZVE1_APPFW=/path/to/appFw.so pytest tests/test_dualbaseiso_zv.py -q
ZVE1_APPFW=/path/to/appFw.so python3 contrib/zv-e1/dualbaseiso/build_dualbaseiso.py
```
