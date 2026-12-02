# Higher Bitrates (`hbr_zv_v1`, steps `e19` / `e20`)

RAM-only, data-only step (108 `av-cam.bin` data sites, 0 code sites) that raises the bitrate of 27 4K Long-GOP movie profiles on the Sony ZV-E1 (firmware 2.02) up to 200 / 300 Mbps.

## Compatibility
- Works standalone on stock firmware OR stacked on top of `3840x2560` open gate (`M19`), `hevc25` (`H19`), `xml3x2` (`x37`), `sihevc` (`s29`), and `cardspeed` (`f19`) — **0 overlapping sites** with any of them.
- Refuses cleanly (0 writes) if `4224x2816` (`K19` / `R19`) is already applied (`--rate300` / `R19` already raises 4224x2816 to 300 Mbps).
- Use a fast SD card (V60 / V90) for sustained ~300 Mbps writes.

## Usage
```bash
python windows/tools/camera_tests/CT6_memory_read_check/zv_apply.py hbr
python windows/tools/camera_tests/CT6_memory_read_check/zv_apply.py hbr-putback
```
Or use `macos/hbr_apply.command` / `macos/hbr_putback.command` (macOS) or `windows/hbr_apply.cmd` / `windows/hbr_putback.cmd` (Windows). A cold boot (10-second battery pull) also returns all sites to stock.

## Verification Status

### Hardware Proof (PAL ZV-E1 2.02, 2026-12-02)
Applied on top of PAL 25p `3840x2560` open gate (`L13, P5, L16, M19, S16, C19`) and recorded a 5.76s clip in **XAVC S 4K 25p `140M` 4:2:2 10-bit**:
- **Video stream:** `h264 (High 4:2:2) (avc1)`, `yuv422p10le`, `3840x2560 [SAR 1:1 DAR 3:2]`, `25 fps`, **`299.5 Mbps` actual video bitrate** (`373.2 Mbps` total container)
- **Full decode (`ffmpeg -v error -f null -`):** `0` errors
- **Audio & metadata:** `pcm_s16be` 48 kHz stereo + `rtmd` gyro track intact
- Apply (`e19`) and putback (`e20`) both verified `DONE` on real hardware.

### Not Yet Hardware-Tested
- Other profiles among the 27 patched entries (e.g., NTSC 24p/60p, XAVC HS 4K 100M/200M) and long continuous takes / thermal limits.
