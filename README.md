# ZV-E1 open gate: test kit (firmware 2.02)

<p><b>Second version, run on one ZV-E1 (firmware 2.02, 2026-11-24): it records 3840 × 2560 at 24p in XAVC HS 4K.</b> See <a href="#tested-on-a-zv-e1">Tested on a ZV-E1</a> for what worked and what did not. This is the A7S III open-gate kit, which works on an A7S III, rebuilt for the ZV-E1 from the ZV-E1's own firmware. The first version was run once (2026-11-23): every step applied, then the camera restarted itself when movie mode started. The cause has been found and fixed (see <a href="#what-changed-after-the-first-test">What changed after the first test</a>). Everything the kit writes goes to RAM only, and a battery pull removes it.</p>

The kit records a true 3840 × 2560 (3:2) file of the whole sensor area in XAVC HS 4K and XAVC S 4K at 23.98p. It also shows the live view at 3:2 on the rear screen and adds an anamorphic preview on the C2 key.

**New (2026-11-28), NOT RUN ON A CAMERA YET: a 4224 × 2816 state, the sensor pixel for pixel.** The ZV-E1's sensor gives 4240 × 2832. The default state above squeezes those rows into 2,392 and makes a 3840 × 2560 file from them. The new state keeps the pixels: the file is the central **4224 × 2816** of the sensor at scale 1 (8 columns and 8 rows are left out at each edge), in XAVC HS 4K and XAVC S 4K at 23.98p. It is the A7S III kit's new state, rebuilt from the ZV-E1's own files.

- **Why not 4240 × 2832:** the camera's second scaler works in two units, and each needs a width that is a multiple of 32. Its own planning code refuses a 4240-wide picture with one, two and four units; 4224 is the widest it takes from this sensor. With 2,832 rows the picture could not be cut at scale exactly 1 either; with 2,816 it can.
- **What is new in it:** the output planes grow (step `D16`, the memory step that runs on the FX6), the first scaler passes the picture one to one (`H5`), the output size is 4224 × 2816 (`K16`), and the encoder runs it on both of its cores with Level 6 (`K19`). The raw write buffer step (`L13`) and the sensor's own settings are those of the default state, which records on a ZV-E1.
- **Two ways to test, smallest first:** `open_gate_test_real_rows` applies only the new first-scaler step with the proven 3840 × 2560 output: the file is 3840 × 2560 as before, made from 4224 × 2816 real pixels. `open_gate_apply_4224x2816` is the whole state. `..._300mbps` records the 100M settings at 300 Mbps (V60 / V90 card); `..._no_meta` leaves the MP4 headers at 3840 × 2160.
- **What to send back:** whether it records and stops by itself, the clip or MediaInfo's text, the live view, and `camera_private`. If some frames show a band of wrong rows (about 300, top or bottom), say so, and say whether going to stills and back to movie clears it.
- **Less was checked offline on this body than on the A7S III:** the ZV-E1's encoder software is another compile. Its request matching, clip code, memory blocks and MP4 headers were run in emulation with the new size and pass. Its start-block builder and its codec's memory calculation could not be run; for those the design rests on being the A7S III design field for field.
- The three states share memory sites. Put one back, or pull the battery for 10 seconds, before applying another; a step that meets another state's bytes writes nothing and says so. After the power switch (no battery pull) the encoder side stays applied, as in the default state: battery out for 10 seconds before recording.

**MP4 headers (since 2026-11-24): no remux needed.** The encoder step now also sets the height in the MP4 headers (tkhd, the stsd entry and Sony's PROF box) to 2560, as `ogfile2560_hs_s_v2` does on the A7 IV, so the file says 3840 × 2560 as it comes off the card and editors show it at 3:2. Sony's own XML (the `M01.XML` file next to the clip, and the XML inside the clip) still says 3840 × 2160, 16:9 (`HEVC_3840_2160`); Catalyst Browse and Gyroflow read that. `--no-meta` gives the earlier encoder step, with 3840 × 2160 in the headers.

**The power switch is not a full reset on this body.** After switching off for a few seconds and on again (battery in), `check_readonly` read every coprocessor site as stock (sensor, output size, screen, raw write buffer) but the encoder side as still applied (all 101 av-cam.bin sites and the four libmpr.so rows; the v2 check used in that session did not read the two header instructions). A 4K 24p clip recorded in that state was a 3840 × 2560 file with the 16:9 picture in the middle and exactly 200 black rows above and below; its headers said 3840 × 2560, which matches the stream. That is one clip, so take it as what was seen, not as a rule. `open_gate_putback` (in the same power-on) or a battery pull clears the encoder side; see below.

The desktop read-only check and dump now include both MP4 header sites (AVC and HEVC). A fresh preflight reports `VERDICT READY (stock preflight)` only when the firmware identity matches and all required sites are stock (with the existing runtime-filled exception for `stored_record`, `outsize`, and `outsize_guard0`/`outsize_guard1`). A coherent open-gate `movie_session()` dump (default `apply`, `--no-meta`, `--no-screen`, or C2-cycled anamorphic preview, with `stored_record` target or runtime-filled) reports `VERDICT READY (open gate applied)`. Mixed or partial states—including a warm power-switch state, either MP4 header by itself, partial `cp_og` sites, or screen-on-stock—report `VERDICT NOT READY`. The desktop launcher requires a new v3 result because v2 did not observe either header. The offline regression suite runs from the repository root with `python -m unittest discover -s tests -v` and a host C compiler. The two bundled v3 read-only libraries were built with `ziglang==0.13.0` (`clang version 18.1.6`) using `helper_zv/build_zv.sh` and have been checked offline.

**Why it should carry over:** the ZV-E1 has the A7S III's sensor (IMX510) and the same list of sensor modes, less one. The 4K mode and the full-height mode the patch borrows have the same table values as on the A7S III, except for a few documented differences (see `PORT_NOTES.md`). The picture records were rebuilt with the same model, and the scaler numbers come out the same as the A7S III's working version. The USB service route uses the same commands and login.

**What is different from the A7S III kit:**

- **The screen.** The ZV-E1 has a 3:2 rear screen and no viewfinder; the A7S III has 4:3 panels. So the screen step is the A7 IV's: the whole 3:2 picture fills the screen, with the focus frames.
- **The key.** The preview cycle is on **C2**: 3:2 → 2:1 (1.33x) → 2.25:1 (1.5x) → 2.4:1 (1.6x) → 3:2. While it is applied, C2's own function (Step zoom by default) is gone in movie mode.
- **Switching modes.** The ZV-E1 has no mode dial. Where the A7S III instructions say "dial on stills / movie", use the **Still/Movie/S&Q** button.

## What changed after the first test

The first test applied all five steps cleanly; the camera restarted the moment movie mode started. The coprocessor keeps its log across such a restart, and its last entry is a deliberate stop: the picture pipeline's first stage never started, the firmware reset the sensor 11 times, then forced the restart. The A7 IV did exactly this before its open gate worked.

- **The cause: the raw write buffer.** In movie mode the camera writes each raw frame into one buffer. On the ZV-E1 that buffer holds 4288 × 2408 bytes, just the stock 4K frame. The A7S III gives the same buffer 26,214,400 bytes. The full-height frame needs 4288 × 2848, so the ZV-E1 refused it and the first stage never started.
- **New first step, L13:** one word of the coprocessor's memory manager gives that buffer the A7S III's size. It is checked in the ZV-E1's own allocator code (run in emulation). It must be written before movie mode is entered after a cold boot: if a movie buffer is open, the step writes nothing and says so.
- **Sensor step L5 is now `ogsq_zv_v2`:** two bytes of the stored drive-parameter record (+0x129, +0x15e) were left at stock in v1 (a guess). They now hold the calculated values. The camera's own run-time bytes, which the first test's dumps showed at +0x11a/+0x11b, are not touched.
- **The closing session's order:** the Still/Movie/S&Q button does nothing while the camera is connected as a USB drive. So: unplug, switch to movie, look at the screen, plug in again.
- **`check_readonly` must be run again** with this version: it now also reads the buffer size, and the apply only accepts a check from this version.

Two things from the first report are harmless: the `!! read failed -21` lines (`/proc/driver/pcie/...` entries that are folders on this body), and the camera briefly showing on macOS as a USB HID device (`054C:096F`) when service mode ends.

## Tested on a ZV-E1

One ZV-E1, firmware 2.02, macOS, kit version 2 (`8feaae7`): `check_readonly` said READY, and the six-step `open_gate_apply` ran twice, each time after a battery pull; every step said DONE.

| What | Result |
|---|---|
| XAVC HS 4K 24p (23.976p), open gate | Works: 3840 × 2560 HEVC 10-bit 4:2:0, about 50 Mbps (clips of 25.5 s and 8 s; no recording failed) |
| Field of view | Same width as stock 4K; about 204 rows more above and 196 below (a stock and an open-gate clip from the same spot match at scale 1.000) |
| C2 preview cycle | Works as described |
| SteadyShot Standard / Active / Dynamic Active | Work |
| Focus peaking | Works |
| MP4 header height (step M19), XAVC HS 4K 24p | Works. `open_gate_apply` with M19 run three times from a battery pull: all six steps DONE each time. The stream, tkhd, the `hvc1` sample entry and Sony's VPRF all say 3840 × 2560; Sony's XML still says `HEVC_3840_2160`. The clips show at 3:2 on a Mac without any fix (and earlier, with the same two instructions written by a separate helper, DaVinci Resolve imported them as 3840 × 2560) |
| `open_gate_putback`, same power-on | Works. With the preview at 3:2 first: C20, S17, M20, L17, L6, L14 all DONE; M20 wrote back 107 sites (101 av-cam.bin, the four libmpr.so rows and the two header instructions). The next XAVC HS 4K 24p clip was a plain 3840 × 2160 file with 3840 × 2160 headers |
| Power switch off and on (battery in) | Mixed state: coprocessor sites stock, encoder sites still applied (see above). One 4K 24p clip: a 3840 × 2560 file, the 16:9 picture letterboxed with 200 black rows above and below, headers 3840 × 2560. XAVC S HD 1920 × 1080 23.98p and S&Q (59.94 capture, 29.97 file, 1920 × 1080) recorded normally, with 1920 × 1080 streams and headers. C2 in movie mode did nothing (no preview cycle, no Step zoom). A plain 3840 × 2160 clip from an earlier session (kit version 2 as published) was most likely recorded after a battery pull, not only the power switch (not logged), so it does not contradict this |
| Battery pull | Everything back to stock, header height included. Tested with M19: after a fresh apply (open-gate clip 3840 × 2560 in stream and headers), battery out for 10 seconds, then `check_readonly`: every coprocessor site, the four libmpr.so rows and all 101 av-cam.bin sites stock, VERDICT READY. The next XAVC HS 4K 24p clip was a plain 3840 × 2160 file with 3840 × 2160 headers |

**Known issues (reported on [issue #1](https://github.com/ArcaneLantern/zve1-open-gate-test/issues/1); this change does not touch them):**

- **60p:** the live view is garbage, and starting a recording crashes the camera (seen again with this version). Pressing record at 4K 59.94p also crashed and restarted the camera in the mixed state after a power switch; after that restart C2 did Step zoom again and 4K clips (60p and 24p) were plain 3840 × 2160 files. Stay at 24p.
- **Live view after the apply:** sometimes a purple cast with a garbled strip at the bottom when movie mode is entered; some applies come up clean. Starting a recording fixes it, and it stays fixed. Going from playback to live view, or from photo to video, gives a brief purple flash about half the time.
- **Focus / tracking frame:** works, but looks stretched vertically (the 16:9 frame geometry scaled to 3:2). Cosmetic.

**Not tested yet:** `open_gate_putback`, or a second `open_gate_apply`, after a power switch; open gate in XAVC S 4K (with or without the header height); `--no-meta`; `open_gate_apply_no_screen` with the header step; in-camera playback of a clip with the new headers; Proxy Recording (the A7 IV kit says to turn it off; do so here too); 25p; Gyroflow and Catalyst Browse with these files. The two header instructions are the MP4 writer's only 3840-wide cases (one for AVC, one for HEVC), not one per record setting; two of the writer's cases share each instruction, and which record settings use the second ones (for example an AVC intra setting) has not been checked.

**What the A7S III showed, which may or may not happen here:**

- The live view was glitchy (purple, lower part black) whenever movie mode was entered from stills. Starting and stopping a short recording fixed it until the next visit to stills. The recorded file was always right.
- 60p distorted the picture and crashed the camera while the patch was applied.
- The power switch removed the patch.

| Launcher (`windows/` `.cmd`, `macos/` `.command`) | What it does | Writes to the camera? |
|---|---|---|
| `check_readonly` | Confirms the camera runs the 2.02 software the port was made from, and reads what every patch site holds. Verdict READY / NOT READY | No |
| `dump_info` | The same, plus facts for the port: the camera's logs, sensor register state, internal tables, the display tables | No |
| `open_gate_apply` | Applies the state in six steps (the raw write buffer, open gate with the MP4 header height, the screen at 3:2, the C2 preview), then one read-only session. `--no-meta`: without the header height | **Yes: memory only** |
| `open_gate_apply_no_screen` | Only the four open-gate steps (the raw write buffer and the three open-gate steps, with the MP4 header height; `--no-meta` as above) | **Yes: memory only** |
| `open_gate_test_real_rows` | **New, not run.** The raw write buffer, the new sensor step (`H5`), the default output size and encoder steps: a 3840 × 2560 file from 4224 × 2816 real pixels, plus the screen steps | **Yes: memory only** |
| `open_gate_apply_4224x2816` | **New, not run.** The 4224 × 2816 state in seven steps: the raw write buffer, output planes, sensor side, output size, encoder side (MP4 headers 4224 × 2816), the screen at 3:2, the C2 preview | **Yes: memory only** |
| `open_gate_apply_4224x2816_300mbps` | The same with the 100M record settings at 300 Mbps (`R19`) | **Yes: memory only** |
| `open_gate_apply_4224x2816_no_meta` | The same as the second, MP4 headers left at 3840 × 2160 (`J19`) | **Yes: memory only** |
| `open_gate_putback_4224x2816`, `..._300mbps`, `open_gate_test_real_rows_putback` | Put the matching state back | Yes: memory only |
| `open_gate_putback` | Puts the six steps back, the MP4 header height included (also after an apply with `--no-meta`) | Yes: memory only |
| `screen_putback` | Puts the two screen steps back | Yes: memory only |

Nothing in this kit writes to the camera's firmware or to its settings.

## Before you start

1. The camera's menu must show **Ver. 2.02** (Setup, Setup Option, Version). On any other version, stop and tell us the version.
2. **USB Connection Mode: Mass Storage.** If asked on connection, choose **Image Transfer (MSC)**.
3. A charged battery. Do not record or play back while a step runs.
4. The apply runs the read-only check first, in the same USB connection, and writes nothing unless it says READY. (`check_readonly` alone still works; with `--replug`, the old way, the apply needs a saved check that said READY.)

## Windows, once

1. Install Python 3.10 or later from python.org (with the "py launcher").
2. Run `windows/setup.cmd`.
3. Install the libusb-win32 driver for the camera with [Zadig](https://zadig.akeo.ie): Options, List All Devices, pick the camera, choose libusb-win32, Replace Driver. The first run switches the camera to service mode, where it shows up as a new device (054C:0336): install the driver for that one too, then run the step again.

## macOS, once

1. Python 3.9 or later: the one macOS offers with the Xcode Command Line Tools (run `xcode-select --install` in Terminal) works, or install it from python.org.
2. Double-click `macos/setup.command`. No Homebrew and no driver are needed.
3. Use the `.command` launchers in `macos/`, which match the Windows ones.

Each live run asks for your Mac password. macOS keeps its own driver on the camera's USB connection, and only an administrator can hand the camera over to the script. The script unmounts the camera's memory card first and does not erase anything on it.

If macOS refuses to open a .command file, open System Settings > Privacy & Security and click "Open Anyway". Or, in Terminal, type `bash` and a space, drag the file in, and press Return.

## Android

`android/ZVE1-OpenGate.apk` runs the same files from a phone connected by USB-C (or an OTG adapter). Only the USB access, the dialogs and the folder for the results are the phone's.

1. Install the APK (allow installing from unknown sources). Set the camera's **USB Power Supply to Off**, or it charges from the phone.
2. Press **Apply to camera** (app 0.4: the read-only check runs first in the same USB connection; "Replug between steps" is the old way, "Movie check after apply" adds the closing read-only session). The app carries the tools as published here, the MP4 header height included (app 0.3, 2026-11-28; 0.2 was built before the header height). The "Screen steps" box chooses between six steps (ticked) and four.
3. When Android asks to open *ZV-E1 Open Gate* for the camera, tick **Always**. It asks twice: once for Mass Storage, once for service mode.
4. When the log says **unplug and plug in again**, do that with the phone cable. Never switch the camera off.
5. Afterwards, press **Export logs**. It writes a zip to `Download/ZVE1-OpenGate/`: send that zip back.

**App 0.3 (2026-11-28):** a list under the boxes chooses the state that **2. Apply to camera**, **Put back** and **Dry run** work on: 3840 × 2560 (the default), 4224 × 2816, 4224 × 2816 at 300 Mbps, or the real-rows test. The three new ones have not run on a camera. Use **Put back** with the same choice the apply was made with.

**Self-test** and **Dry run** need no camera.

### One step: everything in one USB connection

Since 2026-11-29 every step goes to the camera in **one** USB connection: no unplugging and replugging between steps, and much faster. The apply starts that connection with the read-only check: nothing is written unless it says READY, so `check_readonly` beforehand is no longer needed (it still works on its own). The steps and their checks are the same as before; the session stops at the first step that does not complete. Before anything is sent, the whole plan runs once on the simulated camera.

Several steps in one connection have worked on an A7 IV and on an FX2, but this kit's build of it has not run on a ZV-E1 yet. If your camera stops at step 2 with "no result was read", pull the battery for 10 seconds and apply again the old way: `--replug` on the command line, or the "Replug between steps" box in the app and the desktop window. Where the steps below say to unplug and replug between steps, that is now only with `--replug`.

**Movie check after apply** (`--movie-check`, OFF by default on this camera): after the apply, one more session that only reads, taken in movie mode after an unplug and replug. On the A7S III it corrected a glitchy live view after the apply; whether the ZV-E1 needs it is not known, so it is off unless you ask for it (step 6 below). `--no-movie-check` leaves it out.

### Desktop window (Windows and macOS)

A window with this kit's write launchers and their options as buttons and boxes: `windows/open_gate_window.cmd` or `macos/open_gate_window.command`, after the setup script. It runs the same script as the launchers, and shows the command line it runs. The firmware version and YES questions come up as dialogs. On a Mac it asks for your password for the apply, as the .command launchers do. **Self-test** and **Dry run** send nothing. See `desktop/README.md`, which also explains how to build a packaged app.

## Running it

1. In the menu, set File Format XAVC S 4K (or XAVC HS 4K) and 24p. APS-C/Super 35 off, S&Q off, Proxy Recording off.
2. Pull the battery for 10 seconds, put it back, and switch on, in **stills** mode. **Do not go into movie mode yet**: step 1 refuses if a movie buffer has been opened since the camera was switched on.
3. Connect USB. (`check_readonly` on its own is optional now: the apply makes the same check first.)
4. Run `open_gate_apply`. It asks for the firmware version and a typed YES. It runs the read-only check and six steps in one USB connection; it stops at the check if that does not say READY.
5. **Do not switch the camera off and do not pull the battery** until it says it is finished. (With `--replug`, the old way, it asks you to unplug and replug the USB cable between steps.)
6. With `--movie-check` (or the box in the app and the window) it then asks for one more session, which only reads: **unplug**, press the Still/Movie/S&Q button until the camera is in **movie** mode, look at the rear screen for five seconds, then **plug in again** (still in movie mode). The script runs the read-only dump itself.
7. When it says so, unplug. Record 20 to 30 seconds, stop, and play the clip back.
8. To return to stock, pull the battery for 10 seconds, or run `open_gate_putback` with the preview at 3:2.

**While it is applied:** use only XAVC HS 4K or XAVC S 4K at 24p. Other formats, frame rates, S&Q and APS-C/Super 35 are likely to fail or hang. 60p crashed the camera when a recording started.

**After switching off and on with the power switch:** the camera can be left in a mixed state, sensor side stock and encoder side (with the header height) still at 2560. In that state a 4K clip came out as a 3840 × 2560 file with the 16:9 picture letterboxed, and 60p crashed the camera. Pull the battery for 10 seconds before recording normal 4K again (`open_gate_putback` clears the encoder side in the same power-on; after a power switch it has not been tried). To shoot open gate again, pull the battery and run `open_gate_apply` again from stills mode.

## Please send back

- The zipped `windows/camera_private` folder, or the phone's export zip.
- What the screen showed between the unplug and the replug of step 6, and after it.
- The clip's size and frame rate (3840 × 2560, 23.976?), and whether the picture shows the whole sensor height (compare with a photo).
- What each C2 press shows, and whether the focus frames sit on the picture.
- Whether the live view is glitchy when you go from stills to movie, and whether a short recording fixes it.
- **One check after a power-off:** switch off and on with the power switch (no battery pull), stills mode, run `check_readonly`, and include that folder. On a ZV-E1 the check after a power switch read the coprocessor sites as stock and the encoder sites as applied.

**If the camera misbehaves** (grey lines, flicker, restart, freeze, recording that stops by itself), and it still responds: don't pull the battery yet. Switch to stills, connect USB, run `dump_info`, send the folder, and then pull the battery. If it does not respond, just pull the battery.

## If something stops

Every stop prints a reason, and says either "Nothing was sent" or what was sent. Please send that text.

- *the camera is in service mode but that device has no libusb driver yet*: this is expected on the first Windows run. Do the Zadig step for the new device and run again.
- *DeviceInfo.xml is not the file of the 2.02 update*: the camera has other firmware. Nothing further is sent.
- *VERDICT NOT READY*: something on the camera is not as the 2.02 files predict. Send the folder; the apply will not start.
- *STOPPED at step 1 (L13): nothing was written*: most likely the camera has been in movie mode since it was switched on. Pull the battery for 10 seconds, switch on in stills mode, and run the apply again.
- *the newest saved read-only check ... does not say READY*: a check from the first version of the kit does not count. Run `check_readonly` again.

## What is in here

- `windows/`: the launchers, `setup.cmd`, and `tools/` (the scripts, the pinned program files and their source, the patch designs, and in `tools/modding/zve1` the builders and the C2 routine's source). `ogfile2560_hs_s_zv_v2` is the encoder design with the MP4 header height (steps M19 / M20); `ogfile2560_hs_s_zv_v1` without it (L19 / L20, `--no-meta`).
- `macos/`: `setup.command` and the `.command` launchers; they run `windows/tools`.
- `android/ZVE1-OpenGate.apk`: the phone app, carrying `windows/tools` as published here.
- `desktop/`: the desktop window (`open_gate_window.py`; `kit_options.json` lists this kit's launchers and options; `desktop/README.md`); `windows/open_gate_window.cmd` and `macos/open_gate_window.command` start it.
- `PORT_NOTES.md`: how the A7S III kit maps onto the ZV-E1, what is the same, what differs, and what is guessed.

Built on [Sony-PMCA-RE](https://github.com/ma1co/Sony-PMCA-RE) (vendored under `windows/tools/third_party`, MIT licence).

## Optional: Third-Party E-Mount Lens Filter Bypass (`lensaf_zv_v1`)

> **OFFLINE-EMULATED ONLY — not yet tested on physical hardware.**

Optional, strictly RAM-only coprocessor step (`readcheck.c` LEVEL 16 apply / LEVEL 17 put back) that makes `cp_Mount_IsModelIdFiltered` always return `0` (ZV-E1 2.02, site `0xa7ae44` (getter `0xa7ae3e+6`), `a5100078` -> `a5100020`, 12 callers). Zero flash writes; cleared on battery pull / cold boot. See [`contrib/zve1/lensaf/README.md`](contrib/zve1/lensaf/README.md).
