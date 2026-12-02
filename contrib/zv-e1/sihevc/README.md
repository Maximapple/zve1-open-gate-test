# HEVC All-Intra XAVC S-I 4K (`ogfilesih2560_zv_v1`, steps `s29` / `s30`)

Status: **Hardware-proven on one PAL ZV-E1 (firmware 2.02, 2026-12-02) at 25p `3840x2560`, plus 8/8 Unicorn ARM64 emulation.**
(Port of the upstream A7 IV / A7C II `ogfilesih2560p1` design to ZV-E1 2.02.)

## What It Does
Turns the camera's **XAVC S-I 4K** menu format (at **23.98p** and **25p**) into **HEVC 4:2:2 10-bit All-Intra** (I-pictures only, `M=1, N=1, Nd=1`, `hvc1` MP4) at **3840 x 2560** using **30 data-only sites (0 code sites)**:
- `libmpr.so` (2 sites, 10 bytes): `g_videoParamComb` row 9 (`0x2b2dd0`) AVC -> HEVC & `3840x2560`, and MP4 track jump table (`0x2ba0f8`) row 9 -> row 7 (`hvc1` 4:2:2 10-bit, picking up the `3840x2560` immediates patched by `M19`).
- `av-cam.bin` (28 sites, 210 bytes): repoints the four XAVC S-I 4K movie descriptors (`105205`, `105206`, `105208`, `105209`) to Sony's two dormant `5760x3240` HEVC 4:2:2 10-bit profiles (`100901` 25p, `101000` 23.98p), rewritten to `3840x2560` two-core landing (`+0x4c = 5760`, `+0x56 = 1280`, `M=1, N=1, Nd=1`).

## How to Use
- Apply with a `3840x2560` open-gate state (`apply` / `applypal25` / `realrows` / `realrowspal25`, which loads `M19`):
  - All in one session: `zv_apply.py applypal25 --sihevc` (or `zv_apply.py apply --sihevc`), put back with `--sihevc`.
  - Or standalone after open gate is applied: `zv_apply.py sihevc` (`s29`) / `zv_apply.py sihevc-putback` (`s30`), or via `macos/sihevc_{apply,putback}.command` / `windows/sihevc_{apply,putback}.cmd`.
- Replaces AVC XAVC S-I (`--si` / `I19`): if AVC `--si` is already applied, `s29` refuses cleanly with 0 writes.
- RAM-only; put back or a 10-second battery pull returns the camera to stock.
- Pair with `cardspeed` (PR #32) if recording on a V60 card.

## Verification

### Hardware Proof (PAL ZV-E1 2.02, 2026-12-02)
Applied on top of PAL 25p `3840x2560` open gate (`L13, P5, L16, M19, S16, C19`) and recorded a 4.88s clip in **XAVC S-I 4K 25p**:
- **Video stream:** `hevc (Rext) (hvc1)`, `yuv422p10le(tv, bt709)`, `3840x2560 [SAR 1:1 DAR 3:2]`, `25 fps`, `~302 Mbps` video (`330.5 Mbps` container)
- **All-Intra verified:** `122 / 122` frames are key / I-frames (`types: {'I': 122}`, no `stss` box needed)
- **Full decode (`ffmpeg -v error -f null -`):** `0` errors across all 122 frames
- **Audio & metadata:** `pcm_s16be` 48 kHz stereo + `rtmd` gyro/metadata track intact
- Check / apply / putback (`s29`, `s30`) verified `DONE` on hardware.

### Offline Unicorn Emulation (8/8 PASS)
Run `python -I -B contrib/zv-e1/sihevc/build_sihevc.py --verify-only` (results in `emulation_result_sihevc.txt`):
- **A1-A3:** Unicorn execution of `libmpr.so` `0x207d14` across all 14 rows (`row 9` becomes `hvc1 4:2:2 10-bit 3840x2560`; all other rows unchanged) + `g_videoParamComb` + all 63 two-core HEVC profile rules.
- **B1-B4:** Compiled `libJit_zv_s29.so` / `libJit_zv_s30.so` apply, re-apply no-op, bit-exact putback on both stock and `M19`-applied memory, 8 refusal tests (including AVC `--si` conflict), and full bit-exact rollback on `pwrite64` and `pread64` failures.

### Not Yet Hardware-Tested
- NTSC 23.98p (`101000` profile) on an NTSC ZV-E1 body (emulated only; same two-core HEVC profile rules as 25p).
- Long continuous takes / thermal limits.
