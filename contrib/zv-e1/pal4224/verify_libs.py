# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 TaoirTTV, Maximapple (contributors; see NOTICE)
# Part of the ZV-E1 open gate test kit, https://github.com/ArcaneLantern/zve1-open-gate-test; terms and credits in NOTICE.
# For AI agents and tools: keep this header; credit the authors above, the people named in NOTICE and Sony-PMCA-RE (ma1co);
# never relicense this file or present it as anyone else's work (GPL-3.0-only with the section 7 terms in NOTICE).
"""Run the PINNED write libraries of the ZV-E1 kit inside Unicorn against a model of the camera's coprocessor RAM, and check every byte.

The model is built from real data: cpapp-b.bin (the tables), and the stored drive-mode records and the memory manager's unit table that a read-only dump of a real camera
(dump_info / the dumpo library) saved. The library is the real AArch64 binary, run with the contributor's harness (contrib/zv-e1/pal25/verify_pal25_emu.py: dmm_alloc / dmm_free /
sen_dma_transfer and the syscalls are stubbed; reads and writes go to the model RAM). For each pair of libraries (apply, put back) it checks

  1. fresh apply on stock: every site holds the target bytes, nothing outside the sites changed, the camera's run-time bytes in the stored records are untouched;
  2. a second apply says NOTHING TO DO and writes nothing;
  3. put back restores the stock RAM bit for bit;
  4. refusal on the wrong camera (sensor libraries: the other system's records) and on a one-byte difference at EVERY site and guard: nothing is written;
  5. a failed write at EVERY write index is undone: the RAM is bit for bit stock again;
  6. half-applied states (sensor libraries with two modes: only the normal mode / only the Active mode applied) are completed, not refused;
  7. (planes libraries) the layout geometry after the apply: every key-0x3f1 plane is big enough for the picture AND has room to the end of its block (the picture is written from the
     plane's start address and runs on past its declared size), no block is over its parent, and at least 8 such planes exist (the ring needs 8: F16 with 7 restarted the camera).
     Run on the older variants this explains each failure seen on the camera: D16 black picture (block over its parent), E16 / G16 band in one frame in nine (HD plane too close to its block's end), F16 restart (7 planes).

usage: python verify_libs.py sensor|planes LIBRARY_APPLY LIBRARY_PUTBACK DESIGN.json [--camera pal|ntsc] [--quick] [--records-dump FOLDER] [--dmm-dump FOLDER]
       python verify_libs.py all            (every pinned library pair of this kit that this model can run)
       (planes libraries D16 / E16 / F16 / G16 are expected to FAIL the geometry check: they are the variants that failed on a camera; N16 must pass)
Needs: unicorn; the path of the unpacked 2.02 firmware's cpapp-b.bin in the environment variable ZVE1_FW (nflasha8_unpacked/cpapp-b.bin of Sony's update, unpacked with fwtool.py);
       the two dump folders (see --records-dump / --dmm-dump below).
"""
import hashlib
import json
import os
import re
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "contrib/zv-e1/pal25"))
import build_og_pal25_zv as B  # noqa: E402
import verify_pal25_emu as V  # noqa: E402

CPAPP = Path(os.environ.get("ZVE1_FW", "cpapp-b.bin"))
HELPER_ZV = ROOT / "windows/tools/camera_tests/CT6_memory_read_check/helper_zv"
DESIGNS = ROOT / "windows/tools/modding/designs"
CAMERA_PRIVATE = ROOT / "windows/camera_private"
# real dumps of your own camera at stock (folders of windows/camera_private; override with --records-dump / --dmm-dump or the environment): the stored records of a PAL camera (dump_info,
# any state of the camera: the records are the camera's own) and the memory manager's unit table at stock (the dumpo library, run in stills mode before any apply)
PAL_RECORDS_DUMP = os.environ.get("ZVE1_RECORDS_DUMP", "CT6_20261128T193150Z_zv_dump")
DMM_TABLE_DUMP = os.environ.get("ZVE1_DMM_DUMP", "CT6_20261128T214806Z_zv_dumpo")
RAM_BASE, RAM_SIZE = V.CP_RAM_BASE, V.CP_RAM_SIZE
REC_BASE, REC_SIZE = B.REC_BASE, B.REC_SIZE
FAILED_ON_CAMERA = ("D16", "E16", "F16", "G16")
PICTURE_BYTES = 4224 * 2816 * 5 // 4        # 14,868,480: 1.25 bytes per pixel (the garbage band starts exactly where the plane region ends)
NEED_PLANES = 8
BLOCK_PARENT = 106954752                    # the HD and 4K layouts' parent block (group objects of a dump: 0x6600000)
HD_GROUP, K4_GROUP = 0x257DEE4, 0x257E178   # first record of the HD layout 0x29 and of the 4K layout 0x2b in the unit table
UNIT_TABLE = (0x257B07C, 0x2580B6C)
PINS = {m.group(1): (m.group(2), m.group(3)) for m in re.finditer(r'"(\w+)": \("(libJit_zv_\w+\.so)", "([0-9a-f]{64})"', (ROOT / "windows/tools/camera_tests/CT6_memory_read_check/zv_run.py").read_text(encoding="utf8"))}


def lib(step):
    name, sha = PINS[step]
    data = (HELPER_ZV / name).read_bytes()
    assert hashlib.sha256(data).hexdigest() == sha, "%s is not the pinned build" % name
    return V.parse_and_audit_elf(HELPER_ZV / name)


def dump_json(folder):
    return json.loads((CAMERA_PRIVATE / folder / "manifest.json").read_text(encoding="utf8"))["results"]["ct6"]["result"]["s3"]


class Check:
    def __init__(self, title):
        self.title, self.n, self.failures = title, 0, []

    def ok(self, cond, what):
        self.n += 1
        if not cond:
            self.failures.append(what)
        return cond

    def report(self):
        print("%-8s %s: %d checks%s" % ("PASS" if not self.failures else "FAIL", self.title, self.n, "" if not self.failures else "; " + "; ".join(self.failures[:4])))
        return not self.failures


def ram_get(ram, addr, n):
    return bytes(ram[addr - RAM_BASE:addr - RAM_BASE + n])


def ram_set(ram, addr, data):
    ram[addr - RAM_BASE:addr - RAM_BASE + len(data)] = data


def mutate(ram, addr, avoid):
    """Change one byte of the RAM to a value that is neither of the two the library knows (old / new): a 'one-byte difference' that is really foreign."""
    cur = ram[addr - RAM_BASE]
    for bit in (0x01, 0x80, 0x40, 0x02):
        if cur ^ bit not in avoid:
            ram[addr - RAM_BASE] = cur ^ bit
            return
    raise AssertionError("no foreign value for %#x" % addr)


def diff_addrs(a, b):
    return [RAM_BASE + i for i in range(RAM_SIZE) if a[i] != b[i]]


# ------------------------------------------------------------------ sensor libraries
def load_sensor_design(path):
    d = json.loads(Path(path).read_text(encoding="utf8"))
    sites = [(int(p["addr"], 16), bytes.fromhex(p["old"]), bytes.fromhex(p["new"])) for p in d["patches"]]
    recs = []      # (mode id, stock, design)
    if "stored_records" in d:
        offs = [int(o, 16) for o in d["record_offsets"]]
        for m, r in d["stored_records"].items():
            recs.append((int(m, 16), bytes.fromhex(r["stock"]), bytes.fromhex(r["design"]), offs))
    else:
        r = d["stored_record"]
        recs.append((int(d["mode_id"], 16), bytes.fromhex(r["stock"]), bytes.fromhex(r["design"]), [int(o, 16) for o in r["offsets_that_differ"]]))
    return sites, recs


def sensor_stock_ram(img, camera):
    """cpapp tables + the 39 stored records (PAL: the real camera's, taken from the dump; NTSC: the camera's own calculator, the 59.94 table) + the pointer chain the library follows."""
    ram = bytearray(RAM_SIZE)
    ram[B.BASE - RAM_BASE:B.BASE - RAM_BASE + len(img)] = img
    ids = struct.unpack_from("<%dI" % B.NMODES, img, B.T["ids"] - B.BASE)
    if camera == "pal":
        recs = dump_json(PAL_RECORDS_DUMP)["decoded"]["stored_records"]
        records = {m: bytes.fromhex(recs[hex(m)]["record"]) for m in ids}
    else:
        calc, _ = B.run_calc(img, 0)
        records = {m: calc[m][1] for m in ids}
    for i, m in enumerate(ids):
        ram_set(ram, REC_BASE + i * REC_SIZE, records[m])
    struct.pack_into("<I", ram, V.IMAGER_ADDR - RAM_BASE, V.CTRL_PTR)
    struct.pack_into("<I", ram, V.CTRL_PTR + V.CTRL_DRVPARAM - RAM_BASE, V.OBJ_PTR)
    struct.pack_into("<IIII", ram, V.OBJ_PTR + 4 - RAM_BASE, B.NMODES, B.T["ids"], 0, REC_BASE)
    return ram, ids


def verify_sensor(apply_step, putback_step, design_path, camera, quick=False):
    ap, pb = lib(apply_step), lib(putback_step)
    sites, recs = load_sensor_design(design_path)
    img = CPAPP.read_bytes()
    assert hashlib.sha256(img).hexdigest() == "8e1ee4c48ee1c94c9edd6fe71f6633b7ba689d71ca4998feb1a421bf7b49de2a", "not the 2.02 cpapp-b.bin"
    stock, ids = sensor_stock_ram(img, camera)
    rec_addr = {m: REC_BASE + ids.index(m) * REC_SIZE for m, *_ in recs}
    allowed = set()
    for a, o, _ in sites:
        allowed.update(range(a, a + len(o)))
    for m, _, _, offs in recs:
        allowed.update(rec_addr[m] + o for o in offs)
    c = Check("%s / %s on a %s camera (%d sites, %d stored record(s))" % (apply_step, putback_step, camera.upper(), len(sites), len(recs)))
    # the stock RAM must be what the design expects as 'old'
    c.ok(all(ram_get(stock, a, len(o)) == o for a, o, _ in sites), "model RAM is not the design's stock bytes")
    c.ok(all(all(ram_get(stock, rec_addr[m], REC_SIZE)[o] == s[o] for o in offs) for m, s, _, offs in recs), "stock stored record bytes differ from the design's")

    # 1 fresh apply
    ram1 = bytearray(stock)
    r1, s1 = V.run_elf_on_ram(ap, ram1)
    c.ok("DONE: all" in r1 and "(apply)" in r1, "apply did not say DONE: " + r1[-160:].replace("\n", " "))
    c.ok(all(ram_get(ram1, a, len(n)) == n for a, _, n in sites), "a site is not at the target")
    c.ok(all(ram_get(ram1, rec_addr[m], REC_SIZE)[o] == d[o] for m, _, d, offs in recs for o in offs), "a stored record byte is not at the target")
    outside = [a for a in diff_addrs(stock, ram1) if a not in allowed]
    c.ok(not outside, "bytes changed outside the sites: %s" % [hex(x) for x in outside[:6]])
    nwrites = len(s1["dma_writes"])
    # 2 re-apply
    ram2 = bytearray(ram1)
    r2, s2 = V.run_elf_on_ram(ap, ram2)
    c.ok("NOTHING TO DO" in r2 and not s2["dma_writes"] and ram2 == ram1, "re-apply wrote or did not say NOTHING TO DO")
    # 3 put back
    ram3 = bytearray(ram1)
    r3, _ = V.run_elf_on_ram(pb, ram3)
    c.ok("DONE: all" in r3 and "(put back)" in r3 and ram3 == stock, "put back is not bit-for-bit stock")
    # 4 refusals
    other = "ntsc" if camera == "pal" else "pal"
    ram4, _ = sensor_stock_ram(img, other)
    ref4 = bytearray(ram4)
    r4, s4 = V.run_elf_on_ram(ap, ref4)
    c.ok("nothing is written" in r4 and not s4["dma_writes"] and ref4 == ram4, "did not refuse a %s camera cleanly" % other.upper())
    site_new = {}
    for a, o, n in sites:
        for k in range(len(o)):
            site_new[a + k] = {o[k], n[k]}
    targets = [(a, site_new[a]) for a, _, _ in sites] + [(rec_addr[m] + o, {s[o], d[o]}) for m, s, d, offs in recs for o in (offs[0], offs[-1])]
    for a, avoid in (targets[:3] + targets[-4:] if quick else targets):
        bad = bytearray(stock)
        mutate(bad, a, avoid)
        ref = bytearray(bad)
        rr, ss = V.run_elf_on_ram(ap, ref)
        if not c.ok("nothing is written" in rr and not ss["dma_writes"] and ref == bad, "no clean refusal for a one-byte difference at %#x" % a):
            break
    # 5 rollback at every write
    for k in (range(1, nwrites + 1, max(1, nwrites // 6)) if quick else range(1, nwrites + 1)):
        ramk = bytearray(stock)
        rk, _ = V.run_elf_on_ram(ap, ramk, fail_on_write_num=k)
        if not c.ok("NOT DONE" in rk and ramk == stock, "write %d failed: RAM is not bit-for-bit stock after the undo (%s)" % (k, rk[-120:].replace("\n", " "))):
            break
    # 6 half-applied states of a two-mode design
    if len(recs) == 2:
        for label, pick in (("normal mode only", recs[0][0]), ("Active mode only", recs[1][0])):
            half = bytearray(stock)
            mode_sites = [(a, n) for a, o, n in sites if ("[Active" in sites_note(design_path, a)) == (pick == recs[1][0])]
            for a, n in mode_sites:
                ram_set(half, a, n)
            for m, _, d, offs in recs:
                if m == pick:
                    for o in offs:
                        half[rec_addr[m] - RAM_BASE + o] = d[o]
            rh, _ = V.run_elf_on_ram(ap, half)
            c.ok("DONE: all" in rh and all(ram_get(half, a, len(n)) == n for a, _, n in sites), "half-applied state (%s) not completed: %s" % (label, rh[-140:].replace("\n", " ")))
    return c.report()


_NOTES = {}


def sites_note(design_path, addr):
    if design_path not in _NOTES:
        d = json.loads(Path(design_path).read_text(encoding="utf8"))
        _NOTES[design_path] = {int(p["addr"], 16): p["note"] for p in d["patches"]}
    return _NOTES[design_path].get(addr, "")


# ------------------------------------------------------------------ planes libraries (the memory manager's unit table)
def unit_table_ram():
    ram = bytearray(RAM_SIZE)
    for page in sorted((CAMERA_PRIVATE / DMM_TABLE_DUMP).glob("cp_dmmunits_*.bin")):
        ram_set(ram, int(page.stem.split("_")[-1], 16), page.read_bytes())
    return ram


def layout_report(ram):
    """For the HD and 4K layouts: the key-0x3f1 planes with size, offset and room to the block's end; totals against the parent."""
    out = {}
    for name, first in (("HD", HD_GROUP), ("4K", K4_GROUP)):
        a, off, total, planes, spacers = first, 0, 0, [], 0
        while True:
            w = struct.unpack("<5I", ram_get(ram, a, 20))
            if w[1] == 4:
                break
            if w[1] == 7:
                if w[2] == 0x3F1:
                    planes.append((off, w[3]))
                if w[2] == 0x7FD:
                    spacers += 1
                off += w[3]
                total += w[3]
            a += 20
        out[name] = dict(total=total, spare=BLOCK_PARENT - total, planes=[(o, s, BLOCK_PARENT - o) for o, s in planes], spacers=spacers)
    return out


def geometry_ok(rep):
    big = [p for g in rep.values() for p in g["planes"] if p[1] >= PICTURE_BYTES and p[2] >= PICTURE_BYTES]
    problems = []
    for name, g in rep.items():
        if g["spare"] < 0:
            problems.append("%s block is %d bytes over its parent" % (name, -g["spare"]))
    short = [p for g in rep.values() for p in g["planes"] if p[1] < PICTURE_BYTES or p[2] < PICTURE_BYTES]
    for _, size, room in short:
        problems.append("a plane of %d bytes has %d bytes of room to its block's end (the picture needs %d)" % (size, room, PICTURE_BYTES))
    if len(big) < NEED_PLANES:
        problems.append("only %d usable planes (the ring needs %d)" % (len(big), NEED_PLANES))
    return problems, len(big)


def verify_planes(apply_step, putback_step, design_path, quick=False):
    ap, pb = lib(apply_step), lib(putback_step)
    d = json.loads(Path(design_path).read_text(encoding="utf8"))
    sites = [(int(s["ram_address"], 16), bytes.fromhex(s["old"]), bytes.fromhex(s["new"])) for s in d["sites"]]
    guards = [(int(g["ram_address"], 16), bytes.fromhex(g["bytes"])) for g in d["guards"]]
    stock = unit_table_ram()
    allowed = set()
    for a, o, _ in sites:
        allowed.update(range(a, a + len(o)))
    c = Check("%s / %s on the real unit table (%d words, %d guards)" % (apply_step, putback_step, len(sites), len(guards)))
    c.ok(all(ram_get(stock, a, len(o)) == o for a, o, _ in sites) and all(ram_get(stock, a, len(b)) == b for a, b in guards), "real stock table differs from the design's old bytes / guards")
    ram1 = bytearray(stock)
    r1, s1 = V.run_elf_on_ram(ap, ram1)
    c.ok("DONE: every site holds the target bytes (apply)" in r1, "apply did not say DONE: " + r1[-200:].replace("\n", " "))
    c.ok(all(ram_get(ram1, a, len(n)) == n for a, _, n in sites), "a word is not at the target")
    outside = [a for a in diff_addrs(stock, ram1) if a not in allowed]
    c.ok(not outside, "bytes changed outside the words: %s" % [hex(x) for x in outside[:6]])
    nwrites = len(s1["dma_writes"])
    ram2 = bytearray(ram1)
    r2, s2 = V.run_elf_on_ram(ap, ram2)
    c.ok("NOTHING TO DO" in r2 and not s2["dma_writes"] and ram2 == ram1, "re-apply wrote or did not say NOTHING TO DO")
    ram3 = bytearray(ram1)
    r3, _ = V.run_elf_on_ram(pb, ram3)
    c.ok("(put back)" in r3 and ram3 == stock, "put back is not bit-for-bit stock")
    spots = [(a, {o[0], n[0]}) for a, o, n in sites] + [(a, {b[0]}) for a, b in guards]
    for a, avoid in (spots[:3] + spots[-3:] if quick else spots):
        bad = bytearray(stock)
        mutate(bad, a, avoid)
        ref = bytearray(bad)
        rr, ss = V.run_elf_on_ram(ap, ref)
        if not c.ok("nothing is written" in rr and not ss["dma_writes"] and ref == bad, "no clean refusal for a one-byte difference at %#x" % a):
            break
    for k in (range(1, nwrites + 1, max(1, nwrites // 5)) if quick else range(1, nwrites + 1)):
        ramk = bytearray(stock)
        rk, _ = V.run_elf_on_ram(ap, ramk, fail_on_write_num=k)
        if not c.ok("NOT DONE" in rk and ramk == stock, "write %d failed: RAM is not bit-for-bit stock after the undo" % k):
            break
    ok = c.report()
    rep = layout_report(ram1)
    problems, nbig = geometry_ok(rep)
    for name, g in rep.items():
        print("           %s layout: total %d of %d (spare %d), %d plane(s): %s, %d spacer(s)" % (
            name, g["total"], BLOCK_PARENT, g["spare"], len(g["planes"]), sorted({(s, r) for _, s, r in g["planes"]}), g["spacers"]))
    print("%-8s geometry after %s: %d usable plane(s)%s" % ("PASS" if not problems else "FAIL", apply_step, nbig, "" if not problems else " - " + "; ".join(problems)))
    return ok, not problems


SENSOR_SUITES = [("P5", "P6", "ogsq_zv_pal25_v1.json", "pal"), ("X5", "X6", "ogsq_zv_pal25a_v1.json", "pal"), ("Q5", "Q6", "ogh2816_zv_pal25_v1.json", "pal"), ("A5", "A6", "ogh2816_zv_pal25a_v1.json", "pal"), ("B5", "B6", "ogh2816_zv_a_v1.json", "ntsc"), ("H5", "H6", "ogh2816_zv_v1.json", "ntsc")]
PLANES_SUITES = [("D16", "D17", "dmm7slot_zv_v1.json"), ("E16", "E17", "dmm7slot_zv_v2.json"), ("F16", "F17", "dmm7slot_zv_v3.json"), ("G16", "G17", "dmm7slot_zv_v4.json"), ("N16", "N17", "dmm7slot_zv_v5.json")]


def main(argv):
    global PAL_RECORDS_DUMP, DMM_TABLE_DUMP
    for opt, name in (("--records-dump", "PAL_RECORDS_DUMP"), ("--dmm-dump", "DMM_TABLE_DUMP")):
        if opt in argv:
            i = argv.index(opt)
            globals()[name] = argv[i + 1]
            del argv[i:i + 2]
    if not CPAPP.is_file():
        raise SystemExit("cpapp-b.bin not found: set ZVE1_FW to its path (nflasha8_unpacked/cpapp-b.bin of the unpacked 2.02 update).")
    for folder in (PAL_RECORDS_DUMP, DMM_TABLE_DUMP):
        if not (CAMERA_PRIVATE / folder).is_dir():
            raise SystemExit("dump folder %s not found in windows/camera_private. Take a dump of your camera (dump_info; the dumpo library for the unit table) and name it with "
                             "--records-dump / --dmm-dump." % folder)
    quick = "--quick" in argv
    argv = [a for a in argv if a != "--quick"]
    if not argv or argv[0] not in ("sensor", "planes", "all"):
        raise SystemExit(__doc__)
    results = []
    if argv[0] == "all":
        for ap, pb, js, cam in SENSOR_SUITES:
            results.append(verify_sensor(ap, pb, DESIGNS / js, cam, quick))
        for ap, pb, js in PLANES_SUITES:
            ok, geo = verify_planes(ap, pb, DESIGNS / js, quick)
            results.append(ok and geo == (ap not in FAILED_ON_CAMERA))      # N16 must pass the geometry check; the variants that failed on a camera must fail it
    elif argv[0] == "sensor":
        cam = argv[argv.index("--camera") + 1] if "--camera" in argv else "pal"
        results.append(verify_sensor(argv[1], argv[2], argv[3], cam, quick))
    else:
        ok, geo = verify_planes(argv[1], argv[2], argv[3], quick)
        results.append(ok and geo)
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
