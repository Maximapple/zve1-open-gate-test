# ZV-E1 2.02 One-Button Dual Base ISO Toggle (`dualbaseiso_zv_v1`)

> **Status: OFFLINE-EMULATED ONLY — not yet tested on physical hardware.**

Volatile RAM-only patch for Sony ZV-E1 firmware `2.02` (`appFw.so`, SHA-256 `88146fa5f5844b45de9f20ab5f1750aa6e821e10658af37f88ce7d4d76a833f8`). No flash, NAND, `Backup.bin`, or bootloader files are modified; a 10-second battery pull (cold boot) or `dualbaseiso-putback` (`q38`) restores stock behavior.

## Behavior

- **Active mode**: Movie mode (`*appfw_system_mode() == 3`) when Cine EI is **not** active (`*log_shooting_prop() not in (2, 3)`).
- **Triggers**:
  - Physical **Trash / Delete** button (`0x02030000` ON / `0x02030001` OFF / `0x02030002` REPEAT), or
  - Any Custom Key remapped to Sony's **Switch Base ISO** (`EVENT_FUNC_CUSTOM_BASE_ISO_SELECT_ON` `0x021A0058` / `_OFF` `0x021A0059`).
- **Toggle rule**: Reads current Movie/shared ISO property (`get_is_separate_movie_iso() ? *get_movie_iso_prop() : *get_iso_prop()`). If at Low Base ISO (`800`, enum `0x0E`), switches to High Base ISO (`12800`, enum `0x1A`); otherwise switches to `800` (`0x0E`). Swallows the trigger event (`KEY_NONE = 0x20000001`).
- **Pass-through**: Stills (`mode == 2`), Playback (`mode == 4`), and Cine EI (`log_shooting in (2, 3)`) pass straight through to stock handlers untouched.
- **Zero-NVRAM guarantee**:
  - Skips `write_backup_shadow` (`0x01D39FE8` at `0x02693078` and `0x026930B8`) while inside toggle (`state.in_toggle == 1`).
  - Hooks `Backup_write` thread & wrapper sites (`0x0347926C` / `0x034792B8`, disjoint from `Backup_write@PLT` at `0x017DEAB0`) to return `0` without calling `Backup_write` for `BKID_ISO` (`0x02CF0332`) and `BKID_MOVIE_ISO` (`0x02CF1098`) once toggled (`state.active == 1`).
- **Coexistence**:
  - RX code cave `0x017D5000..0x017D5800` (disjoint from `shutter3` `0x017D2000`, `bkclamp3` `0x017D2C18`, `cineei2` `0x017D4000`, `lcdcycle` `0x017D6000`).
  - RW state `0x09691F80..0x09691FC0` (disjoint from `ceitrace2`, `bkclamp3`, `cineei2`, and `shutter3`).
  - Input hook at `0x01F7C740` (post-remap `bl`), disjoint from `shutter3` (`0x01F7C718`) and `lcdcycle` (`0x01F7C61C`).
  - Pinned steps `q36` (check), `q37` (apply), `q38` (putback).

## Launchers / CLI

- `python windows/tools/camera_tests/CT6_memory_read_check/zv_apply.py dualbaseiso` (`--selftest` / `--dry-run`)
- `python windows/tools/camera_tests/CT6_memory_read_check/zv_apply.py dualbaseiso-putback`
- `macos/dualbaseiso_apply.command` / `macos/dualbaseiso_putback.command`
- `windows/dualbaseiso_apply.cmd` / `windows/dualbaseiso_putback.cmd`
