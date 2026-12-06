# camid: Camera ID, Reel Number, Camera Position and the "Cam ID + Reel#" file name format

> [!WARNING]
> **DO NOT RUN ON PHYSICAL HARDWARE YET — Known Persistent Movie REC Lockout Bug (`BKID 0x1728`).**
>
> Testing `D19` (`camid_zv_v1`, toggling `File Name Format` -> `Cam ID + Reel#` and back -> `Standard`, then running `D20` putback) on a physical ZV-E1 (`2.02`) left **all XAVC movie recording disabled** even after `D20` putback, a 10-second battery pull, SD card swaps, `Recover Image DB`, and `Camera Settings Reset`:
> - Pressing physical **REC** or the touchscreen REC icon in Movie mode silently does nothing; pressing **REC** in Stills mode displays `"This function is currently disabled."`.
> - **Root cause (verified via read-only `Backup.bin` diffs & `appFw.so` `2.02`):** selecting `Cam ID + Reel#` writes `BKID_APP_UPDATE_REQUIRED_XAVCS_FILE_NAME_REEL_NUMBER` (`0x1728`, `attr=0x0040`) = `0x00` (`UNSETTLED`) instead of factory `0x02` (`OFF`). 46 Movie REC start sites (`0x1c313d8`, `0x1c53d30`, `0x1c8cc8c`, reading `0x28e3234`) abort whenever `val` is `0x00` (`UNSETTLED`) or `0x01` (`RUNNING`) during XAVC recording. Because `0x1728` has BK4 `attr=0x0040` (not `0x0060`), `Camera Settings Reset` leaves it stuck at `0x00`.
> - **Recovery (verified on ZV-E1 `2.02`):** **`Menu -> Setup -> Reset/Save Settings -> Setting Reset -> Initialize`** resets `attr=0x0040` properties (`0x1728 -> 0x02 OFF`, `0x175a -> 0x00 NOT_YET`) and immediately restores video recording. Reloading a pre-incident SD settings backup works normally afterward.
> - **Required fix before unblocking:** prevent `BKID 0x1728` (`0x00`/`0x01`) and `BKID 0x02a3` (`0x01`) from persisting to `Backup.bin` (analogous to `bkclamp3` in `cineei`), or fix the `0 -> 1 -> 2` reel-scan gate.

The ZV-E1 2.02 firmware contains the whole feature (menu rows, Backup properties, the clip-name prefix builder with the `<CamPosC|L|R>` placeholders, libmpr's reel-number file check) but hides it: the four
rows and 30 choice records carry class-column word 0 for this camera's column 13 (1 for column 0), and the File Name Format choice "Cam ID + Reel#" is marked "not supported" by one byte of a support
array, and greyed by one state byte.

**Status.** Blocked on physical ZV-E1 (`2.02`, 2026-12-06) due to the `BKID 0x1728` persistence lockout above (earlier menu/clip-name test on 2026-12-01..02 had produced `A001C001_261202QA.MP4` + `A001C001_261202QAM01.XML`, but 2026-12-06 re-testing triggered persistent `BKID 0x1728 = 0x00 UNSETTLED`):
- In **Movie** mode (`Menu -> Shooting -> File -> File Settings`), the Camera ID, Reel Number, Camera Position, and Cam ID + Reel# Settings rows and the File Name Format choice "Cam ID + Reel#" all appeared and were usable.
- Recording a clip with **Cam ID + Reel#** active produced **`A001C001_261202QA.MP4`** and **`A001C001_261202QAM01.XML`** (clean 3840x2560 HEVC All-Intra clip, 0 decode errors).
- Not yet tested: multi-clip reel rollover check, or leaving "Cam ID + Reel#" saved across a power cycle (the step is RAM only: a cold boot undoes it — always switch File Name Format back to Standard first).

## What it does
`gen_camid_zv.py` re-derives everything from the firmware file (every number asserted) and writes `expected_mp_camid_zv_v1.h` (kit helper header) and `designs/camid_zv_v1.json`. One library pair, built
with the kit's `readcheck.c` levels 19 / 20 and `-DMP_LD` (`build_camid.py`); kit steps `camid` (apply) and `camid-putback`:

| sites | where | change |
|---|---|---|
| 4 | menu item class words at item + 0x2c + 26 (0x55353fe Reel Number, 0x553beae Camera ID, 0x55869c6 Camera Position, 0x559c23e Cam ID + Reel# Settings) | 0000 -> 0100 |
| 30 | choice record class words at record + 0x1c + 26 (File Name Format record 1, the 26 Camera ID letters, the 3 Camera Position records) | 0000 -> 0100 |
| 1 | support array of property 0x590 (File Name Format): 0x45670b1, in the r-xp code mapping, choice 1 | 00 -> 01 |
| 1 | the grey state byte of that choice (bss byte 0x7e49c26, read by the inhibit function of choice record 1; 1 = greyed at stock) | 1 -> 0 |

121 data entries and 12 code entries are guarded: the leaf head, the bytes around each site, the relocated pointer words, the support-table entry of property 0x590, the 32 bytes of the lookup function,
the whole support array, the kit's usual code guards and the av-cam.bin guards. All 36 sites are applied or none (journal and rollback of the kit's library). Only these bytes are written, through
/proc/self/mem, the same way the kit's other text-segment sites are.

## Files
`gen_camid_zv.py`, `build_camid.py`, `emu_camid.py` (Unicorn), `emulation_result_camid.txt` (the recorded result of the emulation), this README. Libraries: `helper_zv/libJit_zv_D19.so` (apply), `D20` (put back);
header `helper/expected_mp_camid_zv_v1.h`; design record `windows/tools/modding/designs/camid_zv_v1.json`. The generator and the emulation reuse the loader and simulated process of `contrib/zv-e1/ftp`
(`gen_pageunhide_zv.py`, `emu_pageunhide.py`, `emu_ftpscreens.py`, `gen_ftpbytes_zv.py`) and `contrib/zv-e1/dsq/fwlib.py`; `contrib/zv-e1/ftp/camera_maps_zv202.txt` is a copy of the camera's /proc/self/maps
(system libraries only) that the simulated process uses. There is no read-only check library for this step: the kit's generic stock check runs first in the same session, and `dumpm`-style readouts show the state.

Run the emulation (needs `unicorn`, `capstone`, `pyelftools`; the unpacked 2.02 `appFw.so` and `av-cam.bin`):

    python -B emu_camid.py libJit_zv_D19.so libJit_zv_D20.so APPFW_SO AV_CAM_BIN contrib/zv-e1/ftp/camera_maps_zv202.txt expected_mp_camid_zv_v1.h

## What the emulation proves (and does not)
Proven (Unicorn, the real library code, the real 2.02 appFw.so, the camera's own maps): apply writes exactly the 36 sites with the target bytes, the code byte first; the array becomes { 1, 1, 1, 1, 1 };
re-apply and put back at stock do nothing; put back restores bit for bit; the two partial states (code byte alone, data words alone) complete; every one-bit change of any guard byte (data guards, relocated
words, code guards, av-cam.bin guards) or any site byte that is neither stock nor target refuses with nothing written; a failed or unseen write at each position of apply (and a failed write at each of put back)
ends NOT DONE with the memory back to its start; wrong or missing mappings refuse.
Not proven by the emulation: anything about the camera (see Status for the one real-camera observation).

## Risks (said plainly)
- **Saved value.** Choosing "Cam ID + Reel#" saves File Name Format = 1 (Backup property BKID_APP_SETTING_XAVCS_AUTO_NAMING). A stock camera marks choice 1 unsupported; what it does with a saved unsupported
  value was not read in the firmware. **Before switching off or running `camid-putback`, set File Name Format back to Standard.** The design writes nothing to Backup itself.
- **RAM only.** The step writes into the running camera's memory (not firmware, not settings); battery out for 10 seconds returns the camera to stock.
- **Camera ID, Reel Number and Camera Position edits** are saved by the camera's own menu code like any other setting.
