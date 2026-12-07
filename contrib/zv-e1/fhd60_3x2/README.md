# `fhd60_3x2_zv_v1` — 1920x1280 50p/59.94p 3:2 Open Gate (`ZV-E1 2.02`)

**Status:** `OFFLINE-EMULATED ONLY` (100% volatile RAM-only; not yet camera-run on hardware).

Enables true `1920x1280` 3:2 Open Gate recording on XAVC-S / XAVC-HS HD (`0x0ae0`, both NTSC 59.94p and PAL 50p stored records) with 3:2 LCD/HDMI aspect handling, `libmpr.so` MP4/combiner/NRT/HEVC/AVC/playback hooks (`DT_NEEDED=[]`), and `av-cam.bin` (`115` descriptor/table patches).

## Steps & Levels

- `fhd49` (`LEVEL=8249`): read-only check of the 16 `cpapp-b.bin` sites, 11 `cp_guards[]`, and the `0x0ae0` NTSC/PAL stored record (`links libsencore.so`).
- `fhd5` (`LEVEL=8205`): ordered apply (`CP-cave` first, 4 Thumb-2 hooks last) with full guard checks and reverse-order rollback on any failure.
- `fhd6` (`LEVEL=8206`): ordered putback (4 Thumb-2 hooks first, `CP-cave` last).
- `fhd18` (`LEVEL=8218`): read-only check of the 115 `av-cam.bin` sites + 16 guards and 27 `libmpr.so` entries (18 cave chunks + 9 hooks/tables) + 11 guards (`DT_NEEDED=[]`).
- `fhd19` (`LEVEL=8219`): ordered main-processor apply (`MPR-cave` chunks written first, hooks/tables last; cached `/dev/mem` + `/proc/self/mem` with kernel-view verification).
- `fhd20` (`LEVEL=8220`): ordered main-processor putback (hooks/tables restored first, `MPR-cave` chunks last).

## Cave Relocations & Disjointness (`main` + PRs `#32..#64`)

- **`cpapp-b.bin` cave:** relocated from `0xc0fe90..0xc0ff70` to `0xc44500..0xc445e0` (`224 B`), avoiding PR `#62` (`hfr-fallback` guard `0xc0ff00`) and PR `#49` (`ddxbase` `0xc0ff40..0xc0ffdc`), while remaining strictly disjoint from PR `#54` (`desqueeze_osd` `0xc43ed0..0xc44380`), PR `#53` (`hdmi32_pro` `0xc44390..0xc44478`), and `lens_af_bypass_zv_v1` (`0xc44480..0xc444a4`).
- **`libmpr.so` cave:** relocated from `0x67040..0x67160` to `0x675e0..0x67700` (`288 B`), avoiding `hevc25_zv_v1` (`0x67000..0x6706c`), PR `#35` (`xml3x2` `0x67208..0x67268`), and PR `#62` (`hfr-fallback` `0x673f0..0x67598`).

## Reconciliation: `0x1f5eda` Overlap with `hdmi32_zv_v1` (`#53`) & Single-Feature Guards

`fhd60_3x2_zv_v1` (`CP-hdmi-pict`) patches `0x1f5eda..0x1f5ee8` (`14 B`), which lies inside `hdmi32_zv_v1`'s `0x1f5ed0..0x1f5ee8` hook. To guarantee zero silent overwrites, `expected_sites_fhd60_3x2_zv_v1.h` adds a `10 B` static stock-byte guard over `0x1f5ed0..0x1f5eda` (`2dd20020acf804102de0`) in `cp_guards[]` alongside stock-byte checks on `0x1f5eda`: if `hdmi32_zv_v1` is active, `fhd49`/`fhd5` refuse with zero writes. Site-stock checks likewise refuse without writes if `hfr-fallback` (`0x1f5c60` / `0xc9834`) or `xml3x2` (`0x20794c`) is already applied.

## Build & Verify

```sh
ZV_FW_DEV=/path/to/firmware/dev python3 contrib/zv-e1/fhd60_3x2/build_fhd60_3x2.py
```
