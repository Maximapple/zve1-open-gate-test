# ZV-E1 2.02 NTSC/PAL Boot Popup Suppress (`ntscpal_zve1_v1`)

> **Status: OFFLINE-EMULATED ONLY — not yet tested on physical hardware. ZV-E1 `2.02` only.**

Replaces the two `cbz w21, ...` guards in `appFw.so` `rep_boot_controller::init` with unconditional `b` jumps over the NTSC/PAL boot modal popup display blocks:

- `0x02145CFC`: `cbz w21, #0x2145dac` -> `b #0x2145dac` (caution ID `0x353`, NTSC)
- `0x021461D8`: `cbz w21, #0x2146260` -> `b #0x2146260` (caution ID `0x35B`, PAL)

## Caveats

- Applies to **warm standby/resume cycles only** (cold boot runs before a session-scoped RAM patch is applied).
- Strictly volatile RAM-only (`appFw.so` via `/proc/self/mem`); zero flash or backup writes. A cold boot (battery out for 10 seconds) or `ntscpal-putback` (`n38`) restores stock behavior bit-for-bit.
- Pinned steps: `libJit_zv_n36.so` (check), `libJit_zv_n37.so` (apply), `libJit_zv_n38.so` (putback).

## Verify

```sh
ZVE1_APPFW=/path/to/appFw.so pytest tests/test_ntscpal_zv.py -q
ZVE1_APPFW=/path/to/appFw.so python3 contrib/zv-e1/ntscpal/build_ntscpal.py
```
