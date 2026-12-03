"""Design ftpinhibit4_zv_v1 (ZV-E1 2.02; apply only with Wi-Fi Connect ON; part of the hardened FTP v2 stack):
take the camera class-5 start-up inhibit (+1) off the 42 pure FTP / transfer / server / FTPES / SFTP ids.

  APPFW=<appFw.so> python gen_ftpinhibit4_zv.py ZVE1_APPFW AV_CAM_BIN LIVE_DUMPX_RESULT LCDCYCLE_HEADER XR_DIR OUT_DIR

Why v4 replaces ftpinhibit3 (44 -> 42 sites):
  1. Drops ID 23097 (VAL_save_load_settings_operation_destination_SAVE_LOAD_SETTINGS_OPERATION_DESTINATION_MEDIA, 0x7e0e4f4):
     NOT class-5 inhibited (0x456d6c0 = [1, 1, 1]). It is held solely by a kind-5 rule while slot-1 SD card is mounting
     (PRM_media_mount_state_slot1 == MOUNT_RUNNING / NOT_MOUNT). Decrementing it from 1 -> 0 caused an underflow
     (0 -> -1, __assert_fail at exclusion_manager.cpp:1766) ~0.8 s later when the SD card finished mounting.
  2. Drops ID 16620 (VAL_setting_subject_detection_SUBJECT_DETECTION_AUTO, 0x7e07fc0):
     Unrelated to FTP (belongs to Subject Detection Auto).

Every remaining 42 ID is genuinely class-5 inhibited (10 FTP PRMs with fn == 0x28f8e50, their 30 VALs, and
VAL 21442 ON_FTPES / VAL 21443 ON_SFTP under PRM 2581 pid 0x7f3).
Writes OUT_DIR/ftpinhibit4_zv_v1.json and OUT_DIR/expected_mp_ftpinhibit4_zv_v1.h (readcheck.c levels 19 / 20 with -DMP_LD and kind 4).
"""
import collections
import hashlib
import json
import os
import re
import struct
import sys
from pathlib import Path

ZV_SHA = "88146fa5f5844b45de9f20ab5f1750aa6e821e10658af37f88ce7d4d76a833f8"
COUNTERS = 0x7DF7C10
CODE_GUARDS = [(0x0, 16), (0x19149AC, 16), (0x25156D8, 16), (0x2515B0C, 16), (0x2516D04, 16)]
FIRST_LOAD_END = 0x4AFB000
EXCLUDED_IDS = {
    23097: "NOT class-5 inhibited (0x456d6c0=[1,1,1]); held only by kind-5 rule PRM_media_mount_state_slot1==MOUNT_RUNNING/NOT_MOUNT (tgt=2836, a=23097). Zeroing it caused 0->-1 underflow __assert_fail at exclusion_manager.cpp:1766 ~0.8s later when SD mount completed.",
    16620: "Unrelated to FTP (Subject Detection Auto); belongs to autosubject, not FTP UI.",
}


def hx(b):
    return ", ".join("0x%02x" % x for x in b.ljust(16, b"\0"))


def main(zv_path, av_path, dump_path, lcd_header, xr_dir, out_dir):
    z, av = Path(zv_path).read_bytes(), Path(av_path).read_bytes()
    assert hashlib.sha256(z).hexdigest() == ZV_SHA, "not the ZV-E1 2.02 appFw.so"
    sys.path.insert(0, xr_dir)
    os.environ.setdefault("APPFW", zv_path)
    import exclusion_rules_local as X
    t = X.decode("zve1")
    name = t["name"]
    live = {}
    for line in Path(dump_path).read_text(errors="replace").splitlines():
        if line.startswith("appdata "):
            p = line.split()
            live.setdefault(p[1], []).append((int(p[2], 16), bytes.fromhex(p[3])))

    def asm(n):
        ch = sorted(live[n])
        b0 = ch[0][0]
        b = bytearray(ch[-1][0] + len(ch[-1][1]) - b0)
        for va, x in ch:
            b[va - b0:va - b0 + len(x)] = x
        return b0, bytes(b)

    cb, cnt = asm("inhibit_counters")
    sb, st = asm("param_state")
    assert cb == COUNTERS
    n = len(st) // 24
    cur = lambda p: struct.unpack_from("<I", st, p * 24 + 8)[0]
    ctr = lambda i: struct.unpack_from("<I", cnt, i * 4)[0]

    nmap = dict(name) if isinstance(name, dict) else dict(enumerate(name))
    prm = {nme[4:]: i for i, nme in nmap.items() if nme.startswith("PRM_")}
    vals = collections.defaultdict(list)
    for i, nme in nmap.items():
        if nme.startswith("VAL_"):
            rest = nme[4:]
            for k in range(len(rest) - 1, 0, -1):
                if rest[k] == "_" and rest[:k] in prm and not re.search(r"[a-z]", rest[k + 1:]):
                    vals[prm[rest[:k]]].append(i)
                    break
    model = collections.Counter()
    for a in t["actions"]:
        if a["src"] >= n or not (a["sv"] == -1 or cur(a["src"]) == a["sv"]):
            continue
        if a["kind"] == 5:
            model[a["tgt"]] += 1
        elif a["kind"] in (0, 6, 7):
            model[a["a"]] += 1
        elif a["kind"] == 1:
            for v in vals.get(a["tgt"], ()):
                if v != a["b"]:
                    model[v] += 1

    ids = [
        i for i in range(len(cnt) // 4)
        if i < len(name) and ctr(i)
        and any(k in name[i].lower() for k in ("ftp", "transfer", "set_server", "certif"))
        and not name[i].startswith("FUNC_")
        and "still_lock" not in name[i].lower()
    ]
    sel = [i for i in ids if ctr(i) - model.get(i, 0) == 1 and i not in EXCLUDED_IDS]
    assert len(sel) == 42, "expected 42 pure FTP/server/FTPES/SFTP ids, got %d" % len(sel)
    skipped = [(i, ctr(i), model.get(i, 0)) for i in ids if i not in sel]
    print("FTP / server ids with a live counter: %d; pure class-5 count only (counter - rules = 1): %d; left alone: %d" % (len(ids), len(sel), len(skipped)))

    patches, entries = [], []
    for i in sorted(sel):
        va = COUNTERS + 4 * i
        old, new = struct.pack("<I", ctr(i)), struct.pack("<I", ctr(i) - 1)
        assert ctr(i) >= 1 and cb <= va and va + 4 <= cb + len(cnt)
        patches.append(dict(binary="appFw.so", kind="bss", va=hex(va), id=i, name=name[i], old=old.hex(), new=new.hex(), code=False))
        entries.append((va, 4, 4, old, new, "id %d %s" % (i, name[i][:50])))
    entries.sort()
    assert all(a[0] + a[1] <= b[0] for a, b in zip(entries, entries[1:]))
    assert len(entries) <= 400

    lm = []
    for va, nn in CODE_GUARDS:
        assert va + nn <= FIRST_LOAD_END
        lm.append((va, nn, 0, z[va:va + nn], b"", "code guard"))
    lm.sort()
    head = Path(lcd_header).read_text(encoding="utf8")
    av_block = re.search(r"static const struct mp_site mp_av\[\] = \{[^\n]*\n(.*?)\n\};", head, re.S).group(0)
    for m in re.finditer(r"\{ (0x[0-9a-f]+), (\d+), 0, \{ ([^}]*) \}", av_block):
        off, nn, by = int(m.group(1), 16), int(m.group(2)), bytes(int(x, 16) for x in m.group(3).split(","))[:int(m.group(2))]
        assert av[off:off + nn] == by, "av-cam.bin guard %#x differs from the firmware file" % off
    print("checks passed: %d sites (u32 counters, each live value - 1), %d code guards in the first mapping, av-cam.bin guards as in the file" % (len(entries), len(lm)))

    design = dict(
        design="ftpinhibit4_zv_v1",
        title="ZV-E1 2.02: remove camera class-5 start-up inhibit from the 42 pure FTP/server/FTPES/SFTP ids (fixes o19 underflow crash by excluding rule-held ID 23097 SAVE_LOAD_SETTINGS_OPERATION_DESTINATION_MEDIA, and drops unrelated ID 16620 SUBJECT_DETECTION_AUTO)",
        generated_by="gen_ftpinhibit4_zv.py",
        library="appFw.so",
        artifact_sha256={"appFw.so": ZV_SHA},
        build="zve1_202",
        mechanism="readcheck.c levels 19 / 20 with MP_LD, kind 4: 32-bit words in the anonymous read-write mapping that follows appFw.so's data mapping (written through /proc/self/mem)",
        counters_base=hex(COUNTERS),
        engine=dict(inhibit_function="0x2515b0c", class_list_function="0x2516d04", menu_item_getter="0x19149ac", is_inhibited="0x25156d8"),
        dropped_from_ftpinhibit3=[
            {"id": cid, "va": hex(COUNTERS + 4 * cid), "name": name[cid], "reason": reason}
            for cid, reason in EXCLUDED_IDS.items()
        ],
        left_alone=[dict(id=i, name=name[i], counter=c, rules=m) for i, c, m in skipped],
        code_guards=[dict(va=hex(v), len=nn, stock=s.hex()) for v, nn, _, s, _, _ in lm],
        not_checked=[
            "that FTP works end to end: the settings UI was reachable on one PAL ZV-E1 (2.02) with Wi-Fi Connect on; no transfer to a server was tested",
            "that the live counters equal these values at apply time (they include the rules' contributions: Wi-Fi, FTP function, connect method settings); the library refuses otherwise",
            "FUNC_start_all_transfer (counter 5, rule model 1) is left alone",
        ],
        patches=patches,
    )
    out = Path(out_dir)
    with open(out / "ftpinhibit4_zv_v1.json", "w", encoding="utf8", newline="\n") as f:
        f.write(json.dumps(design, indent=1) + "\n")

    avs = [int(m.group(1), 16) for m in re.finditer(r"\{ (0x[0-9a-f]+), \d+, 0, \{", av_block)]
    first = min(avs) & ~0xFFF
    span = ((max(int(m.group(1), 16) + int(m.group(2)) for m in re.finditer(r"\{ (0x[0-9a-f]+), (\d+), 0, \{", av_block)) - first) + 0xFFF) & ~0xFFF
    h = [
        "/* Generated by gen_ftpinhibit4_zv.py from ftpinhibit4_zv_v1.json (ZV-E1 2.02). Do not edit. */",
        "/* appFw.so %s... (2.02). kind 4: 42 pure FTP/server/FTPES/SFTP 32-bit inhibit counters in anonymous .bss (stock = 1, changed = 0); kind 0: guard. */" % ZV_SHA[:16],
        '#define MP_DESIGN "ftpinhibit4_zv_v1"',
        '#define MP_LIB "appFw.so"',
        "#define MP_LD 1                            /* the data table mp_ld[] / mp_ld_foff[] */",
        "#define MP_MAX 400",
        "#define MP_AV_FIRST 0x%xUL                 /* av-cam.bin: two guards only, nothing written there */" % first,
        "#define MP_AV_BYTES 0x%xUL" % span,
        "struct mp_site { u32 off; u8 len; u8 kind; u8 stock[16]; u8 changed[16]; };",
        av_block,
        "static const struct mp_site mp_lm[] = {      /* appFw.so, first mapping: file offset = virtual address */",
    ]
    h += ["    { 0x%x, %d, %d, { %s }, { %s } }," % (v, nn, k, hx(s), hx(c)) for v, nn, k, s, c, _ in lm] + ["};"]
    h.append("static const struct mp_site mp_ld[] = {      /* appFw.so .bss: virtual addresses (the load base is added) */")
    h += ["    { 0x%x, %d, %d, { %s }, { %s } },   /* %s */" % (v, nn, k, hx(s), hx(c), nt) for v, nn, k, s, c, nt in entries] + ["};"]
    h.append("static const u64 mp_ld_foff[] = {           /* unused for kind 4 */")
    h += ["    0," for _ in entries] + ["};"]
    with open(out / "expected_mp_ftpinhibit4_zv_v1.h", "w", encoding="utf8", newline="\n") as f:
        f.write("\n".join(h) + "\n")
    print("wrote", out / "ftpinhibit4_zv_v1.json", out / "expected_mp_ftpinhibit4_zv_v1.h")


if __name__ == "__main__":
    if len(sys.argv) != 7:
        raise SystemExit(__doc__)
    main(*sys.argv[1:])
