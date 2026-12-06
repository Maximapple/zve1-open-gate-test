"""Offline Unicorn ARM32 Thumb-2, AArch64 ELF, and lifecycle tests for ZV-E1 HDMI 3:2 steps (m43..m48).

Status: offline-emulated only, not yet tested on physical hardware.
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

from unicorn import (
    UC_ARCH_ARM,
    UC_ARCH_ARM64,
    UC_ERR_FETCH_PROT,
    UC_HOOK_CODE,
    UC_HOOK_INTR,
    UC_MODE_ARM,
    UC_MODE_THUMB,
    UC_PROT_ALL,
    UC_PROT_READ,
    UC_PROT_WRITE,
    Uc,
    UcError,
)
from unicorn.arm64_const import (
    UC_ARM64_REG_CPACR_EL1,
    UC_ARM64_REG_LR,
    UC_ARM64_REG_PC,
    UC_ARM64_REG_SP,
    UC_ARM64_REG_X0,
    UC_ARM64_REG_X1,
    UC_ARM64_REG_X2,
    UC_ARM64_REG_X3,
    UC_ARM64_REG_X4,
    UC_ARM64_REG_X5,
    UC_ARM64_REG_X8,
)
from unicorn.arm_const import (
    UC_ARM_REG_CPSR,
    UC_ARM_REG_IP,
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_R1,
    UC_ARM_REG_R2,
    UC_ARM_REG_R3,
    UC_ARM_REG_R4,
    UC_ARM_REG_R8,
    UC_ARM_REG_R9,
    UC_ARM_REG_R10,
    UC_ARM_REG_SP,
)

ROOT = Path(__file__).resolve().parents[1]
CT6 = ROOT / "windows/tools/camera_tests/CT6_memory_read_check"
sys.path.insert(0, str(CT6))
import zv_run  # noqa: E402
import zv_apply  # noqa: E402
import ct1_common as c  # noqa: E402

DESIGNS = ROOT / "windows/tools/modding/designs"
HELPER = CT6 / "helper"
CP_BASE = 0x108000
CP_RAM_BASE = 0x00100000
CP_RAM_SIZE = 0x02700000
DRIVE_MODE_ADDR = 0x17F2728


def find_cpapp() -> Path:
    env = os.environ.get("ZVE1_CPAPP")
    if env and Path(env).is_file():
        return Path(env)
    cand = (
        Path.home()
        / ".paradev/zve1fw/out/firmware.tar_unpacked/0700_part_image/dev/nflasha8_unpacked/cpapp-b.bin"
    )
    return cand if cand.is_file() else None


def parse_elf64(path: Path) -> dict:
    elf = path.read_bytes()
    assert len(elf) <= 65520, f"{path.name}: {len(elf)} > 65520"
    assert elf[:4] == b"\x7fELF" and elf[4] == 2 and elf[5] == 1
    e_type, e_machine = struct.unpack_from("<HH", elf, 0x10)
    assert e_type == 3 and e_machine == 183
    e_phoff = struct.unpack_from("<Q", elf, 0x20)[0]
    e_phentsize, e_phnum = struct.unpack_from("<HH", elf, 0x36)
    loads, dyn_ph = [], None
    for k in range(e_phnum):
        pt, pf, poff, pva, _, pfsz, pmsz, _ = struct.unpack_from("<IIQQQQQQ", elf, e_phoff + k * e_phentsize)
        if pt == 1:
            loads.append((pva, pfsz, pmsz, poff, pf))
        elif pt == 2:
            dyn_ph = (pva, pfsz, poff)
    assert dyn_ph is not None
    va2off = lambda va: next(poff + va - pva for pva, pfsz, _, poff, _ in loads if pva <= va < pva + pfsz)
    cstr = lambda off: elf[off : elf.index(b"\0", off)].decode("ascii")
    dyns = []
    off = dyn_ph[2]
    while off < dyn_ph[2] + dyn_ph[1]:
        t, v = struct.unpack_from("<qQ", elf, off)
        off += 16
        if t == 0:
            break
        dyns.append((t, v))
    dmap = {t: v for t, v in dyns}
    strtab = va2off(dmap[5])
    symtab = va2off(dmap[6])
    assert [cstr(strtab + v) for t, v in dyns if t == 1] == ["libsencore.so"]
    assert cstr(strtab + dmap[14]) == "libJit.so"
    assert dmap.get(27, 0) == 8
    _, nchain = struct.unpack_from("<II", elf, va2off(dmap[4]))
    syms, undef = {}, set()
    for si in range(nchain):
        st_name, _, _, st_shndx, _, _ = struct.unpack_from("<IBBHQQ", elf, symtab + si * 24)
        nm = cstr(strtab + st_name) if st_name else ""
        syms[si] = nm
        if si > 0 and st_shndx == 0:
            undef.add(nm)
    assert undef == {"_Z9dmm_allocjPj", "_Z8dmm_freej", "sen_dma_transfer"}, undef
    relas = []
    for bt, st in ((7, 8), (23, 2)):
        if bt in dmap:
            ro = va2off(dmap[bt])
            for j in range(0, dmap[st], 24):
                r_off, r_info, r_add = struct.unpack_from("<QQq", elf, ro + j)
                relas.append((r_off, r_info & 0xFFFFFFFF, r_info >> 32, r_add))
    return {"bytes": elf, "loads": loads, "init_array_va": dmap[25], "syms": syms, "relas": relas}


def run_elf_on_ram(elf_info: dict, ram: bytearray, fail_on_write_num=None):
    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    mu.reg_write(UC_ARM64_REG_CPACR_EL1, mu.reg_read(UC_ARM64_REG_CPACR_EL1) | (3 << 20))
    SO_BASE, STUB_BASE, DMA_BUF, DMA_PHYS = 0x10000000, 0x20000000, 0x30000000, 0x410000000
    STACK, STOP = 0x40000000, 0x50000000
    for b, sz in ((SO_BASE, 0x100000), (STUB_BASE, 0x1000), (DMA_BUF, 0x2000), (STACK, 0x100000), (STOP, 0x1000)):
        mu.mem_map(b, sz)
    elf = elf_info["bytes"]
    for pva, pfsz, _, poff, _ in elf_info["loads"]:
        mu.mem_write(SO_BASE + pva, elf[poff : poff + pfsz])
    stubs = {"_Z9dmm_allocjPj": STUB_BASE, "_Z8dmm_freej": STUB_BASE + 16, "sen_dma_transfer": STUB_BASE + 32}
    for a in stubs.values():
        mu.mem_write(a, struct.pack("<I", 0xD65F03C0))
    for r_off, r_type, r_sym, r_add in elf_info["relas"]:
        if r_type == 1027:
            val = SO_BASE + r_add
        elif r_type in (1025, 1026):
            val = stubs[elf_info["syms"][r_sym]] + r_add
        else:
            raise AssertionError(f"unsupported reloc {r_type}")
        mu.mem_write(SO_BASE + r_off, struct.pack("<Q", val))

    st = {"dma_reads": [], "dma_writes": [], "alloc": 0, "files": {}, "mmap_rw": 0, "mmap_ro": 0}
    xs = [UC_ARM64_REG_X0, UC_ARM64_REG_X1, UC_ARM64_REG_X2, UC_ARM64_REG_X3, UC_ARM64_REG_X4, UC_ARM64_REG_X5]

    def ret(v):
        mu.reg_write(UC_ARM64_REG_X0, v & 0xFFFFFFFFFFFFFFFF)
        mu.reg_write(UC_ARM64_REG_PC, mu.reg_read(UC_ARM64_REG_LR))

    def on_alloc(*_):
        mu.mem_write(mu.reg_read(UC_ARM64_REG_X1), struct.pack("<I", 1))
        st["alloc"] += 1
        ret(DMA_PHYS)

    def on_free(*_):
        st["alloc"] -= 1
        ret(0)

    def on_dma(*_):
        d, src, dst, n = (mu.reg_read(r) for r in xs[:4])
        if d == 0:
            assert dst == DMA_PHYS and src % 64 == 0 and n % 64 == 0 and n <= 4096
            st["dma_reads"].append((src, n))
            mu.mem_write(DMA_BUF, bytes(ram[src - CP_RAM_BASE : src - CP_RAM_BASE + n]))
            ret(0)
        elif d == 1:
            assert src == DMA_PHYS and dst % 64 == 0 and n == 64
            st["dma_writes"].append(dst)
            if fail_on_write_num and len(st["dma_writes"]) == fail_on_write_num:
                ret(1)
                return
            ram[dst - CP_RAM_BASE : dst - CP_RAM_BASE + n] = mu.mem_read(DMA_BUF, n)
            ret(0)
        else:
            raise AssertionError(f"invalid dma dir {d}")

    mu.hook_add(UC_HOOK_CODE, on_alloc, begin=stubs["_Z9dmm_allocjPj"], end=stubs["_Z9dmm_allocjPj"] + 3)
    mu.hook_add(UC_HOOK_CODE, on_free, begin=stubs["_Z8dmm_freej"], end=stubs["_Z8dmm_freej"] + 3)
    mu.hook_add(UC_HOOK_CODE, on_dma, begin=stubs["sen_dma_transfer"], end=stubs["sen_dma_transfer"] + 3)

    def on_svc(*_):
        nr = mu.reg_read(UC_ARM64_REG_X8)
        a = [mu.reg_read(r) for r in xs]
        r = 0
        if nr == 56:  # openat
            p = bytearray()
            while (b := mu.mem_read(a[1] + len(p), 1)[0]) != 0:
                p.append(b)
            path = p.decode("utf8", "replace")
            if path == "/tmp_wbshd/readcheck_result.txt":
                st["files"][10] = bytearray()
                r = 10
            elif path == "/dev/mem":
                r = 11
            else:
                r = -2
        elif nr == 64:  # write
            if a[0] == 10:
                st["files"][10] += mu.mem_read(a[1], a[2])
                r = a[2]
            else:
                r = -9
        elif nr == 63:  # read
            r = 0
        elif nr == 222:  # mmap
            assert a[4] == 11 and a[5] == (DMA_PHYS & ~0xFFF)
            if a[2] & 2:
                st["mmap_rw"] += 1
                mu.mem_protect(DMA_BUF, 0x2000, UC_PROT_ALL)
            else:
                st["mmap_ro"] += 1
                mu.mem_protect(DMA_BUF, 0x2000, UC_PROT_READ)
            r = DMA_BUF
        elif nr not in (57, 61, 175, 215):
            raise AssertionError(f"unexpected syscall {nr}")
        mu.reg_write(UC_ARM64_REG_X0, r)

    mu.hook_add(UC_HOOK_INTR, on_svc)
    mu.reg_write(UC_ARM64_REG_SP, STACK + 0xF0000)
    mu.reg_write(UC_ARM64_REG_LR, STOP)
    ctor = struct.unpack("<Q", mu.mem_read(SO_BASE + elf_info["init_array_va"], 8))[0]
    mu.emu_start(ctor, STOP, count=50_000_000)
    assert st["alloc"] == 0, "DMA buffer leaked"
    return st["files"][10].decode("utf8"), st


def make_ram_from_designs(cpapp: Path = None) -> bytearray:
    ram = bytearray(CP_RAM_SIZE)
    if cpapp is not None:
        img = cpapp.read_bytes()
        ram[CP_BASE - CP_RAM_BASE : CP_BASE - CP_RAM_BASE + len(img)] = img
    else:
        for fname in ("hdmi32_zv_v1.json", "hdmi32_pro_zv_v1.json"):
            d = json.loads((DESIGNS / fname).read_text(encoding="utf8"))
            for s in d["sites"]:
                a = int(s["ram_address"], 16)
                ram[a - CP_RAM_BASE : a - CP_RAM_BASE + 4] = bytes.fromhex(s["old"])
            for g in d["guards"]:
                a = int(g["ram_address"], 16)
                b = bytes.fromhex(g["bytes"])
                ram[a - CP_RAM_BASE : a - CP_RAM_BASE + len(b)] = b
    return ram


def apply_design_to_ram(ram: bytearray, design_name: str):
    d = json.loads((DESIGNS / f"{design_name}.json").read_text(encoding="utf8"))
    for s in d["sites"]:
        a = int(s["ram_address"], 16)
        ram[a - CP_RAM_BASE : a - CP_RAM_BASE + 4] = bytes.fromhex(s["new"])


def make_thumb_uc(ram: bytearray):
    """Map coprocessor image/RAM [0x100000..0x1800000) with XN .rodata [0xc10000..0x1097000) + stack + stub page."""
    mu = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    # Enforce ZV-E1 2.02 startup MMU (0x108398, table 0x12812c):
    # 0x100000..0xc10000 RWX (XN=0), 0xc10000..0x1097000 UC_PROT_READ (XN=1), 0x1097000..0x1800000 RW (XN=1).
    mu.mem_map(0x100000, 0xC10000 - 0x100000, UC_PROT_ALL)
    mu.mem_map(0xC10000, 0x1097000 - 0xC10000, UC_PROT_READ)
    mu.mem_map(0x1097000, 0x1800000 - 0x1097000, UC_PROT_READ | UC_PROT_WRITE)
    mu.mem_write(0x100000, bytes(ram[0 : 0x1700000]))
    STACK, STUB, STOP = 0x20000000, 0x21000000, 0x22000000
    mu.mem_map(STACK, 0x20000)
    mu.mem_map(STUB, 0x1000)
    mu.mem_map(STOP, 0x1000)
    mu.reg_write(UC_ARM_REG_SP, STACK + 0x10000)
    mu.reg_write(UC_ARM_REG_LR, STOP | 1)
    return mu, STACK, STUB, STOP


class Hdmi32StaticAndLifecycleTests(unittest.TestCase):
    def test_libraries_are_present_pinned_and_audited(self):
        for step in ("m43", "m44", "m45", "m46", "m47", "m48"):
            name, sha, _ = zv_run.WRITE_STEPS[step]
            p = zv_run.S3 / name
            self.assertTrue(p.is_file(), name)
            self.assertEqual(c.sha256(p.read_bytes()), sha, step)
            parse_elf64(p)

    def test_level_numbers_do_not_collide(self):
        lvls = [zv_run.LEVELS[k] for k in zv_run.WRITE_STEPS]
        self.assertEqual(len(lvls), len(set(lvls)))

    def test_designs_4byte_aligned_headers_and_zero_sibling_overlap(self):
        ours = []
        for fname in ("hdmi32_zv_v1.json", "hdmi32_pro_zv_v1.json"):
            d = json.loads((DESIGNS / fname).read_text(encoding="utf8"))
            hdr = (HELPER / f"expected_words_{d['design']}.h").read_text(encoding="utf8")
            self.assertIn(f'#define WORDS_DESIGN "{d["design"]}"', hdr)
            self.assertIn("#define WORDS_ORDERED 1", hdr)
            sites = d["sites"]
            seen = set()
            for s in sites:
                a = int(s["ram_address"], 16)
                self.assertEqual(a % 4, 0, f"{fname} unaligned {a:#x}")
                self.assertEqual(len(bytes.fromhex(s["old"])), 4)
                self.assertEqual(len(bytes.fromhex(s["new"])), 4)
                self.assertNotIn(a, seen)
                seen.add(a)
                ours.append((a, 4, d["design"], "site"))
            for g in d["guards"]:
                a = int(g["ram_address"], 16)
                n = len(bytes.fromhex(g["bytes"]))
                self.assertTrue(0 < n <= 16)
                for sa in seen:
                    self.assertFalse(a < sa + 4 and sa < a + n)
                ours.append((a, n, d["design"], "guard"))

            # Verify header table rows match JSON byte-for-byte
            wblk = hdr.split("ram_words[] = {")[1].split("};")[0]
            hrows = re.findall(r"\{\s*(0x[0-9a-f]+),\s*\{([^}]+)\},\s*\{([^}]+)\}\s*\}", wblk)
            self.assertEqual(len(hrows), len(sites))
            for (addr_s, st_s, ch_s), s in zip(hrows, sites):
                self.assertEqual(int(addr_s, 16), int(s["ram_address"], 16))
                self.assertEqual(bytes(int(x, 16) for x in st_s.split(",")).hex(), s["old"])
                self.assertEqual(bytes(int(x, 16) for x in ch_s.split(",")).hex(), s["new"])

        # Cave allocation check (must live strictly inside 0xc0fca8..0xc0fd70 <= 192 B, < 0xc10000, before hfr-fallback 0xc0fd70..0xc0fe90)
        pro = json.loads((DESIGNS / "hdmi32_pro_zv_v1.json").read_text(encoding="utf8"))
        self.assertEqual(pro["cave_range"], ["0xc0fca8", "0xc0fd60"])
        self.assertLessEqual(pro["summary"]["cave_bytes"], 192)
        self.assertGreaterEqual(int(pro["cave_range"][0], 16), 0xC0FCA8)
        self.assertLessEqual(int(pro["cave_range"][1], 16), 0xC0FD70)
        self.assertLessEqual(int(pro["cave_range"][1], 16), 0xC10000)

        # Mutual & sibling overlap check
        for i, (a, n, da, ka) in enumerate(ours):
            for b, m, db, kb in ours[i + 1 :]:
                self.assertFalse(a < b + m and b < a + n, f"{da} {ka} {a:#x} overlaps {db} {kb} {b:#x}")
        for p in sorted(DESIGNS.glob("*.json")):
            if p.stem in ("hdmi32_zv_v1", "hdmi32_pro_zv_v1"):
                continue
            other = json.loads(p.read_text(encoding="utf8"))
            for key in ("sites", "patches", "guards"):
                for e in other.get(key) or []:
                    if e.get("binary", "cpapp-b.bin") not in ("cpapp-b.bin", "cp_image"):
                        continue
                    addr_s = e.get("ram_address") or e.get("addr")
                    if not addr_s:
                        continue
                    b = int(addr_s, 16)
                    m = len(bytes.fromhex(e.get("old") or e.get("bytes") or ""))
                    for a, n, da, ka in ours:
                        self.assertFalse(a < b + m and b < a + n, f"{p.name} {key} {b:#x} overlaps {da} {ka} {a:#x}")

    def test_launchers_and_kit_options(self):
        for name in ("hdmi32_apply", "hdmi32_putback", "hdmi32_pro_apply", "hdmi32_pro_putback"):
            cmd_mac = ROOT / "macos" / f"{name}.command"
            cmd_win = ROOT / "windows" / f"{name}.cmd"
            self.assertTrue(cmd_mac.is_file(), str(cmd_mac))
            self.assertTrue(os.access(cmd_mac, os.X_OK), f"{cmd_mac} not executable")
            self.assertTrue(cmd_win.is_file(), str(cmd_win))
        ko = json.loads((ROOT / "desktop/kit_options.json").read_text(encoding="utf8"))
        action_args = [tuple(a["args"]) for a in ko["actions"]]
        for args in (("hdmi32",), ("hdmi32-putback",), ("hdmi32-pro",), ("hdmi32-pro-putback",)):
            self.assertIn(args, action_args)
        box_args = [tuple(b["args"]) for b in ko["boxes"]]
        self.assertIn(("--hdmi32",), box_args)
        self.assertIn(("--hdmi32-pro",), box_args)
        self.assertIn("--hdmi32", ko["extra"])
        self.assertIn("--hdmi32-pro", ko["extra"])

    def test_zv_apply_plans_and_selftest(self):
        run = lambda *args: subprocess.run(
            [sys.executable, "-I", "-B", str(CT6 / "zv_apply.py"), *args],
            capture_output=True,
            text=True,
            encoding="utf8",
            errors="replace",
        )
        steps_of = lambda out: [
            ln.split()[1] for ln in out.splitlines() if ln[:4].strip().rstrip(".").isdigit() and len(ln.split()) > 1
        ]

        # Standalone selftests
        for form, want in (
            ("hdmi32-check", ["m43"]),
            ("hdmi32", ["m43", "m44"]),
            ("hdmi32-putback", ["m45"]),
            ("hdmi32-pro-check", ["m46"]),
            ("hdmi32-pro", ["m46", "m47"]),
            ("hdmi32-pro-putback", ["m48"]),
        ):
            r = run(form, "--selftest")
            self.assertEqual(r.returncode, 0, (form, r.stdout[-400:], r.stderr[-400:]))
            self.assertEqual(steps_of(r.stdout), want)

        # Opt-in composition with open-gate apply & putback
        r_app = run("apply", "--hdmi32", "--hdmi32-pro", "--selftest")
        self.assertEqual(r_app.returncode, 0, r_app.stdout[-400:])
        self.assertEqual(
            steps_of(r_app.stdout),
            ["check", "L13", "L5", "L16", "M19", "S16", "C19", "m43", "m44", "m46", "m47"],
        )
        r_pb = run("putback", "--hdmi32", "--hdmi32-pro", "--selftest")
        self.assertEqual(r_pb.returncode, 0, r_pb.stdout[-400:])
        self.assertEqual(
            steps_of(r_pb.stdout),
            ["m48", "m45", "C20", "S17", "M20", "L17", "L6", "L14"],
        )
        # Default apply unchanged when opt-in flags omitted
        r_def = run("apply", "--dry-run")
        self.assertEqual(steps_of(r_def.stdout), ["check", "L13", "L5", "L16", "M19", "S16", "C19"])
        # Refusals on invalid combinations
        self.assertNotEqual(run("hdmi32-check", "--nr-off", "--dry-run").returncode, 0)
        self.assertNotEqual(run("nr-off", "--hdmi32", "--dry-run").returncode, 0)


class Hdmi32ElfEmulationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cpapp = find_cpapp()
        cls.elves = {s: parse_elf64(zv_run.S3 / zv_run.WRITE_STEPS[s][0]) for s in ("m43", "m44", "m45", "m46", "m47", "m48")}

    def test_m43_m44_m45_full_lifecycle_guards_and_rollback(self):
        stock = make_ram_from_designs(self.cpapp)
        ram = bytearray(stock)

        # m43 read-only check on stock -> READY, 0 DMA writes, 0 RW mmaps
        rep, st = run_elf_on_ram(self.elves["m43"], ram)
        self.assertTrue(rep.startswith("readcheck 1 level 43\n"), rep)
        self.assertIn("== level 43 verdict: READY:", rep)
        self.assertEqual(st["dma_writes"], [])
        self.assertEqual(st["mmap_rw"], 0)
        self.assertEqual(ram, stock)

        # m44 apply -> DONE, 16 writes
        rep, st = run_elf_on_ram(self.elves["m44"], ram)
        self.assertTrue(rep.startswith("readcheck 1 level 44\n"), rep)
        self.assertIn("DONE: every site holds the target bytes (apply)", rep)
        self.assertEqual(len(st["dma_writes"]), 16)

        # m43 check after apply -> APPLIED, 0 DMA writes
        rep, st = run_elf_on_ram(self.elves["m43"], ram)
        self.assertIn("== level 43 verdict: APPLIED:", rep)
        self.assertEqual(st["dma_writes"], [])

        # m44 idempotent re-apply -> NOTHING TO DO, 0 DMA writes
        after_apply = bytes(ram)
        rep, st = run_elf_on_ram(self.elves["m44"], ram)
        self.assertIn("NOTHING TO DO:", rep)
        self.assertEqual(st["dma_writes"], [])
        self.assertEqual(bytes(ram), after_apply)

        # m45 putback -> bit-exact stock
        rep, st = run_elf_on_ram(self.elves["m45"], ram)
        self.assertTrue(rep.startswith("readcheck 1 level 45\n"), rep)
        self.assertIn("DONE: every site holds the target bytes (put back)", rep)
        self.assertEqual(ram, stock)

        # Guard refusal (0 writes)
        d1 = json.loads((DESIGNS / "hdmi32_zv_v1.json").read_text(encoding="utf8"))
        for g in d1["guards"]:
            bad = bytearray(stock)
            ga = int(g["ram_address"], 16)
            bad[ga - CP_RAM_BASE] ^= 1
            before = bytes(bad)
            rep, st = run_elf_on_ram(self.elves["m44"], bad)
            self.assertIn("nothing is written", rep)
            self.assertEqual(st["dma_writes"], [])
            self.assertEqual(bytes(bad), before)

        # Mid-apply & mid-putback rollback -> bit-exact
        for wnum in (1, 6, 16):
            r_app = bytearray(stock)
            rep, _ = run_elf_on_ram(self.elves["m44"], r_app, fail_on_write_num=wnum)
            self.assertIn("NOT DONE: a step failed", rep)
            self.assertEqual(r_app, stock)

            r_pb = bytearray(after_apply)
            rep, _ = run_elf_on_ram(self.elves["m45"], r_pb, fail_on_write_num=wnum)
            self.assertIn("NOT DONE: a step failed", rep)
            self.assertEqual(bytes(r_pb), after_apply)

    def test_m46_m47_m48_ordered_cave_and_hooks_lifecycle(self):
        stock = make_ram_from_designs(self.cpapp)
        ram = bytearray(stock)

        # m46 read-only check on stock -> READY, 0 DMA writes, 0 RW mmaps
        rep, st = run_elf_on_ram(self.elves["m46"], ram)
        self.assertTrue(rep.startswith("readcheck 1 level 46\n"), rep)
        self.assertIn("== level 46 verdict: READY:", rep)
        self.assertEqual(st["dma_writes"], [])
        self.assertEqual(st["mmap_rw"], 0)

        # m47 apply -> cave lines written strictly before hooks 0x1f6074 and 0x6ba6bc
        rep, st = run_elf_on_ram(self.elves["m47"], ram)
        self.assertTrue(rep.startswith("readcheck 1 level 47\n"), rep)
        self.assertIn("DONE: every site holds the target bytes (apply)", rep)
        self.assertEqual(len(st["dma_writes"]), 48)
        self.assertEqual(st["dma_writes"][-2:], [0x1F6074 & ~63, 0x6BA6BC & ~63])

        # m46 after apply -> APPLIED
        rep, st = run_elf_on_ram(self.elves["m46"], ram)
        self.assertIn("== level 46 verdict: APPLIED:", rep)
        self.assertEqual(st["dma_writes"], [])

        # m48 putback -> hooks unhooked strictly BEFORE cave lines zeroed (WORDS_ORDERED)
        rep, st = run_elf_on_ram(self.elves["m48"], ram)
        self.assertTrue(rep.startswith("readcheck 1 level 48\n"), rep)
        self.assertIn("DONE: every site holds the target bytes (put back)", rep)
        self.assertEqual(len(st["dma_writes"]), 48)
        self.assertEqual(st["dma_writes"][:2], [0x6BA6BC & ~63, 0x1F6074 & ~63])
        self.assertEqual(ram, stock)

        # Guard refusal on pre-cave and post-cave guards
        for ga in (0xC0FC98, 0xC0FD60):
            bad = bytearray(stock)
            bad[ga - CP_RAM_BASE] ^= 0xFF
            rep, st = run_elf_on_ram(self.elves["m47"], bad)
            self.assertIn("nothing is written", rep)
            self.assertEqual(st["dma_writes"], [])

        # Rollback on last write (hook) restores bit-exact stock
        r_app = bytearray(stock)
        rep, _ = run_elf_on_ram(self.elves["m47"], r_app, fail_on_write_num=48)
        self.assertIn("NOT DONE: a step failed", rep)
        self.assertEqual(r_app, stock)


class Hdmi32Thumb2EmulationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cpapp = find_cpapp()

    def test_rodata_xn_enforced(self):
        """Confirm Unicorn rejects execution inside .rodata >= 0xc10000 with UC_ERR_FETCH_PROT."""
        ram = make_ram_from_designs(self.cpapp)
        mu, _, _, STOP = make_thumb_uc(ram)
        with self.assertRaises(UcError) as ctx:
            mu.emu_start(0xC44390 | 1, STOP, count=10)
        self.assertEqual(ctx.exception.errno, UC_ERR_FETCH_PROT)

    def test_cave_pillarbox_3x2_geometry_standalone(self):
        """Run our 184-byte cave helper 0xc0fca8 directly in Unicorn ARM32 Thumb-2 (works even without cpapp-b.bin)."""
        ram = make_ram_from_designs(self.cpapp)
        apply_design_to_ram(ram, "hdmi32_pro_zv_v1")
        mu, _, _, STOP = make_thumb_uc(ram)
        rect_addr = 0x20001000
        for inp, want in (
            ((0, 0, 1920, 1080), (150, 0, 1620, 1080)),    # Clean 1080p HDMI -> 1620x1080
            ((0, 0, 3840, 2160), (300, 0, 3240, 2160)),    # Clean 4K HDMI -> 3240x2160
            ((0, 135, 1920, 810), (354, 135, 1212, 810)),  # Cinema OSD 1080p -> 1212x810 inside bars
            ((240, 135, 1440, 810), (354, 135, 1212, 810)),
            ((0, 270, 3840, 1620), (706, 270, 2428, 1620)),  # Cinema OSD 4K -> 2428x1620 inside bars
            ((150, 0, 1620, 1080), (150, 0, 1620, 1080)),  # Already 3:2 -> preserved
            ((0, 0, 900, 1080), (0, 240, 900, 600)),       # Narrower than 3:2 -> letterboxed 3:2
        ):
            mu.mem_write(rect_addr, struct.pack("<4H", *inp))
            mu.reg_write(UC_ARM_REG_R0, rect_addr)
            mu.reg_write(UC_ARM_REG_LR, STOP | 1)
            mu.emu_start(0xC0FCA8 | 1, STOP, count=10000)
            got = struct.unpack("<4H", mu.mem_read(rect_addr, 8))
            self.assertEqual(got, want, f"input {inp} -> {got} != {want}")

    def test_cpapp_picture_ratio_desqueeze_crop_and_osd_hooks(self):
        """Full Unicorn ARM32 Thumb-2 verification against ZV-E1 2.02 cpapp-b.bin."""
        if self.cpapp is None:
            self.skipTest("cpapp-b.bin not present on host")

        def run_picture_ratio(ram, w, h, panel_type, aspect_idx, fit, flags=0):
            mu, STACK, _, STOP = make_thumb_uc(ram)
            out_rect = STACK + 0x2000
            mu.mem_write(out_rect, b"\xaa" * 8)
            sp = STACK + 0x10000
            mu.mem_write(sp, struct.pack("<3I", fit, flags, out_rect))
            mu.reg_write(UC_ARM_REG_SP, sp)
            mu.reg_write(UC_ARM_REG_R0, 0)
            mu.reg_write(UC_ARM_REG_R1, (h << 16) | w)
            mu.reg_write(UC_ARM_REG_R2, panel_type)
            mu.reg_write(UC_ARM_REG_R3, aspect_idx)
            mu.reg_write(UC_ARM_REG_LR, STOP | 1)
            mu.emu_start(0x1F5E5C | 1, STOP, count=20000)
            return struct.unpack("<4H", mu.mem_read(out_rect, 8))

        def make_dev_obj(mu, base, panel_type, aspect=2, vtable_6a8_val=0):
            vt = base + 0x200
            stub_pt = base + 0x1000
            stub_asp = base + 0x1020
            stub_6a8 = base + 0x1040
            # stub_pt: movs r0, #panel_type; bx lr (Wait: 0x6cf0f0 is called for panel_type, which calls vtable+0x660 -> r0=panel, r1=0? Let's stub 0x6cf0f0 directly!)
            mu.mem_write(stub_asp, struct.pack("<HH", 0x2000 | aspect, 0x4770))  # movs r0, #aspect; bx lr
            mu.mem_write(stub_6a8, struct.pack("<HH", 0x2000 | vtable_6a8_val, 0x4770))
            mu.mem_write(vt + 0x468, struct.pack("<I", stub_asp | 1))
            mu.mem_write(vt + 0x6A8, struct.pack("<I", stub_6a8 | 1))
            mu.mem_write(vt + 0x778, struct.pack("<I", stub_pt | 1))
            mu.mem_write(stub_pt, struct.pack("<I", base + 0x1800) if False else b"")
            # vtable+0x778 returns pointer to byte [dsq_code]
            return vt, base + 0x1800

        stock_ram = make_ram_from_designs(self.cpapp)
        patched_ram = bytearray(stock_ram)
        apply_design_to_ram(patched_ram, "hdmi32_zv_v1")
        apply_design_to_ram(patched_ram, "hdmi32_pro_zv_v1")

        # 1. Clean HDMI 3:2 pillarboxing (panel_type=2, aspect=2, fit=0) vs Rear 3:2 LCD untouched (panel_type=1)
        self.assertEqual(run_picture_ratio(stock_ram, 1920, 1080, 2, 2, 0), (0, 0, 1920, 1080))
        self.assertEqual(run_picture_ratio(stock_ram, 3840, 2160, 2, 2, 0), (0, 0, 3840, 2160))
        self.assertEqual(run_picture_ratio(patched_ram, 1920, 1080, 2, 2, 0), (150, 0, 1620, 1080))
        self.assertEqual(run_picture_ratio(patched_ram, 3840, 2160, 2, 2, 0), (300, 0, 3240, 2160))
        # Rear 3:2 LCD (panel_type=1, fit=0) untouched: still fills rear 3:2 panel
        self.assertEqual(run_picture_ratio(patched_ram, 720, 480, 1, 2, 0), (0, 0, 720, 480))
        # Rear 3:2 LCD (panel_type=1, fit=3 letterbox) untouched
        self.assertEqual(run_picture_ratio(patched_ram, 720, 480, 1, 2, 3), (0, 38, 720, 404))
        # Overflow / tbb case 4 -> clean fill fallback
        self.assertEqual(run_picture_ratio(patched_ram, 1920, 1080, 2, 4, 0), (0, 0, 1920, 1080))
        self.assertEqual(run_picture_ratio(patched_ram, 1920, 1080, 2, 9, 0), (0, 0, 1920, 1080))

        # 2. hdmi_desqueeze_ratio (0x1f6250) on HDMI (panel=2): 2.0x -> 1/3 (3:1), 1.3x -> 20/39 (1.95:1)
        def run_hdmi_dsq(ram, w, h, dsq_code):
            mu, STACK, _, STOP = make_thumb_uc(ram)
            obj = STACK + 0x3000
            vt = obj + 0x200
            mu.mem_write(obj, struct.pack("<I", vt))
            dsq_ptr = obj + 0x1800
            mu.mem_write(dsq_ptr, struct.pack("<B", dsq_code))
            stub_778 = obj + 0x1000
            stub_468 = obj + 0x1020
            stub_6a8 = obj + 0x1040
            stub_4a8 = obj + 0x1060
            mu.mem_write(stub_778, struct.pack("<HH", 0x4770, 0xBF00))
            mu.mem_write(stub_468, struct.pack("<HH", 0x4770, 0xBF00))
            mu.mem_write(stub_6a8, struct.pack("<HH", 0x4770, 0xBF00))
            mu.mem_write(stub_4a8, struct.pack("<HH", 0x4770, 0xBF00))
            mu.hook_add(UC_HOOK_CODE, lambda u, *_: u.reg_write(UC_ARM_REG_R0, dsq_ptr), begin=stub_778, end=stub_778 + 1)
            mu.hook_add(UC_HOOK_CODE, lambda u, *_: u.reg_write(UC_ARM_REG_R0, 2), begin=stub_468, end=stub_468 + 1)
            mu.hook_add(UC_HOOK_CODE, lambda u, *_: u.reg_write(UC_ARM_REG_R0, 0), begin=stub_6a8, end=stub_6a8 + 1)
            mu.hook_add(UC_HOOK_CODE, lambda u, *_: u.reg_write(UC_ARM_REG_R0, 7), begin=stub_4a8, end=stub_4a8 + 1)
            mu.mem_write(vt + 0x778, struct.pack("<I", stub_778 | 1))
            mu.mem_write(vt + 0x468, struct.pack("<I", stub_468 | 1))
            mu.mem_write(vt + 0x6A8, struct.pack("<I", stub_6a8 | 1))
            mu.mem_write(vt + 0x4A8, struct.pack("<I", stub_4a8 | 1))
            out_rect = STACK + 0x2000
            mu.mem_write(out_rect, struct.pack("<4H", 0, 0, w, h))
            sp = STACK + 0x10000
            mu.mem_write(sp, struct.pack("<I", obj))
            mu.reg_write(UC_ARM_REG_SP, sp)
            mu.reg_write(UC_ARM_REG_R0, 0)
            mu.reg_write(UC_ARM_REG_R1, (h << 16) | w)
            mu.reg_write(UC_ARM_REG_R2, (h << 16) | w)
            mu.reg_write(UC_ARM_REG_R3, out_rect)
            mu.reg_write(UC_ARM_REG_LR, STOP | 1)
            mu.emu_start(0x1F6250 | 1, STOP, count=20000)
            return struct.unpack("<4H", mu.mem_read(out_rect, 8))

        self.assertEqual(run_hdmi_dsq(stock_ram, 1920, 1080, 2), (0, 180, 1920, 720))     # stock 2.0x -> 3/8 (720)
        self.assertEqual(run_hdmi_dsq(patched_ram, 1920, 1080, 2), (0, 220, 1920, 640))   # 3:2 2.0x -> 1/3 (640 = 3:1)
        self.assertEqual(run_hdmi_dsq(patched_ram, 3840, 2160, 2), (0, 440, 3840, 1280))  # 4K 2.0x -> 1/3 (1280 = 3:1)
        self.assertEqual(run_hdmi_dsq(stock_ram, 1920, 1080, 1), (0, 124, 1920, 832))     # stock 1.3x -> 45/104
        self.assertEqual(run_hdmi_dsq(patched_ram, 1920, 1080, 1), (0, 48, 1920, 984))    # 3:2 1.3x -> 20/39 (1.95:1)
        self.assertEqual(run_hdmi_dsq(patched_ram, 3840, 2160, 1), (0, 96, 3840, 1968))   # 4K 1.3x -> 20/39 (1.95:1)

        # 3. desqueeze_ratio (0x6ba80a): auto layout 2.0x -> 1/3 & 1.3x -> 20/39
        def run_auto_dsq(ram, w, h, dsq_code, aspect=2):
            mu, STACK, _, STOP = make_thumb_uc(ram)
            obj = STACK + 0x3000
            vt = obj + 0x200
            mu.mem_write(obj, struct.pack("<I", vt))
            dsq_ptr = obj + 0x1800
            mu.mem_write(dsq_ptr, struct.pack("<B", dsq_code))
            stub_778, stub_6a8 = obj + 0x1000, obj + 0x1020
            mu.mem_write(stub_778, struct.pack("<HH", 0x4770, 0xBF00))
            mu.mem_write(stub_6a8, struct.pack("<HH", 0x4770, 0xBF00))
            mu.hook_add(UC_HOOK_CODE, lambda u, *_: u.reg_write(UC_ARM_REG_R0, dsq_ptr), begin=stub_778, end=stub_778 + 1)
            mu.hook_add(UC_HOOK_CODE, lambda u, *_: u.reg_write(UC_ARM_REG_R0, 0), begin=stub_6a8, end=stub_6a8 + 1)
            mu.mem_write(vt + 0x778, struct.pack("<I", stub_778 | 1))
            mu.mem_write(vt + 0x6A8, struct.pack("<I", stub_6a8 | 1))
            out_rect = STACK + 0x2000
            sp = STACK + 0x10000
            mu.mem_write(sp, struct.pack("<5I", 0, 0, out_rect, obj, 0))
            mu.reg_write(UC_ARM_REG_SP, sp)
            mu.reg_write(UC_ARM_REG_R0, 0)
            mu.reg_write(UC_ARM_REG_R1, (h << 16) | w)
            mu.reg_write(UC_ARM_REG_R2, 2)
            mu.reg_write(UC_ARM_REG_R3, aspect)
            mu.reg_write(UC_ARM_REG_LR, STOP | 1)
            mu.emu_start(0x6BA80A | 1, STOP, count=20000)
            return struct.unpack("<4H", mu.mem_read(out_rect, 8))

        self.assertEqual(run_auto_dsq(patched_ram, 1920, 1080, 2), (0, 220, 1920, 640))
        self.assertEqual(run_auto_dsq(patched_ram, 1920, 1080, 1, aspect=2), (0, 48, 1920, 984))

        # 4. desqueeze 2.0x 4:3 centre crop (0x6bc35e) disabled: input rect stays uncropped
        def run_crop(ram, dsq_code):
            mu, STACK, _, STOP = make_thumb_uc(ram)
            obj = STACK + 0x3000
            vt = obj + 0x200
            mu.mem_write(obj, struct.pack("<I", vt))
            dsq_ptr = obj + 0x1800
            mu.mem_write(dsq_ptr, struct.pack("<B", dsq_code))
            stub_778 = obj + 0x1000
            mu.mem_write(stub_778, struct.pack("<HH", 0x4770, 0xBF00))
            mu.hook_add(UC_HOOK_CODE, lambda u, *_: u.reg_write(UC_ARM_REG_R0, dsq_ptr), begin=stub_778, end=stub_778 + 1)
            mu.mem_write(vt + 0x778, struct.pack("<I", stub_778 | 1))
            # Force 0x6cf0f0=1, 0x6d195c=0, 0x6d1a64=1
            mu.hook_add(UC_HOOK_CODE, lambda u, *_: (u.reg_write(UC_ARM_REG_R0, 1), u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))), begin=0x6CF0F0, end=0x6CF0F1)
            mu.hook_add(UC_HOOK_CODE, lambda u, *_: (u.reg_write(UC_ARM_REG_R0, 0), u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))), begin=0x6D195C, end=0x6D195D)
            mu.hook_add(UC_HOOK_CODE, lambda u, *_: (u.reg_write(UC_ARM_REG_R0, 1), u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))), begin=0x6D1A64, end=0x6D1A65)
            in_struct = STACK + 0x2000
            in_bytes = struct.pack("<8H4H", 0, 0, 0, 0, 3840, 2560, 0, 0, 3840, 2560, 0, 0)
            mu.mem_write(in_struct, in_bytes)
            r1_buf = bytearray(0x20)
            r1_buf[0x1E] = 2
            mu.mem_write(STACK + 0x2400, bytes(r1_buf))
            mu.reg_write(UC_ARM_REG_R0, in_struct)
            mu.reg_write(UC_ARM_REG_R1, STACK + 0x2400)
            mu.reg_write(UC_ARM_REG_R2, obj)
            mu.reg_write(UC_ARM_REG_R3, 0)
            mu.reg_write(UC_ARM_REG_LR, STOP | 1)
            mu.emu_start(0x6BC35E | 1, STOP, count=20000)
            return bytes(mu.mem_read(in_struct, len(in_bytes))) == in_bytes

        self.assertFalse(run_crop(stock_ram, 2))    # stock 2.0x crops the 3:2 rect to 4:3
        self.assertTrue(run_crop(patched_ram, 2))   # patched leaves 3:2 uncropped!

        # 5. Cinema OSD hook 0x1f6074 (hdmi32_pro_zv_v1) and chunk 0x17 hook 0x6ba6bc
        def run_osd_hook(ram, panel_type, rect_in, sb=4, osd_x=0, drive_mode=0x8C0):
            mu, STACK, _, STOP = make_thumb_uc(ram)
            mu.mem_write(DRIVE_MODE_ADDR, struct.pack("<H", drive_mode))
            mu.hook_add(
                UC_HOOK_CODE,
                lambda u, *_: (u.reg_write(UC_ARM_REG_R0, panel_type), u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))),
                begin=0x6CF0F0,
                end=0x6CF0F1,
            )
            mu.hook_add(
                UC_HOOK_CODE,
                lambda u, *_: (u.reg_write(UC_ARM_REG_R0, 1), u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))),
                begin=0x6BA7A2,
                end=0x6BA7A3,
            )
            # Stop right at 0x1f612c (applied/HDMI exit) or 0x1f6106 (rear LCD exit) or 0x1f6088 (stock 9/16 path)
            mu.hook_add(UC_HOOK_CODE, lambda u, *_: u.reg_write(UC_ARM_REG_PC, STOP), begin=0x1F612C, end=0x1F612D)
            mu.hook_add(UC_HOOK_CODE, lambda u, *_: u.reg_write(UC_ARM_REG_PC, STOP), begin=0x1F6106, end=0x1F6107)
            mu.hook_add(UC_HOOK_CODE, lambda u, *_: u.reg_write(UC_ARM_REG_PC, STOP), begin=0x1F6088, end=0x1F6089)
            sp = STACK + 0x10000
            mu.mem_write(sp + 0x34, struct.pack("<HH", rect_in[2], 1080))
            mu.mem_write(sp + 0x40, struct.pack("<H", osd_x))
            mu.mem_write(sp + 0x48, struct.pack("<4H", *rect_in))
            mu.reg_write(UC_ARM_REG_SP, sp)
            mu.reg_write(UC_ARM_REG_R9, sb)
            mu.reg_write(UC_ARM_REG_R10, STACK + 0x3000)
            mu.emu_start(0x1F606E | 1, STOP, count=20000)
            return struct.unpack("<4H", mu.mem_read(sp + 0x48, 8)), mu.reg_read(UC_ARM_REG_PC)

        # With hdmi32 + hdmi32_pro applied: HDMI Cinema OSD rect preserved at 3:2 (1212x810), bypassing 9/16 squeeze!
        r_osd, _ = run_osd_hook(patched_ram, panel_type=2, rect_in=(0, 135, 1920, 810), sb=4)
        self.assertEqual(r_osd, (354, 135, 1212, 810))
        # Rear LCD (panel_type=1) stays untouched on rear LCD path
        r_lcd, _ = run_osd_hook(patched_ram, panel_type=1, rect_in=(0, 0, 720, 480), sb=4)
        self.assertEqual(r_lcd, (0, 0, 720, 480))
        # Pro-only (hdmi32 NOT applied -> 0x1f5eda == 0): active on 0x8c0/0x820/0x28c0/0x2820, stock on non-OG drive_mode 0x100
        pro_only = bytearray(stock_ram)
        apply_design_to_ram(pro_only, "hdmi32_pro_zv_v1")
        r_og, _ = run_osd_hook(pro_only, panel_type=2, rect_in=(0, 135, 1920, 810), drive_mode=0x2820)
        self.assertEqual(r_og, (354, 135, 1212, 810))
        r_nonog, _ = run_osd_hook(pro_only, panel_type=2, rect_in=(0, 135, 1920, 810), drive_mode=0x100)
        self.assertEqual(r_nonog, (0, 135, 1920, 810))

        # 6. Chunk 0x17 OSD hook 0x6ba6bc
        def run_c17_hook(ram, panel_type, rect_in, aspect=2):
            mu, STACK, _, STOP = make_thumb_uc(ram)
            mu.hook_add(
                UC_HOOK_CODE,
                lambda u, *_: (u.reg_write(UC_ARM_REG_R0, panel_type), u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))),
                begin=0x6CF0F0,
                end=0x6CF0F1,
            )
            sp = STACK + 0x10000
            mu.mem_write(sp + 0x20, struct.pack("<I", aspect))
            mu.mem_write(sp + 0x40, struct.pack("<4H", *rect_in))
            mu.reg_write(UC_ARM_REG_SP, sp)
            mu.reg_write(UC_ARM_REG_R4, STACK + 0x3000)
            mu.emu_start(0x6BA6BC | 1, 0x6BA6DC, count=20000)
            return struct.unpack("<4H", mu.mem_read(sp + 0x40, 8))

        self.assertEqual(run_c17_hook(patched_ram, 2, (0, 135, 1920, 810), aspect=2), (354, 135, 1212, 810))
        self.assertEqual(run_c17_hook(patched_ram, 1, (0, 0, 720, 480), aspect=2), (0, 0, 720, 480))
        self.assertEqual(run_c17_hook(patched_ram, 2, (0, 0, 1920, 1080), aspect=0), (0, 0, 1920, 1080))


if __name__ == "__main__":
    unittest.main()
