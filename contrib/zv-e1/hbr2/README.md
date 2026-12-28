# High Bitrate v2 (`og_highbitrate2_zv_v1`, steps `e18`–`e20`)

**Status: OFFLINE-EMULATED ONLY — not yet tested on physical hardware.**

Standalone freestanding `aarch64` helper (`DT_NEEDED=[]`) raising bitrate and codec level (Level 6.1: HEVC `0xb7`, AVC `0x3d`) across **33 high-tier 4K Long-GOP movie profiles** (including 50p/60p) in `av-cam.bin` RAM on Sony ZV-E1 (firmware 2.02):

| Tier | Profiles | Codec | Level |
|---|---|---|---|
| `hevc_380` | 6 | HEVC (`0x0e`, `fps_code <= 1`, stock > 144M) | `0xb7` (L6.1) |
| `hevc_240` | 11 | HEVC (`0x0e`, stock >= 95M) | `0xb7` (L6.1) |
| `avc_450` | 6 | AVC (`0x04`, `fps_code <= 1`, stock >= 135M) | `0x3d` (L6.1) |
| `avc_300` | 10 | AVC (`0x04`, `fps_code > 1`, stock >= 95M) | `0x3d` (L6.1) |

## SD Card & Stacking Notes
- **Use a fast V60 or V90 SD card** for sustained 240–450 Mbps writes.
- Accepts **both** stock (`old_lvl`) and Open Gate (`og_lvl`: `0xb4` HEVC / `0x3c` AVC) level bytes on check/apply.
- On put back (`e20`), checks each profile's live height (`[prof+0x38]`): restores `og_lvl` if height > 2160, else `old_lvl`.
- Stack **after** `ogfile4224_all` (or stock/3840x2560 OG) and put back **before** `ogfile4224_all`.
- Cold boot (10-second battery pull) restores everything cleanly.

## Usage

```bash
python windows/tools/camera_tests/CT6_memory_read_check/zv_apply.py hbr2-check
python windows/tools/camera_tests/CT6_memory_read_check/zv_apply.py hbr2
python windows/tools/camera_tests/CT6_memory_read_check/zv_apply.py hbr2-putback
```

Launchers: `macos/hbr2_apply.command`, `macos/hbr2_putback.command`, `windows/hbr2_apply.cmd`, `windows/hbr2_putback.cmd`.

## Rebuild & Emulate

```bash
python -I -B contrib/zv-e1/hbr2/gen_hbr2_zv.py /path/to/av-cam.bin contrib/zv-e1/hbr2
python -I -B contrib/zv-e1/hbr2/build_hbr2.py contrib/zv-e1/hbr2 windows/tools/camera_tests/CT6_memory_read_check/helper_zv
python -I -B contrib/zv-e1/hbr2/emu_hbr2.py /path/to/av-cam.bin contrib/zv-e1/hbr2 windows/tools/camera_tests/CT6_memory_read_check/helper_zv
```

Emulation log: `emulation_result_hbr2.txt` (stock 16:9, 3840x2560 OG, 4224x2816 OG, guard refusal, and rollback). **Not yet tested on physical hardware.**
