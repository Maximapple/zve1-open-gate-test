# `xml3x2_zv_v1` — ZV-E1 2.02 Scoped 3:2 XML Sidecar & Long-GOP AVC Level Fix

RAM-only `libmpr.so` polish step for open-gate recordings on the Sony ZV-E1 (firmware 2.02).

## What It Fixes

With standard open-gate steps (`M19` / `K19`), the MP4 container headers (`tkhd`, `stsd`, `PROF`) already report the true open-gate size (`3840x2560` or `4224x2816`), but two metadata outputs in `libmpr.so` still assumed stock 16:9:

1. **Sony NRT XML sidecar (`M01.XML` and embedded NRT metadata):** still wrote `pixel="3840" numOfVerticalLine="2160" aspectRatio="16:9"`, which causes Sony Catalyst Browse / Catalyst Prepare and gyro-stabilization tools to read a wrong aspect ratio.
2. **Long-GOP XAVC S `avcC` level (`0x20794c`):** checked `height == 2160` (`b.eq`) instead of `height >= 2160` (`b.hs`), causing heights above `2160` (`2560`, `2816`) to fall back to H.264 Level `4.0` instead of `5.1` (`51`) / `5.2` / `6.0`.

## How `xml3x2_zv_v1` Works

All writes live in `libmpr.so` RAM only (zero overlap with `ogfile2560`, `ogfile4224`, or `hevc25_zv_v1`):

- **Scoped 84-byte AArch64 cave at `0x67208..0x6725c`** (inside 4 whole 24-byte `R_AARCH64_ABS64` records in `.rela.dyn`, disjoint from `hevc25` at `0x67000..0x6706c`), hooked by a single branch at `0x238108` in `NrtMetaWrapper::Init`:
  - Triggers **only** when the stock target dimensions at `[x20,#0x5c..0x5e]` are `3840x2160` **and** live `g_videoParamComb[0]` (`0x2b2cfc`) has `height > 2160` (e.g. `3840x2560` or `4224x2816`).
  - Updates `VideoLayout` (`pixel`, `numOfVerticalLine`) to the live open-gate `(width, height)` and clears `b_aspectValid = 0` so no bogus `aspectRatio="16:9"` attribute is written.
  - Leaves `1280x720`, `1920x1080`, `4096x2160`, `7680x4320`, and stock `3840x2160` 100% untouched.
- **Long-GOP AVC level fix at `0x20794c`:** `b.eq` -> `b.hs` so heights `> 2160` select the proper 4K+ level (`L5.1` for 25p `3840x2560`), leaving `<= 2160` untouched.
- **Safe commit / rollback order:** `x37` writes the cave first, AVC level second, and hook `0x238108` **last**. `x38` restores hook `0x238108` **first**, then AVC level and cave. `x36` is read-only.

## Usage

Apply standalone or on top of an open-gate state (in one USB connection, with built-in read-only check):

```bash
python windows/tools/camera_tests/CT6_memory_read_check/zv_apply.py xml3x2-check
python windows/tools/camera_tests/CT6_memory_read_check/zv_apply.py xml3x2
python windows/tools/camera_tests/CT6_memory_read_check/zv_apply.py xml3x2-putback
```

Or use `macos/xml3x2_apply.command` / `macos/xml3x2_putback.command` (macOS) or `windows/xml3x2_apply.cmd` / `windows/xml3x2_putback.cmd` (Windows).

## Verification Status

### Offline Unicorn Emulation (9/9 PASS)
Recorded in `emulation_result_xml3x2.txt` (`build_xml3x2.py`):
- `3840x2560` and `4224x2816` open-gate XML rewrite + `b_aspectValid = 0`
- Stock `3840x2160`, `1920x1080`, `1280x720`, `4096x2160` pass-through untouched
- Long-GOP AVC level `b.hs` behavior for `2560`, `2816`, and `<= 2160`
- Helper library emulation (`x36` check, `x37` apply, `x38` putback)

### Real Camera Hardware Proof (PAL ZV-E1 2.02, 2026-12-02)
Tested on one PAL ZV-E1 (firmware 2.02) on top of Open Gate PAL 25p `3840x2560` (`L13, P5, L16, M19, S16, C19`):
- **Open-gate XAVC S 4K 25p clip:**
  - Sidecar XML: `<VideoLayout pixel="3840" numOfVerticalLine="2560"/>` (bogus `aspectRatio="16:9"` omitted; Gyro, Accel, Device metadata intact)
  - MP4 `avcC`: `level=51` (H.264 Level `5.1`)
- **Stock 1080p clip recorded right after (same power-on, `xml3x2` still active):**
  - Sidecar XML: `<VideoLayout pixel="1920" numOfVerticalLine="1080" aspectRatio="16:9"/>`
  - MP4 `avcC`: `level=41` (H.264 Level `4.1`) — 100% untouched stock!
- Full check -> apply -> putback (`x36`, `x37`, `x38`, `x36`) verified `DONE` on hardware.

### Not Yet Hardware-Tested
- `4224x2816` open gate (`xml3x2` reads live dimensions dynamically from `g_videoParamComb[0]`; emulated for `4224x2816`, hardware-tested at `3840x2560` so far).
- Importing the resulting clip into Sony Catalyst Browse for gyro stabilization.
