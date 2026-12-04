# ZV-E1 open gate: test kit (firmware 2.02)

> **Kits before 1.0: if you ever used the noise reduction off option, clear one setting the camera saved.** Taking the battery out does not undo it. See [The saved noise reduction setting](#the-saved-noise-reduction-setting-clear-it-once-kit-10).
>
> **Kits before 1.1: if you ever ran `burst80_apply`, run `burst80_putback` once.** Taking the battery out may not undo that step either. See [The saved burst interval](#the-saved-burst-interval-clear-it-once-kit-11).

<p><b>Second version, run on one ZV-E1 (firmware 2.02, 2026-11-24): it records 3840 × 2560 at 24p in XAVC HS 4K.</b> See <a href="#tested-on-a-zv-e1">Tested on a ZV-E1</a> for what worked and what did not. This is the A7S III open-gate kit, which works on an A7S III, rebuilt for the ZV-E1 from the ZV-E1's own firmware. The first version was run once (2026-11-23): every step applied, then the camera restarted itself when movie mode started. The cause has been found and fixed (see <a href="#what-changed-after-the-first-test">What changed after the first test</a>). All patches the kit applies go to RAM only, and a battery pull removes them (each run also temporarily writes and removes its helper library on the service partition; see <a href="#what-the-read-only-check-touches">What the read-only check touches</a>).</p>

The kit records a true 3840 × 2560 (3:2) file of the whole sensor area in XAVC HS 4K and XAVC S 4K at 23.98p. It also shows the live view at 3:2 on the rear screen and adds an anamorphic preview on the C2 key.

**New (2026-11-29): a 4224 × 2816 state, the sensor pixel for pixel. Recorded clean on a PAL ZV-E1 (XAVC S 4K 25p, 300 Mbps setting, SteadyShot Off, Standard, Active and Dynamic Active); NOT RUN ON AN NTSC CAMERA YET.** The ZV-E1's sensor gives 4240 × 2832. The default state above squeezes those rows into 2,392 and makes a 3840 × 2560 file from them. The new state keeps the pixels: the file is the central **4224 × 2816** of the sensor at scale 1 (8 columns and 8 rows are left out at each edge), 4:2:2 10-bit. Recorded in XAVC S 4K (H.264); XAVC HS 4K was not tried with it. It is the A7S III kit's new state, rebuilt from the ZV-E1's own files.

- **PAL cameras: use the `..._pal25` launchers.** A PAL camera has no 4K 24p: its 4K is 25p, which is another drive mode (`0x820`; per the PAL contrib's notes SteadyShot Active is `0x2820`) than the 24p mode (`0x8c0`) the NTSC steps patch, and its stored records hold the 50 Hz table. `open_gate_apply_4224x2816_pal25_300mbps` (and `..._pal25`, `open_gate_test_real_rows_pal25`, and `open_gate_apply_pal25` for the default 3840 × 2560 state) are the PAL versions; the NTSC ones refuse a PAL camera and write nothing. Switching the camera between NTSC and PAL may ask to format the card; the kit never needs it, so do not switch. They are made for XAVC S 4K 25p; set that File Format and frame rate before recording (S-I and 50p are not covered).
- **Tested (one PAL ZV-E1, 2026-11-29):** apply, record, put back (no battery pull; camera in stills mode, preview at 3:2), apply again, record. Every frame of every clip decoded clean: Active 336 frames, Dynamic Active 288, Standard 276, Off 1,524 (60 s, no dropped frames), and a clip after the re-apply 408. File size over duration was 280 to 320 Mbps on the 100M settings with `--rate300`. A SteadyShot setting does not need another launcher.
- **In-camera playback of the 4224 × 2816 clips does not work; do not try it more than once.** On a PAL ZV-E1 the camera shows "nicht darstellbar" (unable to display) and does not crash; one earlier attempt hung it (a battery pull cleared it), most likely a repeat after the refusal. Two layers were seen: the camera first checks the width the MP4 header declares, and refuses anything wider than 4096 (tested with the header of an ordinary 3840 × 2160 clip rewritten to 4224 × 2160: refused; 4096 × 2160 and 3840 × 2816: played; the height is not limited), and a real 4224 × 2816 stream under a 3840 × 2560 header starts "playing" but the picture never updates. Copy the clip off the card and use a computer. **3840 × 2560 clips (the default state and `realrows`) play fine on the camera**, including one with motion. Shoot 4K only: the output-planes step (`N16`) is made for 4K.
- **What it took (the symptoms in issue [#13](https://github.com/ArcaneLantern/zve1-open-gate-test/issues/13): black or frozen picture on entering Movie mode; the cause below is what was found on the PAL camera, not confirmed on the reporters' NTSC cameras):** the output planes step as first published (`D16`) also enlarged the HD layout's plane, which put that layout 884,736 bytes over its parent block and made the picture black as soon as Movie mode started. Without that word one frame in nine had its last rows wrong: the camera writes a plane from its start address at 1.25 bytes per pixel (14,868,480 bytes for 4224 × 2816), and the HD layout's plane sits at the end of its block with only 14,057,472 bytes before the block ends, so rows 2662 to 2815 ran into the next block. `N16` turns one never-used slot in front of that plane into a spacer, so the plane has 17.4 MB of room. `contrib/zv-e1/pal4224/verify_libs.py` runs every pinned library on a model of the camera's RAM (built from your own read-only dump) and shows each earlier failure from the geometry.
- **Check your own clips:** `contrib/zv-e1/pal4224/check_clip_bands.py CLIP.MP4` decodes every frame and reports a noisy band (needs `pip install av numpy`). A clip header saying 4224 × 2816 proves nothing about the picture.
- **Why not 4240 × 2832:** the camera's second scaler works in two units, and each needs a width that is a multiple of 32. Its own planning code refuses a 4240-wide picture with one, two and four units; 4224 is the widest it takes from this sensor. With 2,832 rows the picture could not be cut at scale exactly 1 either; with 2,816 it can.
- **Steps:** the raw write buffer (`L13`), the output planes (`N16`), the sensor side with the first stage passed one to one (`H5`, NTSC; `A5`, PAL, which also covers the Active mode), the output size 4224 × 2816 (`K16`) and the encoder on both of its cores with Level 6 (`K19`; `R19` for 300 Mbps). `--active` on the NTSC launchers uses `B5`, which also covers the NTSC Active mode `0x28c0` (not run on a camera).
- **Two ways to test, smallest first:** `open_gate_test_real_rows` (PAL: `..._pal25`) applies only the new first-scaler step with the proven 3840 × 2560 output: the file is 3840 × 2560, made from 4224 × 2816 real pixels. `open_gate_apply_4224x2816` is the whole state. `..._300mbps` records the 100M settings at 300 Mbps (V60 / V90 card); `..._no_meta` leaves the MP4 headers at 3840 × 2160.
- The states share memory sites. Put one back, or pull the battery for 10 seconds, before applying another; a step that meets another state's bytes writes nothing and says so. After the power switch (no battery pull) the encoder side stays applied, as in the default state: battery out for 10 seconds before recording or applying.

**MP4 headers (since 2026-11-24): no remux needed.** The encoder step now also sets the height in the MP4 headers (tkhd, the stsd entry and Sony's PROF box) to 2560, as `ogfile2560_hs_s_v2` does on the A7 IV, so the file says 3840 × 2560 as it comes off the card and editors show it at 3:2. Sony's own XML (the `M01.XML` file next to the clip, and the XML inside the clip) still says 3840 × 2160, 16:9 (`HEVC_3840_2160`); Catalyst Browse and Gyroflow read that. `--no-meta` gives the earlier encoder step, with 3840 × 2160 in the headers.

**The power switch is not a full reset on this body.** After switching off for a few seconds and on again (battery in), `check_readonly` read every coprocessor site as stock (sensor, output size, screen, raw write buffer) but the encoder side as still applied (all 101 av-cam.bin sites and the four libmpr.so rows; the v2 check used in that session did not read the two header instructions). A 4K 24p clip recorded in that state was a 3840 × 2560 file with the 16:9 picture in the middle and exactly 200 black rows above and below; its headers said 3840 × 2560, which matches the stream. That is one clip, so take it as what was seen, not as a rule. `open_gate_putback` (in the same power-on) or a battery pull clears the encoder side; see below. `check_readonly` and `dump_info` name this mixed state (kit 1.2).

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
- **4224 × 2816 state, in-camera playback:** "nicht darstellbar", no crash (see the first bullet of this section); the clip decodes on a computer. 3840 × 2560 clips play on the camera.
- **4224 × 2816 state, what was and was not tried (one PAL ZV-E1):** stills mode and the live view after the apply work; 25p only (50p, 60p, and the 4K 24p of an NTSC camera are not covered by the PAL steps); HD movie and S&Q were not tried and the HD layout's plane is not used while it is applied (`N16`); the longest take was 60 s (heat and long takes are untested); the Windows launchers were written like the macOS ones but not run.

**Not tested yet:** `open_gate_putback`, or a second `open_gate_apply`, after a power switch; open gate in XAVC S 4K (with or without the header height); `--no-meta`; `open_gate_apply_no_screen` with the header step; in-camera playback of a clip with the new headers; Proxy Recording (the A7 IV kit says to turn it off; do so here too); 25p; Gyroflow and Catalyst Browse with these files. The two header instructions are the MP4 writer's only 3840-wide cases (one for AVC, one for HEVC), not one per record setting; two of the writer's cases share each instruction, and which record settings use the second ones (for example an AVC intra setting) has not been checked.

**What the A7S III showed, which may or may not happen here:**

- The live view was glitchy (purple, lower part black) whenever movie mode was entered from stills. Starting and stopping a short recording fixed it until the next visit to stills. The recorded file was always right.
- 60p distorted the picture and crashed the camera while the patch was applied.
- The power switch removed the patch.

| Launcher (`windows/` `.cmd`, `macos/` `.command`) | What it does | Writes to the camera? |
|---|---|---|
| `check_readonly` | Confirms the camera runs the 2.02 software the port was made from, and reads what every patch site holds. Verdict READY / NOT READY. Its last lines, **WHAT THIS SAYS**, say whether the open gate is in place (kit 1.2) | Temporary helper only (no memory/settings) |
| `dump_info` | Its last lines, **WHAT THIS SAYS**, say whether the steps are still in place or the camera restarted by itself (kit 1.2). The same as the check, plus facts for the port: the camera's logs, sensor register state, internal tables, the display tables | Temporary helper only (no memory/settings) |
| `open_gate_apply` | Applies the state in six steps (the raw write buffer, open gate with the MP4 header height, the screen at 3:2, the C2 preview), then one read-only session. `--no-meta`: without the header height | **Yes: memory only** |
| `open_gate_apply_no_screen` | Only the four open-gate steps (the raw write buffer and the three open-gate steps, with the MP4 header height; `--no-meta` as above) | **Yes: memory only** |
| `open_gate_test_real_rows` | **NTSC: not run on an NTSC camera.** The raw write buffer, the new sensor step (`H5`), the default output size and encoder steps: a 3840 × 2560 file from 4224 × 2816 real pixels, plus the screen steps | **Yes: memory only** |
| `open_gate_apply_4224x2816` | **NTSC: not run on an NTSC camera.** The 4224 × 2816 state in seven steps: the raw write buffer, output planes (`N16`), sensor side, output size, encoder side (MP4 headers 4224 × 2816), the screen at 3:2, the C2 preview. `--active`: the sensor step also covers SteadyShot Active | **Yes: memory only** |
| `open_gate_apply_4224x2816_300mbps` | The same with the 100M record settings at 300 Mbps (`R19`) | **Yes: memory only** |
| `open_gate_apply_4224x2816_no_meta` | The same as the second, MP4 headers left at 3840 × 2160 (`J19`) | **Yes: memory only** |
| `open_gate_putback_4224x2816`, `..._300mbps`, `open_gate_test_real_rows_putback` | Put the matching state back | Yes: memory only |
| `open_gate_apply_4224x2816_pal25_300mbps` | **PAL cameras: the one to use.** The 4224 × 2816 state in 4K 25p at 300 Mbps (V60 / V90 card), for SteadyShot Off, Standard, Active and Dynamic Active. Tested on a PAL ZV-E1 | **Yes: memory only** |
| `open_gate_apply_4224x2816_pal25` | The same with the standard record settings (`K19`) | **Yes: memory only** |
| `open_gate_test_real_rows_pal25` | PAL: only the new sensor side into the proven 3840 × 2560 file (4224 × 2816 real rows scaled to 3840 × 2560). Tested | **Yes: memory only** |
| `open_gate_putback_4224x2816_pal25_300mbps`, `..._pal25`, `open_gate_test_real_rows_pal25_putback` | Put the matching PAL state back (preview at 3:2, camera in stills mode). Tested: the camera is then at stock without a battery pull | Yes: memory only |
| `open_gate_apply_pal25` | **PAL cameras: the default 3840 × 2560 state** (the PAL counterpart of `open_gate_apply`): the sensor step `P5` is the PAL design contributed in `contrib/zv-e1/pal25`, re-verified offline by this kit. Recorded a clean 3840 × 2560 clip on a PAL ZV-E1 (62.9 s, every frame decoded). SteadyShot Off or Standard; with `--active` (`X5`) also Active and Dynamic Active, which use another drive mode (`0x2820`). Active: a 61.9 s clip decoded clean | **Yes: memory only** |
| `open_gate_putback_pal25` | Puts that state back (preview at 3:2, camera in stills mode; add `--active` if it was applied with it). Tested: stock again without a battery pull | Yes: memory only |
| `hevc25_apply` | **PAL cameras, optional, contributed:** the menu entry XAVC S 4K 25p 100M 4:2:0 8-bit records HEVC 4:2:0 10-bit (`contrib/zv-e1/hevc25`; it ran once on one PAL ZV-E1). Libmpr.so only, independent of the open-gate states: to combine, add `--hevc` to an apply (and to its put back) | **Yes: memory only** |
| `hevc25_putback` | Puts the HEVC step back | Yes: memory only |
| `burst80_apply` | **Stills, optional, contributed:** RAW continuous shooting at an 80 ms interval for Hi+ instead of 100 ms (`contrib/zv-e1/burst`; one PAL ZV-E1 measured 12.49 fps over 42 shots with the step of kits before 1.1). Since kit 1.1: six pointers in the coprocessor's RAM, no longer the table that the camera saves; same effect, **emulated only**. Independent of the open-gate states. Long bursts, heat, AF and image quality not tested | **Yes: memory only** |
| `burst80_putback` | Puts the burst interval back, also the one that kits before 1.1 wrote. Run it once if you ever used that step: see [The saved burst interval](#the-saved-burst-interval-clear-it-once-kit-11) | Yes: memory, and (for a camera that had the earlier step) a table the camera saves |
| `dsqmenu_apply` | **Optional, new:** the menu item *De-Squeeze Display* in Display Option, stills and movie, with nine ratio choices (3:2, 2:1, 2.25:1, 2.39:1, 2.55:1 and, for a lens turned 90 degrees, 1.33x / 1.5x / 1.6x / 1.7x), which reframes the preview and can sit on a custom key (`contrib/zv-e1/dsq`). Apply an open-gate state first: its screen step is what the movie lines need. Sony's own De-Squeeze setting is never touched. Tested on one ZV-E1, set to PAL and then to NTSC: all nine choices work in stills and movie, on a custom key, and the put back leaves stock | **Yes: memory only** |
| `dsqmenu_putback` | Puts the menu rows back (the small code block stays mapped until a cold boot; nothing runs in it). Tested: the item is gone, the custom key does nothing, and the step's own check reads stock again | Yes: memory only |
| `--si` (option of `open_gate_apply`, `open_gate_apply_pal25` and the real-rows tests; also of their put back) | **Optional, new:** adds the step `I19`, so the menu entry XAVC S-I 4K (4:2:2 10-bit, All-Intra) records 3840 × 2560 (`contrib/zv-e1/xavcsi`; ported from the FX3 kit). Tested on one ZV-E1, on PAL 25p and NTSC 24p: every frame decoded, about 230 Mbps. The tests used a V60 card with the card-speed check taken off separately; the camera asks a V90 card for S-I 4K and that was not tried. Never use S-I at 50p or 60p | **Yes: memory only** |
| `open_gate_putback` | Puts the six steps back, the MP4 header height included (also after an apply with `--no-meta`) | Yes: memory only |
| `screen_putback` | Puts the two screen steps back | Yes: memory only |

Nothing in this kit writes to the camera's firmware or changes a setting that the camera saves. Earlier kits did, in two steps: see [The saved noise reduction setting](#the-saved-noise-reduction-setting-clear-it-once-kit-10) (kits before 1.0) and [The saved burst interval](#the-saved-burst-interval-clear-it-once-kit-11) (kits before 1.1). The put backs for those two write the camera's own values back.

### What the read-only check touches

`check_readonly` and `dump_info` do not modify camera settings, firmware files, or running camera memory, but they are not zero-write on the camera's internal service storage:

- **What only reads runtime state:** the helper library (`libJit_zv_check.so` / `libJit_zv_dump.so`, built from `windows/tools/camera_tests/CT6_memory_read_check/helper_zv/zvread.c`) reads `/proc` files (`/proc/version`, `/proc/cmdline`, `/proc/iomem`, `/proc/mounts`, `/proc/modules`, `/proc/meminfo`, `/proc/self/status`, `/proc/self/maps`; `dump_info` also reads `/sys/module/liro/parameters` and `/log`), mapped process libraries such as `libmpr.so`, coprocessor memory via read-only DMA transfer (`sen_dma_transfer` direction `0`), and the kernel's copy of `av-cam.bin` through `/dev/mem` opened read-only. It contains no memory or firmware writes, and writes its report only to `/tmp_wbshd/readcheck_result.txt` on the RAM disk (cleared by a cold boot / battery pull).
- **Temporary helper file on internal flash:** every session (`check_readonly`, `dump_info`, and each apply/putback step) uploads its pinned helper library as `/tmp/jiritsu/libJit.so` to the service partition (`/dev/nflasha6`, mounted `sync,dirsync`) so the camera loads it once, then deletes it (`FILE_DELETE2`) and reads the path back (`GET_FILE2`) to confirm removal in the same session.
- **Lazy `/tmp/jiritsu` mount directory on units without it (`0x10000004`):** on units where `/tmp/jiritsu` does not exist at boot (`/tmp` is persistent flash `/dev/nflasha10`), the first read of `DeviceInfo.xml` returns `0x10000004`. The kit then sends `JIRITSU_MOUNT` (`00 00`) once to create `/tmp/jiritsu` and mount `/dev/nflasha6`, retries `DeviceInfo.xml`, and sends `JIRITSU_MOUNT` (`00 01`) during session cleanup (`finally`) to unmount and remove `/tmp/jiritsu`. Units that already have `/tmp/jiritsu` receive zero `JIRITSU_MOUNT` packets.
- **If interrupted before cleanup:** if USB drops or power is lost between uploading `/tmp/jiritsu/libJit.so` and deleting it, `libJit.so` stays on `/dev/nflasha6` across a battery pull (it is not executed automatically on boot; the next kit run removes it first if its SHA-256 matches a known kit library, or stops without overwriting if it is unrecognized, and `--remove-only` removes a known library explicitly). If the lazy `JIRITSU_MOUNT` fallback ran and unmount fails or the connection drops before `JIRITSU_MOUNT` (`00 01`) finishes, `/tmp/jiritsu` may remain on `/tmp` (`/dev/nflasha10`), which behaves like a unit that already had the folder. The RAM-disk result `/tmp_wbshd/readcheck_result.txt` disappears on a cold boot.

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

**App 0.7 (2026-11-29): pull request 16.** The app carries the kit as merged (#16): the 4224 × 2816 choices use the fixed output-planes step `N16` (the fix for the frozen or black movie mode of #13), and the state list has four PAL choices for a camera set to PAL (4K 25p): *PAL camera: 3840 × 2560*, *PAL camera: 4224 × 2816*, the same *at 300 Mbps*, and the *real-rows test*. Use the PAL choices only on a camera set to PAL, and the others only on an NTSC one; on a camera of the other system the sensor step refuses and writes nothing, but the steps before it (the raw write buffer, and for 4224 × 2816 the planes) are already applied: put back with the matching choice, or pull the battery for 10 seconds. The SteadyShot Active forms (`--active`) are on the PC only. Not run on a phone yet.

**App 0.6 (2026-11-29): USB fix.** The app now sends every USB write to the camera in pieces of 16 KB, as a PC does. Before, a phone often failed to send the larger programs (about 50 KB) in one go: the run stopped with "The write got no answer" and the camera dropped off USB (seen on an A7S III tester's phone). The camera receives exactly the same data, and the kit's files are unchanged. Not run on a phone yet.

**App 0.5 (2026-11-29): new screen.** It scrolls at any text size, with *Setup* and *Log* tabs; *Self-test*, *Dry run*, *USB devices* and *Export logs* are under *Tools*; a run shows its last line, whether the camera is on USB and then the result in a bar at the bottom, and *Share zip* sends the exported logs from the phone. The buttons run the same steps as before.

`android/ZVE1-OpenGate.apk` runs the same files from a phone connected by USB-C (or an OTG adapter). Only the USB access, the dialogs and the folder for the results are the phone's.

1. Install the APK (allow installing from unknown sources). Set the camera's **USB Power Supply to Off**, or it charges from the phone.
2. Press **Apply to camera** (app 0.4: the read-only check runs first in the same USB connection; "Replug between steps" is the old way, "Movie check after apply" adds the closing read-only session). The app carries the tools as they were when it was built, the MP4 header height included (app 0.3, 2026-11-28; 0.2 was built before the header height). The "Screen steps" box chooses between six steps (ticked) and four.
3. When Android asks to open *ZV-E1 Open Gate* for the camera, tick **Always**. It asks twice: once for Mass Storage, once for service mode.
4. When the log says **unplug and plug in again**, do that with the phone cable. Never switch the camera off.
5. Afterwards, press **Export logs**. It writes a zip to `Download/ZVE1-OpenGate/`: send that zip back.

**App 0.3 (2026-11-28):** a list under the boxes chooses the state that **2. Apply to camera**, **Put back** and **Dry run** work on: 3840 × 2560 (the default), 4224 × 2816, 4224 × 2816 at 300 Mbps, or the real-rows test. The three new ones have not run on a camera. Use **Put back** with the same choice the apply was made with.

**Self-test** and **Dry run** need no camera.

### One step: everything in one USB connection

Since 2026-11-29 every step goes to the camera in **one** USB connection: no unplugging and replugging between steps, and much faster. The apply starts that connection with the read-only check: nothing is written unless it says READY, so `check_readonly` beforehand is no longer needed (it still works on its own). The steps and their checks are the same as before; the session stops at the first step that does not complete. DONE holds until the camera restarts ("The steps said DONE", below). Before anything is sent, the whole plan runs once on the simulated camera.

Several steps in one connection have worked on an A7 IV and on an FX2, but this kit's build of it has not run on a ZV-E1 yet. If your camera stops at step 2 with "no result was read", pull the battery for 10 seconds and apply again the old way: `--replug` on the command line, or the "Replug between steps" box in the app and the desktop window. Where the steps below say to unplug and replug between steps, that is now only with `--replug`.

**Movie check after apply** (`--movie-check`, OFF by default on this camera): after the apply, one more session that only reads, taken in movie mode after an unplug and replug. It says whether the steps are still in place. The script counts only a cable that has been out for 8 seconds, because the camera can also leave USB by itself for a moment when a session ends (kits before 1.2 could take that for your unplug and read the camera too early). On the A7S III it also corrected a glitchy live view after the apply; whether the ZV-E1 needs it is not known, so it is off unless you ask for it (step 6 below). `--no-movie-check` leaves it out. Without it, run `dump_info` in movie mode yourself, before you switch the camera off or take the battery out.

### Desktop window (Windows and macOS)

A window with this kit's write launchers and their options as buttons and boxes: `windows/open_gate_window.cmd` or `macos/open_gate_window.command`, after the setup script. It runs the same script as the launchers, and shows the command line it runs. The firmware version and YES questions come up as dialogs. On a Mac it asks for your password for the apply, as the .command launchers do. **Self-test** and **Dry run** send nothing. See `desktop/README.md`, which also explains how to build a packaged app.

## Running it

1. In the menu, set File Format XAVC S 4K (or XAVC HS 4K) and 24p. APS-C/Super 35 off, S&Q off, Proxy Recording off.
2. Pull the battery for 10 seconds, put it back, and switch on, in **stills** mode. **Do not go into movie mode yet**: step 1 refuses if a movie buffer has been opened since the camera was switched on.
3. Connect USB. (`check_readonly` on its own is optional now: the apply makes the same check first.)
4. Run `open_gate_apply`. It asks for the firmware version and a typed YES. It runs the read-only check and six steps in one USB connection; it stops at the check if that does not say READY.
5. **Do not switch the camera off and do not pull the battery** until it says it is finished. (With `--replug`, the old way, it asks you to unplug and replug the USB cable between steps.)
6. With `--movie-check` (or the box in the app and the window) it then asks for one more session, which only reads: **unplug**, press the Still/Movie/S&Q button until the camera is in **movie** mode, look at the rear screen for ten seconds, then **plug in again** (still in movie mode). The script runs the read-only dump itself.
7. When it says so, unplug. Record 20 to 30 seconds, stop, and play the clip back. Then connect USB, still in movie mode, and run `dump_info` before you switch the camera off or take the battery out: its last lines say whether the steps are still in place.
8. To return to stock, pull the battery for 10 seconds, or run `open_gate_putback` with the preview at 3:2.

**While it is applied:** use only XAVC HS 4K or XAVC S 4K at 24p. Other formats, frame rates, S&Q and APS-C/Super 35 are likely to fail or hang. 60p crashed the camera when a recording started. A PAL camera confirmed the same: the PAL states record clean in XAVC S 4K 25p, but the 4224 × 2816 state recorded an empty 64 MiB file in XAVC S-I, and the 3840 × 2560 state rebooted the camera at REC in XAVC S 4K 50p (issue #14). The movie mode can come up with other settings than the ones set before the apply, so **check File Format and frame rate in the movie menu right before pressing REC**.

**After switching off and on with the power switch:** the camera can be left in a mixed state, sensor side stock and encoder side (with the header height) still at 2560. In that state a 4K clip came out as a 3840 × 2560 file with the 16:9 picture letterboxed, and 60p crashed the camera. Pull the battery for 10 seconds before recording normal 4K again (`open_gate_putback` clears the encoder side in the same power-on; after a power switch it has not been tried). To shoot open gate again, pull the battery and run `open_gate_apply` again from stills mode.

## Please send back

- The zipped `windows/camera_private` folder, or the phone's export zip.
- What the screen showed between the unplug and the replug of step 6, and after it.
- The clip's size and frame rate (3840 × 2560, 23.976?), and whether the picture shows the whole sensor height (compare with a photo).
- What each C2 press shows, and whether the focus frames sit on the picture.
- Whether the live view is glitchy when you go from stills to movie, and whether a short recording fixes it.
- **One check after a power-off:** switch off and on with the power switch (no battery pull), stills mode, run `check_readonly`, and include that folder. On a ZV-E1 the check after a power switch read the coprocessor sites as stock and the encoder sites as applied; its last lines name that mixed state (kit 1.2).

**If the camera misbehaves** (grey lines, flicker, restart, freeze, recording that stops by itself), and it still responds: don't switch it off and don't pull the battery yet. Switch to stills, connect USB, run `dump_info`, send the folder, and then pull the battery. If it does not respond, just pull the battery. The last lines of `dump_info` say whether the camera restarted by itself, and which task stopped (kit 1.2). A restart is easy to miss: the screen goes dark for a moment, and the camera is on again.

## The saved noise reduction setting: clear it once (kit 1.0)

**If you ever ran `nr_off_apply` or `nr_off_all_apply` from a kit before 1.0, or ticked "Temporal NR off (3DNR)" in the phone app, do this once:**

1. Take the battery out for 10 seconds, put it back, and switch on in stills mode.
2. Run `windows/clear_temporal_nr_setting.cmd` or `macos/clear_temporal_nr_setting.command`. In the desktop window it is "Clear the saved temporal noise reduction switch". If it says NOTHING TO DO, you are finished.
3. If it wrote the value, the camera still has to save it: unplug USB. Switch to movie mode and leave the live view running for about 20 seconds. Open the menu, change any one setting and change it back. Take one still photo. Then switch the camera off **with the power switch** and wait 10 seconds.
4. To check: take the battery out for 10 seconds, switch on, and run it once more. It must say NOTHING TO DO. If it wrote the value again, the old one had come back: repeat step 3.

**Why.** Those options also switched the camera's temporal noise reduction off, with one byte in a block of settings that the camera saves itself and loads at every start. So **taking the battery out does not undo it**, although earlier kits said it did: the camera may go on recording without temporal noise reduction (more grain, most visible at high ISO).

**What changed in kit 1.0.** This kit no longer sets that byte. The noise reduction option now switches off only the spatial part (and the high-ISO limiter, if you choose it). Those switches lie outside the areas the camera saves: taking the battery out undoes them. The clearing step writes 0 only if the byte reads 1, and nothing in any other case.

**The phone app published so far still has the "Temporal NR off (3DNR)" box.** Leave it off, and use a computer for the clearing: the app does not tell you how to make the camera save it.

The clearing step is **emulated only**: we know of no run on a ZV-E1 yet. If you run it, please tell us what it said the first and the second time.

**The noise reduction launchers since kit 1.0:** `nr_off_apply` switches the spatial noise reduction off in video, `nr_off_all_apply` the high-ISO limiter (LIM28) too, and `nr_off_putback` / `nr_off_all_putback` put them back (and the temporal switch of kits before 1.0).

## The saved burst interval: clear it once (kit 1.1)

**If you ever ran `burst80_apply` from a kit before 1.1, do this once:**

1. Switch on in stills mode and run `windows/burst80_putback.cmd` or `macos/burst80_putback.command`. In the desktop window it is "Put back the RAW burst step". Look at its second step, `T17`: if it says NOTHING TO DO, you are finished.
2. If `T17` says DONE, the camera still has to save the value: unplug USB. Switch to movie mode and leave the live view running for about 20 seconds. Open the menu, change any one setting and change it back. Take one still photo. Then switch the camera off **with the power switch** and wait 10 seconds.
3. To check: take the battery out for 10 seconds, switch on, and run it once more. `T17` must say NOTHING TO DO. If it says DONE again, the old value had come back: repeat step 2.

**Why.** That step wrote the 80 ms into a table that is part of the settings the camera saves itself and loads at every start. So taking the battery out may not undo it, although earlier kits said it did: the camera may go on shooting Hi+ at 80 ms. This was read from the firmware; nobody has checked it on a camera.

**What changed in kit 1.1.** The step no longer touches that table. The camera's burst code finds each interval through a list of pointers in ordinary memory; the new step (`W16`) points the six Hi+ entries at a byte that holds 80. That list is not among the areas the camera saves: taking the battery out undoes the step. The design and the measurements behind it are TaoirTTV's and Maximapple's.

The new step and the put back are **emulated only**: Sony's own interval code gives the same answers with the new step as with the earlier one, for every input we tried. If you run either, please tell us what it said and the frame rate you measured.

**The phone app published so far does not offer the burst step.**

## If something stops

Every stop prints a reason, and says either "Nothing was sent" or what was sent. Please send that text.

- *the camera is in service mode but that device has no libusb driver yet*: this is expected on the first Windows run. Do the Zadig step for the new device and run again.
- *DeviceInfo.xml is not the file of the 2.02 update*: the camera has other firmware. Nothing further is sent.
- *VERDICT NOT READY*: something on the camera is not as the 2.02 files predict. Send the folder; the apply will not start.
- *STOPPED at step 1 (L13): nothing was written*: most likely the camera has been in movie mode since it was switched on. Pull the battery for 10 seconds, switch on in stills mode, and run the apply again.
- *The service partition is not mounted (status 0x10000004 ...)*: on some ZV-E1 units (reported on a camera bought new in March 2025, firmware 2.02) the folder `/tmp/jiritsu` does not exist, because `/tmp` is persistent flash (`/dev/nflasha10`) and nothing at start-up creates it, while `GET_FILE2` tries to mount `/dev/nflasha6` there without creating the folder first. The kit now handles this lazily: if the first read of `DeviceInfo.xml` returns `0x10000004`, it sends `JIRITSU_MOUNT` (`00 00`) once to create `/tmp/jiritsu` and mount it, retries the read, and unmounts (`00 01`, which removes `/tmp/jiritsu` again) when the session ends. Cameras that already have `/tmp/jiritsu` receive zero extra packets. If `JIRITSU_MOUNT` itself fails, the session stops with its status and writes nothing; please send that text. The fix and the reason were found by the author of OpenGate Studio (github.com/jeromykovatana/opengate-studio, issue 2).
- *a libJit.so is already on the service partition*: a previous session broke between upload and delete. Replug, and run the same step with `--remove-only` (if it matches a known kit library, the next kit run also cleans it up automatically).
- *the newest saved read-only check ... does not say READY*: a check from the first version of the kit does not count. Run `check_readonly` again.

### The steps said DONE, but the clip is 3840 × 2160 and `dump_info` reads stock

Both are right. DONE means that every place was written, and read back from the camera, in that USB session. It holds until the camera restarts. A camera that restarts by itself is back at stock: its next clip is an ordinary 3840 × 2160 one, and `dump_info` finds the camera's own values. The restart is easy to miss: the screen goes dark for a moment, and the camera is on again. A tester of our ZV-E10 II kit ran into this ([issue 17](https://github.com/ArcaneLantern/zve10ii-open-gate-test/issues/17) there).

Since kit 1.2 `dump_info` says so itself. Its last lines, **WHAT THIS SAYS**, compare the camera with your newest apply and read the crash record in the camera's own log. The camera keeps that log over a restart. Taking the battery out clears it, and switching the camera off can clear it too. So run `dump_info` **before** you switch the camera off or take the battery out. The Android app does not print these lines yet.

If the crash record names the task `CAM_VD_SEQUENCE` and pc `0x004b2d86`, the restart is the camera's own doing: after 11 frames that did not finish, its software stops on purpose and starts again. The first test of this kit ended that way ([What changed after the first test](#what-changed-after-the-first-test)). [jeromykovatana](https://github.com/jeromykovatana) worked out the same stop on the ZV-E10 II. If yours shows a crash record, please send the folder. `PORT_NOTES.md` has the technical side.

## What is in here

- `windows/`: the launchers, `setup.cmd`, and `tools/` (the scripts, the pinned program files and their source, the patch designs, and in `tools/modding/zve1` the builders and the C2 routine's source). `ogfile2560_hs_s_zv_v2` is the encoder design with the MP4 header height (steps M19 / M20); `ogfile2560_hs_s_zv_v1` without it (L19 / L20, `--no-meta`).
- `macos/`: `setup.command` and the `.command` launchers; they run `windows/tools`.
- `android/ZVE1-OpenGate.apk`: the phone app, carrying `windows/tools` as it was when the app was built.
- `desktop/`: the desktop window (`open_gate_window.py`; `kit_options.json` lists this kit's launchers and options; `desktop/README.md`); `windows/open_gate_window.cmd` and `macos/open_gate_window.command` start it.
- `PORT_NOTES.md`: how the A7S III kit maps onto the ZV-E1, what is the same, what differs, and what is guessed.

Built on [Sony-PMCA-RE](https://github.com/ma1co/Sony-PMCA-RE) (vendored under `windows/tools/third_party`, MIT licence).

## Licence and credit

Copyright (C) 2026 Arcane Lantern — https://github.com/ArcaneLantern

Licensed under the GNU General Public License, version 3 only (GPL-3.0-only), with additional terms under section 7. See [LICENSE](LICENSE) and [NOTICE](NOTICE).

If you use this work, or anything taken from it (code, designs, patch sites and values, helper libraries, findings), including a port to another camera:

- keep the copyright line and the link above, and the LICENSE and NOTICE files;
- credit **Arcane Lantern** with a link to https://github.com/ArcaneLantern, in your source, your README and where your program shows its legal notices;
- mark your changes, and don't present this work, or a work based on it, as your own original work or claim copyright in it;
- keep the licence: a work based on this one stays GPL-3.0-only with the NOTICE terms, so it can't be relicensed (MIT, Apache or closed source);
- don't use the name Arcane Lantern, or our contributors' names, to promote your work or in its name: "based on Arcane Lantern's work" with the link is the credit to give.

Thank you to Maximapple, jeromykovatana, TaoirTTV, itsAllexB and leogenot (macOS layer). Sony-PMCA-RE (MIT, ma1co) is vendored in `windows/tools/third_party`. See NOTICE for every contribution and third-party licence.

Contributors keep the copyright in their own contributions (see NOTICE). Not affiliated with Sony. This kit comes with ABSOLUTELY NO WARRANTY; patching a camera is at your own risk.
