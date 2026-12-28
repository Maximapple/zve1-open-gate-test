# 4.2K Full-Matrix Encoder (`ogfile4224_all_zv_v1`, `g18`–`g20`) & Playback Guard (`pb42kblk_zv_v1`, `g36`–`g38`)

**Status: OFFLINE-EMULATED ONLY — not yet tested on physical hardware.**

Two standalone freestanding `aarch64` helpers (`DT_NEEDED=[]`) for Sony ZV-E1 (firmware 2.02):

1. **`ogfile4224_all_zv_v1` (`g18` check, `g19` apply, `g20` put back)** — expands 4224x2816 encoding across all **92 UHD profiles** (84 Long-GOP + 8 XAVC S-I 4K All-Intra):
   - **Correctness catch vs external v3.0.1 mod:** All 8 `XAVC S-I 4K` (`codec == 0x18`) profiles already hold native `(UseCore=2, +0x3c=7/8, +0x70=2)`. We promote `(0, 1, 0) -> (2, 6, 2)` **only** on the 84 Long-GOP profiles and preserve native `+0x3c` (`7` or `8`) on all 8 XAVC S-I profiles.
   - Updates `av-cam.bin` fixed tables (`0x38f878`, `0x38d800`, `0x38d840`, `0x356788`), 4 `av-cam.bin` code words (`0x1a07a4`, `0x1a07b0`, `0x2191d4`, `0x2191e0`, with `CTR_EL0` check + `dc cvau`/`ic ivau`), and `libmpr.so` (5 `g_videoParamComb` rows incl. `0x2b2dd4` + 13 code sites, split-VMA safe).
   - **Pairing note:** Pair with the matching sensor step (`H5`/`B5`/`A5`) and `dmm7slot_zv_v5` (`N16`). If stacking High Bitrate v2 (`hbr2`), apply `hbr2` **after** `ogfile4224_all` and put `hbr2` back **before** `ogfile4224_all`.
2. **`pb42kblk_zv_v1` (`g36` check, `g37` apply, `g38` put back)** — stateless 8-instruction (32-byte) leaf cave at `libmpr.so+0x67280..0x672a0` (inside `.rela.dyn`, disjoint from `xml3x2` `0x67208..0x6725c`), hooked at `libmpr.so+0xf9270` (`cmp w1, #0x5a0` -> `b 0x67280`), cleanly returning `w0 = 0` for any clip with `w > 4096 || h > 2560` to prevent playback hangs.

A cold boot (10-second battery pull) restores everything to stock.

## Usage

```bash
python windows/tools/camera_tests/CT6_memory_read_check/zv_apply.py og4224-all-check
python windows/tools/camera_tests/CT6_memory_read_check/zv_apply.py og4224-all
python windows/tools/camera_tests/CT6_memory_read_check/zv_apply.py og4224-all-putback
python windows/tools/camera_tests/CT6_memory_read_check/zv_apply.py pb42kblk-check
python windows/tools/camera_tests/CT6_memory_read_check/zv_apply.py pb42kblk
python windows/tools/camera_tests/CT6_memory_read_check/zv_apply.py pb42kblk-putback
```

Emulation log: `emulation_result_og4224_all.txt`. **Not yet tested on physical hardware.**
