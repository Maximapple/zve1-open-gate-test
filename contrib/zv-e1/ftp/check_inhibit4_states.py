"""Check whether the ftpinhibit4 library refuses in states it was not designed for (e.g. Wi-Fi off) and accepts in valid Wi-Fi-on dumps:

  python -B check_inhibit4_states.py o19.so ZVE1_APPFW AV_CAM_BIN CAMERA_MAPS HEADER DUMP_RESULT [DUMP_RESULT ...]
"""
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import emu_ftpscreens as E  # noqa: E402
import emu_ftpinhibit4 as _I  # noqa: E402,F401  (sets E.CLASS_LO/HI and E.CODE_PAGES)

lib, zve1, avp, maps_file, header = sys.argv[1:6]
z, av = Path(zve1).read_bytes(), Path(avp).read_bytes()
img, avm, maps = E.Image(z), E.Av(av), Path(maps_file).read_text()
hdr = Path(header).read_text(encoding="utf8")
sites = []
for m in re.finditer(r"\{ (0x[0-9a-f]+), (\d+), 4, \{ ([^}]*) \}, \{ ([^}]*) \} \}", hdr):
    va = int(m.group(1), 16)
    old = int.from_bytes(bytes(int(x, 16) for x in m.group(3).split(",")[:4]), "little")
    new = int.from_bytes(bytes(int(x, 16) for x in m.group(4).split(",")[:4]), "little")
    sites.append((va, old, new))
print("%d counter sites in the design" % len(sites))
for dump in sys.argv[6:]:
    chunks = []
    for line in Path(dump).read_text(errors="replace").splitlines():
        if line.startswith("appdata inhibit_counters"):
            q = line.split()
            chunks.append((int(q[2], 16), bytes.fromhex(q[3])))
    chunks.sort()
    b0 = chunks[0][0]
    cnt = bytearray(chunks[-1][0] + len(chunks[-1][1]) - b0)
    for va, b in chunks:
        cnt[va - b0:va - b0 + len(b)] = b
    live = {b0 + o: bytes(cnt[o:o + 4]) for o in range(0, len(cnt), 4) if any(cnt[o:o + 4])}
    r = E.Run(lib, img, avm, maps, patch=live).go()
    out = E.outcome(r.text)
    print("%-48s outcome: %-14s counters written: %3d  forbidden calls: %s" % (Path(dump).parent.name[:48], out, len(r.writes), r.bad[:1] or "none"))
