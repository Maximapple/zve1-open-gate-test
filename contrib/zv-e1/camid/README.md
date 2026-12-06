# camid: Camera ID, Reel Number, Camera Position and the "Cam ID + Reel#" file name format

> [!IMPORTANT]
> **v2 Dual Fix Applied — OFFLINE-EMULATED ONLY (pending physical ZV-E1 `2.02` re-test).**
>
> Testing v1 (`D19`, 36 sites) on a physical ZV-E1 (`2.02`, 2026-12-06) caused persistent Movie REC disablement (`BKID 0x1728 = 0x00 UNSETTLED`, `attr=0x0040`, surviving `Camera Settings Reset`; recovered by `Menu -> Setup -> Reset/Save Settings -> Setting Reset -> Initialize`).
>
> **v2 fixes BOTH causes in volatile RAM:**
> 1. **`camid_zv_v1` (`D19` / `D20`, 38 sites):** adds two guarded skip branches (`0x327e1e8: b.ne -> b #0x327e214` and `0x3283ba8: b.ne -> b #0x3283be0`) so switching `File Name Format` to `Cam ID + Reel#` never sets app state `0x30fe` (`BKID 0x1728`) to `0x00 UNSETTLED`.
> 2. **`camid_bkclamp_zv_v1` (`C36` / `C37` / `C38`):** hooks `Backup_write` (`0x17deab0`, RX cave `0x17d4208..0x17d42c8`, private slots `0x9691df0`/`0x9691df8`) to clamp `BKID 0x02cf1728` (`0/1 -> 2 OFF`) and `BKID 0x02cf02a3` (`!=0 -> 0 Standard`) before flash write while leaving live RAM untouched. Applied first by `camid` (`C37`, `D19`) and restored last by `camid-putback` (`D20`, `C38`).
>
> **Recovery if you already ran v1 and Movie REC is disabled:** **`Menu -> Setup -> Reset/Save Settings -> Setting Reset -> Initialize`** resets `attr=0x0040` properties (`0x1728 -> 0x02 OFF`, `0x175a -> 0x00 NOT_YET`) and immediately restores video recording; reloading a pre-incident SD settings backup works normally afterward.

The ZV-E1 2.02 firmware contains the whole feature (menu rows, Backup properties, the clip-name prefix builder with the `<CamPosC|L|R>` placeholders, libmpr's reel-number file check) but hides it: the four
rows and 30 choice records carry class-column word 0 for this camera's column 13 (1 for column 0), and the File Name Format choice "Cam ID + Reel#" is marked "not supported" by one byte of a support
array, and greyed by one state byte.

**Status.** v2 (`C37` + `D19`, 38 sites) is **OFFLINE-EMULATED ONLY — pending physical ZV-E1 (`2.02`) re-test** (v1 on 2026-12-01..02 produced `A001C001_261202QA.MP4` + `A001C001_261202QAM01.XML`, then 2026-12-06 v1 re-test hit persistent `BKID 0x1728 = 0x00 UNSETTLED`):
- Save an SD settings backup (`Save/Load Settings -> Save`) before re-testing v2 on hardware.
- Not yet tested on physical hardware: v2 (`0x30fe` skip branches + `camid_bkclamp`), multi-clip reel rollover check, or leaving "Cam ID + Reel#" saved across a power cycle.

## What it does
`gen_camid_zv.py` and `gen_camid_bkclamp_zv.py` re-derive everything from the firmware file (every number asserted) and write `expected_mp_camid_zv_v1.h`, `expected_pb_camid_bkclamp_zv_v1.h`, `designs/camid_zv_v1.json`, and `designs/camid_bkclamp_zv_v1.json`. `camid` applies `C37` (`camid_bkclamp_zv_v1`) then `D19` (`camid_zv_v1`); `camid-putback` runs `D20` then `C38`:

| sites | where | change |
|---|---|---|
| 4 | menu item class words at item + 0x2c + 26 (0x55353fe Reel Number, 0x553beae Camera ID, 0x55869c6 Camera Position, 0x559c23e Cam ID + Reel# Settings) | 0000 -> 0100 |
| 30 | choice record class words at record + 0x1c + 26 (File Name Format record 1, the 26 Camera ID letters, the 3 Camera Position records) | 0000 -> 0100 |
| 2 | appFw.so reel-scan UNSETTLED branches (`0x327e1e8` b.ne -> b #0x327e214, `0x3283ba8` b.ne -> b #0x3283be0) in `mp_lm` | skip `0x30fe = 0` |
| 1 | support array of property 0x590 (File Name Format): 0x45670b1, in the r-xp code mapping, choice 1 | 00 -> 01 |
| 1 | the grey state byte of that choice (bss byte 0x7e49c26, read by the inhibit function of choice record 1; 1 = greyed at stock) | 1 -> 0 |
| clamp | `camid_bkclamp_zv_v1` (`C36` check / `C37` apply / `C38` put back): cave `0x17d4208..0x17d42c8` + hook `0x17deab0` (`Backup_write`) | clamp `0x02cf1728` `<2 -> 2` & `0x02cf02a3` `!=0 -> 0` |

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
