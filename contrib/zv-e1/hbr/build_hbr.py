"""Build and emulate hbr_zv_v1 / og_highbitrate_zv_v1 (Higher Bitrates 200/300 Mbps for 4K Long-GOP on ZV-E1 2.02):
  libJit_zv_e19.so  readcheck.c level 19: apply (160 av-cam.bin data sites, 0 code sites)
  libJit_zv_e20.so  readcheck.c level 20: put back (bit-exact restore)

Covers all 40 4K Long-GOP profiles (XAVC HS 4K and XAVC S 4K at 23.98p, 25p, and 29.97p) on ZV-E1 2.02:
  - 16 high-tier profiles (qc 21, 24, 26 -> stock 97M / 140M / 200M): raised to 300.0M / 339.97M max / 340.0M buf,
    Level 6.1 (AVC 0x3d, HEVC 0xb7) — byte-identical to R19 (ogfile4224r300_zv_v1) on all 60 overlapping sites.
  - 24 mid/low-tier profiles (qc 32, 33, 34, 36, 39, 41 -> stock 33M..70M): raised to 200.0M
    (AVC: 200M / 200M max / 200M buf, Level 6.0 0x3c; HEVC: 200M / 204M max / 204M buf, Level 6.0 0xb4).

0 overlapping sites with ogfile2560_hs_s_zv_v1/v2 (L19/M19), hevc25_zv_v1 (H19), ogfilesih2560_zv_v1 (s29),
avdec32_zv_v2 (P29), hfr_fallback_zv_v2, or xml3x2_zv_v1 (x36/x37).
Guards width=3840 (+0x04, 2 B) on profile key 3 (0x3a54a4) so K19/J19/R19 (4224x2816) are refused cleanly with 0 writes.

Usage:
  ZV_FW_DIR=/path/to/0700_part_image/dev python build_hbr.py [--verify-only]
"""
import argparse
import hashlib
import json
import os
import struct
import subprocess
import sys
from pathlib import Path

from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_INTR
from unicorn import arm64_const as A

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
CT6 = REPO / "windows/tools/camera_tests/CT6_memory_read_check"
HELPER = CT6 / "helper"
HELPER_ZV = CT6 / "helper_zv"
DESIGNS = REPO / "windows/tools/modding/designs"

DESIGN = "og_highbitrate_zv_v1"
MP_DESIGN = "hbr_zv_v1"
LIBMPR_SHA256 = "e45dde41291cf45dd80897e0d9fa03818c1cdc14ae4d466c64f3d48af419e7cd"
AVCAM_SHA256 = "36b49addab28db7010966b2ac2b89b75a0c99e8a8fa0e33c331f2733d15eb455"
LOAD0 = 0x2C7EE4
AVCAM_PHYS = 0x401000000

AV_CLIP = 0x38D7EC
AV_UNIT = 0x38F848
PROF_ALIGN = 0xA0
KEY3_BASE = 0x3A54A0

KEYS_40 = [
    2, 3, 4, 5, 6, 7,
    101606, 101607, 101608, 101609, 101610, 101611,
    101702, 101703, 101705,
    101900, 101901, 101904, 101905, 101906, 101907,
    102000, 102002, 102003,
    102408, 102409, 102410,
    102500, 102501, 102502, 102503,
    102600, 102601, 102602, 102603, 102604, 102607,
    102908, 102909, 103004,
]
HIGH_QC = {21, 24, 26}
RATE_LABEL = {2: "29.97p", 3: "25p", 5: "23.98p"}

X = lambda n: getattr(A, f"UC_ARM64_REG_X{n}")


def hx(b: bytes) -> str:
    return ", ".join(f"0x{x:02x}" for x in b)


def find_fw_file(fw_dir: Path, rels):
    for rel in rels:
        p = fw_dir / rel
        if p.is_file():
            return p
    raise FileNotFoundError(f"Missing firmware file under {fw_dir}: {rels}")


def load_firmware(fw_dir: Path):
    lm_path = Path(os.environ["ZV_LIBMPR"]) if os.environ.get("ZV_LIBMPR") else find_fw_file(
        fw_dir, ("nflasha15_unpacked/lib/libmpr.so", "nflasha15/lib/libmpr.so", "libmpr.so"))
    av_path = Path(os.environ["ZV_AVCAM"]) if os.environ.get("ZV_AVCAM") else find_fw_file(
        fw_dir, ("nflasha3_unpacked/av-cam.bin", "nflasha3/av-cam.bin", "av-cam.bin"))
    lm = lm_path.read_bytes()
    av = av_path.read_bytes()
    assert hashlib.sha256(lm).hexdigest() == LIBMPR_SHA256, f"libmpr.so sha mismatch: {hashlib.sha256(lm).hexdigest()}"
    assert hashlib.sha256(av).hexdigest() == AVCAM_SHA256, f"av-cam.bin sha mismatch: {hashlib.sha256(av).hexdigest()}"
    return lm, av


def locate_profiles(av: bytes):
    profs = {}
    for off in range(0x3A0000 + PROF_ALIGN, 0x3D5000, 0x100):
        if off + 0x100 > len(av):
            break
        fmt, w, h = struct.unpack_from("<IHH", av, off)
        if w != 3840 or h != 2160:
            continue
        w2, h2 = struct.unpack_from("<II", av, off + 0x34)
        if w2 != 3840 or h2 != 2160:
            continue
        key, neg1 = struct.unpack_from("<Ii", av, off + 0x20)
        if neg1 == -1:
            profs[key] = (off, fmt)
    return profs


def build_design(lm: bytes, av: bytes):
    profs = locate_profiles(av)
    assert profs[3][0] == KEY3_BASE, f"unexpected key 3 offset: 0x{profs[3][0]:x}"
    r19 = json.loads((DESIGNS / "ogfile4224r300_zv_v1.json").read_text(encoding="utf8"))
    r19_map = {int(p["file_off"], 16): p["new"] for p in r19["patches"] if p["binary"] == "av-cam.bin"}

    entries = []
    for key in KEYS_40:
        assert key in profs, f"missing profile key {key}"
        off, fmt = profs[key]
        entries.append((off, key, fmt))
    entries.sort()

    patches = []
    key_guards = []
    r19_same = 0
    r19_diff = 0
    high_cnt = 0
    low_cnt = 0

    for off, key, fmt in entries:
        is_hevc = (fmt == 0x0E)
        rc = struct.unpack_from("<I", av, off + 0x0C)[0]
        qc = struct.unpack_from("<I", av, off + 0x14)[0]
        assert rc in RATE_LABEL, f"unexpected rc={rc} for key={key}"
        codec = "HEVC" if is_hevc else "AVC"
        rate_s = RATE_LABEL[rc]
        key_guards.append((off + 0x20, av[off + 0x20:off + 0x24]))
        assert struct.unpack("<I", key_guards[-1][1])[0] == key

        if qc in HIGH_QC:
            high_cnt += 1
        else:
            low_cnt += 1

        if is_hevc:
            lo, bo, mo, uo = off + 0x9E, off + 0xAC, off + 0xB4, off + 0xBC
            assert av[lo] == 0x96
            if qc in HIGH_QC:
                nl, nb, nm, nu = "b7", "02000000a2e11100", "0900000086280000", "070000007e880200"
                lvl_desc, rate_desc = "150 -> 6.1 (183)", "300.0M / 339.97M max / 340.0M buf"
            else:
                nl, nb, nm, nu = "b4", "08000000ae2f0000", "08000000a2300000", "06000000310a0300"
                lvl_desc, rate_desc = "150 -> 6.0 (180)", "200.0M / 204.0M max / 204.0M buf"
        else:
            lo, bo, mo, uo = off + 0xA7, off + 0xB0, off + 0xB8, off + 0xC0
            assert av[lo] == 0x33
            if qc in HIGH_QC:
                nl, nb, nm, nu = "3d", "02000000a2e11100", "0900000086280000", "070000007e880200"
                lvl_desc, rate_desc = "51 -> 6.1 (61)", "300.0M / 339.97M max / 340.0M buf"
            else:
                nl, nb, nm, nu = "3c", "08000000ae2f0000", "08000000ae2f0000", "06000000effa0200"
                lvl_desc, rate_desc = "51 -> 6.0 (60)", "200.0M / 200.0M max / 200.0M buf"

        specs = [
            ("A2-level", lo, 1, nl, f"{codec} profile key={key} ({rate_s}, qc={qc}): level {lvl_desc}"),
            ("A2-rate",  bo, 8, nb, f"{codec} profile key={key} ({rate_s}): bit_rate +0x{bo - off:x} -> {rate_desc}"),
            ("A2-rate",  mo, 8, nm, f"{codec} profile key={key} ({rate_s}): max_bit_rate +0x{mo - off:x} -> {rate_desc}"),
            ("A2-rate",  uo, 8, nu, f"{codec} profile key={key} ({rate_s}): stream_buffer +0x{uo - off:x} -> {rate_desc}"),
        ]
        for kind, addr, ln, new_h, note in specs:
            old_b = av[addr:addr + ln]
            new_b = bytes.fromhex(new_h)
            assert len(old_b) == len(new_b) == ln and old_b != new_b
            if addr in r19_map:
                if r19_map[addr] == new_h:
                    r19_same += 1
                else:
                    r19_diff += 1
            patches.append({
                "binary": "av-cam.bin",
                "kind": kind,
                "file_off": f"0x{addr:x}",
                "old": old_b.hex(),
                "new": new_h,
                "note": note,
                "code": False,
            })

    assert len(patches) == 160 and (high_cnt, low_cnt) == (16, 24), (len(patches), high_cnt, low_cnt)
    assert (r19_same, r19_diff) == (60, 0), (r19_same, r19_diff)

    # Verify strict non-overlap with ogfile2560_hs_s_zv_v1/v2 and hevc25_zv_v1
    spans = [(int(p["file_off"], 16), len(p["old"]) // 2) for p in patches]
    for fname in ("ogfile2560_hs_s_zv_v1.json", "ogfile2560_hs_s_zv_v2.json", "hevc25_zv_v1.json"):
        for q in json.loads((DESIGNS / fname).read_text(encoding="utf8")).get("patches", []):
            if q.get("binary") == "av-cam.bin":
                a, n = int(q["file_off"], 16), len(q["old"]) // 2
                assert all(s + m <= a or a + n <= s for s, m in spans), f"overlap with {fname} at 0x{a:x}"

    design = {
        "design": DESIGN,
        "mp_design": MP_DESIGN,
        "build": "zve1_202",
        "camera": "ZV-E1, firmware 2.02",
        "title": "Higher bitrates (200M / 300M) and levels for 40 4K Long-GOP profiles (23.98p, 25p, 29.97p)",
        "generated_by": "contrib/zv-e1/hbr/build_hbr.py",
        "source": "Verified directly against ZV-E1 2.02 av-cam.bin (OpenGate Studio GPL-3.0 24p/25p + 30p rate tables)",
        "artifact_sha256": {"av-cam.bin": AVCAM_SHA256},
        "profiles": sorted(KEYS_40),
        "rates": ["23.98p", "25p", "29.97p"],
        "tier_counts": {"300M_L61": high_cnt, "200M_L60": low_cnt},
        "sites": len(patches),
        "guards": len(key_guards) + 3,
        "crosscheck_r19": {"identical": r19_same, "different": r19_diff},
        "patches": patches,
    }
    return design, key_guards


def write_header(design: dict, key_guards: list, lm: bytes, av: bytes, out_path: Path):
    av_sites = [(int(p["file_off"], 16), 1, bytes.fromhex(p["old"]), bytes.fromhex(p["new"])) for p in design["patches"]]
    av_guards = [
        (AV_CLIP + 0x50, av[AV_CLIP + 0x50:AV_CLIP + 0x60]),
        (AV_UNIT + 0x20, av[AV_UNIT + 0x20:AV_UNIT + 0x30]),
        # Guard width=3840 (+0x04, 2 B) on profile key 3 so e19 works on stock & M19 (3840x2560)
        # while cleanly refusing K19/J19/R19 (4224x2816, which rewrite +0x04 to 4224) with 0 writes.
        (KEY3_BASE + 0x04, av[KEY3_BASE + 0x04:KEY3_BASE + 0x06]),
    ] + key_guards
    assert struct.unpack("<4I", av_guards[0][1]) == (1, 3840, 2160, 23)
    assert struct.unpack("<4I", av_guards[1][1]) == (0x486, 0x474, 0x477, 0x47A)
    assert struct.unpack("<H", av_guards[2][1])[0] == 3840

    for ga, gb in av_guards:
        for sa, _, so, _ in av_sites:
            assert ga + len(gb) <= sa or sa + len(so) <= ga, f"av guard 0x{ga:x} overlaps site 0x{sa:x}"
    av_tab = sorted(av_sites + [(ga, 0, gb, b"") for ga, gb in av_guards])
    for k in range(len(av_tab) - 1):
        assert av_tab[k][0] + len(av_tab[k][2]) <= av_tab[k + 1][0], "av entries overlap"

    lm_tab = [(0, 0, lm[:16], b"")]
    first = av_tab[0][0] & ~0xFFF
    last = max(a + len(o) for a, _, o, _ in av_tab)
    span = ((last - first) + 0xFFF) & ~0xFFF
    mp_max = (len(av_tab) + 31) & ~31

    h16 = lambda b: hx(b.ljust(16, b"\0"))
    lines = [
        f"/* Generated by contrib/zv-e1/hbr/build_hbr.py from {DESIGN}.json (ZV-E1 2.02 av-cam.bin {AVCAM_SHA256[:16]}...). Do not edit. */",
        f'#define MP_DESIGN "{MP_DESIGN}"',
        f"#define MP_MAX {mp_max}",
        f"#define MP_AV_FIRST 0x{first:x}UL                 /* file offset of the first page read of av-cam.bin */",
        f"#define MP_AV_BYTES 0x{span:x}UL                  /* whole pages: every entry of mp_av lies inside */",
        "struct mp_site { u32 off; u8 len; u8 kind; u8 stock[16]; u8 changed[16]; };",
        "static const struct mp_site mp_av[] = {      /* av-cam.bin: file offsets */",
    ]
    for off, kind, old, new in av_tab:
        lines.append(f"    {{ 0x{off:x}, {len(old)}, {kind}, {{ {h16(old)} }}, {{ {h16(new)} }} }},")
    lines.append("};")
    lines.append("static const struct mp_site mp_lm[] = {      /* libmpr.so: file offsets (nothing to change; the ELF header guard only) */")
    for off, kind, old, new in lm_tab:
        lines.append(f"    {{ 0x{off:x}, {len(old)}, {kind}, {{ {h16(old)} }}, {{ {h16(new)} }} }},")
    lines.append("};")
    out_path.write_bytes(("\n".join(lines) + "\n").encode("utf8"))
    return first, span, mp_max, av_tab, lm_tab


def compile_libs():
    env = os.environ.copy()
    env["ZIG_PYTHON"] = sys.executable
    subprocess.run(["bash", str(HELPER_ZV / "build_zv_write.sh"), "--only-hbr"], env=env, check=True)
    built = {}
    for step in ("e19", "e20"):
        out = HELPER_ZV / f"libJit_zv_{step}.so"
        raw = out.read_bytes()
        assert len(raw) <= 65520, f"{out.name} too large: {len(raw)}"
        built[step] = (out, hashlib.sha256(raw).hexdigest(), len(raw))
    return built


def apply_design_bytes(design: dict, av: bytes):
    av_b = bytearray(av)
    for p in design["patches"]:
        off = int(p["file_off"], 16)
        new = bytes.fromhex(p["new"])
        av_b[off:off + len(new)] = new
    return bytes(av_b)


def run_so(so_path: Path, lm_mem: bytes, av_mem: bytes, av_read_override=None):
    elf = so_path.read_bytes()
    assert elf[:4] == b"\x7fELF" and struct.unpack_from("<H", elf, 0x12)[0] == 183 and len(elf) <= 65520
    off, es, num = struct.unpack_from("<Q", elf, 0x20)[0], *struct.unpack_from("<HH", elf, 0x36)
    ph = [struct.unpack_from("<IIQQQQQQ", elf, off + k * es) for k in range(num)]
    SO, LIB, AVVA, STACK, STOP = 0x10000000, 0x7F00000000, 0x60000000, 0x40000000, 0x50000000
    lib_map_sz = (LOAD0 + 0xFFF) & ~0xFFF
    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    mu.reg_write(A.UC_ARM64_REG_CPACR_EL1, mu.reg_read(A.UC_ARM64_REG_CPACR_EL1) | (3 << 20))
    for base, size in ((SO, 0x100000), (LIB, lib_map_sz), (AVVA, 0x100000), (STACK, 0x100000), (STOP, 0x1000)):
        mu.mem_map(base, size)
    for p in ph:
        if p[0] == 1:
            mu.mem_write(SO + p[3], elf[p[2]:p[2] + p[5]])
    mu.mem_write(LIB, lm_mem[:LOAD0].ljust(lib_map_sz, b"\0"))
    av_buf = bytearray(av_mem)

    dyn = next(p for p in ph if p[0] == 2)
    tags = {}
    for o in range(dyn[2], dyn[2] + dyn[5], 16):
        t, v = struct.unpack_from("<qQ", elf, o)
        if t == 0:
            break
        assert t != 1, "unexpected DT_NEEDED"
        tags[t] = v
    va2off = lambda va: next(p[2] + va - p[3] for p in ph if p[0] == 1 and p[3] <= va < p[3] + p[5])
    for t, s in ((7, 8), (23, 2)):
        for o in range(va2off(tags[t]), va2off(tags[t]) + tags[s], 24) if t in tags else ():
            where, info, add = struct.unpack_from("<QQq", elf, o)
            assert info & 0xFFFFFFFF == 1027
            mu.mem_write(SO + where, struct.pack("<Q", SO + add))
    ctor = struct.unpack("<Q", mu.mem_read(SO + tags[25], 8))[0]

    st = {"out": bytearray(), "lm_writes": [], "files": {}, "next": 10, "av": None, "pread_hits": 0}
    maps = f"7f00000000-{LIB + lib_map_sz:x} r-xp 00000000 fd:00 42 /usr/lib/libmpr.so\n".encode()

    def cstr(va):
        out = bytearray()
        while (c := mu.mem_read(va + len(out), 1)[0]):
            out.append(c)
        return out.decode()

    def svc(uc, *_):
        nr, a = uc.reg_read(X(8)), [uc.reg_read(X(i)) for i in range(6)]
        ret = 0
        if nr == 56:
            ret = st["next"]
            st["next"] += 1
            st["files"][ret] = [cstr(a[1]), 0]
        elif nr == 57:
            st["files"].pop(a[0])
        elif nr == 63:
            name, pos = st["files"][a[0]]
            chunk = maps[pos:pos + a[2]] if name == "/proc/self/maps" else b""
            if chunk:
                uc.mem_write(a[1], chunk)
            st["files"][a[0]][1] += len(chunk)
            ret = len(chunk)
        elif nr == 64:
            assert st["files"][a[0]][0].endswith("readcheck_result.txt")
            st["out"] += uc.mem_read(a[1], a[2])
            ret = a[2]
        elif nr == 67:
            assert st["files"][a[0]][0] == "/dev/mem"
            o = a[3] - AVCAM_PHYS
            if st["av"] is not None:
                mo, mn = st["av"]
                av_buf[mo:mo + mn] = bytes(uc.mem_read(AVVA, mn))
            data = bytes(av_buf[o:o + a[2]])
            if av_read_override is not None and o == av_read_override[0]:
                st["pread_hits"] += 1
                if st["pread_hits"] == av_read_override[1]:
                    data = bytes(b ^ 0xFF for b in data)
            uc.mem_write(a[1], data)
            ret = a[2]
        elif nr == 68:
            st["lm_writes"].append(a[3] - LIB)
            uc.mem_write(a[3], bytes(uc.mem_read(a[1], a[2])))
            ret = a[2]
        elif nr == 222:
            assert st["files"][a[4]][0] == "/dev/mem"
            mo = a[5] - AVCAM_PHYS
            st["av"] = (mo, a[1])
            uc.mem_write(AVVA, bytes(av_buf[mo:mo + a[1]]))
            ret = AVVA
        elif nr == 215:
            mo, mn = st["av"]
            av_buf[mo:mo + mn] = bytes(uc.mem_read(AVVA, mn))
            st["av"] = None
        elif nr in (61, 175):
            ret = 0
        else:
            raise AssertionError(f"unhandled syscall {nr}")
        uc.reg_write(X(0), ret & 0xFFFFFFFFFFFFFFFF)

    mu.hook_add(UC_HOOK_INTR, svc)
    mu.reg_write(A.UC_ARM64_REG_SP, STACK + 0xF0000)
    mu.reg_write(A.UC_ARM64_REG_LR, STOP)
    mu.emu_start(ctor, STOP, count=200_000_000)
    assert mu.reg_read(A.UC_ARM64_REG_PC) == STOP and not st["files"] and st["av"] is None
    lm_after = bytes(mu.mem_read(LIB, LOAD0)) + lm_mem[LOAD0:]
    return st["out"].decode(), lm_after, bytes(av_buf), st["lm_writes"]


def verify_so_emulation(design: dict, av_tab: list, lm_tab: list, lm: bytes, av: bytes, log: list):
    e19 = HELPER_ZV / "libJit_zv_e19.so"
    e20 = HELPER_ZV / "libJit_zv_e20.so"

    m19 = json.loads((DESIGNS / "ogfile2560_hs_s_zv_v2.json").read_text(encoding="utf8"))
    lm_m19, av_m19 = bytearray(lm), bytearray(av)
    for p in m19["patches"]:
        o, n = int(p["file_off"], 16), bytes.fromhex(p["new"])
        (lm_m19 if p["binary"] == "libmpr.so" else av_m19)[o:o + len(n)] = n
    lm_m19, av_m19 = bytes(lm_m19), bytes(av_m19)

    for label, base_lm, base_av in (("stock", lm, av), ("with M19 applied", lm_m19, av_m19)):
        exp_av = apply_design_bytes(design, base_av)
        rep, lm1, av1, w = run_so(e19, base_lm, base_av)
        assert rep.startswith("readcheck 1 level 19\n") and "DONE: every site holds the target bytes (apply)" in rep, rep
        assert lm1 == base_lm and av1 == exp_av and not w, (label, len(w))

        rep, lm2, av2, w = run_so(e19, lm1, av1)
        assert "NOTHING TO DO" in rep and lm2 == base_lm and av2 == av1 and not w, rep

        rep, lm3, av3, w = run_so(e20, lm1, av1)
        assert rep.startswith("readcheck 1 level 20\n") and "DONE: every site holds the target bytes (put back)" in rep, rep
        assert lm3 == base_lm and av3 == base_av and not w, label

        rep, lm4, av4, w = run_so(e20, lm3, av3)
        assert "NOTHING TO DO" in rep and lm4 == base_lm and av4 == base_av and not w, rep
        log.append(f"PASS B1 ({label}): e19 apply (160 sites, 0 libmpr writes), e19 re-apply no-op, e20 putback bit-exact, e20 re-putback no-op")

    # Refusal test: K19, J19, and R19 (4224x2816) already applied -> refuses cleanly with 0 writes
    for tag4224, fname4224 in (("K19", "ogfile4224_zv_v1.json"), ("J19", "ogfile4224nm_zv_v1.json"), ("R19", "ogfile4224r300_zv_v1.json")):
        d4224 = json.loads((DESIGNS / fname4224).read_text(encoding="utf8"))
        lm_4, av_4 = bytearray(lm), bytearray(av)
        for p in d4224["patches"]:
            o, n = int(p["file_off"], 16), bytes.fromhex(p["new"])
            (lm_4 if p["binary"] == "libmpr.so" else av_4)[o:o + len(n)] = n
        rep, lma, ava, w = run_so(e19, bytes(lm_4), bytes(av_4))
        assert "nothing is written" in rep and lma == bytes(lm_4) and ava == bytes(av_4) and not w, (tag4224, rep)

    # Exhaustive 1-bit flip refusal on EVERY guard (43 av-cam + 1 libmpr) AND EVERY site (160 av-cam)
    flip_count = 0
    for off, _, _, _ in lm_tab:
        blm = bytearray(lm)
        blm[off] ^= 1
        rep, lma, ava, w = run_so(e19, bytes(blm), av)
        assert "nothing is written" in rep and lma == bytes(blm) and ava == av and not w, (hex(off), rep)
        flip_count += 1
    for off, kind, old, new in av_tab:
        bav = bytearray(av)
        # Flip a bit guaranteed not to collide with target byte
        bav[off] ^= 0x80 if (kind == 1 and (old[0] ^ 1) == new[0]) else 1
        rep, lma, ava, w = run_so(e19, lm, bytes(bav))
        assert "nothing is written" in rep and lma == lm and ava == bytes(bav) and not w, (hex(off), kind, rep)
        flip_count += 1
    log.append(f"PASS B2 refusals: K19/J19/R19 (4224x2816) conflicts + all {flip_count} guard/site 1-bit flips refused with 0 writes")

    # Pass-1 kernel-view mismatch refusal + post-write readback mismatch rollback (apply & putback)
    first_site = int(design["patches"][0]["file_off"], 16)
    last_site = int(design["patches"][-1]["file_off"], 16)
    exp_av = apply_design_bytes(design, av)
    rep, lma, ava, w = run_so(e19, lm, av, av_read_override=(first_site, 1))
    assert "differs from the mapping; nothing is written" in rep and lma == lm and ava == av and not w, rep
    for tag, so, bav in (("apply", e19, av), ("putback", e20, exp_av)):
        rep, lma, ava, w = run_so(so, lm, bav, av_read_override=(last_site, 2))
        assert "NOT DONE: a step failed" in rep and lma == lm and ava == bav and not w, (tag, rep)
    log.append("PASS B3 av-cam pread64 checks: pass-1 mismatch refused (0 writes) + post-write readback mismatch rolled back bit-exact (apply & putback)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--verify-only", action="store_true")
    ap.add_argument("--fw-dir", type=Path, default=Path(os.environ.get("ZV_FW_DIR") or (REPO / "work/extracted/zve1_202/0700_part_image/dev")))
    args = ap.parse_args()

    lm, av = load_firmware(args.fw_dir)
    design, key_guards = build_design(lm, av)
    json_path = DESIGNS / f"{DESIGN}.json"
    local_json = HERE / f"{DESIGN}.json"
    hdr_name = f"expected_mp_{MP_DESIGN}.h"
    hdr_path = HELPER / hdr_name
    local_hdr = HERE / hdr_name

    if not args.verify_only:
        text = json.dumps(design, indent=1) + "\n"
        json_path.write_bytes(text.encode("utf8"))
        local_json.write_bytes(text.encode("utf8"))
        first, span, mp_max, av_tab, lm_tab = write_header(design, key_guards, lm, av, hdr_path)
        local_hdr.write_bytes(hdr_path.read_bytes())
        built = compile_libs()
        for step, (path, sha, sz) in built.items():
            print(f"BUILT {path.name}: {sz} bytes, sha256={sha}")
        print(f"MP_AV_FIRST=0x{first:x}, MP_AV_BYTES=0x{span:x}, MP_MAX={mp_max}")
    else:
        assert json_path.exists() and hdr_path.exists()
        _, _, _, av_tab, lm_tab = write_header(design, key_guards, lm, av, Path("/dev/null"))

    log = [f"=== Emulation of {DESIGN} ({MP_DESIGN}: libJit_zv_e19.so / libJit_zv_e20.so) ==="]
    log.append("PASS A1 profile check: 40 4K Long-GOP profiles (23.98p, 25p, 29.97p; 16x 300M/L6.1 + 24x 200M/L6.0), 160 av-cam.bin data sites (0 code sites), R19 crosscheck 60/60 identical")
    verify_so_emulation(design, av_tab, lm_tab, lm, av, log)
    log.append("ALL PASS")
    out_txt = "\n".join(log) + "\n"
    print(out_txt, end="")
    if not args.verify_only:
        (HERE / "emulation_result_hbr.txt").write_bytes(out_txt.encode("utf8"))


if __name__ == "__main__":
    main()
