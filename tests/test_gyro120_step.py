"""Offline verification and Unicorn emulation tests for 4K 100p/120p LmbCollo gyro metadata.

Covers both halves:
  - gyro120_cp_zv_v1 (W16 / W17): cpapp-b.bin IsColloProducerEnabled (0x00b1d460, 4B volatile CP RAM)
  - gyro120_zv_v1    (W19 / W20): libmpr.so IsColloEnabled (0x0f6304) + GetLargeMetaInfoForCollo (0x0f5a38, 0x0f5a64)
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
from unittest.mock import patch

from unicorn import UC_ARCH_ARM, UC_ARCH_ARM64, UC_HOOK_CODE, UC_HOOK_INTR, UC_MODE_ARM, UC_MODE_THUMB, Uc
from unicorn import arm64_const as A64
from unicorn import arm_const as ARM

ROOT = Path(__file__).resolve().parents[1]
CT6 = ROOT / "windows/tools/camera_tests/CT6_memory_read_check"
CT1 = ROOT / "windows/tools/camera_tests/CT1_usb_first_contact"
sys.path[:0] = [str(CT1), str(CT6)]
import ct1_common as c  # noqa: E402
import zv_apply  # noqa: E402
import zv_run  # noqa: E402

MP_DESIGN_PATH = ROOT / "windows/tools/modding/designs/gyro120_zv_v1.json"
MP_HEADER_PATH = CT6 / "helper/expected_mp_gyro120_zv_v1.h"
CP_DESIGN_PATH = ROOT / "windows/tools/modding/designs/gyro120_cp_zv_v1.json"
CP_CONTRIB_DESIGN_PATH = ROOT / "contrib/zve1/gyro120_cp/gyro120_cp_zv_v1.json"
CP_HEADER_PATH = ROOT / "contrib/zve1/gyro120_cp/expected_words_gyro120_cp_zv_v1.h"

CP_BASE = 0x108000
EXPECTED_CPAPP_SHA256 = "8e1ee4c48ee1c94c9edd6fe71f6633b7ba689d71ca4998feb1a421bf7b49de2a"

IS_COLLO_ENABLED_OFF = 0x0F62C4
GET_COLLO_META_OFF = 0x0F5A38
INTERLACE_STUB_OFF = 0x0758D0
LMB_FETCH_PRIMARY_OFF = 0x0E9FBC
LMB_FETCH_SECONDARY_OFF = 0x0EA04C

AV_PHYS = 0x401000000
AV_FIRST = 0x38F000
AV_BYTES = 0x1000
LM_BASE = 0x7F00000000
LEAK_PATTERNS = (b"/Us" + b"ers/", b".para" + b"dev", b"D08D60" + b"1F53D9")


def _find_fw(env_var, name, rel_fallback):
    candidates = []
    if os.environ.get(env_var):
        candidates.append(Path(os.environ[env_var]))
    if os.environ.get("ZVE1_FW_DIR"):
        fw_dir = Path(os.environ["ZVE1_FW_DIR"])
        candidates.extend([fw_dir / name, *list(fw_dir.rglob(name))])
    candidates.append(ROOT / rel_fallback)
    for p in candidates:
        if p.is_file():
            return p
    return None


def _elf_needed(so_path):
    elf = so_path.read_bytes()
    off, es, num = struct.unpack_from("<Q", elf, 0x20)[0], *struct.unpack_from("<HH", elf, 0x36)
    ph = [struct.unpack_from("<IIQQQQQQ", elf, off + k * es) for k in range(num)]
    va2off = lambda va: next(p[2] + va - p[3] for p in ph if p[0] == 1 and p[3] <= va < p[3] + p[5])
    dyn = next(p for p in ph if p[0] == 2)
    tags, needed = {}, []
    for o in range(dyn[2], dyn[2] + dyn[5], 16):
        t, v = struct.unpack_from("<qQ", elf, o)
        if t == 0:
            break
        needed.append(v) if t == 1 else tags.__setitem__(t, v)
    cstr = lambda o: elf[o:elf.index(b"\0", o)].decode()
    return [cstr(va2off(tags[5]) + n) for n in needed]


def _parse_mp_header():
    text = MP_HEADER_PATH.read_text(encoding="utf8")

    def parse_table(name):
        blk = text.split(f"static const struct mp_site {name}[] = {{")[1].split("};")[0]
        rows = []
        for m in re.finditer(r"\{\s*(0x[0-9a-fA-F]+),\s*(\d+),\s*(\d+),\s*\{([^}]+)\},\s*\{([^}]+)\}\s*\}", blk):
            off = int(m.group(1), 16)
            ln = int(m.group(2))
            kind = int(m.group(3))
            old = bytes(int(x, 16) for x in m.group(4).split(","))[:ln]
            new = bytes(int(x, 16) for x in m.group(5).split(","))[:ln]
            rows.append((off, ln, kind, old, new))
        return rows

    return parse_table("mp_av"), parse_table("mp_lm")


def _load_elf_arm64(so_path):
    elf = so_path.read_bytes()
    off, es, num = struct.unpack_from("<Q", elf, 0x20)[0], *struct.unpack_from("<HH", elf, 0x36)
    ph = [struct.unpack_from("<IIQQQQQQ", elf, off + k * es) for k in range(num)]
    SOB, STACK, STOP = 0x10000000, 0x40000000, 0x50000000
    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    mu.reg_write(A64.UC_ARM64_REG_CPACR_EL1, mu.reg_read(A64.UC_ARM64_REG_CPACR_EL1) | (3 << 20))
    for base, size in ((SOB, 0x100000), (STACK, 0x100000), (STOP, 0x1000)):
        mu.mem_map(base, size)
    for p in ph:
        if p[0] == 1:
            mu.mem_write(SOB + p[3], elf[p[2]:p[2] + p[5]])
    va2off = lambda va: next(p[2] + va - p[3] for p in ph if p[0] == 1 and p[3] <= va < p[3] + p[5])
    dyn = next(p for p in ph if p[0] == 2)
    tags, needed = {}, []
    for o in range(dyn[2], dyn[2] + dyn[5], 16):
        t, v = struct.unpack_from("<qQ", elf, o)
        if t == 0:
            break
        needed.append(v) if t == 1 else tags.__setitem__(t, v)
    assert needed == []
    for t, s in ((7, 8), (23, 2)):
        for o in range(va2off(tags[t]), va2off(tags[t]) + tags[s], 24) if t in tags else ():
            where, info, add = struct.unpack_from("<QQq", elf, o)
            assert info & 0xFFFFFFFF == 1027
            mu.mem_write(SOB + where, struct.pack("<Q", SOB + add))
    init = [struct.unpack("<Q", mu.mem_read(SOB + tags[25] + o, 8))[0] for o in range(0, tags[27], 8)]
    return mu, STACK, STOP, init


def _run_mp_elf(so_path, av_buf, lm_buf, fail_lm_write_readback=False, split_vma=False):
    mu, STACK, STOP, init = _load_elf_arm64(so_path)
    lm_span = (len(lm_buf) + 0xFFF) & ~0xFFF
    AV_MAP = 0x30000000
    mu.mem_map(AV_MAP, AV_BYTES)
    mu.mem_write(AV_MAP, bytes(av_buf[:AV_BYTES]))
    mu.mem_map(LM_BASE, lm_span)
    mu.mem_write(LM_BASE, bytes(lm_buf))

    if split_vma:
        split = 0x0F6000
        maps_bytes = (
            f"{LM_BASE:x}-{LM_BASE + split:x} r-xp 00000000 fd:00 42 /usr/lib/libmpr.so\n"
            f"{LM_BASE + split:x}-{LM_BASE + lm_span:x} rwxp {split:08x} fd:00 42 /usr/lib/libmpr.so\n"
        ).encode()
    else:
        maps_bytes = f"{LM_BASE:x}-{LM_BASE + lm_span:x} r-xp 00000000 fd:00 42 /usr/lib/libmpr.so\n".encode()

    st = {"out": bytearray(), "lm_writes": [], "fds": {}}
    X = lambda n: getattr(A64, f"UC_ARM64_REG_X{n}")

    def hook_svc(uc, _i, _):
        nr, a0, a1, a2, a3, a4, a5 = (uc.reg_read(X(i)) for i in (8, 0, 1, 2, 3, 4, 5))
        if nr == 56:
            raw = uc.mem_read(a1, 128)
            path = raw[:raw.index(0)].decode()
            if path == "/dev/mem":
                r = 4
            elif path == "/proc/self/maps":
                r = 5
                st["fds"][5] = [maps_bytes, 0]
            elif path == "/proc/self/mem":
                r = 6
            elif path.endswith("readcheck_result.txt"):
                r = 3
            else:
                r = -2
        elif nr == 63:
            if a0 in st["fds"]:
                buf, pos = st["fds"][a0]
                chunk = buf[pos:pos + a2]
                if chunk:
                    uc.mem_write(a1, chunk)
                st["fds"][a0][1] = pos + len(chunk)
                r = len(chunk)
            else:
                r = 0
        elif nr == 67:
            assert a0 == 4 and a3 >= AV_PHYS + AV_FIRST and a3 + a2 <= AV_PHYS + AV_FIRST + AV_BYTES
            off = a3 - (AV_PHYS + AV_FIRST)
            uc.mem_write(a1, bytes(av_buf[off:off + a2]))
            r = a2
        elif nr == 68:
            assert a0 == 6 and a3 >= LM_BASE and a3 + a2 <= LM_BASE + len(lm_buf)
            data = bytes(uc.mem_read(a1, a2))
            off = a3 - LM_BASE
            st["lm_writes"].append((off, data))
            if fail_lm_write_readback and len(st["lm_writes"]) == 1:
                corrupt = bytes(b ^ 0xFF for b in data)
                uc.mem_write(a3, corrupt)
                lm_buf[off:off + a2] = corrupt
            else:
                uc.mem_write(a3, data)
                lm_buf[off:off + a2] = data
            r = a2
        elif nr == 64:
            if a0 == 3:
                st["out"].extend(uc.mem_read(a1, a2))
            r = a2
        elif nr == 57:
            st["fds"].pop(a0, None)
            r = 0
        elif nr == 222:
            assert a4 == 4 and a5 == AV_PHYS + AV_FIRST and a1 == AV_BYTES
            r = AV_MAP
        elif nr == 215:
            r = 0
        elif nr in (61, 78, 160, 172, 173, 174, 175, 176, 177):
            r = 0 if nr != 172 else 100
        else:
            raise AssertionError(f"unexpected syscall {nr}")
        uc.reg_write(X(0), r & 0xFFFFFFFFFFFFFFFF)

    mu.hook_add(UC_HOOK_INTR, hook_svc)
    for fn in init:
        mu.reg_write(A64.UC_ARM64_REG_SP, STACK + 0xF0000)
        mu.reg_write(A64.UC_ARM64_REG_X30, STOP)
        mu.emu_start(fn, STOP)
    return st["out"].decode(), st


def _emu_is_collo_enabled(lm_bytes):
    """Emulate ZV-E1 2.02 xavcsMovieMeta::IsColloEnabled (0x0f62c4) and helper 0x0f5700."""
    uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    uc.reg_write(A64.UC_ARM64_REG_CPACR_EL1, uc.reg_read(A64.UC_ARM64_REG_CPACR_EL1) | (3 << 20))
    OBJ, STACK, STOP = 0x20000000, 0x30000000, 0x40000000
    for base, size in ((0x00075000, 0x2000), (0x000F5000, 0x2000), (0x002B4000, 0x1000), (OBJ, 0x1000), (STACK, 0x10000), (STOP, 0x1000)):
        uc.mem_map(base, size)
    uc.mem_write(0x000F5000, lm_bytes[0x000F5000:0x000F7000])
    uc.mem_write(0x002B4000, lm_bytes[0x002B4000:0x002B5000])
    uc.mem_write(INTERLACE_STUB_OFF, struct.pack("<I", 0xD65F03C0))

    interlace_by_enum = {4: 1, 6: 1}

    def on_interlace(u, _addr, _sz, _user):
        enum_val = u.reg_read(A64.UC_ARM64_REG_W0)
        ptr = u.reg_read(A64.UC_ARM64_REG_X1)
        u.mem_write(ptr, bytes([interlace_by_enum.get(enum_val, 0)]))
        u.reg_write(A64.UC_ARM64_REG_W0, 0)

    uc.hook_add(UC_HOOK_CODE, on_interlace, begin=INTERLACE_STUB_OFF, end=INTERLACE_STUB_OFF + 4)

    def call(enum_val):
        uc.mem_write(OBJ + 0x48, struct.pack("<I", enum_val))
        uc.reg_write(A64.UC_ARM64_REG_X0, OBJ)
        uc.reg_write(A64.UC_ARM64_REG_SP, STACK + 0x8000)
        uc.reg_write(A64.UC_ARM64_REG_X30, STOP)
        uc.emu_start(IS_COLLO_ENABLED_OFF, STOP)
        return uc.reg_read(A64.UC_ARM64_REG_W0) & 0xFF

    return call


def _emu_get_collo_meta(lm_bytes):
    """Emulate ZV-E1 2.02 xavcsMovieMeta::GetLargeMetaInfoForCollo (0x0f5a38)."""
    uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    uc.reg_write(A64.UC_ARM64_REG_CPACR_EL1, uc.reg_read(A64.UC_ARM64_REG_CPACR_EL1) | (3 << 20))
    OBJ, META, OUT, BUF, STACK, STOP = 0x20000000, 0x20002000, 0x20004000, 0x20006000, 0x30000000, 0x40000000
    for base, size in ((0x000E9000, 0x2000), (0x000F5000, 0x2000), (0x002B4000, 0x1000), (OBJ, 0x1000), (META, 0x1000), (OUT, 0x1000), (STACK, 0x10000), (STOP, 0x1000)):
        uc.mem_map(base, size)
    uc.mem_write(0x000F5000, lm_bytes[0x000F5000:0x000F7000])
    uc.mem_write(0x002B4000, lm_bytes[0x002B4000:0x002B5000])
    uc.mem_write(LMB_FETCH_PRIMARY_OFF, struct.pack("<I", 0xD65F03C0))
    uc.mem_write(LMB_FETCH_SECONDARY_OFF, struct.pack("<I", 0xD65F03C0))

    def on_primary(u, _addr, _sz, _user):
        idx = u.reg_read(A64.UC_ARM64_REG_W1)
        u.reg_write(A64.UC_ARM64_REG_X0, 0x11000000 + idx)

    def on_secondary(u, _addr, _sz, _user):
        idx = u.reg_read(A64.UC_ARM64_REG_W1)
        u.reg_write(A64.UC_ARM64_REG_X0, 0x22000000 + idx)

    uc.hook_add(UC_HOOK_CODE, on_primary, begin=LMB_FETCH_PRIMARY_OFF, end=LMB_FETCH_PRIMARY_OFF + 4)
    uc.hook_add(UC_HOOK_CODE, on_secondary, begin=LMB_FETCH_SECONDARY_OFF, end=LMB_FETCH_SECONDARY_OFF + 4)

    def call(enum_val, idx0=0x11, idx1=0x22):
        uc.mem_write(META + 0xB2, bytes([1, 1]))
        uc.mem_write(META + 0x204, struct.pack("<I", idx0))
        uc.mem_write(META + 0x2FC, struct.pack("<I", idx1))
        uc.mem_write(OUT, struct.pack("<QQ", 0xDEADBEEF, 0xDEADBEEF))
        uc.reg_write(A64.UC_ARM64_REG_X0, OBJ)
        uc.reg_write(A64.UC_ARM64_REG_X1, META)
        uc.reg_write(A64.UC_ARM64_REG_W2, enum_val)
        uc.reg_write(A64.UC_ARM64_REG_X3, OUT)
        uc.reg_write(A64.UC_ARM64_REG_X4, BUF)
        uc.reg_write(A64.UC_ARM64_REG_SP, STACK + 0x8000)
        uc.reg_write(A64.UC_ARM64_REG_X30, STOP)
        uc.emu_start(GET_COLLO_META_OFF, STOP)
        return struct.unpack("<QQ", uc.mem_read(OUT, 16))

    return call


def _emu_is_collo_producer_enabled(cp_bytes):
    """Emulate ZV-E1 2.02 cpapp-b.bin IsColloProducerEnabled (0x00b1d3f6, Thumb-2)."""
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    CODE_LO, CODE_HI = 0x00B1C000, 0x00B20000
    FLAG_PG = 0x019AF000
    COLLO_EN_PG = 0x01A5D000
    STACK, STOP = 0x02050000, 0x0200F000
    for base, size in ((CODE_LO, CODE_HI - CODE_LO), (FLAG_PG, 0x1000), (COLLO_EN_PG, 0x1000), (STACK, 0x10000), (STOP, 0x1000)):
        uc.mem_map(base, size)
    uc.mem_write(CODE_LO, cp_bytes[CODE_LO - CP_BASE:CODE_HI - CP_BASE])
    # Stub 0xb1ca42 -> return 0 (skips telemetry mirror writes)
    uc.mem_write(0x00B1CA42, bytes.fromhex("00207047"))  # movs r0, #0; bx lr

    def call(flags_dict, collo_en=0):
        buf = bytearray(16)
        for off, val in flags_dict.items():
            buf[off] = val
        uc.mem_write(0x019AFF4C, bytes(buf))
        uc.mem_write(0x01A5D383, bytes([collo_en]))
        uc.reg_write(ARM.UC_ARM_REG_SP, STACK + 0xE000)
        uc.reg_write(ARM.UC_ARM_REG_LR, STOP | 1)
        uc.emu_start(0x00B1D3F6 | 1, STOP, count=2000)
        assert uc.reg_read(ARM.UC_ARM_REG_PC) == STOP
        return uc.reg_read(ARM.UC_ARM_REG_R0)

    return call


class Gyro120ZvTest(unittest.TestCase):
    def test_libraries_are_present_and_pinned(self):
        for step in ("W26", "W27", "W19", "W20"):
            name, sha, _ = zv_run.WRITE_STEPS[step]
            path = zv_run.S3 / name
            self.assertTrue(path.is_file(), f"missing {path}")
            raw = path.read_bytes()
            self.assertEqual(c.sha256(raw), sha, step)
            for needle in LEAK_PATTERNS:
                self.assertNotIn(needle, raw, f"leak in {name}")
            if step in ("W19", "W20"):
                self.assertEqual(_elf_needed(path), [])
                self.assertIn(b"gyro120_zv_v1", raw)
            else:
                self.assertIn(b"gyro120_cp_zv_v1", raw)
                self.assertIn(b"sen_dma_transfer", raw)

    def test_level_numbers_and_step_ids_do_not_collide(self):
        self.assertEqual(zv_run.LEVELS["W26"], 3326)
        self.assertEqual(zv_run.LEVELS["W27"], 3327)
        self.assertEqual(zv_run.LEVELS["W19"], 3319)
        self.assertEqual(zv_run.LEVELS["W20"], 3320)
        vals = [zv_run.LEVELS[k] for k in zv_run.WRITE_STEPS]
        self.assertEqual(len(set(vals)), len(vals))
        lower_keys = [k.lower() for k in zv_run.WRITE_STEPS]
        self.assertEqual(len(set(lower_keys)), len(lower_keys))

    def test_design_header_alignment_and_no_overlap(self):
        mp_design = json.loads(MP_DESIGN_PATH.read_text(encoding="utf8"))
        mp_av, mp_lm = _parse_mp_header()
        self.assertEqual(len(mp_av), 1)
        self.assertEqual(len(mp_lm), 9)  # 6 guards + 3 sites
        self.assertEqual(sum(1 for r in mp_lm if r[2] == 1), 3)
        self.assertEqual(len(mp_design["sites"]), 3)

        cp_design = json.loads(CP_DESIGN_PATH.read_text(encoding="utf8"))
        cp_contrib = json.loads(CP_CONTRIB_DESIGN_PATH.read_text(encoding="utf8"))
        self.assertEqual(cp_design, cp_contrib)
        self.assertEqual(cp_design["persistent_writes"], False)
        self.assertEqual(len(cp_design["sites"]), 1)
        s = cp_design["sites"][0]
        addr = int(s["ram_address"], 16)
        self.assertEqual(addr % 4, 0)
        self.assertLessEqual(addr & 63, 60)
        covered = set(range(addr, addr + 4))
        for g in cp_design["guards"]:
            ga = int(g["ram_address"], 16)
            self.assertLessEqual((ga & 63) + g["len"], 64)
            self.assertTrue(all(b not in covered for b in range(ga, ga + g["len"])))

    def test_forms_flags_launchers_and_desktop_options(self):
        self.assertEqual(zv_apply.STEPS["gyro-120p"], ("W26", "W19"))
        self.assertEqual(zv_apply.STEPS["gyro-120p-putback"], ("W20", "W27"))
        for name in ("gyro_120p_apply", "gyro_120p_putback"):
            self.assertTrue((ROOT / "macos" / f"{name}.command").is_file(), name)
            self.assertTrue((ROOT / "windows" / f"{name}.cmd").is_file(), name)
        opts = json.loads((ROOT / "desktop/kit_options.json").read_text(encoding="utf8"))
        actions = [tuple(a["args"]) for a in opts["actions"]]
        self.assertIn(("gyro-120p",), actions)
        self.assertIn(("gyro-120p-putback",), actions)
        self.assertIn("--gyro-120p", opts["extra"])
        self.assertIn(("--gyro-120p",), [tuple(b["args"]) for b in opts["boxes"]])

        run = lambda *args: subprocess.run(
            [sys.executable, "-I", "-B", str(CT6 / "zv_apply.py"), *args, "--dry-run"],
            capture_output=True, text=True, encoding="utf8", errors="replace",
        )
        r_apply = run("apply", "--gyro-120p")
        self.assertEqual(r_apply.returncode, 0, (r_apply.stdout[-300:], r_apply.stderr[-300:]))
        order = [ln.split()[1] for ln in r_apply.stdout.splitlines() if ln[:4].strip().rstrip(".").isdigit() and len(ln.split()) > 1]
        self.assertEqual(order[-2:], ["W26", "W19"], order)
        r_pb = run("putback", "--gyro-120p")
        self.assertEqual(r_pb.returncode, 0, (r_pb.stdout[-300:], r_pb.stderr[-300:]))
        order_pb = [ln.split()[1] for ln in r_pb.stdout.splitlines() if ln[:4].strip().rstrip(".").isdigit() and len(ln.split()) > 1]
        self.assertEqual(order_pb[:2], ["W20", "W27"], order_pb)
        self.assertNotEqual(run("dsqmenu-check", "--gyro-120p").returncode, 0)

    def test_selftest_dry_run_and_header_ok(self):
        for what in ("gyro-120p", "gyro-120p-putback"):
            for mode in ("--selftest", "--dry-run"):
                r = subprocess.run(
                    [sys.executable, "-I", "-B", str(CT6 / "zv_apply.py"), what, mode],
                    capture_output=True, text=True, encoding="utf8", errors="replace",
                )
                self.assertEqual(r.returncode, 0, (what, mode, r.stdout[-400:], r.stderr[-400:]))
                if mode == "--selftest":
                    self.assertIn("every check passed", r.stdout)

        for step, lvl, txt in (
            ("W26", 16, "DONE: every word holds the target value\n"),
            ("W27", 17, "DONE: every word holds the target value\n"),
            ("W19", 19, "DONE: every site holds the target bytes (apply)\n"),
            ("W20", 20, "DONE: every site holds the target bytes (put back)\n"),
        ):
            with patch.object(zv_run, "WHICH", step):
                res = zv_run.write_result(f"readcheck 1 level {lvl}\neuid 0\n== level {lvl}: test\n{txt}== done, bytes written before this line: 90\n".encode())
                self.assertTrue(res["header_ok"] and res["s3"]["ok"], step)

    def test_aarch64_elf_emulation_full_lifecycle_and_split_vma(self):
        design = json.loads(MP_DESIGN_PATH.read_text(encoding="utf8"))
        sites = [(int(s["file_off"], 16), bytes.fromhex(s["old"]), bytes.fromhex(s["new"])) for s in design["sites"]]

        lm_path = _find_fw("ZVE1_LIBMPR", "libmpr.so", "windows/work/extracted/zve1_202/0700_part_image/dev/nflasha15/lib/libmpr.so")
        av_path = _find_fw("ZVE1_AVCAM", "av-cam.bin", "windows/work/extracted/zve1_202/0700_part_image/dev/nflasha8/av-cam.bin")
        if not (lm_path and av_path):
            self.skipTest("ZV-E1 2.02 libmpr.so / av-cam.bin not present")
        stock_lm = lm_path.read_bytes()
        full_av = av_path.read_bytes()
        self.assertEqual(hashlib.sha256(stock_lm).hexdigest(), design["artifact_sha256"]["libmpr.so"])
        self.assertEqual(hashlib.sha256(full_av).hexdigest(), design["artifact_sha256"]["av-cam.bin"])
        stock_av = full_av[AV_FIRST:AV_FIRST + AV_BYTES]

        w19 = zv_run.S3 / zv_run.WRITE_STEPS["W19"][0]
        w20 = zv_run.S3 / zv_run.WRITE_STEPS["W20"][0]

        for split_vma in (False, True):
            lm = bytearray(stock_lm)
            av = bytearray(stock_av)
            out, st = _run_mp_elf(w19, av, lm, split_vma=split_vma)
            self.assertIn("DONE: every site holds the target bytes (apply)", out)
            self.assertEqual(st["lm_writes"], [(sa, nb) for sa, _ob, nb in sites])
            applied_lm = bytes(lm)

            out2, st2 = _run_mp_elf(w19, av, lm, split_vma=split_vma)
            self.assertIn("NOTHING TO DO", out2)
            self.assertEqual(st2["lm_writes"], [])

            out3, st3 = _run_mp_elf(w20, av, lm, split_vma=split_vma)
            self.assertIn("DONE: every site holds the target bytes (put back)", out3)
            self.assertEqual(st3["lm_writes"], [(sa, ob) for sa, ob, _nb in sites])
            self.assertEqual(bytes(lm), stock_lm)

        # Guard refusal & rollback checks
        bad_av = bytearray(stock_av)
        bad_av[int(design["av_guards"][0]["file_off"], 16) - AV_FIRST] ^= 0x01
        o, s = _run_mp_elf(w19, bad_av, bytearray(stock_lm))
        self.assertEqual(s["lm_writes"], [])
        self.assertIn("nothing is written", o)

        for g in design["guards"]:
            ga = int(g["file_off"], 16)
            bad_lm = bytearray(stock_lm)
            bad_lm[ga] ^= 0x01
            o, s = _run_mp_elf(w19, bytearray(stock_av), bad_lm)
            self.assertEqual(s["lm_writes"], [])
            self.assertIn("nothing is written", o)

        for so, base_lm in ((w19, stock_lm), (w20, applied_lm)):
            bad_lm = bytearray(base_lm)
            o, _ = _run_mp_elf(so, bytearray(stock_av), bad_lm, fail_lm_write_readback=True)
            self.assertEqual(bytes(bad_lm), base_lm)
            self.assertIn("NOT DONE:", o)

    def test_aarch64_real_firmware_collo_ap_matrix(self):
        lm_path = _find_fw("ZVE1_LIBMPR", "libmpr.so", "windows/work/extracted/zve1_202/0700_part_image/dev/nflasha15/lib/libmpr.so")
        av_path = _find_fw("ZVE1_AVCAM", "av-cam.bin", "windows/work/extracted/zve1_202/0700_part_image/dev/nflasha8/av-cam.bin")
        if not (lm_path and av_path):
            self.skipTest("ZV-E1 2.02 libmpr.so / av-cam.bin not present")
        stock_lm = lm_path.read_bytes()
        stock_av = av_path.read_bytes()[AV_FIRST:AV_FIRST + AV_BYTES]

        lm = bytearray(stock_lm)
        _run_mp_elf(zv_run.S3 / zv_run.WRITE_STEPS["W19"][0], bytearray(stock_av), lm)
        applied_lm = bytes(lm)
        _run_mp_elf(zv_run.S3 / zv_run.WRITE_STEPS["W20"][0], bytearray(stock_av), lm)
        restored_lm = bytes(lm)
        self.assertEqual(restored_lm, stock_lm)

        # IsColloEnabled: enum -> expected (stock vs W19)
        for label, blob, patched in (("stock", stock_lm, False), ("W19", applied_lm, True), ("W20", restored_lm, False)):
            en = _emu_is_collo_enabled(blob)
            for enum_val in range(12):
                if enum_val in (4, 6):
                    exp = 0  # interlaced stays disabled
                elif enum_val in (10, 11):
                    exp = 0  # 200p/240p stays disabled
                elif enum_val in (8, 9):
                    exp = 1 if patched else 0  # 100p/120p unlocked by W19
                else:
                    exp = 1  # 24/25/30/50/60p
                self.assertEqual(en(enum_val), exp, f"IsColloEnabled {label} enum={enum_val}")

            gm = _emu_get_collo_meta(blob)
            for enum_val in range(12):
                p0, p1 = gm(enum_val, 0x11, 0x22)
                if enum_val <= 3:
                    exp = (0x11000011, 0x22000022)
                elif enum_val in (5, 7):
                    exp = (0x11000011, 0)
                elif enum_val in (4, 6, 8, 9) and patched:
                    exp = (0x11000011, 0)  # 4/6 interlaced excluded by IsColloEnabled
                else:
                    exp = (0, 0)
                self.assertEqual((p0, p1), exp, f"GetLargeMetaInfoForCollo {label} enum={enum_val}")

    def test_cp_tables_and_thumb2_unicorn_collo_producer(self):
        design = json.loads(CP_DESIGN_PATH.read_text(encoding="utf8"))
        s = design["sites"][0]
        word_entry = struct.pack("<I", int(s["ram_address"], 16)) + bytes.fromhex(s["old"]) + bytes.fromhex(s["new"])
        guard_entries = [
            struct.pack("<II", int(g["ram_address"], 16), g["len"]) + bytes.fromhex(g["bytes"]).ljust(16, b"\x00")
            for g in design["guards"]
        ]
        for step in ("W26", "W27"):
            raw_so = (zv_run.S3 / zv_run.WRITE_STEPS[step][0]).read_bytes()
            self.assertIn(word_entry, raw_so, step)
            for ge in guard_entries:
                self.assertIn(ge, raw_so, step)

        cp_path = _find_fw("ZVE1_CPAPP_B", "cpapp-b.bin", "windows/work/extracted/zve1_202/0700_part_image/dev/nflasha8/cpapp-b.bin")
        if not cp_path:
            self.skipTest("ZV-E1 2.02 cpapp-b.bin not present")
        stock_cp = cp_path.read_bytes()
        self.assertEqual(hashlib.sha256(stock_cp).hexdigest(), EXPECTED_CPAPP_SHA256)
        addr = int(s["ram_address"], 16)
        old_b, new_b = bytes.fromhex(s["old"]), bytes.fromhex(s["new"])
        self.assertEqual(stock_cp[addr - CP_BASE:addr - CP_BASE + 4], old_b)

        patched_cp = bytearray(stock_cp)
        patched_cp[addr - CP_BASE:addr - CP_BASE + 4] = new_b
        reverted_cp = bytearray(patched_cp)
        reverted_cp[addr - CP_BASE:addr - CP_BASE + 4] = old_b
        self.assertEqual(bytes(reverted_cp), stock_cp)

        for label, blob, patched in (("stock", stock_cp, False), ("W16", bytes(patched_cp), True), ("W17", bytes(reverted_cp), False)):
            fn = _emu_is_collo_producer_enabled(blob)
            # r4[8]=1, all other flags 0 -> 1 in both
            self.assertEqual(fn({8: 1}), 1, label)
            # r4[8]=0, collo_en=0 -> 0 in both
            self.assertEqual(fn({8: 0}, collo_en=0), 0, label)
            # r4[8]=1, r4[1]=1 (the 100p/120p block!) -> 0 stock, 1 patched
            self.assertEqual(fn({8: 1, 1: 1}), 1 if patched else 0, label)
            # Other safety flags (0xa, 0xb, 0xc, 0xf) MUST still suppress producer!
            for foff in (0x0A, 0x0B, 0x0C, 0x0F):
                self.assertEqual(fn({8: 1, foff: 1}), 0, f"{label} foff={foff:#x}")


if __name__ == "__main__":
    unittest.main()
