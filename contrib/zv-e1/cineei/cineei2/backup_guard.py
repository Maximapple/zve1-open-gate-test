"""Guard for the Cine EI 2 put back: reads the SAVED (Backup) Log Shooting value out of a zv_backup_read.py result and says whether a put back is allowed.

Why: while Cine EI is selected the saved Log Shooting value reads 03 (contrib/zv-e1/cineei2/README.md). What a stock camera does at boot with a saved 3 is NOT known.
The safe routine is: set Log-Aufnahme to Aus in the camera menu, read the saved value (it must be 00), then put the step back. The launchers cineei2_putback
(macos/ and windows/) call this file between the read-only Backup readout and the put back, and refuse unless it exits 0.

Pure standard library, never talks to a camera, never writes anything (it only reads the readout text). Every doubt means "refuse".

  python backup_guard.py --parse-only FILE          prints the value found in FILE, exit 0 only when it is 00
  python backup_guard.py --list PRIVATE_DIR         prints the names of the existing *_zv_backup_read session folders (one per line)
  python backup_guard.py --private PRIVATE_DIR --before LISTFILE
                                                    takes the NEWEST session folder that is not in LISTFILE (made by --list before the readout) and applies
                                                    the --parse-only rule to its backup_read.txt; no new folder = refuse

Exit codes: 0 = saved value is 00, a put back is allowed;  3 = saved value is not 00 (refuse: set Log-Aufnahme to Aus);
            4 = no usable value (no new readout, no Log Shooting line, an error or empty value, more than one line, anything else: refuse);  2 = wrong use.
"""
import argparse
import re
import sys
from pathlib import Path

LOG_SHOOTING_ID = 0x02CF1018
LOG_SHOOTING_NAME = "BKID_APP_SETTING_LOG_SHOOTING"
READOUT_DIR_SUFFIX = "_zv_backup_read"
READOUT_FILE = "backup_read.txt"
# one readout line:  0x02cf1018 BKID_APP_SETTING_LOG_SHOOTING                                  00   (the value is the hex of the bytes the camera returned)
_LINE = re.compile(r"^\s*(?:(0x[0-9a-fA-F]{8})\s+)?" + LOG_SHOOTING_NAME + r"(?:\s+(\S.*?))?\s*$")
_ONE_BYTE = re.compile(r"^[0-9a-fA-F]{2}$")

EXIT_OK, EXIT_USAGE, EXIT_NOT_OFF, EXIT_UNKNOWN = 0, 2, 3, 4


def parse_log_shooting(text):
    """The saved Log Shooting value of a zv_backup_read.py readout as an int, or None when it cannot be told for certain.

    None for: not text, no Log Shooting line, more than one such line, a line with another property id, a missing / '(empty)' / '!! error' value,
    a value that is not exactly one byte of hex. A name that only starts like it (BKID_APP_SETTING_LOG_SHOOTING_X) is not the property."""
    if not isinstance(text, str):
        return None
    found = []
    for line in text.splitlines():
        if LOG_SHOOTING_NAME not in line:
            continue
        m = _LINE.match(line)
        if m is None:                                   # the name occurs but not as this exact line shape: fields, a longer name, junk
            found.append(None)
            continue
        pid, value = m.group(1), m.group(2)
        if pid is not None and int(pid, 16) != LOG_SHOOTING_ID:
            found.append(None)
            continue
        found.append(int(value, 16) if value is not None and _ONE_BYTE.match(value) else None)
    if len(found) != 1:                                 # none, or two lines that could disagree
        return None
    return found[0]


def list_readouts(private):
    """Names of the readout session folders (CT6_<UTC time>_zv_backup_read) in the private folder, oldest first (the names sort by time)."""
    p = Path(private)
    if not p.is_dir():
        return []
    return sorted(d.name for d in p.iterdir() if d.is_dir() and d.name.startswith("CT6_") and d.name.endswith(READOUT_DIR_SUFFIX))


def newest_new_readout(private, before_names):
    """The newest readout folder that did not exist before (name not in before_names), or None."""
    new = [n for n in list_readouts(private) if n not in set(before_names)]
    return Path(private) / new[-1] if new else None


def verdict_for_file(path):
    """(exit code, message) for one readout file."""
    try:
        text = Path(path).read_text(encoding="utf-8", errors="strict")
    except (OSError, UnicodeError) as e:
        return EXIT_UNKNOWN, "REFUSED: cannot read %s (%s)." % (path, e.__class__.__name__)
    v = parse_log_shooting(text)
    if v is None:
        return EXIT_UNKNOWN, "REFUSED: the readout has no single, readable Log Shooting value (%s)." % path
    if v != 0:
        return EXIT_NOT_OFF, "REFUSED: the saved Log Shooting value is %02x, not 00. Set Log-Aufnahme to Aus in the camera menu, then run this again." % v
    return EXIT_OK, "OK: the saved Log Shooting value is 00."


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--parse-only", metavar="FILE", help="check one backup_read.txt (nothing else is touched)")
    ap.add_argument("--list", metavar="PRIVATE_DIR", help="print the existing zv_backup_read session folder names")
    ap.add_argument("--private", metavar="PRIVATE_DIR", help="the camera_private folder (with --before)")
    ap.add_argument("--before", metavar="LISTFILE", help="the output of --list taken before the readout (with --private)")
    a = ap.parse_args(argv)
    if a.list is not None and a.parse_only is None and a.private is None and a.before is None:
        for n in list_readouts(a.list):
            print(n)
        return EXIT_OK
    if a.parse_only is not None and a.list is None and a.private is None and a.before is None:
        code, msg = verdict_for_file(a.parse_only)
        print(msg)
        return code
    if a.private is not None and a.before is not None and a.list is None and a.parse_only is None:
        try:
            before = [x.strip() for x in Path(a.before).read_text(encoding="utf-8").splitlines() if x.strip()]
        except (OSError, UnicodeError):
            print("REFUSED: the list of readouts taken before the run cannot be read.")
            return EXIT_UNKNOWN
        d = newest_new_readout(a.private, before)
        if d is None:
            print("REFUSED: the readout left no new session folder (camera not connected, run stopped or refused?).")
            return EXIT_UNKNOWN
        code, msg = verdict_for_file(d / READOUT_FILE)
        print(msg)
        return code
    ap.print_usage(sys.stderr)
    return EXIT_USAGE


if __name__ == "__main__":
    sys.exit(main())
