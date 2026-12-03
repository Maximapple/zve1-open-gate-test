# ZV-E1 2.02 Seamless 50p/60p/120p 16:9 Auto-Fallback (`hfr_fallback_zv_v2`) + Live Probe (`h15`)

- **Status:** **OFFLINE-EMULATED ONLY — NOT YET RUN ON A CAMERA.**
- **Scope:** Volatile RAM only (`cpapp-b.bin` via coprocessor DMA + `libmpr.so` via `/proc/self/mem`). Zero flash, Backup, or settings writes; a 10-second battery pull or `hfr-fallback-putback` restores bit-exact stock.

## Prerequisite: Live `h15` Probe First

`CP-pict-ratio`, `CP-hdmi-pict`, and `CP-lcdfill` read `*(uint16_t*)0x17f2728` (`Imager 0x17f21f4 + 0x534`). Run the read-only `h15` probe (`hfr-probe`, zero writes) first across 24p/25p, 50p/60p, 100p/120p, Stills, and Playback to verify the live values at `0x17f2728` before running `hfr-fallback`.

## Libraries & Step Order

| Step | Library | Target | Role |
|---|---|---|---|
| `h15` | `libJit_zv_h15.so` | `cpapp-b.bin` (RO) | Read-only `probe_17f2728` (dumps `0x17f2728`, Imager head, debug block, `core_log`) + checks all `cpapp` guards/sites |
| `h16` / `h17` | `libJit_zv_h16.so` / `h17.so` | `cpapp-b.bin` | Step 1 apply / Step 2 putback: 51-word Thumb-2 cave at `0xc0fd80` (dead zero text tail, disjoint from `ddxbase` `0xc0ff30`) |
| `j16` / `j17` | `libJit_zv_j16.so` / `j17.so` | `cpapp-b.bin` | Step 2 apply / Step 1 putback: 4 single 4-byte-aligned atomic branch commits (`0x4c7b20`, `0x1f5e90`, `0x1f5edc`, `0x1f5c60`) |
| `h36` / `h37` / `h38` | `libJit_zv_h36.so` / `h37.so` / `h38.so` | `libmpr.so` | Read-only check / apply / putback (`LEVEL=36/37/38`): `.rela.dyn` cave `0x67400` + `L2-lvl-avc` + `MPR-sq-norm` + `MPR-comb-1/2` + `MPR-l2-mp4` + `MPR-nrt-xml` |

- **Apply (`hfr-fallback`):** `h15 -> h36 -> h16 -> j16 -> h37`
- **Putback (`hfr-fallback-putback`):** `h38 -> j17 -> h17` (hooks restored before caves are zeroed)

## Fixes Over Baseline Design

1. **NRT XML & Gyroflow metadata preserved (`0x238108`):** Drops the pre-`SetVideoFrame` `0x102fb8` hook (which broke `FUN_00235628` codec key lookup across HEVC, AVC S-I, and AVC Long-GOP, returning `0x99 -> "" -> SetXmlAttr` error `4` and aborting before `<VideoLayout>` and `<Device>`/Gyroflow), drops `0x238114`, drops `L2-lvl-hevc` (`0x207aa8`, collides with `hevc25`), and drops `L4-play-w/h` and `Opt-vprf-si`. Instead hooks `NrtMetaWrapper::Init` at `0x238108` *after* `SetVideoFrame` succeeds on stock `3840x2160`, updating `numOfVerticalLine = 2560` and `b_aspectValid = 0` iff `width == 3840 && height == 2160 && formatFps <= 30 && captureFps <= 30`.
2. **Atomic 4-byte-aligned `CP-hdmi-pict` (`0x1f5edc`):** Moves the HDMI hook from 2-byte-aligned `0x1f5eda` (torn 32-bit Thumb-2 write hazard across two 4-byte DMA writes) to 4-byte-aligned `0x1f5edc` (`strh.w r0, [ip]`), and splits `cpapp-b.bin` into dead-cave (`h16/h17`) + 4 single-word aligned commits (`j16/j17`).
3. **Full S&Q capture-rate gating:** Gates `MPR-comb-1` (`0xc9834`) and `MPR-comb-2` (`0xc9aa4`) on `[x19, #0x86] <= 30` (zeroed by stock code outside S&Q), normalizes `RecAttributeParam+0x28` at `0x109f20` via `is_sq` (`[x21, #0x134] == 1`) so stale default `60` never leaks into normal modes while gating `MPR-l2-mp4` (`0x207e08`) on `<= 30`, and gates `0x238108` on both `formatFps` and `captureFps`.

## Compatibility & Stacking

- **Replaces:** `outsz2560_zv_v1` (`L16/L17`), `lcdfill_zv_v2` (`S16/S17`), `xml3x2_zv_v1` (`x36-x38`), and `hdmi32v2`. Do not stack those simultaneously.
- **Zero byte/guard overlap with:** `ddxbase`, `hevc25` (`H19/H20`), `ogfile2560_hs_s_zv_v2` (`M19/M20`), `dmmwb` (`L13`), `dmm7slot` (`N16`), `hbr`, `shutterangle3`, `cineei2`, `camid`, `avdec32`, `ftp_v2`.
- **SteadyShot Active:** `CP-cave` treats `{0x0820, 0x2820, 0x08c0, 0x28c0}` as open-gate; pair with an Active-aware `ogsq` sensor step (e.g. `X5` `ogsq_zv_pal25a_v1` on PAL) when using SteadyShot Active at 24p/25p/30p.
- **4224x2816:** Not compatible with `4224x2816` states (`hfr_fallback_zv_v2` targets `3840x2560`).

## Rebuilding & Offline Emulation

```bash
python contrib/zv-e1/hfr_fallback/build_hfr_fallback.py /path/to/unpacked/0700_part_image/dev /tmp/hfr_built
```

See `emulation_result_hfr_fallback.txt` for the full Unicorn ARM32 Thumb-2 + AArch64 + ELF verification log.
