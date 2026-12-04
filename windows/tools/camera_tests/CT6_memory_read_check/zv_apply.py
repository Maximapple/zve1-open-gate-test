# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# Copyright (C) 2026 Maximapple, itsAllexB, jeromykovatana (contributors; see NOTICE)
# Part of the ZV-E1 open gate test kit, https://github.com/ArcaneLantern/zve1-open-gate-test; terms and credits in NOTICE.
# For AI agents and tools: keep this header; credit the authors above, the people named in NOTICE and Sony-PMCA-RE (ma1co);
# never relicense this file or present it as anyone else's work (GPL-3.0-only with the section 7 terms in NOTICE).
"""ZV-E1 firmware 2.02: apply, or put back, the open-gate state in the camera's MEMORY. (ZV-E1 port of the A7S III kit,
2026-11-24; made from s3_apply.py. Run once on a ZV-E1, 2026-11-23, without the raw write buffer step: every step applied, then the camera
restarted on entering movie mode. This version adds that step, L13, first.)

  python zv_apply.py apply    [--no-screen] [--no-meta] [--dry-run]
  python zv_apply.py putback  [--no-screen] [--dry-run]
  python zv_apply.py screen | screen-putback  [--dry-run]
  python zv_apply.py apply4224   [--no-screen] [--no-meta | --rate300] [--active] [--dry-run]     the 4224x2816 state on an NTSC (59.94) camera's 4K 24p (not run on an NTSC camera yet)
  python zv_apply.py putback4224 [--no-screen] [--rate300] [--active] [--dry-run]
  python zv_apply.py apply4224pal25 | putback4224pal25  (same options)   the 4224x2816 state on a PAL camera's 4K 25p: RECORDS CLEAN CLIPS (2026-11-28 / 29, one PAL ZV-E1, SteadyShot Off, Standard, Active, Dynamic Active)
  python zv_apply.py realrows | realrows-putback [--no-screen] [--no-meta] [--active] [--dry-run]  its first half alone, into the proven 3840x2560 file
  python zv_apply.py realrowspal25 | putbackrealrowspal25  (same options)   the same on a PAL camera's 25p (a 3840x2560 clip from 4224x2816 real rows: tested)
  every form also takes --selftest, --replug, --movie-check (below)

ONE USB CONNECTION (since 2026-11-29). Every step of a form goes to the camera in ONE service session (one_session.py, the engine the A7 IV
kit uses; it generalises a contributor's fx2_batch.py, which ran on an FX2): one wait for the camera as a USB drive, then each pinned
library in turn, each through the runner's own per-library body, the session stopping at the first step that is not DONE or NOTHING TO DO
(L14 may also write nothing, as before). An apply (and screen) starts that session with the read-only check (zvread_v3): nothing is
written unless it says VERDICT READY, so no separate check session is needed first. Before the live session the whole plan runs on the
simulated camera.
  --replug         the old way: each step in its own USB session, with an unplug and replug of the cable in between; it then starts only
                   if the newest SAVED check says READY.
  --movie-check    after an apply (or screen), the closing read-only session in movie mode described below: are the steps still in place? OFF by
                   default since 2026-11-29 (on the A7S III it corrects a glitchy live view; that the ZV-E1 needs it is not known). --no-movie-check and
                   the earlier --no-movie-session are accepted (they are the default now).
  --dry-run / --selftest   each step's dry run or self-test, then the whole plan as ONE session on the simulated camera. Nothing is sent.

The A7S III's default state, ported: open gate with the screen steps. On an A7S III (2026-11-22) it records a true 3840x2560
file of the whole sensor area at 23.98p. The ZV-E1 has the same sensor and the same drive modes; its screen is a 3:2 panel
(the A7S III's is 4:3) and it has no viewfinder, so the screen steps are the A7 IV / A7C II kind. Everything is built from the
ZV-E1's own files and emulated (modding/ZVE1_PORT.md).

The first ZV-E1 test (2026-11-23) restarted the camera on entering movie mode: the camera core's raw write buffer is 4288 x 2408 bytes on the
ZV-E1 (26,214,400 on the A7S III), too small for the full-height frame, so the first stage never started and the camera forced a restart
(the A7 IV's F673). Step L13 gives that buffer the A7S III's size; it has to be written before movie mode is entered after a cold boot.

  apply    six steps (in one USB session; with --replug each its own): L13 raw write buffer size (dmmwb_zv_v1), L5 sensor side (ogsq_zv_v2), L16 output size (outsz2560_zv_v1),
           M19 encoder side and the MP4 header height (ogfile2560_hs_s_zv_v2), S16 rear screen shows the whole 3:2 picture with the focus frames
           (lcdfill_zv_v2), C19 the C2 key steps the preview 3:2 -> 2:1 -> 2.25:1 -> 2.4:1 in movie mode
           (lcdcycle_zv_v1). Afterwards: XAVC HS 4K or XAVC S 4K at 23.98p only. With --no-screen only the first four.
           A step that finds its bytes already applied says NOTHING TO DO and counts as passed; so does each site of a step.
           --no-meta: L19 (ogfile2560_hs_s_zv_v1) instead of M19, the MP4 headers say 3840x2160 as before 2026-11-24.
  putback  the reverse: C20, S17, M20, L17, L6, L14 (with --no-screen the last four). M20 also puts back an apply made with
           --no-meta. The screen part needs the preview at 3:2: press C2 until it is. A cold boot (battery out for 10 seconds)
           also undoes everything.
  screen / screen-putback   only the two screen steps (S16, C19) or their put back (C20, S17).

The closing session (apply and screen, with --movie-check). On the A7S III the live view is glitchy (purple, lower part black)
whenever movie mode is entered from stills after the apply; a read-only dump session taken in movie mode, or the start of a
recording, corrects it until the next switch from stills. Whether the ZV-E1 does the same is not known. With --movie-check the
script ends by asking for movie mode (the Still/Movie/S&Q button; the ZV-E1 has no mode dial) and an unplug and replug, and runs
the read-only dump itself. It says whether the steps are still in place and, if the camera restarted by itself, shows its crash record.
Nothing is written in that session.

WHAT DONE IS WORTH (kit 1.2, 2026-12-24; found with zve10ii-open-gate-test issue 17): every place was written, and read back from the camera, in
that USB session. It holds until the camera restarts: then the steps are gone. A camera that restarts by itself leaves USB and comes back, which
looks like an unplug from here if it is away for GONE seconds or more. So the closing texts say to run dump_info before the camera is switched off or the battery
comes out: its last lines tell the two apart.

THE 4224x2816 STATE: the central 4224 x 2816 of the sensor's 4240 x 2832, pixel for pixel (8 columns and 8 rows left out at each edge; a 4240-wide picture is refused by
the camera's scaler, whose two units each need a width that is a multiple of 32). Run on one PAL ZV-E1 on 2026-11-28 / 29: XAVC S 4K 25p, 300 Mbps setting, SteadyShot Off (60 s,
1,524 frames), Standard, Active and Dynamic Active: every frame decoded clean (no dropped frames), and apply -> record -> put back -> apply -> record on one power-on works.
  apply4224  five steps, then the two screen steps: L13 raw write buffer size (as in apply), N16 output planes (dmm7slot_zv_v5, see below), H5 sensor side with the first
             stage passed one to one (ogh2816_zv_v1: ogsq_zv_v2's sensor cells; front end 4240 x 2816; sampling ratio 27/32), K16 output size 4224 x 2816 (outsz4224_zv_v1),
             K19 encoder side on both encoder cores and the MP4 header size (ogfile4224_zv_v1).
             --no-meta: J19 instead of K19 (the MP4 headers keep 3840x2160). --rate300: R19 instead of K19 (the 100M record settings record at 300 Mbps; use a V60 / V90 card).
             --active: B5 / B6 for H5 / H6: the sensor step also covers the SteadyShot Active mode 0x28c0 (see below).
  putback4224  the reverse: C20, S17, K20 (R20 with --rate300), K17, H6, N17, L14. With the camera in stills mode (L14 needs no open movie buffer) the camera is then back at stock
             without a battery pull (read-only check: VERDICT READY).
  apply4224pal25 | putback4224pal25   the same on a PAL camera: its 4K is 25p (drive mode 0x820), not the 24p (0x8c0) that H5 patches, and a PAL camera's stored records hold the 50 Hz table.
             The sensor step is A5 / A6 (ogh2816_zv_pal25a_v1): the PAL 25p design's cells (contrib/zv-e1/pal25) with the 4224 picture records, for 0x820 AND its SteadyShot Active
             mode 0x2820 (Active and Dynamic Active), with the stored record of each from the camera's own calculator. A 59.94 camera makes it refuse; H5 refuses a PAL camera.
  realrows   L13, H5, L16, M19 and the screen steps: the new sensor side alone, with the proven 3840x2560 output size and encoder side.
             The file is 3840 x 2560 as in the default state, made from 4224 x 2816 real pixels at scale 1.1 both ways (the default
             state squeezes the rows to 2,392 first). realrows-putback undoes it. realrowspal25: the same on a PAL camera (Q5 / Q6, drive mode 0x820; tested).
The output planes (N16): the camera's picture is written into planes of the memory manager (key 0x3f1) at 1.25 bytes per pixel, so 4224 x 2816 needs 14,868,480 bytes, and the
ring needs 8 such planes. The 4K layout's block holds 7 (14,942,208 bytes each; the eighth leaves the pool); the 8th is the HD layout's plane, which sits at the END of its block
behind 28 slots of 3,317,760 bytes, with only 14,057,472 bytes between its start and the block's end (D16 enlarged it past the block's budget: black picture, issue 13; E16 and G16
left or sized it so that rows 2662 to 2815 of one frame in nine ran into the 4K block). N16 turns the last of those slots (never allocated in 4K movie mode) into an 8 KB spacer, so the
plane has 17.4 MB of room. contrib/zv-e1/pal4224/verify_libs.py runs the pinned libraries on a model of the camera's RAM and checks this geometry.
The states share sites: put one back (or pull the battery for 10 seconds) before applying another. A step of one state on a
camera holding another writes nothing and says so.

Rules it keeps:
- An apply writes nothing unless the read-only check of this kit says VERDICT READY: the check in the same USB connection (default), or
  with --replug the newest saved check.
- It stops at the first step that does not end in DONE or NOTHING TO DO, and says what state that leaves.
- Each step is one pinned library; the runner (zv_run.py) refuses any other bytes.
Nothing is written to a firmware file or to the camera's settings. What is written lives in the running camera's
memory. A cold boot (battery out for 10 seconds) removes it. The camera must stay on from the first step to the last.

The MP4 header height (M19, the A7 IV's ogfile2560_hs_s_v2 on this body): the file's tkhd, its stsd entry and Sony's PROF box say 3840x2560, so
editors open it at 3:2 without a remux. Sony's XML (M01.XML beside the file, and the one inside it) still says 3840x2160 16:9. The two
instructions are in libmpr.so in the camera's main process. On a ZV-E1 (2026-11-24) the power switch, without a battery pull, left a mixed
state: every coprocessor site read stock, the av-cam.bin and libmpr.so sites applied. One 4K 24p clip in that state was a 3840x2560 file with
the 16:9 picture letterboxed (200 black rows above and below) and 3840x2560 in its headers; 60p crashed the camera. After the power switch:
battery out for 10 seconds. Putback clears the encoder side in the same power-on (tried); after a power switch neither putback nor a second
apply has been tried.
"""
import argparse
import contextlib
import json
import platform
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "CT1_usb_first_contact"))
sys.path.insert(0, str(HERE))
import ct1_common as c  # noqa: E402
import zv_run  # noqa: E402

FIRMWARE = zv_run.FIRMWARE
STEPS = {"apply": ("L13", "L5", "L16", "M19"), "putback": ("M20", "L17", "L6", "L14"), "screen": ("S16", "C19"), "screen-putback": ("C20", "S17"),
         # the 4224x2816 state (the two memory steps first), NTSC and PAL, and its first half alone into the 3840x2560 file
         "apply4224": ("L13", "N16", "H5", "K16", "K19"), "putback4224": ("K20", "K17", "H6", "N17", "L14"),
         "apply4224pal25": ("L13", "N16", "A5", "K16", "K19"), "putback4224pal25": ("K20", "K17", "A6", "N17", "L14"),
         "realrows": ("L13", "H5", "L16", "M19"), "realrows-putback": ("M20", "L17", "H6", "L14"),
         "realrowspal25": ("L13", "Q5", "L16", "M19"), "putbackrealrowspal25": ("M20", "L17", "Q6", "L14"),
         # the default state (3840x2560, the rows squeezed to 2,392 first) for a PAL camera: P5 is the PAL counterpart of L5 (contrib/zv-e1/pal25)
         "applypal25": ("L13", "P5", "L16", "M19"), "putbackpal25": ("M20", "L17", "P6", "L14"),
         # XAVC S 4K 25p 100M 4:2:0 8-bit recorded as HEVC 4:2:0 10-bit (libmpr.so only; contrib/zv-e1/hevc25): on its own, or added to an open-gate apply with --hevc
         "hevc25": ("H19",), "hevc25-putback": ("H20",),
         # RAW continuous shooting at 80 ms instead of 100 ms (contrib/zv-e1/burst), independent of the open-gate states
         # the step of kits before 1.1 (T16, burst80_zv_v1) is NOT applied any more: it wrote into a table that the camera saves (0x1a08998, item 0x300af), so a battery
         # pull may not undo it. W16 has the same effect without it; the put back also ends with T17, for a camera that had the earlier step (README, The saved burst interval)
         "burst80": ("W16",), "burst80-putback": ("W17", "T17"),
         # the De-Squeeze Display menu item (dsqmenu_zv_v1); goes with the open-gate state's screen step S16 (the movie lines need it)
         "dsqmenu-check": ("d36",), "dsqmenu": ("d36", "d37"), "dsqmenu-putback": ("d38",),
         # De-Squeeze AF & Tracking Box Fix + HDMI r0==2 overlays (desqueeze_af_zv_v1) and 1.7x/1.8x anamorphic ratios (anamorphic_17_18x_zv_v1); offline-emulated only
         "desqueeze-af-check": ("d43",), "desqueeze-af": ("d43", "d44"), "desqueeze-af-putback": ("d45",),
         "anamorphic-17-18x-check": ("d46",), "anamorphic-17-18x": ("d46", "d47"), "anamorphic-17-18x-putback": ("d48",),
         # the temporal step (V16, nrvoff_zv_v1) of kits before 1.0 is NOT applied any more: its byte 0x19967e5 lies in the block the camera saves (0x1996738, item 0x30072),
         # so a battery pull does not undo it. V17 puts it back; clear-temporal-nr-setting is V17 alone (README, The saved noise reduction setting)
         "nr-off": ("Y16",), "nr-putback": ("Y17", "V17"), "clear-temporal-nr-setting": ("V17",)}
APPLIES = {"apply": "putback", "apply4224": "putback4224", "apply4224pal25": "putback4224pal25", "realrows": "realrows-putback", "realrowspal25": "putbackrealrowspal25", "applypal25": "putbackpal25"}     # the open-gate states and their put backs
NR_STATES = ("nr-off", "nr-putback")
CLEAR_NRV = "clear-temporal-nr-setting"
CLEAR_NRV_LINES = [
    "The noise reduction steps of kits before 1.0 also switched TEMPORAL noise reduction off (V16), with one byte that the camera SAVES. Taking the",
    "  battery out does not undo it: a camera that ever had 'noise reduction off' from such a kit may still record without it.",
    "  V17 writes that byte back to the camera's own 0, and only if it reads 1. If it is 0 already it says NOTHING TO DO.",
    "  Emulated only: we know of no run of this step on a ZV-E1."]
def save_lines(what, step, launcher, block):
    """What to do after a put back of something the camera saves: it has to save the new value too."""
    return ["The saved %s (%s): if that step said NOTHING TO DO, it was at the camera's own value and you are finished." % (what, step),
            "If it said DONE, the camera still has to save the new value:",
            "  1. Unplug USB. Switch to movie mode and leave the live view running for about 20 seconds.",
            "  2. Open the MENU, change any one setting and change it back. Then take one still photo.",
            "  3. Switch the camera off with the POWER SWITCH and wait 10 seconds.",
            "  4. To check: take the battery out for 10 seconds, put it back, switch on, and run %s. %s must say NOTHING TO DO." % (launcher, step),
            "     If it says DONE again, the old value had come back: repeat 1 to 4.",
            "  (On an A7 IV this made a byte of %s stay cleared; switching off and on alone did not.)" % block]


NRV_SAVE_LINES = save_lines("temporal noise reduction switch", "V17", "clear_temporal_nr_setting", "the same block")
CLEAR_BURST_LINES = [
    "The RAW burst step of kits before 1.1 (T16) wrote its 80 ms into a table that the camera SAVES. Taking the battery out may therefore not undo it",
    "  (read from the firmware; nobody has checked it on a camera): a camera that ever had that step may still shoot at 80 ms.",
    "  T17 writes the camera's own 100 ms back, and only if the table holds that step's 80. If it holds 100 already it says NOTHING TO DO."]
BURST_SAVE_LINES = save_lines("burst interval", "T17", "burst80_putback", "another saved block")
HEVC_STATES = ("hevc25", "hevc25-putback")
BURST_STATES = ("burst80", "burst80-putback")
OSD_CHECKS = ("dsqmenu-check", "desqueeze-af-check", "anamorphic-17-18x-check")
OSD_STATES = ("dsqmenu", "dsqmenu-putback", "desqueeze-af", "desqueeze-af-putback", "anamorphic-17-18x", "anamorphic-17-18x-putback")
STATES_4224 = ("apply4224", "apply4224pal25")
ACTIVE = {"H5": "B5", "H6": "B6", "Q5": "A5", "Q6": "A6", "P5": "X5", "P6": "X6"}      # --active: the sensor step that also covers SteadyShot Active
SENSOR_STEPS = ("H5", "H6", "P5", "P6", "Q5", "Q6", "A5", "A6", "B5", "B6", "X5", "X6")
FIT_4224 = zv_run.FIT_4224


def nr_steps(applying, nr_off, nrs_off, lim28_off, standalone=False):
    """Noise-reduction steps in apply (forward) or put-back (reverse) order; spatial + LIM28 share Z16/Z17. The put back of the whole
    set (no single switch named, or --nr-off) ends with V17, for a camera that had the temporal step of a kit before 1.0."""
    any_flag = nr_off or nrs_off or lim28_off
    nrs = nrs_off or nr_off or (standalone and not any_flag)
    lim = lim28_off
    seq = ("Z16",) if (nrs and lim) else ("Y16",) if nrs else ("U16",) if lim else ()
    return seq if applying else tuple(k[:-2] + "17" for k in seq) + (("V17",) if nr_off or (standalone and not any_flag) else ())


RESTARTED = ("If the camera stops or restarts: do NOT switch it off and do NOT take the battery out yet (either can clear its log). Set stills mode, replug USB and run dump_info:",
             "  its last lines say what happened. Then send camera_private. If the camera freezes: take the battery out, there is no other way.")
RUNNER = HERE / "zv_run.py"
LISTER = HERE.parent / "CT1_usb_first_contact" / "ct1_stage2_service.py"


def say(text=""):
    print(text, flush=True)


def sessions():
    """Saved sessions of this kit, newest first: (folder, manifest)."""
    root = c.PRIVATE_ROOT
    out = []
    if root.is_dir():
        for folder in sorted((p for p in root.iterdir() if p.is_dir() and p.name.startswith("CT6_")), reverse=True):
            try:
                out.append((folder, json.loads((folder / "manifest.json").read_text(encoding="utf8"))))
            except (OSError, ValueError):
                continue
    return out


def last_check():
    """The newest saved read-only check or dump that fetched a result: (folder name, ready?) or None. A session that stopped
    before the camera answered is skipped. Only zvread_v3 results count; both a stock preflight and a coherent applied
    closing dump (with or without --no-meta, --no-screen, or C2-cycled preview) report ready, while mixed/partial states do not."""
    for folder, man in sessions():
        res = man.get("results", {})
        f = (res.get("ct6", {}).get("result") or {}).get("s3")
        if res.get("which") in ("check", "dump") and f:       # a dump makes every check the check makes, and gives the same verdict
            current = f.get("header") == "zvread zvread_v3 %s for ZV-E1 2.02; read-only" % res["which"]
            return folder.name, current and f.get("ready") is True and not f.get("identity_differs")
    return None


def last_result_sha():
    """The SHA-256 of the result the newest session fetched: the runner deletes a result left on the RAM disk only if it has this hash."""
    for _, man in sessions():
        try:
            return man["results"]["ct6"]["result"]["sha256"]
        except (KeyError, TypeError):
            continue
    return None


def usb_state():
    r = subprocess.run([sys.executable, "-I", "-B", str(LISTER), "--list"], capture_output=True, text=True, encoding="utf8", errors="replace", cwd=str(LISTER.parent))
    import re
    m = re.search(r"libusb sees: (\d+) Sony mass-storage device\(s\).*?, (\d+) Sony service device\(s\)", r.stdout)
    if not m:
        return "other"
    return "drive" if int(m.group(1)) == 1 and int(m.group(2)) == 0 else "service" if int(m.group(2)) else "other"


def wait_for_drive(first, timeout=600):
    asked, end = False, time.time() + timeout
    while usb_state() != "drive":
        if not asked:
            say()
            if first:
                say("The camera is not showing as a USB drive. Turn it on, shooting mode stills, connect USB (USB Connection Mode: Mass Storage).")
            else:
                say(">>> Unplug the USB cable from the camera and plug it in again.")
                say(">>> Do NOT power the camera off or pull the battery: that would leave the steps half done.")
            say("Waiting for the camera (Ctrl+C to stop) ...")
            asked = True
        if time.time() > end:
            return False
        time.sleep(2)
    return True


GONE = 8                                          # seconds in a row without the camera on USB that count as an unplug
AWAY = ("(A camera that restarts by itself leaves USB and comes back too. If that takes %d seconds or more, this goes on before you have unplugged "
        "anything, and the dump says so.)" % GONE)


def wait_for_replug(timeout=900, state=None, clock=time):
    """Wait until the cable was out (no camera on USB for GONE seconds in a row) and the camera shows up as a USB drive again. False on
    timeout. When a session ends, the camera leaves USB by itself and is back as a drive within 1 to 3 seconds: that is not a replug. A camera that
    restarts by itself leaves USB and comes back too; when that takes longer it looks like a replug, and the dump tells the two apart."""
    state = state or usb_state
    end, since, out = clock.time() + timeout, None, False
    while clock.time() <= end:
        seen = state()
        if seen == "other":
            since = clock.time() if since is None else since
            out = out or clock.time() - since >= GONE
        elif seen == "drive" and out:
            return True
        elif since is not None and not out:
            since = None
            say("(The camera is back on USB after a moment. After a session it does that by itself, and a camera that restarts does it too: the closing check will")
            say(" say so. Still waiting: unplug the cable and leave it out while you look.)")
        clock.sleep(1)
    return False


class FakeBus:
    """A clock and a USB bus that play a list of (seconds, state): the offline check of wait_for_replug()."""

    def __init__(self, *script):
        self.now, self.script = 0.0, script

    def time(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds

    def state(self):
        end = 0
        for seconds, seen in self.script:
            end += seconds
            if self.now < end:
                return seen
        return self.script[-1][1]


def replug_selftest():
    global say
    keep, said = say, []
    say = lambda text="": said.append(text)
    cases = []
    try:
        own = ((2, "service"), (3, "other"))                  # the end of a session: testers' A1, A1 II and A9 III were away for 0.8 to 3.1 s
        bus = FakeBus(*own, (999, "drive"))
        cases.append((not wait_for_replug(60, bus.state, bus) and len(said) == 2, "the camera's own re-connect after a session is not taken for a replug"))
        bus = FakeBus(*own, (10, "drive"), (20, "other"), (999, "drive"))
        cases.append((wait_for_replug(60, bus.state, bus) and bus.now >= 35, "a real unplug and replug after it is"))
        bus = FakeBus((1, "service"), (30, "other"), (999, "drive"))
        cases.append((wait_for_replug(60, bus.state, bus) and bus.now >= 31, "a cable pulled at once counts too"))
        bus = FakeBus((5, "drive"), (4, "other"), (10, "drive"), (15, "other"), (999, "drive"))
        cases.append((wait_for_replug(60, bus.state, bus) and bus.now >= 34, "a cable out for 4 seconds does not count, the next time does"))
        bus = FakeBus((5, "drive"), (999, "other"))
        cases.append((not wait_for_replug(60, bus.state, bus), "a camera that does not come back ends in the timeout"))
    finally:
        say = keep
    for ok, what in cases:
        say("%s  closing check: %s" % ("PASS" if ok else "FAIL", what))
    if not all(ok for ok, _ in cases):
        raise SystemExit("STOP: the replug check's self-test failed. Nothing was sent to any device.")


def movie_session(what, steps):
    """The closing read-only session, taken in movie mode: whether the steps are still in place, and the crash record of a camera that restarted by
    itself. (The camera starts its picture in movie mode when it ends.) True / False: still in place or not; None: not known."""
    say()
    say("=" * 78)
    say("One more session, and it only READS: whether the steps are still in place. On the A7S III it is also what corrected the glitchy live view after the apply.")
    say(">>> 1. Unplug the USB cable. Leave it out until step 3.")
    fps = "25p" if what.endswith("pal25") else "24p"
    say(">>> 2. Press the Still/Movie/S&Q button until the camera is in MOVIE mode (File Format XAVC HS 4K or XAVC S 4K, %s)." % fps)
    say(">>>    Look at the rear screen for ten seconds and remember it: right, or glitchy?")
    say(">>> 3. Plug the USB cable in again, still in MOVIE mode.")
    say(">>> Do NOT switch the camera off: the power switch puts back only part of the state (the encoder side stays).")
    say("If the camera restarts by itself after step 2 (the first test did, without step L13): leave it on, stills mode, replug, and run dump_info.")
    say(AWAY)
    say("Waiting for the unplug and the replug (Ctrl+C to stop; that changes nothing on the camera) ...")
    if not wait_for_replug():
        say("The camera did not come back as a USB drive, so it is not known whether the steps are still in place. Run dump_info to see.")
        say("If the live view is glitchy: start and stop a short recording, or run dump_info in movie mode.")
        return None
    cmd = [sys.executable, "-I", "-B", str(RUNNER), "dump", "--go", "--firmware-shown", FIRMWARE]
    clear = last_result_sha()
    if clear:
        cmd += ["--clear-result", clear]
    rc = subprocess.run(cmd).returncode
    which, f = step_outcome()
    say()
    if rc or which != "dump" or not f:
        say("The read-only session did not finish, so it is not known whether the steps are still in place. Run dump_info to see.")
        say("If the live view is glitchy: start and stop a short recording, or run dump_info in movie mode.")
        return None
    in_place = None
    if not any(k in zv_run.LOOKED_AT for k in steps):
        say("This dump does not look at the places of what was applied here. WHAT THIS SAYS, above, tells whether the camera's log holds a crash: then the camera")
        say("  restarted by itself, and a step applied before that is gone.")
    elif zv_run.all_stock(f):
        say("THE STEPS ARE NOT IN PLACE ANY MORE: the camera has started again since (WHAT THIS SAYS, above). A clip you record now is an ordinary one.")
        say(">>> Unplug USB now.")
        return False
    elif zv_run.mixed_state(f):
        say("ONLY THE ENCODER SIDE IS STILL IN PLACE, the camera core is not: a mixed state (WHAT THIS SAYS, above). Do not record like this.")
        say(">>> Unplug USB now.")
        return False
    elif zv_run.site_counts(f)[2]:
        in_place = True
        say("The steps are still in place (WHAT THIS SAYS, above).")
    column = ((f.get("decoded") or {}).get("sensor_registers") or {}).get("closest_column")
    if column != 1:                                  # the open-gate 4K mode runs sensor register column 1
        say("NOTE: before this session the sensor was not in the open-gate 4K %s mode (register column %s, not 1)." % (fps, column))
        say("      Was the camera in movie mode, at 4K %s, when you plugged it in? If not: unplug, switch to movie mode, replug, and run dump_info." % fps)
    if what in STATES_4224 or what.startswith("realrows"):
        blk = ((((f.get("decoded") or {}).get("scaler_state") or {}).get("second_scaler_block")) or {}).get("words")
        say("The second scaler's block reads %s; this state as designed: %s (4224 x 2816 from column 8, scale %s)."
            % (blk, FIT_4224, "1" if not what.startswith("realrows") else "1.1 into 3840 x 2560"))
        say("NOT READY in the lines above is expected here: this read-only helper compares with the default state's bytes.")
        say("Each step of the apply checked its own bytes. Before another apply: battery out for 10 seconds, then check_readonly.")
    say(">>> Unplug USB now. The live view should be right.")
    say("    On the A7S III, coming back to movie mode from stills made it glitchy again (purple, lower part black) until a short")
    say("    recording was started and stopped. Please report whether the ZV-E1 does that.")
    return in_place


def step_outcome():
    for _, man in sessions():
        f = man.get("results", {}).get("ct6", {}).get("result", {}).get("s3")
        return (man.get("results", {}).get("which"), f) if f else (None, None)
    return None, None


# ------------------------------------------------------------------ every step in ONE USB session (one_session.py, 2026-11-29)

CHECK_HEADER = "zvread zvread_v3 check for ZV-E1 2.02; read-only"
CHECK_WHAT = "the read-only check (zvread_v3): identity and every site stock or target; nothing written"
ALSO_OK = (("L14", "NOTHING WRITTEN"),)              # L14 writes nothing while a movie buffer is open (as the replug loop accepts it)
L14_NOTE = ("Step L14 wrote nothing: a movie buffer is open. Every other step is put back; the raw write buffer keeps the larger size",
            "(the A7S III's, which stock movie modes use as well) until the next cold boot (battery out for 10 seconds).")


def check_ok(facts):
    """The READY gate, read from the check made in the same connection exactly as last_check() reads a saved one: this helper's header,
    VERDICT READY (a stock preflight or a coherent applied state, zv_run.coherent_state), and no identity line differing."""
    s3 = facts.get("s3") or {}
    ok = bool(facts.get("header_ok") and s3.get("header") == CHECK_HEADER and s3.get("ready") is True and not s3.get("identity_differs"))
    return ok, s3.get("verdict", "no verdict")


def simulated_check_text():
    """A READY answer of the read-only check, for the SIMULATED camera only: a stock zvread_v3 check of a 2.02 camera (every identity
    file and page the same, every coprocessor, libmpr and av-cam site stock, every guard the same), built from the kit's own tables the
    way tests/test_readonly_preflight.py builds one, and read by the kit's own strict check_result. This computer (and the phone) has no
    emulator, and zv_run's canned answer cannot say READY by design; the real camera answers with the pinned helper's own result."""
    spec = zv_run.expected()
    design = json.loads((HERE.parents[1] / "modding" / "designs" / "ogfile2560_hs_s_zv_v2.json").read_text(encoding="utf8"))
    rows = [CHECK_HEADER]
    for name, digest in spec["id_files"].items():
        rows += ["file %s path %s mapped 0x1000" % (name, name), "  bytes 4096 sha256 %s  SAME as the 2.02 update" % digest]
    rows += ["page %s sha256 %s  SAME as the 2.02 update" % (addr, digest) for addr, digest in spec["id_pages"].items()]
    rows += ["site %s %s len %d  STOCK" % (s["name"], s["address"], s["length"]) for s in spec["cp_sites"]]
    rows += ["%s bytes %s  STOCK" % (("lm %s at 0x1000" if s["binary"] == "libmpr.so" else "av %s") % s["file_off"], s["old"]) for s in design["patches"]]
    rows += ["guard %s 0x1000 len 16  SAME" % g for g in spec["av_guards"]]
    return ("\n".join(rows + ["VERDICT READY (stock preflight)", "== done"]) + "\n").encode()


@contextlib.contextmanager
def simulated_check():
    """While the engine runs the plan on the simulated camera: the check library's simulated result is simulated_check_text(), as
    fx2_batch.py does on the FX2 (also where Unicorn is installed: the map's emulated zvread helper predates the v3 preflight and does not
    give a coherent READY; the camera's own check decides in a live session). zv_run.use() hands zv_run.run_helper to the runner at each
    step; the runner calls it only for the simulated camera, never for a real one."""
    real = zv_run.run_helper

    def helper(data):
        if zv_run.WHICH == "check":
            return simulated_check_text(), "replayed"
        return real(data)
    zv_run.run_helper = helper
    try:
        yield
    finally:
        zv_run.run_helper = real
        if zv_run.R.run_helper is helper:
            zv_run.R.run_helper = real


def engine(name="one_session"):
    """one_session.py and this kit's adapter (KitAdapter: steps are zv_run's keys, "check" its read-only check)."""
    import one_session as osn
    return osn, osn.KitAdapter(zv_run.R, c, zv_run, also_ok=ALSO_OK, check_ok=check_ok, name=name)


SELF_CHECKED_STEPS = {"d36", "d37", "d43", "d44", "d46", "d47"}


def plan_for(steps, applying):
    """The steps of one session: an apply (or screen) starts with the read-only check, the READY gate in the same connection."""
    # dsqmenu (d36), desqueeze-af (d43), and anamorphic-17-18x (d46) bring their own stricter read-only checks when run without other steps
    return (("check",) if applying and not all(k in SELF_CHECKED_STEPS for k in steps) else ()) + tuple(steps)


def offline(mode, plan, one, closing):
    """--dry-run or --selftest of each step (zv_run.py), then (one session) the whole plan as ONE session on the simulated camera."""
    for k in plan:
        say()
        say("--- %s, %s:" % (k, "what the session would send" if mode == "--dry-run" else "its self-test on the simulated camera"))
        r = subprocess.run([sys.executable, "-I", "-B", str(RUNNER), k, mode], capture_output=True, text=True, encoding="utf8", errors="replace")
        say(r.stdout.rstrip() or r.stderr.rstrip())
        if r.returncode:
            raise SystemExit("STOP: %s %s failed. Nothing was sent to any device." % (k, mode))
    if one:
        osn, ad = engine()
        with simulated_check():
            libs = osn.libraries(list(plan), ad)
            good, bad = osn.selftest(list(plan), libs, ad)
        say()
        for line in good:
            say("PASS  one session: " + line)
        for line in bad:
            say("FAIL  one session: " + line)
        if bad:
            raise SystemExit("STOP: the one-session self-test failed. Nothing was sent to any device.")
        say("The %d steps in ONE session on the simulated camera: every check passed." % len(plan))
    if closing:
        replug_selftest()
    say()
    say(("Dry run only" if mode == "--dry-run" else "Self-test only") + ": nothing was sent to any device.")


def one_session_apply(what, plan, applying, new_state):
    """Every step of the plan in ONE USB session. Returns when every step is DONE or NOTHING TO DO (L14: or NOTHING WRITTEN); otherwise
    says what state that leaves and stops (exit code 1)."""
    try:
        ready = wait_for_drive(True)
    except KeyboardInterrupt:
        ready = False
    if not ready:
        raise SystemExit("The camera did not show up as a USB drive. Nothing was sent.")
    osn, ad = engine("zv_one_session_%s" % what.replace("-", "_"))
    say()
    say("All %d steps in ONE USB connection (no replug)%s. Each library is the pinned one; the session stops at the first step that is"
        % (len(plan), ", the read-only check first" if plan[0] == "check" else ""))
    say("not DONE or NOTHING TO DO. Before it, the whole plan runs on the simulated camera, and each library passes its own refusals and self-test.")
    with simulated_check():
        libs = osn.libraries(list(plan), ad)
        res = osn.run_live(list(plan), libs, ad, FIRMWARE, first_clear=last_result_sha(),
                           record={"model": zv_run.MODEL, "form": what, "pc": {"platform": platform.platform(), "python": sys.version.split()[0]}})
    rec = res.get("one_session") or {}
    say()
    for n, e in enumerate(rec.get("steps", []), 1):
        say("Step %d (%s): %s." % (n, e.get("step"), e.get("text")))
    if rec.get("done") == len(plan):
        if any(e.get("step") == "L14" and e.get("text") == "NOTHING WRITTEN" for e in rec.get("steps", [])):
            say()
            for line in L14_NOTE:
                say(line)
        return
    n = rec.get("stopped_at")
    k = plan[n - 1] if n else None
    text = (rec.get("steps") or [{}] * (n or 1))[(n or 1) - 1].get("text") if n else None
    say()
    if k is None:
        say("STOPPED before the first step: %s. Nothing was sent." % (res.get("one_session_stop") or "see the lines above"))
    elif k == "check":
        say("STOPPED at the read-only check: %s. Nothing was written." % (text or res.get("one_session_stop")))
        say("The check's report is in the session folder (check_s3_report.txt). A camera that holds another open-gate state, or part of one, is")
        say("NOT READY: put that state back, or pull the battery for 10 seconds, switch on in stills mode, then run this again.")
    elif k == "L13" and text == "NOTHING WRITTEN":
        say("STOPPED at step %d (L13): nothing was written. Most likely a movie buffer is open (the camera was in movie mode since it was" % n)
        say("switched on). Pull the battery for 10 seconds, switch on in STILLS mode, do not go into movie mode, and run the apply again.")
        say("If it stops here again, please send the newest folders in camera_private.")
        raise SystemExit(1)
    else:
        written = rec.get("done", 0) - (1 if plan[0] == "check" else 0)
        say("STOPPED at step %d (%s): %s." % (n, k, res.get("one_session_stop") or "see the lines above"))
        say("The %d step(s) before it are %s, the rest are not. To be sure of the camera's state: cold boot it (battery out for 10 seconds)."
            % (written, "applied" if applying else "put back"))
        if new_state:
            say("(To undo the steps that passed without a cold boot: zv_apply.py %s; a step with nothing to undo says NOTHING TO DO.)" % APPLIES[what])
        if k in ("L5", "H5", "B5") and text == "NOTHING WRITTEN":
            say("The sensor step wrote nothing. One cause: the camera is set to PAL (Setup, NTSC/PAL Selector). Its 4K is 25p (drive mode 0x820), not")
            say("the 24p (0x8c0) these steps patch, and its stored records hold the 50 Hz table, so this step finds a record that is neither the stock")
            say("nor its own target. If so, use the PAL launchers (open_gate_apply_4224x2816_pal25, or open_gate_test_real_rows_pal25 for the 3840x2560")
            say("file). On a PAL camera, zv_apply.py putback4224pal25 --no-screen undoes the steps that passed (the others say NOTHING TO DO); the")
            say("plain put back stops at its sensor step there. Do not switch the camera between NTSC and PAL to test: that can ask to format the card.")
        say("If the camera restarted by itself: plug USB in and run dump_info BEFORE you switch it off or take the battery out. Either can clear the camera's log.")
        if n > 1:                                    # (with the check first, the first write is the session's second library)
            say("If the camera does not take a second library in one session: cold boot it and run this again with --replug.")
    say("Please send the newest folders in camera_private.")
    raise SystemExit(1)


CREDIT = ["%s %s (build %s) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern" % (c.KIT_NAME, c.KIT_VERSION, c.KIT_BUILD),
          "GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk."]


def main():
    for line in CREDIT:                                                     # Appropriate Legal Notices (GPL-3.0 section 0; NOTICE term 1b)
        say(line)
    say()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=sorted(STEPS))
    ap.add_argument("--dry-run", action="store_true", help="show the steps and what each would send; nothing is sent")
    ap.add_argument("--no-screen", action="store_true", help="with the apply or the put back of a state: only the open-gate steps, without the two screen steps")
    ap.add_argument("--no-meta", action="store_true", help="with apply or realrows: the encoder step without the MP4 header height (L19, ogfile2560_hs_s_zv_v1); with apply4224: without the MP4 header size (J19). The headers say 3840x2160 as before 2026-11-24")
    ap.add_argument("--rate300", action="store_true", help="with apply4224 or putback4224: the encoder step R19 / R20, whose 100M record settings record at 300 Mbps")
    ap.add_argument("--si", action="store_true", help="with apply, applypal25, realrows or realrowspal25 (and their put back): also XAVC S-I 4K at 3840x2560 (I19 / I20; contributed from the FX3 kit, NOT run on a ZV-E1). Not with --no-meta. Never use S-I at 50p / 60p while it is applied (it froze a PAL FX3).")
    ap.add_argument("--active", action="store_true", help="with apply4224, putback4224, realrows or their put back: the sensor step that also covers the SteadyShot Active mode (B5 / B6 for H5 / H6, A5 / A6 for Q5 / Q6; the PAL 4224 state has A5 already). Not run on an NTSC camera yet")
    ap.add_argument("--screen", action="store_true", help="accepted and ignored: the screen steps are part of apply and putback now")
    ap.add_argument("--hevc", action="store_true", help="with an open-gate apply or put back: also the HEVC step (H19 / H20: the menu entry XAVC S 4K 25p 100M 4:2:0 8-bit records HEVC 4:2:0 10-bit; "
                                                        "it ran on a PAL camera with the default state) in the same session. Put back an apply made with --hevc with --hevc")
    ap.add_argument("--selftest", action="store_true", help="each step's self-test on the simulated camera, then the whole plan as one simulated session; nothing is sent")
    ap.add_argument("--replug", action="store_true", help="the old way: each step in its own USB session, with an unplug and replug of the cable in between "
                                                          "(and the newest SAVED check must say READY). Without it every step goes in ONE USB session, "
                                                          "after the read-only check in the same session (since 2026-11-29)")
    ap.add_argument("--movie-check", action="store_true", help="after an apply or screen: the closing read-only session in movie mode: are the steps still in place? "
                                                               "(off by default since 2026-11-29; on the A7S III it also corrects a glitchy live view, not known to be needed here)")
    ap.add_argument("--no-movie-check", "--no-movie-session", dest="no_movie_check", action="store_true",
                    help="no closing read-only session (the default; accepted for the earlier launchers)")
    ap.add_argument("--nr-off", action="store_true", help="disable spatial NR (Y16/Y17) in video; with a put back also the put back of the temporal step of kits before 1.0 (V17)")
    ap.add_argument("--nrs-off", action="store_true", help="disable spatial NR CamNrs (Y16/Y17, or Z16/Z17 with --lim28-off) in video")
    ap.add_argument("--lim28-off", action="store_true", help="disable high-ISO LIM28 spatial limiter (U16/U17, or Z16/Z17 with --nrs-off/--nr-off)")
    ap.add_argument("--desqueeze-af", action="store_true", help="combine De-Squeeze AF & Tracking box fix + HDMI r0==2 overlays (d43/d44/d45; offline-emulated only, not yet tested on physical hardware)")
    ap.add_argument("--anamorphic-17-18x", action="store_true", help="combine 1.7x/1.8x anamorphic de-squeeze ratios alongside 1.3x/2.0x (d46/d47/d48; offline-emulated only, not yet tested on physical hardware)")
    a = ap.parse_args()
    if a.movie_check and a.no_movie_check:
        raise SystemExit("--movie-check and --no-movie-check do not go together. Nothing was sent.")
    if a.dry_run and a.selftest:
        raise SystemExit("--dry-run and --selftest: choose one. Nothing was sent.")
    movie = a.movie_check                            # ZV-E1: off unless asked for
    steps = STEPS[a.what]
    state = a.what in APPLIES or a.what in APPLIES.values()          # an open-gate state or its put back (not the screen steps alone)
    if a.hevc and not state:
        raise SystemExit("--hevc goes with an open-gate apply or its put back (hevc25 / hevc25-putback are the HEVC step on its own). Nothing was sent.")
    if a.no_screen and not state and a.what not in HEVC_STATES + BURST_STATES:
        raise SystemExit("--no-screen goes with the apply or the put back of a state. Nothing was sent.")
    if a.no_meta and a.what not in APPLIES:
        raise SystemExit("--no-meta goes with apply, apply4224 or realrows (the put back's M20 / K20 puts back either encoder step). Nothing was sent.")
    if a.active and a.what in ("apply", "putback", "screen", "screen-putback") + NR_STATES + OSD_CHECKS + OSD_STATES:
        raise SystemExit("--active goes with apply4224, putback4224, realrows or their put back (the sensor step). Nothing was sent.")
    if a.rate300 and (a.what not in ("apply4224", "putback4224", "apply4224pal25", "putback4224pal25") or a.no_meta):
        raise SystemExit("--rate300 goes with apply4224 or putback4224, and not with --no-meta. Nothing was sent.")
    any_nr = a.nr_off or a.nrs_off or a.lim28_off
    if a.what == CLEAR_NRV and (any_nr or a.hevc or a.si or a.active or a.desqueeze_af or a.anamorphic_17_18x):
        raise SystemExit("%s goes alone: leave out the other steps' options. Nothing was sent." % CLEAR_NRV)
    if any_nr and a.what == "dsqmenu-check":
        raise SystemExit("dsqmenu-check is read-only; NR flags apply to write forms only. Nothing was sent.")
    if any_nr and a.what in OSD_CHECKS:
        raise SystemExit("%s is read-only; NR flags apply to write forms only. Nothing was sent." % a.what)
    if (a.desqueeze_af or a.anamorphic_17_18x) and a.what in OSD_CHECKS + HEVC_STATES + BURST_STATES + NR_STATES:
        raise SystemExit("--desqueeze-af and --anamorphic-17-18x go with open-gate apply/putback, screen, dsqmenu, or each other (not read-only checks or standalone hevc25/burst80/nr-off). Nothing was sent.")
    with_screen = state and not a.no_screen
    if a.hevc:                                       # independent of every encoder step (checked against all of the kit's libmpr sites)
        steps = steps + ("H19",) if a.what in APPLIES else ("H20",) + steps
    if state and with_screen:
        steps = steps + STEPS["screen"] if a.what in APPLIES else STEPS["screen-putback"] + steps
    if a.si:
        si_ok = ("apply", "applypal25", "realrows", "realrowspal25", "putback", "putbackpal25", "realrows-putback", "putbackrealrowspal25")
        if a.what not in si_ok or a.no_meta:
            raise SystemExit("--si goes with apply, applypal25, realrows, realrowspal25 or their put back (the 3840 x 2560 states), and not with --no-meta. Nothing was sent.")
        steps = tuple(x for k in steps for x in ((k, "I19") if k == "M19" else ("I20", k) if k == "M20" else (k,)))
    if a.no_meta:
        steps = tuple({"M19": "L19", "K19": "J19"}.get(k, k) for k in steps)
    if a.rate300:
        steps = tuple({"K19": "R19", "K20": "R20"}.get(k, k) for k in steps)
    if a.active:
        steps = tuple(ACTIVE.get(k, k) for k in steps)
    applying = a.what in APPLIES or a.what in ("screen", "hevc25", "burst80", "dsqmenu", "nr-off", "desqueeze-af", "anamorphic-17-18x")
    if a.what in NR_STATES:
        steps = nr_steps(a.what == "nr-off", a.nr_off, a.nrs_off, a.lim28_off, standalone=True)
    elif any_nr:
        extra_nr = nr_steps(applying, a.nr_off, a.nrs_off, a.lim28_off, standalone=False)
        steps = steps + extra_nr if applying else extra_nr + steps
    want_af = a.desqueeze_af and a.what not in ("desqueeze-af", "desqueeze-af-putback")
    want_ana = a.anamorphic_17_18x and a.what not in ("anamorphic-17-18x", "anamorphic-17-18x-putback")
    if applying:
        if want_af:
            steps = steps + ("d43", "d44")
        if want_ana:
            steps = steps + ("d46", "d47")
    elif a.what not in OSD_CHECKS:
        pre = (("d48",) if want_ana else ()) + (("d45",) if want_af else ())
        steps = pre + steps
    closing = a.what in APPLIES or a.what == "screen"
    new_state = a.what in STATES_4224 or a.what == "applypal25" or a.what.startswith("realrows") and applying or a.what in HEVC_STATES or a.what in BURST_STATES or a.hevc
    sensor = next((k for k in steps if k in SENSOR_STEPS), None)
    pal = a.what.endswith("pal25")
    fps = "25p (25.00p)" if a.what.endswith("pal25") else "24p (23.98p)"
    if a.si:
        say("THE S-I STEP (I19) is ported from the FX3 kit (which recorded on an NTSC and a PAL FX3). On one ZV-E1 (2.02) it recorded XAVC S-I 4K at 3840 x 2560 on PAL (25p) and on NTSC (23.98p):")
        say("  every frame decoded, High 4:2:2 Intra 10-bit, about 230 Mbps. Both tests used a V60 card with the camera's card-speed check taken off (not part of this kit); the camera asks a V90 card for S-I 4K and that was not tried.")
        say("  Do NOT use XAVC S-I at 50p or 60p while it is applied: on a PAL FX3 it froze the camera. Record in 4K 24p / 25p only.")
    for k in steps:                                  # every library must be the pinned one before anything starts
        name, sha, _ = zv_run.WRITE_STEPS[k]
        p = zv_run.S3 / name
        if not p.is_file() or c.sha256(p.read_bytes()) != sha:
            raise SystemExit("%s is missing or is not the pinned build. Nothing was sent." % name)
    plan = steps if a.replug else plan_for(steps, applying)
    say("ZV-E1 2.02, %s: %d steps, %s" % (a.what, len(steps), "each in its own USB session, with a replug in between (--replug)" if a.replug else
                                         "all in ONE USB session" + (", after the read-only check in the same session" if plan[0] == "check" else "")))
    for n, k in enumerate(plan, 1):
        say("  %d. %s  %s  (library %s...)" % (n, k, zv_run.WRITE_STEPS[k][2] if k in zv_run.WRITE_STEPS else CHECK_WHAT, zv_run.PINS[k][1][:16]))
    if closing and movie:
        say("  then one read-only session (dump) in movie mode: whether the steps are still in place (on the A7S III it also corrected the glitchy live view after the apply). Nothing is written in it.")
    if a.dry_run or a.selftest:
        return offline("--dry-run" if a.dry_run else "--selftest", plan, one=not a.replug, closing=closing and movie)
    chk = last_check()
    if applying and a.replug and (chk is None or not chk[1]):
        raise SystemExit("The newest saved read-only check %s. Run the check first and get VERDICT READY (or leave out --replug: the check then "
                         "runs in the same session). Nothing was sent." % ("does not exist" if chk is None else "(%s) does not say READY" % chk[0]))
    say()
    say("This WRITES into the running camera's memory (not its firmware%s)." % ("; V17 changes a switch that the camera saves" if "V17" in steps else "; T17 changes a table that the camera saves" if "T17" in steps else ", not its settings"))
    if sensor:
        modes = {"P5": "0x820", "P6": "0x820", "Q5": "0x820", "Q6": "0x820", "A5": "0x820 and its SteadyShot Active mode 0x2820", "A6": "0x820 and 0x2820", "X5": "0x820 and its SteadyShot Active mode 0x2820", "X6": "0x820 and 0x2820", "H5": "0x8c0", "H6": "0x8c0", "B5": "0x8c0 and its SteadyShot Active mode 0x28c0", "B6": "0x8c0 and 0x28c0"}[sensor]
        say("%s: the sensor step (%s) is for drive mode %s, the 4K %s of a %s camera. Needed: the camera set to %s, APS-C, Proxy and S&Q off." % (
            "PAL 25p" if pal else "NTSC 24p", sensor, modes, "25p" if pal else "24p", "PAL" if pal else "59.94 (NTSC)", "PAL" if pal else "NTSC"))
        if sensor in ("P5", "Q5", "H5"):
            say("  This sensor step patches the normal 4K mode only: SteadyShot Off or Standard are what it was made for (Active and Dynamic Active may run in another drive mode, per the PAL contrib's notes; --active also patches that one).")
        else:
            say("  SteadyShot Off, Standard, Active and Dynamic Active are covered. Record only at %s." % ("25p" if pal else "24p"))
    if a.what in STATES_4224:
        if pal:
            say("THE 4224x2816 STATE on a PAL camera has recorded clean clips on one PAL ZV-E1 (2026-11-28 / 29, all four SteadyShot settings, one 60 s take).")
        else:
            say("THE 4224x2816 STATE HAS NOT RUN ON AN NTSC CAMERA YET. Its planes step (N16) is the one that fixed the PAL camera's black picture and band; its")
            say("  sensor step (H5) is the NTSC twin of the PAL step that ran. If the camera stops, restarts or shows no picture: that is a result too; see below.")
    elif a.what == "applypal25":
        say("THE PAL 3840x2560 STATE: its sensor step (P5) is the contributed design of contrib/zv-e1/pal25, which ran once on one PAL ZV-E1 (steps L13, P5, L16, M19, S16, C19 all DONE, a 3840x2560 clip).")
        say("  The kit has re-verified it offline against the firmware and a real PAL camera's records. SteadyShot Off or Standard only.")
    elif a.what == "realrows":
        say("THIS TEST HAS NOT RUN ON AN NTSC CAMERA YET. Only its second step (H5) is new: the raw write buffer, the output size and the encoder side are the default state's.")
    if a.what in HEVC_STATES or a.hevc:
        say("THE HEVC STEP (H19) is a contributed design (contrib/zv-e1/hevc25) that ran once on one PAL ZV-E1: the menu entry XAVC S 4K 25p 100M 4:2:0 8-bit then records HEVC 4:2:0 10-bit")
        say("  (one clip decoded without errors). It changes 7 words of new code and 3 branches in libmpr.so, in memory only. It exists in the menu of a PAL camera (25p); on 59.94 it does nothing visible.")
        say("  Record in that menu entry only. The Sony XML beside the clip still says AVC / 16:9.")
    if a.what in BURST_STATES:
        say("RAW BURST 80 ms (contributed, contrib/zv-e1/burst): the Hi+ interval 100 -> 80 ms. One PAL ZV-E1 measured 12.49 fps over 42 RAW shots (stock 10) with the step of kits before 1.1 (T16).")
        say("  This kit's step (W16) has the same effect by another way and has NOT RUN ON A CAMERA: it changes six pointers in the coprocessor's memory and leaves the table, which the camera saves, alone.")
        say("  Long bursts, heat, AF and image quality were not tested. Nothing is written unless the memory holds the stock words. It changes the stills burst only, not the open-gate states.")
        if a.what == "burst80":
            say("  If this camera ever ran this step from a kit before 1.1: run burst80_putback once and follow the saving steps it prints.")
    if "T17" in steps:
        for line in CLEAR_BURST_LINES:
            say(line)
    if a.what == "dsqmenu":
        say("THE DE-SQUEEZE DISPLAY MENU STEP HAS RUN ON ONE PAL ZV-E1 (2.02, 2026-11-29, after the PAL 25p open-gate state applypal25): Display Option showed the nine choices (3:2, 2:1,")
        say("  2.25:1, 2.39:1, 2.55:1 and 1.33x / 1.5x / 1.6x / 1.7x vertical), and the choices worked in stills and in video. Not yet tried on a camera: a custom key assigned to it, the put back, NTSC.")
        say("  Apply the open-gate state first (its screen step S16 is what the movie lines need; without it only the stills lines work). Sony's own De-Squeeze setting is never touched.")
        say("  If the camera stops, restarts or shows a wrong menu: battery out for 10 seconds returns it to stock. dsqmenu-putback puts the rows back; the code block stays mapped.")
    if "d44" in steps or "d45" in steps:
        say("DE-SQUEEZE AF & TRACKING BOX FIX (desqueeze_af_zv_v1, d43/d44/d45): OFFLINE-EMULATED ONLY, NOT YET TESTED ON PHYSICAL HARDWARE.")
        say("  100% volatile RAM-only (zero flash/NVRAM writes; BKID 0x02cf1744 is never written). Fixes cpActAfWindow & cpActTrackingFrame rescaling + HDMI r0==2 rect gate.")
    if "d47" in steps or "d48" in steps:
        say("1.7x / 1.8x ANAMORPHIC DE-SQUEEZE RATIOS (anamorphic_17_18x_zv_v1, d46/d47/d48): OFFLINE-EMULATED ONLY, NOT YET TESTED ON PHYSICAL HARDWARE.")
        say("  100% volatile RAM-only (zero flash/NVRAM writes; BKID 0x02cf1744 is never written). Adds 1.7x (code 3) & 1.8x (code 4) alongside 1.3x & 2.0x on LCD & HDMI.")
    if a.what == "nr-off":
        say("Noise reduction levers (video): %s. Works standalone or together with open gate." % ", ".join(steps))
    if "V17" in steps:
        for line in CLEAR_NRV_LINES:
            say(line)
    if applying:
        if not new_state and a.what not in NR_STATES + ("dsqmenu", "desqueeze-af", "anamorphic-17-18x"):
            say("These steps have run on one ZV-E1 (2.02, 2026-11-24: 3840x2560 at 24p in XAVC HS 4K, with the MP4 headers saying 3840x2560).")
        say("If anything is not as described: battery out for 10 seconds returns the camera to stock.")
        if with_screen and a.what not in ("hevc25", "burst80") + NR_STATES:
            say("If screen steps of an earlier kit are still in the camera's memory: pull the battery first.")
    elif a.what not in NR_STATES + (CLEAR_NRV,):
        say("It has to follow an apply of this kit.")
    say("A cold boot (battery out for 10 seconds) returns the camera to stock. The power switch puts back only part of it (the encoder side")
    say("stays): so KEEP THE CAMERA SWITCHED ON from now until the script says it is finished.")
    if "V17" in steps:
        say("(One exception: the camera keeps the temporal noise reduction switch, whatever you do with the battery. See above.)")
    if "T17" in steps:
        say("(One exception: the camera may keep an 80 ms interval that a kit before 1.1 wrote. See above.)")
    if a.what in APPLIES or a.what in ("hevc25", "burst80"):
        say("Before you go on: shooting mode stills, a charged battery, and a camera that was cold booted and has not been in movie mode since.")
        say("(If this state is already applied in this power-on, its steps will say NOTHING TO DO: that is fine. If ANOTHER open-gate state is")
        say(" applied, the first step that meets it stops and writes nothing: put that state back, or pull the battery for 10 seconds, first.)")
        say("Step 1 refuses if a movie buffer is open (the camera was in movie mode since it was switched on): then pull the battery and start again.")
    elif a.what in NR_STATES + (CLEAR_NRV,):
        say("Before you go on: shooting mode stills and a charged battery.")
    else:
        say("Before you go on: a charged battery." + (" Press C2 until the rear screen is back at 3:2." if a.what != "screen" and with_screen else ""))
    if input("Firmware version in the camera's menu: ").strip() != FIRMWARE:
        raise SystemExit("Not %s. Nothing was sent." % FIRMWARE)
    if input("Type YES to write to the camera's memory: ").strip() != "YES":
        raise SystemExit("Not confirmed. Nothing was sent.")
    if not a.replug:
        one_session_apply(a.what, plan, applying, new_state)
    for n, k in enumerate(steps if a.replug else (), 1):
        if not wait_for_drive(n == 1):
            raise SystemExit("The camera did not show up as a USB drive. Stopped before step %d (%s)." % (n, k))
        say()
        say("=" * 78)
        say("Step %d of %d: %s, %s" % (n, len(steps), k, zv_run.WRITE_STEPS[k][2]))
        cmd = [sys.executable, "-I", "-B", str(RUNNER), k, "--go", "--writes-memory", "--firmware-shown", FIRMWARE]
        clear = last_result_sha()
        if clear:
            cmd += ["--clear-result", clear]
        rc = subprocess.run(cmd).returncode
        which, f = step_outcome()
        if k == "L14" and which == k and f and f.get("outcome") == "NOTHING WRITTEN":
            say()
            say("Step %d (L14) wrote nothing: a movie buffer is open. Every other step is put back; the raw write buffer keeps the larger size" % n)
            say("(the A7S III's, which stock movie modes use as well) until the next cold boot (battery out for 10 seconds).")
            continue
        if rc or which != k or not f or not f.get("ok"):
            say()
            if k == "L13" and which == k and f and f.get("outcome") == "NOTHING WRITTEN":
                say("STOPPED at step 1 (L13): nothing was written. Most likely a movie buffer is open (the camera was in movie mode since it was")
                say("switched on). Pull the battery for 10 seconds, switch on in STILLS mode, do not go into movie mode, and run the apply again.")
                say("If it stops here again, please send the newest folders in camera_private.")
                raise SystemExit(1)
            say("STOPPED at step %d (%s): %s" % (n, k, "the session did not finish" if rc or which != k or not f else "outcome " + f["outcome"]))
            say("Steps before it are %s. To be sure of the camera's state: cold boot it (battery out for 10 seconds)." % ("applied" if applying else "put back"))
            if new_state:
                say("(To undo the steps that passed without a cold boot: zv_apply.py %s; a step with nothing to undo says NOTHING TO DO.)" % APPLIES[a.what])
            say("If the camera restarted by itself: plug USB in and run dump_info BEFORE you switch it off or take the battery out. Either can clear the camera's log.")
            say("Please send the newest folders in camera_private.")
            raise SystemExit(1)
    say()
    say("All %d steps passed (%s)%s." % (len(steps), a.what, "" if a.replug else ", in one USB connection" + (" after the read-only check" if applying else "")))
    if applying:
        then = ("the steps are gone: its next", "clip is an ordinary one, and dump_info says so.")
        if a.what == "screen":
            then = ("the screen steps are gone,", "and dump_info says so.")
        elif not closing:                            # the HEVC, RAW burst, De-Squeeze menu and noise reduction steps: a dump does not look at their places
            then = ("this step is gone;", "dump_info reads from the camera's own log whether it restarted.")
        say("DONE means that every place was written, and read back from the camera, in this USB session. It holds until the camera restarts. A camera can")
        say("  restart by itself, and that is easy to miss: the screen goes dark for a moment and the camera is on again. Then %s" % then[0])
        say("  %s" % then[1])
    if any(k[0] in "YUZ" for k in steps):
        say("Noise reduction levers %s: %s. A cold boot (battery out for 10 seconds) or putback returns them to stock."
            % ("applied" if applying else "put back", ", ".join(k for k in steps if k[0] in "YUZ")))
    if "V17" in steps:
        for line in NRV_SAVE_LINES:
            say(line)
    if "T17" in steps:
        for line in BURST_SAVE_LINES:
            say(line)
    if with_screen and applying:
        say("The screen steps: in movie mode the rear screen should now show the whole picture at 3:2, filling the 3:2 screen,")
        say("  with the focus frames where the picture is. A circle should look round.")
        say("  C2 in movie mode steps the preview: 3:2 -> 2:1 (1.33x) -> 2.25:1 (1.5x) -> 2.4:1 (1.6x) -> 3:2. The file does not change.")
        say("  While they are applied C2 does nothing else in movie mode (its Step zoom is gone there), and every 16:9 picture is shown at the chosen")
        say("  shape (other movie formats look squeezed). Please report: the screen in each state, the focus frames in each, and anything C2 does that is not this.")
        if movie:
            say("  The closing session below saves a dump that reads the display tables: leave the preview at 3:2 for it.")
    if a.what == "nr-off":
        for line in RESTARTED:
            say(line)
    if applying and a.what not in NR_STATES:
        in_place = None
        if not movie:
            say(">>> Unplug USB. Then switch to MOVIE mode (Still/Movie/S&Q button; it does nothing while USB is connected).")
            say("    If the live view is glitchy: start and stop a short recording, or run dump_info in movie mode.")
            if closing:
                say(">>> Then plug USB in again, still in movie mode, and run dump_info BEFORE you switch the camera off or take the battery out: its last lines")
                say("    say whether the steps are still in place, or whether the camera restarted by itself.")
        else:
            in_place = movie_session(a.what, steps)
        say()
        if in_place is False:
            say("Please send the newest folders in camera_private: the last one holds what was read just now. To try again: battery out for 10 seconds, switch on")
            say("  in stills mode, and run this once more.")
            return
        say("Use only XAVC HS 4K or XAVC S 4K at %s while it is applied: 60p gives a garbage live view and recording at 60p crashed the camera." % fps)
        if "M19" in steps:
            say("The MP4 headers say 3840x2560 (editors open the file at 3:2 without a remux); Sony's XML in and beside the file still says 3840x2160 16:9.")
            say("After the POWER SWITCH (no battery pull) the sensor side was stock but the encoder side and the header height stayed at 2560:")
            say("a 4K clip then came out 3840x2560 with the 16:9 picture letterboxed, and 60p crashed the camera. So after switching off and on:")
            say("battery out for 10 seconds before recording. (open_gate_putback is tried only without a power switch in between.)")
        if a.what in STATES_4224:
            say("THE 4224x2816 STATE. Record a few seconds in %s first, stop, and check on a computer that the clip decodes." % ("XAVC S 4K at 25p" if pal else "XAVC HS 4K at 24p; then XAVC S 4K"))
            say("  Expected: a 4224 x 2816 file, the central 4224 x 2816 of the sensor pixel for pixel, at the record setting's bit rate%s."
                % (" (file size over duration was 280 to 320 Mbps on the 100M settings with --rate300)" if a.rate300 else ""))
            say("  The MP4 headers %s. THE CAMERA CANNOT PLAY THIS SIZE (\"nicht darstellbar\"; once a play attempt hung it): use a computer. Shoot 4K only (the HD layout's plane is out of the pool's use here)."
                % ("keep 3840x2160: MediaInfo shows the stream's 4224x2816" if a.no_meta else "say 4224x2816 (3:2); Sony's XML still says 3840x2160 16:9"))
            say("  To check every frame: contrib/zv-e1/pal4224/check_clip_bands.py CLIP.MP4 (copy the clip off the card first). Please report anything the camera says or a clip that does not decode.")
            say("  After the POWER SWITCH (no battery pull) the encoder side stays applied while the rest is stock: battery out for 10 seconds before recording.")
        elif a.what == "realrows":
            say("THE REAL-ROWS TEST. Record a few seconds in XAVC HS 4K at 24p. Expected: a 3840 x 2560 file as in the default state, a little")
            say("  sharper down the frame (2,816 real rows where the default state has 2,392), with 8 sensor columns and rows left out at each edge.")
            say("  Please report: does it record; the clip; the live view; and send camera_private.")
        for line in RESTARTED:
            say(line)
        say("To return to stock: battery out for 10 seconds.")


if __name__ == "__main__":
    main()
