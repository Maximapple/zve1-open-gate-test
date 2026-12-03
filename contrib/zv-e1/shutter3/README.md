# Shutter Angle (`shutterangle3_zv_v1`, steps `u36` / `u37` / `u38`)

RAM-only Shutter Angle mode for the Sony ZV-E1 (firmware 2.02), displaying centered degree labels (`180°`, `270°`, `300°`, `90°`, etc.) cleanly on screen with zero ghosting underneath.

## Features
- **Top C1 toggle** in Movie mode (Manual / S / Flexible Exposure Manual-Tv) toggles Shutter Angle ON/OFF (Still mode C1 is untouched).
- **19 cinema angles** (`360°`, `300°`, `270°`, `240°`, `216°`, `210°`, `180°`, `172.8°`, `150°`, `144°`, `120°`, `90°`, `86.4°`, `72°`, `45°`, `30°`, `22.5°`, `11.25°`, `5.6°`), stepped smoothly with the rear/top shutter dial.
- **Automatic FPS sync** across PAL/NTSC movie frame rates, file formats, and S&Q frame rates (`180°` @ 25p -> `1/50`, @ 50p -> `1/100`, @ 23.98p -> `1/50` (~172.7°, closest stock 1/3 EV step since ZV-E1's 23.98p stepper omits `1/48`), @ 29.97p -> `1/60`, @ 59.94p -> `1/125`, etc.).
- **Clean centered dual-plane OSD:** hides Sony's RTOS `1/50` shutter plane only while Shutter Angle is active in Movie mode, and draws the degree string centered inside the 94 px Landscape Movie shutter box (`0x02066026` CENTER + 94 px clip width when `rect.y < 480`, 124 px in Portrait). Disappears cleanly in Still mode.
- **Lock-free hot paths:** OSD formatter, mode gate, and C1 key toggle read pure leaf globals with **0 model-lock acquisitions** and static read-only angle strings (`tbl_angles_osd`).
- **Safe commit/rollback order:** `u36` is read-only; `u37` writes the `.rela.dyn` cave first and 14 hooks **last**; `u38` restores 14 hooks **first** and the cave last. A 10-second battery pull also restores stock.

## Usage
```bash
python windows/tools/camera_tests/CT6_memory_read_check/zv_apply.py shutterangle3-check
python windows/tools/camera_tests/CT6_memory_read_check/zv_apply.py shutterangle3
python windows/tools/camera_tests/CT6_memory_read_check/zv_apply.py shutterangle3-putback
```
Or use `macos/shutterangle3_{apply,putback}.command` (macOS) or `windows/shutterangle3_{apply,putback}.cmd` (Windows).

## Verification Status

### Real Camera Hardware Proof (PAL ZV-E1 2.02, 2026-12-02)
- `180°` (and stepped angles `270°`, `300°`, etc.) displays **centered** in the bottom-left Movie shutter box with no `1/50` ghosting underneath.
- Top **C1** toggles ON/OFF smoothly; clicky wheel steps angles smoothly and changes exposure; switching frame rates updates automatically; disappears cleanly in **Still** mode; zero crashes or freezes.
- Full check -> apply -> putback -> check (`u36`, `u37`, `u38`, `u36`) verified `CHECK READY` / `DONE` on hardware.
- **Known cosmetic note:** tapping the bottom-left shutter box on the touchscreen opens Sony's stock `< 20 25 30 40 50 >` scrolling belt showing underlying shutter speed (by design; the bottom-left box continues to show the exact shutter angle).

### Offline Unicorn Emulation (8/8 PASS)
Recorded in `emulation_result_shutter3.txt` (`build_shutter3.py`):
- **A1-A5:** 12-mode lock-free gate (0 lock calls), wheel stepping + bypasses, PAL/NTSC/S&Q FPS sync against real ZV-E1 2.02 `ADDR_BUILD_VALID_LIST` (`0x02d13e28`) + shutter table (`0x045b0f98`) verifying `23.98p` never inserts phantom `1/24`/`1/48`/`1/96` steps and lands on `1/50` at `180°` from any starting shutter (`1/40`..`1/100`), C1 key remap, dual-plane OSD (`0x0200a0c2`, CENTER `0x02066026`, 94 px Landscape / 124 px Portrait width, RTOS plane hidden only for shutter+active, FooterTouch single-value formatter).
- **B1-B3:** Compiled `u36/u37/u38` lifecycle, guard/cave/hook refusals (0 writes), and bit-exact rollback on write faults.

### Not Yet Hardware-Tested
- NTSC 23.98p / 59.94p body after the `w3=0, w4=0` step-list fix (offline Unicorn-emulated against ZV-E1 2.02 `appFw.so` only; awaiting re-test on physical NTSC hardware) and S&Q mode on real hardware (emulated only).
- Portrait orientation OSD layout on real hardware (emulated only).
