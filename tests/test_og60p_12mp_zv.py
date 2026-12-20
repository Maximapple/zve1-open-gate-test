# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
"""Offline tests for ZV-E1 2.02 12MP 3840x2560 59.94p / 50p open gate (V5/V6, Y19/Y20, Z19/Z20).

OFFLINE-EMULATED ONLY - not yet tested on physical hardware.
CAVEAT: ZV-E1 2.02 ships vcd_firmware_imola2.bin SW_VER_45_21_10_0 (327 KB smaller than SW_VER_46_21_02_0).
"""
import hashlib
import json
import os
import re
import struct
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CT6 = ROOT / "windows/tools/camera_tests/CT6_memory_read_check"
HELPER = CT6 / "helper"
LIBS = CT6 / "helper_zv"
DESIGNS = ROOT / "windows/tools/modding/designs"
sys.path.insert(0, str(CT6))
import zv_run  # noqa: E402

CP_SHA = "8e1ee4c48ee1c94c9edd6fe71f6633b7ba689d71ca4998feb1a421bf7b49de2a"
AV_SHA = "36b49addab28db7010966b2ac2b89b75a0c99e8a8fa0e33c331f2733d15eb455"
LM_SHA = "e45dde41291cf45dd80897e0d9fa03818c1cdc14ae4d466c64f3d48af419e7cd"
CP_BASE = 0x108000


def _find_fw():
    env = os.environ.get("ZV_FW_DIR")
    roots = [Path(env)] if env else []
    roots.append(ROOT / "windows/work/extracted/zve1_202")
    for r in roots:
        for cp_rel in ("0700_part_image/dev/nflasha8/cpapp-b.bin", "0700_part_image/dev/nflasha8_unpacked/cpapp-b.bin"):
            for av_rel in ("0700_part_image/dev/nflasha7_unpacked/av-cam.bin", "0700_part_image/dev/nflasha3_unpacked/av-cam.bin"):
                for lm_rel in ("0700_part_image/dev/nflasha15/lib/libmpr.so", "0700_part_image/dev/nflasha15_unpacked/lib/libmpr.so"):
                    cp, av, lm = r / cp_rel, r / av_rel, r / lm_rel
                    if cp.is_file() and av.is_file() and lm.is_file():
                        if (hashlib.sha256(cp.read_bytes()).hexdigest() == CP_SHA
                                and hashlib.sha256(av.read_bytes()).hexdigest() == AV_SHA
                                and hashlib.sha256(lm.read_bytes()).hexdigest() == LM_SHA):
                            return cp, av, lm
    return None


def _plan(*args):
    r = subprocess.run([sys.executable, "-I", "-B", str(CT6 / "zv_apply.py"), *args, "--dry-run"],
                       capture_output=True, text=True, encoding="utf8", errors="replace")
    steps = []
    for ln in r.stdout.splitlines():
        p = ln.split()
        if len(p) >= 2 and ln.startswith("  ") and p[0].endswith(".") and p[0][:-1].isdigit():
            steps.append(p[1])
    return r.returncode, steps, r.stdout + r.stderr


def _parse_mp_header(path):
    t = path.read_text(encoding="ascii")
    out = {}
    for name in ("mp_av", "mp_lm"):
        body = t.split("struct mp_site %s[] = {" % name)[1].split("};")[0]
        rows = []
        for a, n, k, s, c in re.findall(r"\{ (0x[0-9a-f]+), (\d+), (\d+), \{ ([^}]*) \}, \{ ([^}]*) \} \}", body):
            sb = bytes(int(x, 16) for x in s.split(","))[:int(n)]
            cb = bytes(int(x, 16) for x in c.split(","))[:int(n)]
            rows.append((int(a, 16), int(n), int(k), sb, cb))
        out[name] = rows
    first = int(re.search(r"MP_AV_FIRST (0x[0-9a-f]+)UL", t).group(1), 16)
    span = int(re.search(r"MP_AV_BYTES (0x[0-9a-f]+)UL", t).group(1), 16)
    return out, first, span


class ZvOg60WiringTests(unittest.TestCase):
    def test_pins_and_sizes(self):
        for k, design in (("V5", b"ogsq60_zv_v1"), ("V6", b"ogsq60_zv_v1"),
                          ("Y19", b"ogfile2560_60p_zv_v1"), ("Y20", b"ogfile2560_60p_zv_v1"),
                          ("Z19", b"encmem_zv_v1"), ("Z20", b"encmem_zv_v1")):
            name, sha, _ = zv_run.WRITE_STEPS[k]
            data = (LIBS / name).read_bytes()
            self.assertLessEqual(len(data), 65520, "%s exceeds 65520 B" % name)
            self.assertEqual(hashlib.sha256(data).hexdigest(), sha, "%s SHA mismatch" % k)
            self.assertIn(design, data)

    def test_levels_and_names_unique(self):
        want = {"V5": 1105, "V6": 1106, "Y19": 1219, "Y20": 1220, "Z19": 1419, "Z20": 1420}
        self.assertEqual({k: zv_run.LEVELS[k] for k in want}, want)
        self.assertFalse(set(want.values()) & {v for k, v in zv_run.LEVELS.items() if k not in want})
        names = [v[0].lower() for v in zv_run.WRITE_STEPS.values()]
        self.assertEqual(len(names), len(set(names)))

    def test_designs_and_no_overlap(self):
        sq = json.loads((DESIGNS / "ogsq60_zv_v1.json").read_text(encoding="utf-8"))
        og = json.loads((DESIGNS / "ogfile2560_60p_zv_v1.json").read_text(encoding="utf-8"))
        em = json.loads((DESIGNS / "encmem_zv_v1.json").read_text(encoding="utf-8"))
        self.assertEqual(len(sq["required_sites"]), 2)
        self.assertEqual(len(sq["patches"]), 19)
        self.assertEqual(len(og["descriptors"]), 26)
        self.assertEqual(len(og["patches"]), 90)
        self.assertEqual(len(em["patches"]), 1)
        self.assertTrue(all(d["one_core"] == 1 for d in og["descriptors"]))
        self.assertEqual(em["patches"][0]["file_off"], "0x38f87c")
        self.assertEqual(em["patches"][0]["old"], "74040000")
        self.assertEqual(em["patches"][0]["new"], "86040000")

        og_ranges = [(int(p["file_off"], 16), int(p["file_off"], 16) + len(bytes.fromhex(p["old"]))) for p in og["patches"]]
        for fn in ("ogfile2560_hs_s_zv_v2.json", "ogfile2560_hs_s_zv_v1.json", "ogfile4224_zv_v1.json", "ogfile4224r300_zv_v1.json"):
            other = json.loads((DESIGNS / fn).read_text(encoding="utf-8"))
            for op in other["patches"]:
                if op["binary"] != "av-cam.bin":
                    continue
                oa = int(op["file_off"], 16)
                ob = oa + len(bytes.fromhex(op["old"]))
                self.assertFalse(any(wa < ob and oa < wb for wa, wb in og_ranges), "overlap with %s at %#x" % (fn, oa))

    def test_plans(self):
        self.assertEqual(_plan("og60")[1], ["V5", "Y19", "Z19"])
        self.assertEqual(_plan("og60-putback")[1], ["Z20", "Y20", "V6"])
        self.assertEqual(_plan("hs422")[1], ["Z19"])
        self.assertEqual(_plan("hs422-putback")[1], ["Z20"])
        rc, steps, out = _plan("apply", "--og60", "--hs422")
        self.assertEqual((rc, steps), (0, ["check", "L13", "L5", "L16", "M19", "V5", "Y19", "Z19", "S16", "C19"]), out)
        rc, steps, out = _plan("putback", "--og60", "--hs422")
        self.assertEqual((rc, steps), (0, ["C20", "S17", "Z20", "Y20", "V6", "M20", "L17", "L6", "L14"]), out)
        rc, steps, out = _plan("apply")
        self.assertEqual((rc, steps), (0, ["check", "L13", "L5", "L16", "M19", "S16", "C19"]), out)


def _load_elf64(mu, lib_bytes, base, stubs=None):
    e_phoff = struct.unpack_from("<Q", lib_bytes, 32)[0]
    e_phentsize, e_phnum = struct.unpack_from("<HH", lib_bytes, 54)
    init_arr = None
    init_sz = 0
    for i in range(e_phnum):
        off = e_phoff + i * e_phentsize
        p_type, _p_flags, p_offset, p_vaddr, _p_paddr, p_filesz, _p_memsz, _p_align = struct.unpack_from("<IIQQQQQQ", lib_bytes, off)
        if p_type == 1:
            mu.mem_write(base + p_vaddr, lib_bytes[p_offset : p_offset + p_filesz])
        elif p_type == 2:
            for j in range(0, p_filesz, 16):
                tag, val = struct.unpack_from("<qQ", lib_bytes, p_offset + j)
                if tag == 25:
                    init_arr = base + val
                elif tag == 27:
                    init_sz = val
                elif tag == 0:
                    break
    e_shoff = struct.unpack_from("<Q", lib_bytes, 40)[0]
    e_shentsize, e_shnum = struct.unpack_from("<HH", lib_bytes, 58)
    dynsym = dynstr = None
    for i in range(e_shnum):
        so = e_shoff + i * e_shentsize
        sh_type = struct.unpack_from("<I", lib_bytes, so + 4)[0]
        sh_off, sh_sz, sh_link = struct.unpack_from("<QQI", lib_bytes, so + 24)
        if sh_type == 11:
            dynsym = (sh_off, sh_sz)
            str_so = e_shoff + sh_link * e_shentsize
            str_off, str_sz = struct.unpack_from("<QQ", lib_bytes, str_so + 24)
            dynstr = lib_bytes[str_off : str_off + str_sz]
    for i in range(e_shnum):
        so = e_shoff + i * e_shentsize
        sh_type = struct.unpack_from("<I", lib_bytes, so + 4)[0]
        if sh_type == 4:
            sh_off, sh_sz = struct.unpack_from("<QQ", lib_bytes, so + 24)
            for j in range(0, sh_sz, 24):
                r_off, r_info, r_add = struct.unpack_from("<QQq", lib_bytes, sh_off + j)
                rt, sym_i = r_info & 0xFFFFFFFF, r_info >> 32
                if rt == 1027:
                    mu.mem_write(base + r_off, struct.pack("<Q", base + r_add))
                elif rt in (1025, 1026) and stubs and dynsym and dynstr:
                    st_name = struct.unpack_from("<I", lib_bytes, dynsym[0] + sym_i * 24)[0]
                    sname = dynstr[st_name : dynstr.find(b"\x00", st_name)].decode("ascii", "replace")
                    if sname in stubs:
                        mu.mem_write(base + r_off, struct.pack("<Q", stubs[sname]))
    assert init_arr and init_sz >= 8
    return struct.unpack("<Q", mu.mem_read(init_arr, 8))[0]


def _emu_mp_lib(lib_bytes, av0, lm0, av_first, av_span, allowed):
    from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_INTR
    from unicorn import arm64_const as A

    BASE, STACK, RET_STUB = 0x10000000, 0x20000000, 0x30000000
    AV_VA, LM_AT, AVCAM_PHYS = 0x40000000, 0x7F82D15000, 0x401000000
    LM_MAP = (len(lm0) + 0xFFF) & ~0xFFF
    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    mu.mem_map(BASE, 0x20000); mu.mem_map(STACK, 0x20000); mu.mem_map(RET_STUB, 0x1000)
    mu.mem_write(RET_STUB, struct.pack("<I", 0xD65F03C0))
    mu.mem_map(LM_AT, LM_MAP); mu.mem_write(LM_AT, bytes(lm0))
    ctor = _load_elf64(mu, lib_bytes, BASE)
    av, lm = bytearray(av0), bytearray(lm0)
    state = {"av_map": None, "maps_pos": 0, "result": bytearray(), "violations": [], "writes": 0}
    MAPS = b"5500000000-5500010000 r-xp 00000000 b3:0f 11 /usr/bin/pmcacmd\n%x-%x r-xp 00000000 b3:0f 4242 /usr/lib/libmpr.so\n" % (LM_AT, LM_AT + LM_MAP)

    def cstr(addr):
        out = bytearray()
        for k in range(256):
            b = bytes(mu.mem_read(addr + k, 1))
            if b == b"\x00": break
            out += b
        return out.decode("ascii", "replace")

    def on_intr(uc, _intno, _):
        nr = uc.reg_read(A.UC_ARM64_REG_X8)
        a0, a1, a2, a3, a4, a5 = [uc.reg_read(getattr(A, "UC_ARM64_REG_X%d" % k)) for k in range(6)]
        ret = 0
        if nr == 56:
            p = cstr(a1)
            ret = 4 if p == "/dev/mem" else 5 if p == "/proc/self/maps" else 6 if p == "/proc/self/mem" else 3 if (p.endswith(".txt") or "result" in p or "/tmp" in p or "/mnt" in p or "/dev/shm" in p) else -2
            if ret == 5: state["maps_pos"] = 0
        elif nr == 57: ret = 0
        elif nr == 63 and a0 == 5:
            chunk = MAPS[state["maps_pos"] : state["maps_pos"] + a2]
            uc.mem_write(a1, chunk); state["maps_pos"] += len(chunk); ret = len(chunk)
        elif nr == 64:
            if a0 == 3: state["result"] += bytes(uc.mem_read(a1, a2))
            ret = a2
        elif nr == 67 and a0 == 4:
            off = a3 - AVCAM_PHYS
            if state["av_map"] and av_first <= off and off + a2 <= av_first + state["av_map"]:
                uc.mem_write(a1, bytes(uc.mem_read(AV_VA + off - av_first, a2))); ret = a2
            else:
                state["violations"].append("pread64 OOB %#x+%#x" % (off, a2)); ret = -14
        elif nr == 68 and a0 == 6:
            data = bytes(uc.mem_read(a1, a2))
            uc.mem_write(a3, data); lm[a3 - LM_AT : a3 - LM_AT + a2] = data; ret = a2
        elif nr == 222:
            if a4 == 4 and a5 == AVCAM_PHYS + av_first and a1 == av_span:
                uc.mem_map(AV_VA, a1); uc.mem_write(AV_VA, bytes(av[av_first : av_first + a1]))
                state["av_map"] = a1; ret = AV_VA
            else:
                state["violations"].append("bad mmap"); ret = -1
        elif nr == 215:
            if state["av_map"] and a0 == AV_VA:
                got = bytes(uc.mem_read(AV_VA, state["av_map"]))
                for k, (x, y) in enumerate(zip(av[av_first : av_first + state["av_map"]], got)):
                    if x != y:
                        if y not in allowed.get(("av", av_first + k), ()):
                            state["violations"].append("av %#x %02x->%02x" % (av_first + k, x, y))
                        state["writes"] += 1
                av[av_first : av_first + state["av_map"]] = got
                uc.mem_unmap(AV_VA, state["av_map"]); state["av_map"] = None
            ret = 0
        elif nr in (82, 83): ret = 0
        else: ret = -38
        uc.reg_write(A.UC_ARM64_REG_X0, ret & 0xFFFFFFFFFFFFFFFF)

    mu.hook_add(UC_HOOK_INTR, on_intr)
    mu.reg_write(A.UC_ARM64_REG_SP, STACK + 0x1F000); mu.reg_write(A.UC_ARM64_REG_LR, RET_STUB)
    mu.reg_write(A.UC_ARM64_REG_CPACR_EL1, 3 << 20)
    mu.emu_start(ctor, RET_STUB, count=2_000_000)
    txt = state["result"].decode("utf-8", "replace")
    outcome = "UNKNOWN"
    for line in txt.splitlines():
        low = line.lower()
        if "nothing is written" in low or "nothing written" in low or "refused" in low:
            outcome = "NOTHING WRITTEN"
        elif "nothing to do" in low or "already applied" in low or "already as in the file" in low:
            outcome = "NOTHING TO DO"
        elif "applied:" in low or "put back:" in low or "result: done" in low or "-> done" in low or (line.startswith("== ") and "written" in low and "nothing" not in low):
            if outcome == "UNKNOWN": outcome = "DONE"
    if outcome == "UNKNOWN" and "!! " not in txt and state["writes"] > 0:
        outcome = "DONE"
    return av, lm, txt, outcome, state["violations"]


def _emu_cp_lib(lib_bytes, cp_mem_init, allowed_ranges):
    from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_CODE, UC_HOOK_INTR
    from unicorn import arm64_const as A

    BASE, STACK, RET_STUB = 0x10000000, 0x20000000, 0x30000000
    DMA_PHYS, DMA_VA, DMA_SZ = 0x420000000, 0x50000000, 0x4000
    STUB_ALLOC, STUB_FREE, STUB_DMA = 0x30000100, 0x30000110, 0x30000120
    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    mu.mem_map(BASE, 0x20000); mu.mem_map(STACK, 0x20000); mu.mem_map(RET_STUB, 0x1000); mu.mem_map(DMA_VA, DMA_SZ)
    for addr in (RET_STUB, STUB_ALLOC, STUB_FREE, STUB_DMA):
        mu.mem_write(addr, struct.pack("<I", 0xD65F03C0))
    stubs = {"_Z9dmm_allocjPj": STUB_ALLOC, "_Z8dmm_freej": STUB_FREE, "sen_dma_transfer": STUB_DMA}
    ctor = _load_elf64(mu, lib_bytes, BASE, stubs=stubs)
    cp = dict(cp_mem_init)
    state = {"result": bytearray(), "violations": []}

    def on_stub(uc, addr, _sz, _):
        if addr == STUB_ALLOC:
            uc.mem_write(uc.reg_read(A.UC_ARM64_REG_X1), struct.pack("<I", 77))
            uc.reg_write(A.UC_ARM64_REG_X0, DMA_PHYS)
        elif addr == STUB_FREE:
            uc.reg_write(A.UC_ARM64_REG_X0, 0)
        elif addr == STUB_DMA:
            d, src, dst, n = [uc.reg_read(getattr(A, "UC_ARM64_REG_X%d" % k)) for k in range(4)]
            if d == 0:
                uc.mem_write(DMA_VA + (dst - DMA_PHYS), bytes(cp.get(src + k, 0) for k in range(n)))
            else:
                data = bytes(uc.mem_read(DMA_VA + (src - DMA_PHYS), n))
                for k, b in enumerate(data):
                    a = dst + k
                    if b != cp.get(a, 0) and not any(lo <= a < hi for lo, hi in allowed_ranges):
                        state["violations"].append("cp %#x %02x->%02x" % (a, cp.get(a, 0), b))
                    cp[a] = b
            uc.reg_write(A.UC_ARM64_REG_X0, 0)

    def cstr(addr):
        out = bytearray()
        for k in range(256):
            b = bytes(mu.mem_read(addr + k, 1))
            if b == b"\x00": break
            out += b
        return out.decode("ascii", "replace")

    def on_intr(uc, _intno, _):
        nr = uc.reg_read(A.UC_ARM64_REG_X8)
        a0, a1, a2 = [uc.reg_read(getattr(A, "UC_ARM64_REG_X%d" % k)) for k in range(3)]
        ret = 0
        if nr == 56:
            p = cstr(a1)
            ret = 4 if p == "/dev/mem" else 3 if (p.endswith(".txt") or "result" in p or "/tmp" in p or "/mnt" in p or "/dev/shm" in p) else -2
        elif nr == 57: ret = 0
        elif nr == 64:
            if a0 == 3: state["result"] += bytes(uc.mem_read(a1, a2))
            ret = a2
        elif nr == 222: ret = DMA_VA
        elif nr in (215, 82, 83): ret = 0
        else: ret = -38
        uc.reg_write(A.UC_ARM64_REG_X0, ret & 0xFFFFFFFFFFFFFFFF)

    mu.hook_add(UC_HOOK_CODE, on_stub, begin=STUB_ALLOC, end=STUB_DMA + 4)
    mu.hook_add(UC_HOOK_INTR, on_intr)
    mu.reg_write(A.UC_ARM64_REG_SP, STACK + 0x1F000); mu.reg_write(A.UC_ARM64_REG_LR, RET_STUB)
    mu.reg_write(A.UC_ARM64_REG_CPACR_EL1, 3 << 20)
    mu.emu_start(ctor, RET_STUB, count=3_000_000)
    txt = state["result"].decode("utf-8", "replace")
    outcome = "UNKNOWN"
    for line in txt.splitlines():
        if line.startswith("DONE: "): outcome = "DONE"
        elif line.startswith("NOTHING TO DO"): outcome = "NOTHING TO DO"
        elif "nothing is written" in line: outcome = "NOTHING WRITTEN"
    return cp, txt, outcome, state["violations"]


class ZvOg60EmuTests(unittest.TestCase):
    @unittest.skipUnless(_find_fw(), "ZV_FW_DIR not set or zve1_202 firmware missing")
    def test_unicorn_mp_libs_and_avcam(self):
        _, av_p, lm_p = _find_fw()
        av_stock, lm_stock = av_p.read_bytes(), lm_p.read_bytes()
        m19, _, _ = _parse_mp_header(HELPER / "expected_mp_ogfile2560_hs_s_zv_v2.h")
        y_hdr, y_first, y_span = _parse_mp_header(HELPER / "expected_mp_ogfile2560_60p_zv_v1.h")
        z_hdr, z_first, z_span = _parse_mp_header(HELPER / "expected_mp_encmem_zv_v1.h")

        def apply_hdr(av0, lm0, hdr):
            av, lm = bytearray(av0), bytearray(lm0)
            for off, n, k, _s, c in hdr["mp_av"]:
                if k: av[off : off + n] = c
            for off, n, k, _s, c in hdr["mp_lm"]:
                if k: lm[off : off + n] = c
            return bytes(av), bytes(lm)

        def allowed_for(hdr):
            al = {}
            for off, n, k, s, c in hdr["mp_av"]:
                if k:
                    for i in range(n):
                        al.setdefault(("av", off + i), set()).update((s[i], c[i]))
            return al

        y19, y20 = (LIBS / "libJit_zv_Y19.so").read_bytes(), (LIBS / "libJit_zv_Y20.so").read_bytes()
        z19, z20 = (LIBS / "libJit_zv_Z19.so").read_bytes(), (LIBS / "libJit_zv_Z20.so").read_bytes()
        y_al, z_al = allowed_for(y_hdr), allowed_for(z_hdr)

        av, _, txt, out, v = _emu_mp_lib(y19, av_stock, lm_stock, y_first, y_span, y_al)
        self.assertEqual((out, v, bytes(av)), ("NOTHING WRITTEN", [], av_stock), txt)

        av_m19, lm_m19 = apply_hdr(av_stock, lm_stock, m19)
        av_y, lm_y, txt, out, v = _emu_mp_lib(y19, av_m19, lm_m19, y_first, y_span, y_al)
        self.assertEqual((out, v), ("DONE", []), txt)
        exp_y, _ = apply_hdr(av_m19, lm_m19, y_hdr)
        self.assertEqual(bytes(av_y), exp_y)

        av_y2, _, txt, out, v = _emu_mp_lib(y19, av_y, lm_y, y_first, y_span, y_al)
        self.assertEqual((out, v, bytes(av_y2)), ("NOTHING TO DO", [], exp_y), txt)

        av_z, lm_z, txt, out, v = _emu_mp_lib(z19, av_y, lm_y, z_first, z_span, z_al)
        self.assertEqual((out, v), ("DONE", []), txt)
        exp_z, _ = apply_hdr(av_y, lm_y, z_hdr)
        self.assertEqual(bytes(av_z), exp_z)

        av_z2, _, txt, out, v = _emu_mp_lib(z19, av_z, lm_z, z_first, z_span, z_al)
        self.assertEqual((out, v, bytes(av_z2)), ("NOTHING TO DO", [], exp_z), txt)

        av_bad, _, txt, out, v = _emu_mp_lib(y20, av_z, lm_z, y_first, y_span, y_al)
        self.assertEqual((out, v, bytes(av_bad)), ("NOTHING WRITTEN", [], exp_z), txt)

        av_uz, _, txt, out, v = _emu_mp_lib(z20, av_z, lm_z, z_first, z_span, z_al)
        self.assertEqual((out, v, bytes(av_uz)), ("DONE", [], exp_y), txt)
        av_uy, _, txt, out, v = _emu_mp_lib(y20, av_uz, lm_z, y_first, y_span, y_al)
        self.assertEqual((out, v, bytes(av_uy)), ("DONE", [], av_m19), txt)

        # Real ZV-E1 av-cam.bin UNITFN (0x218e88) + throughput gate (0x219250)
        from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM
        from unicorn import arm64_const as A
        self.assertEqual(struct.unpack_from("<3I", av_z, 0x3288D0), (0x470, 0x471, 0x46F))
        self.assertEqual(struct.unpack_from("<4I", av_z, 0x38F878), (0x486, 0x486, 0x477, 0x47A))
        self.assertEqual(struct.unpack_from("<I", av_z, 0x218E8C)[0] & 0xFF000000, 0x34000000)
        mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
        AVB = 0x40000000
        mu.mem_map(AVB, 0xD00000); mu.mem_write(AVB, bytes(av_z[:0xD00000]))
        mu.reg_write(A.UC_ARM64_REG_X24, 3840 * 2560)
        mu.reg_write(A.UC_ARM64_REG_X25, 3840 * 2560 * 60)
        mu.emu_start(AVB + 0x219250, AVB + 0x21926C, count=64)
        nzcv = mu.reg_read(A.UC_ARM64_REG_NZCV)
        self.assertTrue((((nzcv >> 29) & 1) == 0) or (((nzcv >> 30) & 1) == 1))

    @unittest.skipUnless(_find_fw(), "ZV_FW_DIR not set or zve1_202 firmware missing")
    def test_unicorn_v5_v6_ntsc_and_pal(self):
        cp_p, _, _ = _find_fw()
        cp_raw = cp_p.read_bytes()
        sq = json.loads((DESIGNS / "ogsq60_zv_v1.json").read_text(encoding="utf-8"))
        v5_lib = (LIBS / "libJit_zv_V5.so").read_bytes()
        v6_lib = (LIBS / "libJit_zv_V6.so").read_bytes()

        IMAGER, CTRL, OBJ, IDS, REC_BASE, REC_SZ = 0x17F1F64, 0x2000000, 0x2001000, 0x2002000, 0x2003000, 0x170
        REC_ADDR = REC_BASE + 10 * REC_SZ

        def build_mem(apply_l5, variant, corrupt=False):
            m = {}
            def put(addr, data):
                for k, b in enumerate(data):
                    m[addr + k] = b
            for rs in sq["required_sites"]:
                a = int(rs["addr"], 16)
                put(a, bytes.fromhex(rs["bytes"] if apply_l5 else rs["stock"]))
            for p in sq["patches"]:
                a = int(p["addr"], 16)
                old_b = bytes.fromhex(p["old"])
                for x in range(a & ~63, (a + len(old_b) + 63) & ~63):
                    m.setdefault(x, cp_raw[x - CP_BASE])
                put(a, old_b)
            put(IMAGER, struct.pack("<I", CTRL))
            put(CTRL + 0x684, struct.pack("<I", OBJ))
            put(OBJ, struct.pack("<6I", 0, 13, IDS, 0, REC_BASE, 0))
            put(IDS + 10 * 4, struct.pack("<I", 0x820))
            put(REC_ADDR, bytes.fromhex(sq["stored_records"]["0x820"][variant]["stock"]))
            if corrupt:
                m[int(sq["patches"][0]["addr"], 16)] ^= 0xFF
            return m

        allowed = [(int(p["addr"], 16), int(p["addr"], 16) + len(bytes.fromhex(p["old"]))) for p in sq["patches"]]
        allowed.append((REC_ADDR, REC_ADDR + REC_SZ))

        m_stk = build_mem(apply_l5=False, variant="ntsc")
        m_after, txt, out, v = _emu_cp_lib(v5_lib, m_stk, allowed)
        self.assertEqual((out, v, m_after), ("NOTHING WRITTEN", [], m_stk), txt)

        for var in ("ntsc", "pal"):
            m_l5 = build_mem(apply_l5=True, variant=var)
            m_v5, txt, out, v = _emu_cp_lib(v5_lib, m_l5, allowed)
            self.assertEqual((out, v), ("DONE", []), txt)
            for p in sq["patches"]:
                a = int(p["addr"], 16)
                new_b = bytes.fromhex(p["new"])
                self.assertEqual(bytes(m_v5[a + k] for k in range(len(new_b))), new_b)
            exp_rec = bytes.fromhex(sq["stored_records"]["0x820"][var]["design"])
            self.assertEqual(bytes(m_v5[REC_ADDR + k] for k in range(REC_SZ)), exp_rec)

            m_v5_2, txt, out, v = _emu_cp_lib(v5_lib, m_v5, allowed)
            self.assertEqual((out, v, m_v5_2), ("DONE", [], m_v5), txt)
            self.assertEqual(txt.count("already holds the target bytes"), 20, txt)

            m_v6, txt, out, v = _emu_cp_lib(v6_lib, m_v5, allowed)
            self.assertEqual((out, v), ("DONE", []), txt)
            for k in set(m_v6) | set(m_l5):
                self.assertEqual(m_v6.get(k, 0), m_l5.get(k, 0), "mismatch at %#x" % k)

        m_bad = build_mem(apply_l5=True, variant="ntsc", corrupt=True)
        m_after, txt, out, v = _emu_cp_lib(v5_lib, m_bad, allowed)
        self.assertEqual((out, v, m_after), ("NOTHING WRITTEN", [], m_bad), txt)


if __name__ == "__main__":
    unittest.main()
