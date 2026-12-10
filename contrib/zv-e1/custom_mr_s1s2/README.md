# Custom Memory Recall during S1/S2 Half-Press (`custom_mr_s1s2_zv_v1`)

**Status:** `OFFLINE-EMULATED ONLY — not yet tested on physical hardware` *(read-only live CT6 probe `probe_mr_af` confirmed `model_idx=19 (raw_id=5)`, `gate_va=0x35734fc`, `val=1 (NOT_SUPPORT)` on a physical ZV-E1 `2.02`)*

100% volatile RAM-only (`persistent_writes: false`, zero flash/NVRAM/BK4 writes; a 10-second battery pull or `custom-mr-s1s2-putback` restores stock).

## What it patches
- **Binary:** `appFw.so` (`PT_LOAD[0]`, zero relocations)
- **Site:** `0x35734fc` (`0x35734b0 + 19 * 4`, 4 bytes): `0x00000001` (`NOT_SUPPORT`) -> `0x00000000` (`SUPPORT`)
- **Getter:** `0x1914ed4` reads `*(int*)0x567f480` (`model_idx = 19`) and indexes `0x35734b0[model_idx]`.
- **Callers:** 20 `BL 0x1914ed4` call sites (`cbz w0` / `cbnz w0` branches).

## Steps (`LEVELS["mrs"] = 8300`)
- `mrs36` (`LEVEL=36`, `8336`): read-only check (`libJit_zv_mrs36.so`)
- `mrs37` (`LEVEL=37`, `8337`): apply (`libJit_zv_mrs37.so`)
- `mrs38` (`LEVEL=38`, `8338`): put back (`libJit_zv_mrs38.so`)

## Offline Verification
- `python -I -B contrib/zv-e1/custom_mr_s1s2/build_custom_mr_s1s2.py` (with `ZV_FW_DEV` set) verifies the real `appFw.so` bytes, compiles `libJit_zv_mrs36..38.so`, checks ELF size `<= 65520` B and zero leaked paths, emulates getter `0x1914ed4` across all 24 `model_idx` values (`0..23`), and runs full AArch64 Unicorn lifecycle + dirty-guard refusal tests on `mrs36`/`mrs37`/`mrs38`.
