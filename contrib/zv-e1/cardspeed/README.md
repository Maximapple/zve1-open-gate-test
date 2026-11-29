# Card-speed check off for movie recording (ZV-E1, firmware 2.02)

An optional step. `libmpr.so`'s `RateCheck::GetMediaTransferRateInh` compares the card's rate with a threshold per card class (Class 10, V30, V60, V90, CFexpress) and, when the card is too slow for the
movie setting, stores one "too slow" mark. This step turns the two stores of those marks into NOPs, so the camera lets any card try any setting in its tables. A setting that is missing from the tables
still stores 0x400 (two other stores, left alone) and is still refused. It is a port of the FX30 kit's step (`cardspeed_off_fx30_v1`); the ZV-E1 design is built from this firmware's own code.
Memory only; a cold boot (battery out for 10 seconds) undoes it. Use `cardspeed_apply` / `cardspeed_putback`, or `zv_apply.py cardspeed` / `cardspeed-putback`, or the desktop window.

**Risk.** With the check off, a card that cannot keep up makes the recording stop and the clip can be lost. Use a card with nothing you need on it.

## Where
On the 2.02 file the function is at `0xf1f98` (604 bytes; the FX30's is the same shape with a smaller stack frame). The stores are `str w0, [x19]` at `0xf20d8` (marks 0x800 / 0x1000) and `0xf2178`
(marks 0x2000 / 0x4000 / 0x8000). The step checks the 636 bytes from `0xf1f78` (the compare helper and the whole function) and the ELF header against the file, and writes nothing if anything differs.

## What was checked
- **Design:** `build_cardspeed_zv.py LIBMPR.so OUT.json` derives it from the firmware file and RUNS the file's own code in Unicorn from each compare chain at rates around every threshold, stock and patched: stock sets exactly its own mark below the threshold and nothing above, patched sets nothing at any rate. (The run starts at the compare chains, not at the function's entry.)
- **Libraries** (`f18` check, `f19` apply, `f20` put back; `zvcardspeed.c`, `build.sh`, the header from `gen_cardspeed_zv.py`): run in Unicorn against a model of the camera's process (`emu_cs_zv.py`, with the process model of `emu_pb_zv.py`): 25 checks, including each of the 636 guard bytes and 64 ELF header bytes changed one at a time (1,384 runs, all refused with nothing written), every write failing, cut short or not landing (rolled back), and partial states (`emulation_run.txt`).
- **On a camera** (one ZV-E1, 2.02, 2026-11-29 / 30): the read-only check said READY before each apply (both sites as in the file), the apply was DONE without a restart, and XAVC S-I 4K was recorded on a V60 card without the card-speed warning, on PAL (25p) and on NTSC (23.98p); every frame of both clips decoded.

## Not tested
- Other card classes, other recording settings, and what happens when a card really is too slow. Windows launchers. Other firmware versions.
- That the put back restores the card warning: only the libraries' own checks cover it.

Run the emulation with `python -B emu_cs_zv.py cardspeed_off_zv_v1.json libJit_zv_f18.so libJit_zv_f19.so libJit_zv_f20.so LIBMPR.so CAMERA_MAPS .` (the 2.02 `libmpr.so` and a `/proc/self/maps` of the camera are not shipped here).
