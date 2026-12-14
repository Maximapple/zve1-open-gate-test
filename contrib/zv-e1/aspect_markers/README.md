# ZV-E1 Full 16-Ratio Movie Aspect Markers (`aspect16_zve1_v1` + `aspect_bkclamp_zve1_v1`)

**OFFLINE-EMULATED ONLY — not yet tested on physical hardware.**

100% volatile RAM-only `appFw.so` step modules (zero flash, NAND, `Backup.bin`, or `sdboot-loader` writes; battery pull for 10 seconds restores 100% stock).

## Stock Parity Audit (ZV-E1 firmware 2.02)

- **Variable Shutter (`HIGH_RES_SS`, Var. Shutter):** **ALREADY 100% ENABLED IN STOCK ZV-E1 2.02** (`cpapp-b.bin` `cp_hrs=True`, `set_high_reso_shut_mode_i=True`, `HAITA[sid_hrs]=[1, 1]`, `HIGH_RES_SS` / `HIGH_RES_SS_SET` menu leaves `c13=1`, `HRS_grp` menu group active, Movie `mode==3` handler identical to FX2). No Variable Shutter patch is needed or applied.
- **Movie Aspect Markers (`BKID_APP_SETTING_CENTER = 0x02CF0323`, `BKID_APP_MR_SETTING_CENTER = 0x02CF0324`, `sid = 0x606`):** Stock enables **15 of 16** ratios (`0=Off, 1=9:16, 2=4:5, 3=1:1, 4=4:3, 5=13:9, 6=14:9, 7=15:9, 8=17:9, 9=1.66:1, 10=1.85:1, 11=1.91:1, 12=2:1, 13=2.35:1, 14=2.39:1`) and hides only **`val=15` (`16:9`)**. OSD renderer (`0x02DB1C4C`, `0x045BD308`) and OSD notification switch (`0x02DB3BA0`) already support `val=15`.

## Steps

| Step | Design | Sites | Notes |
|---|---|---|---|
| `AB36` / `AB37` / `AB38` | `aspect_bkclamp_zve1_v1` | Cave `0x017D7010..0x017D70E8` (dead `.rela.dyn` ABS64) + hook `0x017DEAB8` (`Backup_write@PLT + 8`), RW `.bss` slots `0x09691FC0` / `0x09691FC8` | Applied FIRST (`AB37`), put back LAST (`AB38`). Clamps `0x02CF0323` and `0x02CF0324` values `>= 15` (`16:9`) to `0` (`Off`) before reaching `Backup.bin`. Chains cleanly after `STUB+0` hooks. |
| `AS36` / `AS37` / `AS38` | `aspect16_zve1_v1` | `0x0272FEC8` (`b.ne -> b`), `0x04568A54` (`HAITA[0x606][15]`), `0x054BDC76` (`foff 0x054ADC76`, menu `row[8] c13: 0 -> 1`) | Unlocks `16:9` (`val=15`) in Movie Aspect Markers for full 16-ratio parity (`0..15`). |

## Usage

- Check (read-only): `python windows/tools/camera_tests/CT6_memory_read_check/zv_apply.py aspect-markers-check`
- Apply standalone: `python windows/tools/camera_tests/CT6_memory_read_check/zv_apply.py aspect-markers`
- Put back: `python windows/tools/camera_tests/CT6_memory_read_check/zv_apply.py aspect-markers-putback`
- Append to any open-gate apply/putback: pass `--aspect-markers`
