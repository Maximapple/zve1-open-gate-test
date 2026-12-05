# Tiered V30/V60 Safe Card-Speed Cap `<= 400 Mbps` (ZV-E1, firmware 2.02)

**Status:** `OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE`

An optional, volatile RAM-only step (`cardspeed400_zv_v1`, steps `w36` check, `w37` apply, `w38` put back) complementing full bypass (`cardspeed`, PR #32).

## What It Changes (Volatile RAM Only)

In `libmpr.so`:
1. **`RateCheck::GetMediaTransferRateInh` (`0xf1f98`, `PT_LOAD[0]` code, 2 sites):**
   - `0xf2158`: `mov w0, #0x190` (`00328052`, 400 Mbps) -> `mov w0, #0x78` (`000f8052`, 120 Mbps V30 threshold)
   - `0xf2168`: `cset w1, eq` (`e1179f1a`, require `[x29+0x29c] == 4`) -> `mov w1, #1` (`21008052`, accept V30 UHS-I as well as UHS-II V60/V90)
   - Class 10 cards (`<= 120 Mbps`) still fail `rateClass >= 2`.
   - `rateClass 4` (`0xf218c`, `> 600 Mbps && type == 4`), `rateClass 5` (`0xf21b8`, `> 1350 Mbps`), `rateClass 6` (`0xf21d4`, `> 2700 Mbps`), and missing-setting `0x400` are untouched and guarded.
2. **`RateCheck` All-Intra tables (`PT_LOAD[1]` `.data`, `VA - file_off = 0x10000`, 8 1-byte `rateClass` sites):**
   - `Normal_AVC_Intra_4K` (`0x2ed190..0x2ed208`, `dual=0`, `<= 300 Mbps`):
     - `0x2ed1c9` (24p 240M): `4 -> 3`
     - `0x2ed1e1` (30p 300M): `4 -> 3`
     - `0x2ed1f9` (25p 250M): `4 -> 3`
     - Leaves `0x2ed199` (60p 600M), `0x2ed1b1` (50p 500M), and all `dual=1` rows untouched at `4` / `5`.
   - `Normal_AVC_Intra_FHD` (`0x2ed478..0x2ed4f0`, `dual=0`, `<= 222 Mbps`):
     - `0x2ed481` (60p 222M): `4 -> 3`
     - `0x2ed499` (50p 185M): `4 -> 3`
     - `0x2ed4b1` (24p 89M): `4 -> 3`
     - `0x2ed4c9` (30p 111M): `4 -> 3`
     - `0x2ed4e1` (25p 93M): `4 -> 3`

## Behaviour While Applied

- **Allowed on V30 & V60 (`<= 400 Mbps`):** XAVC HS/S 4K up to 280M/300M (including 4K 120p 280M Long-GOP), XAVC S-I HD (89M–222M), and XAVC S-I 4K 24p/25p/30p (240M–300M).
- **Still blocked on V30 & V60 (`>= 500 Mbps`):** XAVC S-I 4K 50p (500M) and 60p (600M) (`0x4000`), S&Q 4K 120p All-Intra (1000M–1200M, `0x8000`), dual-slot S-I (`0x8000`), and settings missing from Sony's tables (`0x400`).
- **Non-overlapping & mutually exclusive with `cardspeed` (PR #32):** PR #32's sites (`0xf20d8`, `0xf2178`) are untouched and included inside the 636-byte code guard, so `w36`/`w37` refuse with 0 writes if `cardspeed` is already applied.

## Offline Verification

- `build_cardspeed400_zv.py`: verified 71 end-to-end `RateCheck::GetMediaTransferRateInh` matrix cases on ZV-E1 2.02 `libmpr.so` in Unicorn ARM64.
- `emu_cs400_zv.py` (`emulation_run.txt`): verified compiled `libJit_zv_w36.so`, `libJit_zv_w37.so`, `libJit_zv_w38.so` across 32 ELF checks (1,848 single-byte guard refusals, PR #32 conflict refusals, 60 write-failure/short/unseen rollback cases, 10 partial states, environment refusals) plus 13 functional `RateCheck::GetMediaTransferRateInh` checks directly on the `w37`-applied and `w38`-restored memory pages.
