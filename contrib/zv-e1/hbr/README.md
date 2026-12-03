# Higher Bitrates (`hbr_zv_v1` / `og_highbitrate_zv_v1`, steps `e19` / `e20`)

RAM-only, data-only step (**160 `av-cam.bin` data sites, 0 code sites**, 43 `av-cam.bin` guards + 1 `libmpr.so` ELF guard) that raises the bitrate and codec level of all **40 4K Long-GOP movie profiles** (XAVC HS 4K and XAVC S 4K at **23.98p**, **25p**, and **29.97p**) on the Sony ZV-E1 (firmware 2.02):
- **16 high-tier profiles** (`qc` 21, 24, 26 — stock 97M / 140M / 200M): raised to **300.0 Mbps** (`339.97M max`, `340.0M buf`), Level 6.1 (AVC `0x3d`, HEVC `0xb7`) — byte-identical to `R19` (`ogfile4224r300_zv_v1`) on all 60 overlapping sites (`60/60 identical, 0 different`).
- **24 mid/low-tier profiles** (`qc` 32, 33, 34, 36, 39, 41 — stock 33M–70M): raised to **200.0 Mbps** (AVC `200M max / 200M buf` Level 6.0 `0x3c`; HEVC `204M max / 204M buf` Level 6.0 `0xb4`).

## Compatibility & Stacking
- Works standalone on stock firmware **or** stacked on top of `3840x2560` open gate (`M19`/`L19`), `hevc25` (`H19`), `xml3x2` (`x36`/`x37`), `sihevc` (`s29`), `avdec32` (`P29`), `hfr_fallback`, and `cardspeed` (`f19`) — **0 overlapping sites** with any of them.
- **Refuses cleanly (0 writes)** if `4224x2816` (`K19` / `J19` / `R19`) is already applied: a defensive 2-byte `width == 3840` guard on profile key 3 (`0x3a54a4`) rejects all 4224-wide encoder states (`--rate300` / `R19` already raises 4224x2816 to 300 Mbps).
- Use a fast SD card (V60 / V90) for sustained ~300 Mbps writes.

## Usage
```bash
python windows/tools/camera_tests/CT6_memory_read_check/zv_apply.py hbr
python windows/tools/camera_tests/CT6_memory_read_check/zv_apply.py hbr-putback
# Or combined with 3840x2560 open gate:
python windows/tools/camera_tests/CT6_memory_read_check/zv_apply.py apply --hbr
python windows/tools/camera_tests/CT6_memory_read_check/zv_apply.py applypal25 --hbr
```
Or use `macos/hbr_apply.command` / `macos/hbr_putback.command` (macOS) or `windows/hbr_apply.cmd` / `windows/hbr_putback.cmd` (Windows). A cold boot (10-second battery pull) also returns all sites to stock.

## Verification Status

### Hardware Proof (PAL ZV-E1 2.02, 2026-12-02, v1 27-profile build)
Applied on top of PAL 25p `3840x2560` open gate (`L13, P5, L16, M19, S16, C19`) and recorded a 5.76s clip in **XAVC S 4K 25p `140M` 4:2:2 10-bit**:
- **Video stream:** `h264 (High 4:2:2) (avc1)`, `yuv422p10le`, `3840x2560 [SAR 1:1 DAR 3:2]`, `25 fps`, **`299.5 Mbps` actual video bitrate** (`373.2 Mbps` total container)
- **Full decode (`ffmpeg -v error -f null -`):** `0` errors
- **Audio & metadata:** `pcm_s16be` 48 kHz stereo + `rtmd` gyro track intact
- Apply (`e19`) and putback (`e20`) both verified `DONE` on real hardware.

### Offline Unicorn ARM64 Emulation (Upgraded 40-profile build, ALL PASS)
Recorded in `emulation_result_hbr.txt` (reproducible with `ZV_FW_DIR=/path/to/0700_part_image/dev python -I -B contrib/zv-e1/hbr/build_hbr.py --verify-only`):
- **A1:** All 40 4K Long-GOP profiles (23.98p, 25p, 29.97p; 16x 300M/L6.1 + 24x 200M/L6.0) verified directly against ZV-E1 2.02 `av-cam.bin`, `60/60` byte-identical to `R19`.
- **B1–B3:** Compiled `libJit_zv_e19.so` / `libJit_zv_e20.so` apply (160 sites, 0 `libmpr.so` writes), re-apply no-op, bit-exact putback on stock and `M19`-applied memory, `K19`/`J19`/`R19` conflict refusals + all 204 guard/site 1-bit flip refusals (0 writes), and `pread64` pass-1 refusal + post-write readback mismatch rollback (apply & putback).

### Not Yet Hardware-Tested on the Upgraded 40-Profile Build
- Live camera re-run of the upgraded 40-profile `e19`/`e20` libraries (including the 13 newly added NTSC 29.97p profiles and the defensive `width == 3840` guard), other profiles (e.g., NTSC 23.98p/29.97p, XAVC HS 4K 100M/200M), and long continuous takes / thermal limits.
