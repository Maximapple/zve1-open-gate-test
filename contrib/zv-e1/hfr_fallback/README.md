# ZV-E1 2.02 Seamless 50p/60p/120p 16:9 Auto-Fallback (`hfr_fallback_zv_v3`) + Live Probe (`h15`)

- **Status:** **OFFLINE-EMULATED ONLY (v3 50p/100p fix NOT YET HARDWARE-TESTED).** Earlier v2 was tested on one PAL ZV-E1 2.02 (2026-12-03): 25p recorded clean 3840×2560 with Gyroflow/XML, and 50p MP4/XML fell back to 3840×2160 16:9, which revealed that ZV-E1 4K 50p/60p shares sensor drive mode `0x0820`/`0x2820` with 25p/30p. v3 fixes that root cause.
- **Scope:** Volatile RAM only (`cpapp-b.bin` via coprocessor DMA + `libmpr.so` via `/proc/self/mem`). Zero flash, Backup, or settings writes; a 10-second battery pull or `hfr-fallback-putback` restores bit-exact stock.

## Libraries & Step Order

| Step | Library | Target | Role |
|---|---|---|---|
| `h15` | `libJit_zv_h15.so` | `cpapp-b.bin` (RO) | Read-only `probe_17f2728` + checks all `cpapp` guards/sites |
| `h16` / `h17` | `libJit_zv_h16.so` / `h17.so` | `cpapp-b.bin` | Step 1 apply / Step 2 putback: 93-word Thumb-2 cave at `0xc0fd80` (dead zero text tail, disjoint from `ddxbase` `0xc0ff30`) |
| `j16` / `j17` | `libJit_zv_j16.so` / `j17.so` | `cpapp-b.bin` | Step 2 apply / Step 1 putback: 5 single 4-byte-aligned atomic branch commits (`0x4c7b20`, `0x1f5e90`, `0x1f5edc`, `0x1f5c60`, `0x4b3d3c`) |
| `h36` / `h37` / `h38` | `libJit_zv_h36.so` / `h37.so` / `h38.so` | `libmpr.so` | Read-only check / apply / putback (`LEVEL=36/37/38`): `.rela.dyn` cave `0x67400` + `L2-lvl-avc` + `MPR-sq-norm` + `MPR-comb-1/2` + `MPR-clip-info` (`0xca0e0`) + `MPR-l2-mp4` + `MPR-nrt-xml` |

- **Apply (`hfr-fallback`):** `h15 -> h36 -> h16 -> j16 -> h37`
- **Putback (`hfr-fallback-putback`):** `h38 -> j17 -> h17` (hooks restored before caves are zeroed)

## What v3 Fixes

1. **4K `Fr` enum fix + 50p/60p drive-mode collision (`0x4b3d3c` + `0xb0ba60`):** `cpapp-b.bin` uses `Fr` (`[r0,#0x3b4]` / `[r6,#0x88]` from `0x336d5c`) `0=50i/60i, 1=50p/60p, 2=25p/30p, 3=23.98p, 4=24p, 5=100p/120p, 6=200p/240p`. So `0xb0b948` (`0xb0ba60`) is 50p/60p (`Fr==0/1`) and `0x4b3b70` (`0x4b3d3c`) is 25p/30p (`Fr==2`). When `[0xdcdd50] == 1` (PAL 25p open gate applied), `0xb0ba60` redirects 4K 50p/60p to Sony's untouched stock 16:9 mode `0x0824`, while `0x4b3d3c` keeps PAL 25p in `0x0820`/`0x2820` (`3840x2560`) and redirects NTSC 30p (`[0xdcdd60]==1, [0xdcdd50]!=1`) to `0x0824`.
2. **Live C-column map + FPS defense-in-depth (`0xdcdd50` / `0xdcdd60` & `[r6, #0x88]`):** `CP-size3` and `CP-lcdfill` only enable 3:2 when the active drive mode's C-column map is actually patched to full-height (`1`), and `CP-size3` additionally rejects movie FPS enum `<= 1` (50i/60i/50p/60p) and `>= 5` (100p/120p/200p/240p). This also keeps NTSC 29.97p (`0x0820`, untouched by `L5`) and unpatched stock modes 100% 16:9.
3. **`SetMediaProfileClipInfoParam` (`0xca0e0`) & `FrameRate <= 2` alignment with `M19`:** Hooks the remaining `g_videoParamComb` height reader (`T_MPF_CLIP_INFO + 0x112`) and tightens `libmpr.so` open-gate checks to `23.98p / 24p / 25p` (`FrameRate <= 2`, S&Q/XML `<= 25 fps`) to match `M19` (`ogfile2560_hs_s_zv_v2`).
4. **NRT XML & Gyroflow preservation (`0x238108`):** Post-`SetVideoFrame` hook updates `numOfVerticalLine = 2560` and clears `b_aspectValid` only when `3840x2160` and `formatFps <= 25 && captureFps <= 25`, preserving `<Device>` and Gyroflow metadata.

## Compatibility & Stacking

- **Replaces:** `outsz2560_zv_v1` (`L16/L17`), `lcdfill_zv_v2` (`S16/S17`), `xml3x2_zv_v1` (`x36-x38`), and `hdmi32v2`. Do not stack those simultaneously.
- **Zero byte/guard overlap with:** `ddxbase`, `hevc25` (`H19/H20`), `ogfile2560_hs_s_zv_v2` (`M19/M20`), `dmmwb` (`L13`), `dmm7slot` (`N16`), `hbr`, `shutterangle3`, `cineei2`, `camid`, `avdec32`, `ftp_v2`.
- **4224x2816:** Not compatible with `4224x2816` states (`hfr_fallback_zv_v3` targets `3840x2560`).

## Rebuilding & Offline Emulation

```bash
python contrib/zv-e1/hfr_fallback/build_hfr_fallback.py /path/to/unpacked/0700_part_image/dev /tmp/hfr_built
```

See `emulation_result_hfr_fallback.txt` for the full Unicorn ARM32 Thumb-2 + AArch64 + ELF verification log (`12/12` ELF stages, `80/80` Thumb-2, `745/745` AArch64, `366/366` refusals, `78/78` rollbacks, `0` failed).
