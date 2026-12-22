# Complete Cine EI Suite (`cineei2` + `ceiiso` + `bkclamp3`) for ZV-E1 (2.02)

RAM-only Cine EI suite unlocking Sony's built-in **Cine EI**, **Cine EI Quick**, **Base ISO (800 / 12800)**, and **Exposure Index** on the Sony ZV-E1 (firmware 2.02), together with both required safety/behavior fixes in one atomic session.

## Components (All Three Applied Together by `zv_apply.py cineei`)

1. **`cineei2_zv_v1` (`c40` check / `c41` apply / `c42` putback)** — `contrib/zv-e1/cineei/cineei2/`:
   - Unhides Cine EI / Cine EI Quick, Base ISO, and Exposure Index menus and predicate gates with journal + rollback.
2. **`ceiiso_zv_v1` (`t40` check / `t41` apply / `t42` putback)** — `contrib/zv-e1/cineei/ceiiso/`:
   - Single atomic 8-byte pointer write in `appFw.so` `.data` (`0x5a79920 <- ALCIN_UUD`) so selecting Cine EI automatically forces ISO to Base ISO (`800` / `12800`) and turning Cine EI Off cleanly restores the previous ISO.
3. **`bkclamp3_zv_v1` (`i36` check / `i37` apply / `i38` putback)** — `contrib/zv-e1/cineei/bkclamp3/`:
   - Intercepts Backup writes to `BKID_APP_SETTING_LOG_SHOOTING` (`0x02cf1018`) and clamps low byte `2` / `3` (Cine EI Quick / Cine EI) to `1` (stock Flexible ISO) using a private 8-byte copy (`0x9691df0..0x9691e00`, outside the shared page tail). Live Cine EI stays active in RAM, while Backup never stores an unsupported value — making cold boots and sudden battery pulls safe.

## Usage

All three read-only checks (`c40`, `t40`, `i36`) run **first** before a single byte is written:

```bash
python windows/tools/camera_tests/CT6_memory_read_check/zv_apply.py cineei-check
python windows/tools/camera_tests/CT6_memory_read_check/zv_apply.py cineei
python windows/tools/camera_tests/CT6_memory_read_check/zv_apply.py cineei-putback
```

Or use `macos/cineei_apply.command` / `macos/cineei_putback.command` (macOS) or `windows/cineei_apply.cmd` / `windows/cineei_putback.cmd` (Windows).

- Apply in **Stills** mode with **Log Shooting = Off**.
- Do **not** run **Setting Reset / Initialize** while applied (put back or cold boot first).
- Before running `cineei-putback`, switch **Log Shooting → Off** (or simply cold boot with a 10-second battery pull).

## Optional Step: Live Shooting-Screen Base ISO Readout (`cineei_hud`)

4. **`cineei_hud_zv_v1` (`h40` check / `h41` apply / `h42` putback)** — `contrib/zv-e1/cineei/cineei_hud/`:
   - Single guarded 4-byte volatile RAM patch in `appFw.so` (`0x2496990`: `e1179f1a` `cset w1, eq` -> `01008052` `mov w1, #0`) inside `translator_mp_iso_sensitivity::translate`.
   - Clears `param_t.hide_flag_50` so `view_mp_iso_sensitivity` stays visible under Cine EI / Cine EI Quick.
   - **Dedicated step** (kept separate from `cineei` so the existing `c40-c42` / `t40-t42` / `i36-i38` binaries and hashes remain unchanged):

```bash
python windows/tools/camera_tests/CT6_memory_read_check/zv_apply.py cineei-hud-check
python windows/tools/camera_tests/CT6_memory_read_check/zv_apply.py cineei-hud
python windows/tools/camera_tests/CT6_memory_read_check/zv_apply.py cineei-hud-putback
```

## Verification Status

### Real Camera Hardware Proof (PAL ZV-E1 2.02, 2026-12-02)
- **`cineei2` + `ceiiso`:** With ISO set to `3200`, selecting **Log Shooting → Cine EI** automatically jumped ISO to Base ISO (`800`/`12800`), Base ISO switching and Exposure Index stepping worked smoothly, and switching **Log Shooting → Off** restored ISO cleanly back to `3200`.
- **`bkclamp3` + live cold-boot proof:** With `cineei2` + `ceiiso` + `bkclamp3` applied and the camera running live in **Cine EI**, read-only Backup readout confirmed `0x02cf1018 BKID_APP_SETTING_LOG_SHOOTING = 01` (stock Flexible ISO, clamped from `03`). Pulling the battery for 10 seconds while still in live Cine EI booted cleanly back into stock **Flexible ISO** with no errors or glitches.
- **`cineei_hud` (`h40-h42`):** Verified on physical **PAL ZV-E1 `2.02`**: restores the live shooting-screen **Base ISO** readout (e.g. `12800`) under Cine EI / Cine EI Quick. Does **not** restore the omitted FX3/FX30 Big-6 `"3200EI / 4.0E"` overlay.
- Full check -> apply -> putback -> check (`c40-c42`, `t40-t42`, `i36-i38`) verified `CHECK READY` / `DONE` on hardware.

### Offline Unicorn Emulation
- `cineei2` (`emulation_result_cineei2.txt`), `ceiiso` (`emu_ceiiso_result.txt`), `bkclamp3` (`emulation_result_bkclamp3.txt`, `emulation_result_libraries_bkclamp3.txt`), and `cineei_hud` (`emu_cineei_hud_result.txt`, 35/35 checks): all PASS, including guard refusals and fault-injected rollback.

### Not Yet Hardware-Tested
- NTSC ZV-E1 body (identical `appFw.so` tables; emulated).
- Long recording sessions in Cine EI Quick / Base ISO Auto switching.

## Known Limitations

### Blank Live Shooting-Screen ISO / EI Readout (PR #50)
- While **Cine EI** or **Cine EI Quick** is active, the bottom shooting-screen sensitivity slot on ZV-E1 2.02 is blank (no ISO or EI/Base ISO readout is drawn on the live preview).
- **Root cause (static analysis + Unicorn ARM64 emulation of ZV-E1 2.02 `appFw.so`):**
  - Inside `translator_mp_iso_sensitivity::translate` (`0x249694c`), when `setting_log_shooting` (`model+0x4ba0`) is `2` (`CINE_EI_QUICK`) or `3` (`CINE_EI`) and `model+0x2fc8 == 1`, instruction `0x2496990` (`cset w1, eq`) sets `param_t.hide_flag_50 = 1`.
  - `view_mp_iso_sensitivity::update_visibility` (`0x1990bb4`) reads that flag and hides the live shooting-screen ISO widget (`vis = 3`).
  - On FX3 / FX30, dedicated Cine EI HUD widgets (`No1322_BackgroundOfCineEIForMovieModeIcon`, `No121_BaseISOButton`, `scr7286`) take over the readout; those layout widgets are omitted in ZV-E1 2.02.
- The **Exposure menu** continues to report full `ISO / Base ISO / EI` (`3200EI / 4.0E`, etc.) via `0x2491c20`, and switching **Log Shooting** back to **Flexible ISO** or **Off** restores the live ISO readout immediately.
- The dedicated 4-byte RAM-only step `cineei-hud` (`0x2496990`: `e1179f1a` `cset w1, eq` -> `01008052` `mov w1, #0`) is verified on physical **PAL ZV-E1 `2.02`** and restores the live shooting-screen **Base ISO** readout (e.g. `12800`). It does **not** restore the omitted FX3/FX30 Big-6 `"3200EI / 4.0E"` overlay.
