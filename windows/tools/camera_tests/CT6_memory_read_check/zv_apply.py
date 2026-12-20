"""ZV-E1 firmware 2.02: apply, or put back, the open-gate state in the camera's MEMORY. (ZV-E1 port of the A7S III kit,
2026-11-24; made from s3_apply.py. Run once on a ZV-E1, 2026-11-23, without the raw write buffer step: every step applied, then the camera
restarted on entering movie mode. This version adds that step, L13, first.)

  python zv_apply.py apply    [--no-screen] [--no-meta] [--dry-run]
  python zv_apply.py putback  [--no-screen] [--dry-run]
  python zv_apply.py screen | screen-putback  [--dry-run]
  python zv_apply.py apply4224   [--no-screen] [--no-meta | --rate300] [--dry-run]     the 4224x2816 state (NOT RUN ON A CAMERA YET)
  python zv_apply.py putback4224 [--no-screen] [--rate300] [--dry-run]
  python zv_apply.py realrows | realrows-putback [--no-screen] [--no-meta] [--dry-run]  its first half alone, into the proven 3840x2560 file
  every form also takes --selftest, --replug, --movie-check (below)

ONE USB CONNECTION (since 2026-11-29). Every step of a form goes to the camera in ONE service session (one_session.py, the engine the A7 IV
kit uses; it generalises a contributor's fx2_batch.py, which ran on an FX2): one wait for the camera as a USB drive, then each pinned
library in turn, each through the runner's own per-library body, the session stopping at the first step that is not DONE or NOTHING TO DO
(L14 may also write nothing, as before). An apply (and screen) starts that session with the read-only check (zvread_v3): nothing is
written unless it says VERDICT READY, so no separate check session is needed first. Before the live session the whole plan runs on the
simulated camera.
  --replug         the old way: each step in its own USB session, with an unplug and replug of the cable in between; it then starts only
                   if the newest SAVED check says READY.
  --movie-check    after an apply (or screen), the closing read-only session in movie mode described below. OFF by default since
                   2026-11-29 (on the A7S III it corrects a glitchy live view; that the ZV-E1 needs it is not known). --no-movie-check and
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
the read-only dump itself. Nothing is written in that session.

THE 4224x2816 STATE (2026-11-28, built and emulated, NOT RUN ON A CAMERA; the A7S III kit's state on this body): the central 4224 x 2816
of the sensor's 4240 x 2832, pixel for pixel (8 columns and 8 rows left out at each edge; a 4240-wide picture is refused by the camera's
scaler, whose two units each need a width that is a multiple of 32).
  apply4224  five steps, then the two screen steps: L13 raw write buffer size (as in apply), D16 output planes (dmm7slot_zv_v1: the planes
             of the 4K layout grow from 13,271,040 to 14,942,208 bytes, as the FX6 kit's memory step), H5 sensor side with the first stage
             passed one to one (ogh2816_zv_v1: ogsq_zv_v2's sensor cells; front end 4240 x 2816; sampling ratio 27/32), K16 output size
             4224 x 2816 (outsz4224_zv_v1), K19 encoder side on both encoder cores and the MP4 header size (ogfile4224_zv_v1).
             --no-meta: J19 instead of K19 (the MP4 headers keep 3840x2160). --rate300: R19 instead of K19 (the 100M record
             settings record at 300 Mbps; use a V60 / V90 card).
  putback4224  the reverse: C20, S17, K20 (R20 with --rate300), K17, H6, D17, L14.
  realrows   L13, H5, L16, M19 and the screen steps: the new sensor side alone, with the proven 3840x2560 output size and encoder side.
             The file is 3840 x 2560 as in the default state, made from 4224 x 2816 real pixels at scale 1.1 both ways (the default
             state squeezes the rows to 2,392 first). It is the smaller test: only H5 is new in it. realrows-putback undoes it.
The three states share sites: put one back (or pull the battery for 10 seconds) before applying another. A step of one state on a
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
         # the 4224x2816 state (the two memory steps first) and its first half alone into the 3840x2560 file
         "apply4224": ("L13", "D16", "H5", "K16", "K19"), "putback4224": ("K20", "K17", "H6", "D17", "L14"),
         "realrows": ("L13", "H5", "L16", "M19"), "realrows-putback": ("M20", "L17", "H6", "L14"),
         # 12MP 3840x2560 59.94p / 50p open gate (OFFLINE-EMULATED ONLY; VCD SW_VER_45_21_10_0 unverified; layered on L13 + L5 + M19)
         "og60": ("V5", "Y19", "Z19"), "og60-putback": ("Z20", "Y20", "V6"),
         "hs422": ("Z19",), "hs422-putback": ("Z20",)}
APPLIES = {"apply": "putback", "apply4224": "putback4224", "realrows": "realrows-putback"}     # the open-gate states and their put backs
FIT_4224 = zv_run.FIT_4224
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


def wait_for_replug(timeout=900):
    """Wait until the camera has been unplugged and shows up as a USB drive again. False on timeout."""
    end = time.time() + timeout
    while usb_state() != "other":                    # still plugged in, as a drive or in service mode
        if time.time() > end:
            return False
        time.sleep(1)
    while usb_state() != "drive":
        if time.time() > end:
            return False
        time.sleep(2)
    return True


def movie_session(what="apply"):
    """The closing read-only session, taken in movie mode: the camera starts its picture in movie mode when it ends."""
    say()
    say("=" * 78)
    say("One more session, and it only READS. On the A7S III it is what corrected the glitchy live view after the apply.")
    say(">>> 1. Unplug the USB cable.")
    say(">>> 2. Press the Still/Movie/S&Q button until the camera is in MOVIE mode (File Format XAVC HS 4K or XAVC S 4K, 24p).")
    say(">>>    Look at the rear screen for five seconds and remember it: right, or glitchy?")
    say(">>> 3. Plug the USB cable in again, still in MOVIE mode.")
    say(">>> Do NOT switch the camera off: the power switch puts back only part of the state (the encoder side stays).")
    say("If the camera restarts by itself after step 2 (the first test did, without step L13): leave it on, stills mode, replug, and run dump_info.")
    say("Waiting for the unplug and the replug (Ctrl+C to stop; the patch stays applied either way) ...")
    if not wait_for_replug():
        say("The camera did not come back as a USB drive. The steps are applied all the same.")
        say("If the live view is glitchy: start and stop a short recording, or run dump_info in movie mode.")
        return
    cmd = [sys.executable, "-I", "-B", str(RUNNER), "dump", "--go", "--firmware-shown", FIRMWARE]
    clear = last_result_sha()
    if clear:
        cmd += ["--clear-result", clear]
    rc = subprocess.run(cmd).returncode
    which, f = step_outcome()
    say()
    if rc or which != "dump" or not f:
        say("The read-only session did not finish. The steps are applied all the same.")
        say("If the live view is glitchy: start and stop a short recording, or run dump_info in movie mode.")
        return
    column = ((f.get("decoded") or {}).get("sensor_registers") or {}).get("closest_column")
    if column != 1:                                  # the open-gate 4K 24p mode runs sensor register column 1
        say("NOTE: before this session the sensor was not in the open-gate 4K 24p mode (register column %s, not 1)." % column)
        say("      Was the camera in movie mode, at 4K 24p, when you plugged it in? If not: unplug, switch to movie mode, replug, and run dump_info.")
    if what in ("apply4224", "realrows"):
        blk = ((((f.get("decoded") or {}).get("scaler_state") or {}).get("second_scaler_block")) or {}).get("words")
        say("The second scaler's block reads %s; this state as designed: %s (4224 x 2816 from column 8, scale %s)."
            % (blk, FIT_4224, "1" if what == "apply4224" else "1.1 into 3840 x 2560"))
        say("NOT READY in the lines above is expected here: this read-only helper compares with the default state's bytes.")
        say("Each step of the apply checked its own bytes. Before another apply: battery out for 10 seconds, then check_readonly.")
    say(">>> Unplug USB now. The live view should be right.")
    say("    On the A7S III, coming back to movie mode from stills made it glitchy again (purple, lower part black) until a short")
    say("    recording was started and stopped. Please report whether the ZV-E1 does that.")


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


def plan_for(steps, applying):
    """The steps of one session: an apply (or screen) starts with the read-only check, the READY gate in the same connection."""
    return (("check",) if applying else ()) + tuple(steps)


def offline(mode, plan, one):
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
        if n > 1:                                    # (with the check first, the first write is the session's second library)
            say("If the camera does not take a second library in one session: cold boot it and run this again with --replug.")
    say("Please send the newest folders in camera_private.")
    raise SystemExit(1)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=sorted(STEPS))
    ap.add_argument("--dry-run", action="store_true", help="show the steps and what each would send; nothing is sent")
    ap.add_argument("--no-screen", action="store_true", help="with the apply or the put back of a state: only the open-gate steps, without the two screen steps")
    ap.add_argument("--no-meta", action="store_true", help="with apply or realrows: the encoder step without the MP4 header height (L19, ogfile2560_hs_s_zv_v1); with apply4224: without the MP4 header size (J19). The headers say 3840x2160 as before 2026-11-24")
    ap.add_argument("--og60", action="store_true", help="with apply or putback: add 3840x2560 59.94p/50p sensor + descriptors (V5/V6, Y19/Y20; OFFLINE-EMULATED ONLY, VCD SW_VER_45_21_10_0 unverified)")
    ap.add_argument("--hs422", action="store_true", help="with apply/putback --og60: add encoder LD memory bump 0x474 -> 0x486 (Z19/Z20; OFFLINE-EMULATED ONLY)")
    ap.add_argument("--rate300", action="store_true", help="with apply4224 or putback4224: the encoder step R19 / R20, whose 100M record settings record at 300 Mbps")
    ap.add_argument("--screen", action="store_true", help="accepted and ignored: the screen steps are part of apply and putback now")
    ap.add_argument("--selftest", action="store_true", help="each step's self-test on the simulated camera, then the whole plan as one simulated session; nothing is sent")
    ap.add_argument("--replug", action="store_true", help="the old way: each step in its own USB session, with an unplug and replug of the cable in between "
                                                          "(and the newest SAVED check must say READY). Without it every step goes in ONE USB session, "
                                                          "after the read-only check in the same session (since 2026-11-29)")
    ap.add_argument("--movie-check", action="store_true", help="after an apply or screen: the closing read-only session in movie mode (off by default "
                                                               "since 2026-11-29: on the A7S III it corrects a glitchy live view; not known to be needed here)")
    ap.add_argument("--no-movie-check", "--no-movie-session", dest="no_movie_check", action="store_true",
                    help="no closing read-only session (the default; accepted for the earlier launchers)")
    a = ap.parse_args()
    if a.movie_check and a.no_movie_check:
        raise SystemExit("--movie-check and --no-movie-check do not go together. Nothing was sent.")
    if a.dry_run and a.selftest:
        raise SystemExit("--dry-run and --selftest: choose one. Nothing was sent.")
    movie = a.movie_check                            # ZV-E1: off unless asked for
    steps = STEPS[a.what]
    state = a.what in APPLIES or a.what in APPLIES.values()          # an open-gate state or its put back (not the screen steps alone)
    if a.no_screen and not state:
        raise SystemExit("--no-screen goes with the apply or the put back of a state. Nothing was sent.")
    if a.no_meta and a.what not in APPLIES:
        raise SystemExit("--no-meta goes with apply, apply4224 or realrows (the put back's M20 / K20 puts back either encoder step). Nothing was sent.")
    if a.rate300 and (a.what not in ("apply4224", "putback4224") or a.no_meta):
        raise SystemExit("--rate300 goes with apply4224 or putback4224, and not with --no-meta. Nothing was sent.")
    if a.og60 and a.what not in ("apply", "putback"):
        raise SystemExit("--og60 goes with apply or putback (or run og60 / og60-putback standalone). Nothing was sent.")
    if a.hs422 and not (a.og60 and a.what in ("apply", "putback")):
        raise SystemExit("--hs422 goes with apply/putback --og60 (or run hs422 / hs422-putback standalone). Nothing was sent.")
    with_screen = not a.no_screen
    if state and with_screen:
        steps = steps + STEPS["screen"] if a.what in APPLIES else STEPS["screen-putback"] + steps
    if a.no_meta:
        steps = tuple({"M19": "L19", "K19": "J19"}.get(k, k) for k in steps)
    if a.rate300:
        steps = tuple({"K19": "R19", "K20": "R20"}.get(k, k) for k in steps)
    if a.og60:
        extra = ("V5", "Y19", "Z19") if (a.hs422 and a.what == "apply") else ("V5", "Y19") if a.what == "apply" else ("Z20", "Y20", "V6") if a.hs422 else ("Y20", "V6")
        out_steps = []
        for k in steps:
            if a.what == "putback" and k in ("M20", "L20"):
                out_steps.extend(extra)
            out_steps.append(k)
            if a.what == "apply" and k in ("M19", "L19"):
                out_steps.extend(extra)
        steps = tuple(out_steps)
    applying = a.what in APPLIES or a.what == "screen"
    new_state = a.what in ("apply4224", "realrows")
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
    if applying and movie:
        say("  then one read-only session (dump) in movie mode: on the A7S III it corrected the glitchy live view after the apply. Nothing is written in it.")
    if a.dry_run or a.selftest:
        return offline("--dry-run" if a.dry_run else "--selftest", plan, one=not a.replug)
    chk = last_check()
    if applying and a.replug and (chk is None or not chk[1]):
        raise SystemExit("The newest saved read-only check %s. Run the check first and get VERDICT READY (or leave out --replug: the check then "
                         "runs in the same session). Nothing was sent." % ("does not exist" if chk is None else "(%s) does not say READY" % chk[0]))
    say()
    say("This WRITES into the running camera's memory (not its firmware, not its settings).")
    if a.what == "apply4224":
        say("THE 4224x2816 STATE HAS NOT RUN ON A CAMERA YET. Its raw write buffer step and its sensor cells are those of the state that records")
        say("  on a ZV-E1; new here: the output planes (D16; the same words ran on an FX6), the first stage passed one to one (H5), the output size")
        say("  (K16) and the encoder side on both encoder cores (%s). If the camera stops, restarts or shows no picture: that is a result too; see below."
            % ("R19, 300 Mbps" if a.rate300 else "J19" if a.no_meta else "K19"))
    elif a.what == "realrows":
        say("THIS TEST HAS NOT RUN ON A CAMERA YET. Only its second step (H5) is new: the raw write buffer, the output size and the encoder side are the default state's.")
    if applying:
        if not new_state:
            say("These steps have run on one ZV-E1 (2.02, 2026-11-24: 3840x2560 at 24p in XAVC HS 4K, with the MP4 headers saying 3840x2560).")
        say("If anything is not as described: battery out for 10 seconds returns the camera to stock.")
        if with_screen:
            say("If screen steps of an earlier kit are still in the camera's memory: pull the battery first.")
    else:
        say("It has to follow an apply of this kit.")
    say("A cold boot (battery out for 10 seconds) returns the camera to stock. The power switch puts back only part of it (the encoder side")
    say("stays): so KEEP THE CAMERA SWITCHED ON from now until the script says it is finished.")
    if a.what in APPLIES:
        say("Before you go on: shooting mode stills, a charged battery, and a camera that was cold booted and has not been in movie mode since.")
        say("(If this state is already applied in this power-on, its steps will say NOTHING TO DO: that is fine. If ANOTHER open-gate state is")
        say(" applied, the first step that meets it stops and writes nothing: put that state back, or pull the battery for 10 seconds, first.)")
        say("Step 1 refuses if a movie buffer is open (the camera was in movie mode since it was switched on): then pull the battery and start again.")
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
            say("Please send the newest folders in camera_private.")
            raise SystemExit(1)
    say()
    say("All %d steps passed (%s)%s." % (len(steps), a.what, "" if a.replug else ", in one USB connection" + (" after the read-only check" if applying else "")))
    if with_screen and applying:
        say("The screen steps: in movie mode the rear screen should now show the whole picture at 3:2, filling the 3:2 screen,")
        say("  with the focus frames where the picture is. A circle should look round.")
        say("  C2 in movie mode steps the preview: 3:2 -> 2:1 (1.33x) -> 2.25:1 (1.5x) -> 2.4:1 (1.6x) -> 3:2. The file does not change.")
        say("  While they are applied C2 does nothing else in movie mode (its Step zoom is gone there), and every 16:9 picture is shown at the chosen")
        say("  shape (other movie formats look squeezed). Please report: the screen in each state, the focus frames in each, and anything C2 does that is not this.")
        if movie:
            say("  The closing session below saves a dump that reads the display tables: leave the preview at 3:2 for it.")
    if applying:
        if not movie:
            say(">>> BEFORE you unplug: switch to MOVIE mode (Still/Movie/S&Q button). Then unplug USB.")
            say("    If the live view is glitchy: start and stop a short recording, or run dump_info in movie mode.")
        else:
            movie_session(a.what)
        say()
        say("Use only XAVC HS 4K or XAVC S 4K at 24p (23.98p) while it is applied: 60p gives a garbage live view and recording at 60p crashed the camera.")
        if "M19" in steps:
            say("The MP4 headers say 3840x2560 (editors open the file at 3:2 without a remux); Sony's XML in and beside the file still says 3840x2160 16:9.")
            say("After the POWER SWITCH (no battery pull) the sensor side was stock but the encoder side and the header height stayed at 2560:")
            say("a 4K clip then came out 3840x2560 with the 16:9 picture letterboxed, and 60p crashed the camera. So after switching off and on:")
            say("battery out for 10 seconds before recording. (open_gate_putback is tried only without a power switch in between.)")
        if a.what == "apply4224":
            say("THE 4224x2816 STATE. Record a few seconds in XAVC HS 4K at 24p first, stop, and check that the clip plays on a computer; then XAVC S 4K.")
            say("  Expected: a 4224 x 2816 file, the central 4224 x 2816 of the sensor pixel for pixel, at the record setting's bit rate%s."
                % (" (300 Mbps on the 100M settings)" if a.rate300 else ""))
            say("  The MP4 headers %s. The camera will probably not play the clip itself."
                % ("keep 3840x2160: MediaInfo shows the stream's 4224x2816" if a.no_meta else "say 4224x2816 (3:2); Sony's XML still says 3840x2160 16:9"))
            say("  Please report: does it record and stop by itself; the clip (or MediaInfo's text); whether some frames have a band of wrong rows at the")
            say("  top or bottom (about 300 rows: a plane of the old size still in use; go to stills and back to movie, or record again, and say if it goes);")
            say("  the live view; anything the camera says. And send camera_private.")
            say("  After the POWER SWITCH (no battery pull) the encoder side stays applied while the rest is stock: battery out for 10 seconds before recording.")
        elif a.what == "realrows":
            say("THE REAL-ROWS TEST. Record a few seconds in XAVC HS 4K at 24p. Expected: a 3840 x 2560 file as in the default state, a little")
            say("  sharper down the frame (2,816 real rows where the default state has 2,392), with 8 sensor columns and rows left out at each edge.")
            say("  Please report: does it record; the clip; the live view; and send camera_private. If this works, apply4224 is the next test.")
        say("If the camera stops or restarts: do NOT pull the battery yet. Shooting mode stills, replug USB and run dump_info, then send camera_private.")
        say("To return to stock: battery out for 10 seconds.")


if __name__ == "__main__":
    main()
