# Wi-Fi FTP Transfer settings UI v2 on the ZV-E1 (2.02)

The 2.02 firmware contains the FTP Transfer feature (menu pages, controllers, `libInfraFtpClient.so`), but on the ZV-E1 the menu omits it and the exclusion engine holds it off.
This folder holds the hardened v2 memory-only stack that makes the **Wi-Fi-only FTP Transfer settings UI** reachable while preventing `FTP_FUNCTION` and `AUTO_FTP_TRANSFER` from ever being persisted as ON in flash Backup.

## What changed in v2

1. **`ftpbkclamp` (`f36` check / `f37` apply / `f38` putback) — runs FIRST on apply, LAST on putback.**
   Intercepts flash `Backup_write` calls for `BKID_APP_SETTING_FTP_FUNCTION` (`0x02cf03e0`) and `BKID_APP_SETTING_AUTO_FTP_TRANSFER` (`0x02cf03e8`) across all 5 wrapper callers (`0x2f13244`, `0x2f13df4`, `0x2f24ebc`, `0x2faa4ec`, `0x2faa860`) and the Backup thread (`0x3479228`), clamping low byte `0x00` (ON) to `0x01` (OFF) using a read-only constant in the dead `.rela.dyn` cave (`0x17d4310..0x17d4370`, relocated from `0x17d4208` to avoid `camid_bkclamp_zv_v1`). Zero bytes of BSS RAM are used, caller buffers and live RAM state are untouched, and it composes with `bkclamp3` (Cine EI) in either order with zero overlapping bytes or guard collisions. Even a hard battery pull while FTP is ON boots cleanly into stock with no stuck orange `FTP!` icon.
2. **`ftpinhibit4` (`o19` / `o20`) — replaces `ftpinhibit3` (44 -> 42 sites).**
   - Drops **ID 23097** (`VAL_save_load_settings_operation_destination_SAVE_LOAD_SETTINGS_OPERATION_DESTINATION_MEDIA`, `0x7e0e4f4`), which is NOT class-5 inhibited (`0x456d6c0 = [1, 1, 1]`) and is held solely by a kind-5 SD-mount rule (`PRM_media_mount_state_slot1 == MOUNT_RUNNING / NOT_MOUNT`). Lowering it from `1 -> 0` caused a `0 -> -1` counter underflow assertion (`exclusion_manager.cpp:1766`) ~0.8 s later when SD mount completed.
   - Drops unrelated **ID 16620** (`VAL_setting_subject_detection_SUBJECT_DETECTION_AUTO`, `0x7e07fc0`).
   - Verified across 246 real exclusion-engine transitions over 3 live dumps with 0 underflows and 0 assertions; refuses cleanly while Wi-Fi Connect is Off.
3. **`ftpbytes` (`g19` / `g20`) — restores `0x7e4c8e4` (36 -> 37 bytes).**
   Restores item `0x270` (*FTP Function*, `0x7e4c8e4`, `fn 0x1ceb72c`) so *FTP Function* itself is ungreyed on a cold-booted camera.

## Steps & order

`zv_apply.py ftp` runs all 7 steps in **one USB connection** (and `zv_apply.py ftp-putback` runs the reverse order, removing `f38` last):

| Apply order | Step | Libraries | What it does |
|---|---|---|---|
| 1 | `ftpbkclamp` (check + apply) | `f36`, `f37` / `f38` | Clamps flash `Backup_write` of `FTP_FUNCTION` (`0x02cf03e0`) & `AUTO_FTP_TRANSFER` (`0x02cf03e8`) `0x00 -> 0x01` (OFF); 6 cave chunks + 6 hooks |
| 2 | `ftpinhibit4` | `o19` / `o20` | Subtracts the class-5 start-up hold (`1 -> 0`) from the 42 pure FTP/server/FTPES/SFTP counters in `appFw.so` `.bss`; refuses if Wi-Fi Connect is Off |
| 3 | `ftpbytes` | `g19` / `g20` | Clears the 37 per-item and per-choice inhibit bytes of the FTP page in `.bss` (`1 -> 0`), including `0x7e4c8e4` (`item 0x270` *FTP Function*) |
| 4 | `ftpsub` | `X19` / `X20` | Lists the Save / Load settings page (`0x5552d30`) and its rows (31 words) |
| 5 | `ftp2` | `n19`, `s19` / `s20`, `n20` | Lists the Wi-Fi-only FTP Transfer page (`0x558de20`), its 14 items (`ftpcols2`) and 32 choice records (`ftprecs2`) |

Do not choose USB LAN / tethering in the menus while applied.

## Emulation evidence

All 13 compiled stripped AArch64 `.so` libraries were emulated in Unicorn against the real ZV-E1 2.02 `appFw.so`, `av-cam.bin`, and camera `/proc/self/maps`:

- `emulation_result_ftpbkclamp.txt`: **16 passed, 0 failed** (`f36`/`f37`/`f38` check, chunk-before-hook apply, bit-exact 5 pages, idempotency, reverse putback, 63/63 1-bit flip refusals across all 12 sites + all 9 guards, 48/48 fault-injected rollbacks, plus 114/114 solo live `appFw.so` Backup clamp checks across 3 ASLR bases at relocated cave `0x17d4310..0x17d4370`; relocated build is **offline-emulated only**)
- `emulation_result_ftpinhibit4.txt`: **27 passed, 0 failed** (42 sites, ID 23097 & 16620 excluded, 164/164 refusals, 10 `.bss` mapping checks, 168/168 fault-injected rollbacks; plus 246/246 real exclusion-engine transitions with 0 underflows and clean refusal on Wi-Fi-Off dumps)
- `emulation_result_ftpbytes.txt`: **13 passed, 0 failed** (37 bytes incl. `0x7e4c8e4`, 133/133 refusals, 148/148 fault-injected rollbacks)
- `emulation_result_ftpsub.txt`: **114 passed, 0 failed**
- `emulation_result_ftpcols2.txt`: **70 passed, 0 failed**
- `emulation_result_ftprecs2.txt`: **117 passed, 0 failed**

## Hardware verification (one PAL ZV-E1 2.02, 2026-12-03)

- **Full 7-step apply (`f36 -> f37 -> o19 -> g19 -> X19 -> n19 -> s19`)**: all steps succeeded in one USB session; unplugging USB stayed rock-solid with zero ~0.8 s SD-mount crash.
- **Menu & toggle**: *Network → Transfer/Remote → FTP Transfer Func.* appeared, *FTP Function* was ungreyed, and toggling *FTP Function* to ON worked cleanly with no freeze or crash.
- **Backup-clamp battery-pull proof (`ftpbkclamp`)**: leaving *FTP Function = ON* and pulling the battery for 10 seconds booted cleanly back to 100% stock with NO stuck orange `FTP!` icon.
- **Full reverse putback (`s20 -> n20 -> X20 -> g20 -> o20 -> f38`, followed by `f36 READY`)**: verified clean on live camera.

**Not yet hardware-tested:** end-to-end file upload to an FTP/FTPES/SFTP server, *Auto FTP Transfer* while recording, or live co-resident stacking with `bkclamp3` (Cine EI) (emulated only).
