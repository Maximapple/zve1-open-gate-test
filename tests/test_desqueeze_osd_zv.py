import hashlib
import json
import os
import re
import struct
import subprocess
import sys
import unittest
from pathlib import Path

import unicorn as uc
from unicorn import arm64_const as c64
from unicorn import arm_const as c32

ROOT = Path(__file__).resolve().parents[1]
CT6 = ROOT / "windows/tools/camera_tests/CT6_memory_read_check"
DESIGNS = ROOT / "windows/tools/modding/designs"
HELPER = CT6 / "helper"
sys.path.insert(0, str(CT6))

import zv_apply  # noqa: E402  (also puts CT1 on sys.path)
import ct1_common as c  # noqa: E402
import zv_run  # noqa: E402

LOAD_BASE = 0x108000
DRV_GLOBAL = 0x017F2728

# Documented ZV-E1 2.02 aspect index table (0xcab860) and 15-entry (x, y, w, h) frame tables (0xe9b3e0, 0xe9b458).
ASPECT_INDEX_TABLE = [2, 1, 0, 3, 0, 3, 0, 4]
FRAME_TABLE_ROWS = [
    (0, 0, 640, 428), (36, 0, 568, 428), (106, 0, 428, 428), (0, 60, 640, 360), (0, 71, 640, 338),
    (0, 0, 640, 480), (36, 0, 568, 480), (107, 0, 426, 480), (0, 38, 640, 404), (0, 50, 640, 380),
    (0, 26, 640, 428), (35, 26, 570, 428), (106, 26, 428, 428), (0, 60, 640, 360), (0, 71, 640, 338),
]


def _parse_words_h(path: Path):
    txt = path.read_text(encoding="utf8")
    words, guards = [], []
    mode = None
    for line in txt.splitlines():
        if "ram_words[]" in line:
            mode = "w"
            continue
        if "ram_guards[]" in line:
            mode = "g"
            continue
        if "};" in line:
            mode = None
            continue
        if mode == "w":
            nums = re.findall(r"0x[0-9a-fA-F]+", line)
            if nums:
                addr = int(nums[0], 16)
                bs = bytes(int(x, 16) for x in nums[1:])
                assert len(bs) == 8
                words.append((addr, bs[:4], bs[4:]))
        elif mode == "g":
            m = re.match(r"\s*\{\s*(0x[0-9a-fA-F]+)\s*,\s*(\d+)\s*,\s*\{([^}]+)\}", line)
            if m:
                addr = int(m.group(1), 16)
                ln = int(m.group(2))
                bs = bytes(int(x.strip(), 16) for x in m.group(3).split(","))[:ln]
                guards.append((addr, bs))
    return words, guards


def _xreg(idx: int) -> int:
    return getattr(c64, f"UC_ARM64_REG_X{idx}")


def _run_so_aarch64_unicorn(so_path: Path, cp_ram: dict, fail_on_write=None, expect_ro=False):
    """Emulate a compiled libJit_zv_d43..d48.so in Unicorn AArch64 against sparse page-backed cp_ram."""
    elf = so_path.read_bytes()
    e_phoff = struct.unpack_from("<Q", elf, 0x20)[0]
    e_phentsize, e_phnum = struct.unpack_from("<HH", elf, 0x36)
    phs = [struct.unpack_from("<IIQQQQQQ", elf, e_phoff + i * e_phentsize) for i in range(e_phnum)]

    SOB, STUB, BUF, PHYS, STACK, STOP = 0x10000000, 0x20000000, 0x30000000, 0x410000000, 0x40000000, 0x50000000
    mu = uc.Uc(uc.UC_ARCH_ARM64, uc.UC_MODE_ARM)
    mu.reg_write(c64.UC_ARM64_REG_CPACR_EL1, mu.reg_read(c64.UC_ARM64_REG_CPACR_EL1) | (3 << 20))
    for base, size in ((SOB, 0x100000), (STUB, 0x1000), (BUF, 0x2000), (STACK, 0x100000), (STOP, 0x1000)):
        mu.mem_map(base, size)
    for p in phs:
        if p[0] == 1:
            mu.mem_write(SOB + p[3], elf[p[2] : p[2] + p[5]])

    va2off = lambda va: next(p[2] + va - p[3] for p in phs if p[0] == 1 and p[3] <= va < p[3] + p[5])
    dyn = next(p for p in phs if p[0] == 2)
    tags, needed = {}, []
    for o in range(dyn[2], dyn[2] + dyn[5], 16):
        t, v = struct.unpack_from("<qQ", elf, o)
        if t == 0:
            break
        if t == 1:
            needed.append(v)
        else:
            tags[t] = v

    cstr = lambda o: elf[o : elf.index(b"\0", o)].decode("ascii", "replace")
    assert [cstr(va2off(tags[5]) + n) for n in needed] == ["libsencore.so"]
    sym_name = lambda i: cstr(va2off(tags[5]) + struct.unpack_from("<I", elf, va2off(tags[6]) + 24 * i)[0])
    stubs = {"_Z9dmm_allocjPj": STUB, "_Z8dmm_freej": STUB + 16, "sen_dma_transfer": STUB + 32}
    for addr in stubs.values():
        mu.mem_write(addr, struct.pack("<I", 0xD65F03C0))

    for t, s in ((7, 8), (23, 2)):
        if t in tags:
            for o in range(va2off(tags[t]), va2off(tags[t]) + tags[s], 24):
                where, info, add = struct.unpack_from("<QQq", elf, o)
                val = SOB + add if (info & 0xFFFFFFFF) == 1027 else stubs[sym_name(info >> 32)]
                mu.mem_write(SOB + where, struct.pack("<Q", val))

    ctor = struct.unpack("<Q", mu.mem_read(SOB + tags[25], 8))[0]
    state = {"out": bytearray(), "files": {}, "next_fd": 10, "reads": 0, "write_lines": []}

    def read_cp_bytes(addr: int, n: int) -> bytes:
        out = bytearray()
        for off in range(n):
            a = addr + off
            pg = cp_ram.get(a & ~0xFFF)
            out.append(pg[a & 0xFFF] if pg is not None else 0)
        return bytes(out)

    def write_cp_bytes(addr: int, data: bytes) -> None:
        for off, b in enumerate(data):
            a = addr + off
            pg = cp_ram.setdefault(a & ~0xFFF, bytearray(0x1000))
            pg[a & 0xFFF] = b

    def cstr_mem(va: int) -> str:
        out = bytearray()
        while True:
            ch = mu.mem_read(va + len(out), 1)[0]
            if ch == 0:
                break
            out.append(ch)
        return out.decode("utf8", "replace")

    def hook_code(uc_inst, addr, _sz, _ud):
        if addr == stubs["_Z9dmm_allocjPj"]:
            uc_inst.mem_write(uc_inst.reg_read(_xreg(1)), struct.pack("<I", 1))
            uc_inst.reg_write(_xreg(0), PHYS)
        elif addr == stubs["_Z8dmm_freej"]:
            uc_inst.reg_write(_xreg(0), 0)
        elif addr == stubs["sen_dma_transfer"]:
            d, src, dst, sz = (uc_inst.reg_read(_xreg(i)) for i in range(4))
            if d == 0:
                state["reads"] += 1
                assert PHYS <= dst and dst + sz <= PHYS + 0x1000
                uc_inst.mem_write(BUF + (dst - PHYS), read_cp_bytes(src, sz))
                uc_inst.reg_write(_xreg(0), 0)
            else:
                assert d == 1 and not expect_ro, "read-only check helper must never call DMA write"
                assert PHYS <= src and src + sz <= PHYS + 0x1000
                new_line = bytes(uc_inst.mem_read(BUF + (src - PHYS), sz))
                old_line = read_cp_bytes(dst, sz)
                changed = [dst + k for k in range(sz) if new_line[k] != old_line[k]]
                state["write_lines"].append((dst, changed))
                if fail_on_write is not None and len(state["write_lines"]) == fail_on_write:
                    uc_inst.reg_write(_xreg(0), 0xE1)
                else:
                    write_cp_bytes(dst, new_line)
                    uc_inst.reg_write(_xreg(0), 0)

    def hook_intr(uc_inst, intno, _ud):
        assert intno == 2
        nr = uc_inst.reg_read(_xreg(8))
        a = [uc_inst.reg_read(_xreg(i)) for i in range(6)]
        ret = 0
        if nr == 56:  # openat
            p = cstr_mem(a[1])
            if p == "/dev/mem":
                if expect_ro:
                    assert (a[2] & 3) == 0, f"read-only check opened /dev/mem with flags {a[2]:#x}"
                ret = state["next_fd"]
                state["next_fd"] += 1
                state["files"][ret] = p
            elif p.endswith("readcheck_result.txt"):
                ret = state["next_fd"]
                state["next_fd"] += 1
                state["files"][ret] = p
            else:
                ret = (-2) & 0xFFFFFFFFFFFFFFFF
        elif nr == 57:  # close
            state["files"].pop(a[0], None)
        elif nr in (61, 63):
            ret = 0
        elif nr == 64:  # write
            assert state["files"][a[0]].endswith("readcheck_result.txt")
            state["out"] += uc_inst.mem_read(a[1], a[2])
            ret = a[2]
        elif nr == 175:
            ret = 0
        elif nr == 222:  # mmap
            assert state["files"][a[4]] == "/dev/mem" and a[5] == PHYS
            if expect_ro:
                assert a[2] == 1, f"read-only check mapped /dev/mem with prot {a[2]:#x}"
            ret = BUF
        elif nr == 215:
            ret = 0
        else:
            raise AssertionError(f"Unexpected syscall {nr}")
        uc_inst.reg_write(_xreg(0), ret & 0xFFFFFFFFFFFFFFFF)

    mu.hook_add(uc.UC_HOOK_CODE, hook_code, begin=STUB, end=STUB + 64)
    mu.hook_add(uc.UC_HOOK_INTR, hook_intr)
    mu.reg_write(c64.UC_ARM64_REG_SP, STACK + 0xF0000)
    mu.reg_write(c64.UC_ARM64_REG_LR, STOP)
    mu.emu_start(ctor, STOP, count=2_000_000)
    return state["out"].decode("utf8", "replace"), state["reads"], state["write_lines"]


def _new_thumb_uc() -> uc.Uc:
    mu = uc.Uc(uc.UC_ARCH_ARM, uc.UC_MODE_THUMB)
    mu.mem_map(0x100000, 0xC10000 - 0x100000, uc.UC_PROT_ALL)
    mu.mem_map(0xC10000, 0x1097000 - 0xC10000, uc.UC_PROT_READ)
    mu.mem_map(0x1097000, 0x2900000 - 0x1097000, uc.UC_PROT_ALL)
    cpacr = mu.reg_read(c32.UC_ARM_REG_C1_C0_2)
    mu.reg_write(c32.UC_ARM_REG_C1_C0_2, cpacr | (0xF << 20))
    mu.reg_write(c32.UC_ARM_REG_FPEXC, 0x40000000)
    return mu


class DesqueezeOsdZvTests(unittest.TestCase):
    def test_libraries_are_present_pinned_and_ro_checks_have_no_write(self):
        for step in ("d43", "d44", "d45", "d46", "d47", "d48"):
            name, sha, _ = zv_run.WRITE_STEPS[step]
            blob = (zv_run.S3 / name).read_bytes()
            self.assertEqual(c.sha256(blob), sha, step)
            self.assertLess(len(blob), 65520, step)
        # Verify level numbers do not collide with any other step
        levels = [v for k, v in zv_run.LEVELS.items() if k in zv_run.WRITE_STEPS]
        self.assertEqual(len(levels), len(set(levels)))

    def test_designs_headers_alignment_and_disjoint_cave(self):
        for name, header_name, step_check, step_apply, step_putback, cave_lo, cave_hi in (
            ("desqueeze_af_zv_v1", "expected_words_desqueeze_af_zv_v1.h", "d43", "d44", "d45", 0xC0FC98, 0xC0FDF0),
            ("anamorphic_17_18x_zv_v1", "expected_words_anamorphic_17_18x_zv_v1.h", "d46", "d47", "d48", 0xC0FDF0, 0xC0FF08),
        ):
            doc = json.loads((DESIGNS / f"{name}.json").read_text(encoding="utf8"))
            self.assertFalse(doc["persistent_writes"])
            self.assertEqual(doc["step_check"], step_check)
            self.assertEqual(doc["step_apply"], step_apply)
            self.assertEqual(doc["step_putback"], step_putback)
            self.assertEqual([int(x, 16) for x in doc["cave_range"]], [cave_lo, cave_hi])
            self.assertGreaterEqual(cave_lo, 0xC0FC98)
            self.assertLessEqual(cave_hi, 0xC0FF30)

            hdr_path = HELPER / header_name
            self.assertIn("#define WORDS_ORDERED 1", hdr_path.read_text(encoding="utf8"))
            words, guards = _parse_words_h(hdr_path)
            for addr, st, ch in words:
                self.assertEqual(addr % 4, 0, hex(addr))
                self.assertEqual(len(st), 4)
                self.assertEqual(len(ch), 4)
                self.assertNotEqual(st, ch)
            for ga, gb in guards:
                self.assertTrue(0 < len(gb) <= 16, hex(ga))
                self.assertFalse(any(ga < a + 4 and a < ga + len(gb) for a, _, _ in words))
            # Cave words come strictly before hook words so WORDS_ORDERED writes cave before hooks
            hook_addrs = [int(p["ram_address"], 16) for p in doc["patches"] if p["id"].endswith("hook") or "SetDeSqueeze" in p["id"]]
            first_hook_idx = min(i for i, (a, _, _) in enumerate(words) if a in hook_addrs)
            last_cave_idx = max(i for i, (a, _, _) in enumerate(words) if cave_lo <= a < cave_hi)
            self.assertLess(last_cave_idx, first_hook_idx)

    def test_cli_composition_launchers_and_desktop_options(self):
        self.assertEqual(zv_apply.STEPS["desqueeze-af-check"], ("d43",))
        self.assertEqual(zv_apply.STEPS["desqueeze-af"], ("d43", "d44"))
        self.assertEqual(zv_apply.STEPS["desqueeze-af-putback"], ("d45",))
        self.assertEqual(zv_apply.STEPS["anamorphic-17-18x-check"], ("d46",))
        self.assertEqual(zv_apply.STEPS["anamorphic-17-18x"], ("d46", "d47"))
        self.assertEqual(zv_apply.STEPS["anamorphic-17-18x-putback"], ("d48",))

        self.assertEqual(zv_apply.plan_for(zv_apply.STEPS["dsqmenu"], True), ("d36", "d37"))
        self.assertEqual(zv_apply.plan_for(zv_apply.STEPS["desqueeze-af"], True), ("d43", "d44"))
        self.assertEqual(zv_apply.plan_for(zv_apply.STEPS["anamorphic-17-18x"], True), ("d46", "d47"))

        run = lambda *args: subprocess.run(
            [sys.executable, "-I", "-B", str(CT6 / "zv_apply.py"), *args, "--dry-run"],
            capture_output=True, text=True, encoding="utf8", errors="replace",
        )
        steps_of = lambda out: [ln.split()[1] for ln in out.splitlines() if ln[:4].strip().rstrip(".").isdigit() and len(ln.split()) > 1]

        r_dsq = run("dsqmenu", "--desqueeze-af", "--anamorphic-17-18x")
        self.assertEqual(r_dsq.returncode, 0, r_dsq.stderr)
        self.assertEqual(steps_of(r_dsq.stdout), ["d36", "d37", "d43", "d44", "d46", "d47"])

        r_dsq_pb = run("dsqmenu-putback", "--desqueeze-af", "--anamorphic-17-18x")
        self.assertEqual(r_dsq_pb.returncode, 0, r_dsq_pb.stderr)
        self.assertEqual(steps_of(r_dsq_pb.stdout), ["d48", "d45", "d38"])

        r_app = run("apply", "--desqueeze-af", "--anamorphic-17-18x")
        self.assertEqual(r_app.returncode, 0, r_app.stderr)
        self.assertEqual(steps_of(r_app.stdout), ["check", "L13", "L5", "L16", "M19", "S16", "C19", "d43", "d44", "d46", "d47"])

        r_pb = run("putback", "--desqueeze-af", "--anamorphic-17-18x")
        self.assertEqual(r_pb.returncode, 0, r_pb.stderr)
        self.assertEqual(steps_of(r_pb.stdout), ["d48", "d45", "C20", "S17", "M20", "L17", "L6", "L14"])

        # Read-only check forms refuse write flags
        self.assertNotEqual(run("desqueeze-af-check", "--desqueeze-af").returncode, 0)
        self.assertNotEqual(run("anamorphic-17-18x-check", "--anamorphic-17-18x").returncode, 0)

        # --selftest runs cleanly on simulated camera
        r_st = subprocess.run(
            [sys.executable, "-I", "-B", str(CT6 / "zv_apply.py"), "dsqmenu", "--desqueeze-af", "--anamorphic-17-18x", "--selftest"],
            capture_output=True, text=True, encoding="utf8", errors="replace",
        )
        self.assertEqual(r_st.returncode, 0, r_st.stdout + r_st.stderr)

        for name in ("desqueeze_af_apply", "desqueeze_af_putback", "anamorphic_17_18x_apply", "anamorphic_17_18x_putback"):
            self.assertTrue((ROOT / "macos" / (name + ".command")).is_file(), name)
            self.assertTrue((ROOT / "windows" / (name + ".cmd")).is_file(), name)

        kit = json.loads((ROOT / "desktop/kit_options.json").read_text(encoding="utf8"))
        actions = [tuple(a["args"]) for a in kit["actions"]]
        for form in ("desqueeze-af", "desqueeze-af-putback", "anamorphic-17-18x", "anamorphic-17-18x-putback"):
            self.assertIn((form,), actions)
        box_args = [tuple(b["args"]) for b in kit["boxes"]]
        self.assertIn(("--desqueeze-af",), box_args)
        self.assertIn(("--anamorphic-17-18x",), box_args)
        self.assertIn("--desqueeze-af", kit["extra"])
        self.assertIn("--anamorphic-17-18x", kit["extra"])

    def test_aarch64_unicorn_helpers_d43_to_d48(self):
        packs = [
            ("d43", "d44", "d45", HELPER / "expected_words_desqueeze_af_zv_v1.h", (0x128628, 0x1295B4)),
            ("d46", "d47", "d48", HELPER / "expected_words_anamorphic_17_18x_zv_v1.h", (0x6B6298, 0x6BA824, 0x1F6264)),
        ]
        for chk, app, put, hdr_path, hook_addrs in packs:
            words, guards = _parse_words_h(hdr_path)
            so_chk = zv_run.S3 / zv_run.WRITE_STEPS[chk][0]
            so_app = zv_run.S3 / zv_run.WRITE_STEPS[app][0]
            so_put = zv_run.S3 / zv_run.WRITE_STEPS[put][0]

            def stock_ram():
                ram = {}
                for ga, gb in guards:
                    for i, b in enumerate(gb):
                        a = ga + i
                        ram.setdefault(a & ~0xFFF, bytearray(0x1000))[a & 0xFFF] = b
                for wa, st, _ch in words:
                    for i, b in enumerate(st):
                        a = wa + i
                        ram.setdefault(a & ~0xFFF, bytearray(0x1000))[a & 0xFFF] = b
                return ram

            # 1. Read-only check on stock -> READY, zero writes
            ram = stock_ram()
            out_chk, _, w_chk = _run_so_aarch64_unicorn(so_chk, ram, expect_ro=True)
            self.assertEqual(w_chk, [])
            self.assertIn(f"verdict: READY", out_chk)
            self.assertEqual(ram, stock_ram())

            # 2. Apply -> DONE, cave written strictly before hooks
            out_app, _, w_app = _run_so_aarch64_unicorn(so_app, ram)
            self.assertIn("DONE:", out_app)
            write_addrs = [a for _dst, chg in w_app for a in chg]
            first_hook_pos = next(i for i, a in enumerate(write_addrs) if a in hook_addrs)
            last_cave_pos = max(i for i, a in enumerate(write_addrs) if 0xC0FC98 <= a < 0xC0FF30)
            self.assertLess(last_cave_pos, first_hook_pos)
            for wa, _st, ch in words:
                pg = ram[wa & ~0xFFF]
                self.assertEqual(bytes(pg[wa & 0xFFF : (wa & 0xFFF) + 4]), ch)

            # 3. Read-only check on applied -> APPLIED, zero writes
            out_chk2, _, w_chk2 = _run_so_aarch64_unicorn(so_chk, ram, expect_ro=True)
            self.assertEqual(w_chk2, [])
            self.assertIn("verdict: APPLIED", out_chk2)

            # 4. Re-apply -> NOTHING TO DO, zero writes
            out_idem, _, w_idem = _run_so_aarch64_unicorn(so_app, ram)
            self.assertIn("NOTHING TO DO", out_idem)
            self.assertEqual(w_idem, [])

            # 5. Putback -> DONE, hooks restored strictly before cave zeroed, bit-exact stock
            out_put, _, w_put = _run_so_aarch64_unicorn(so_put, ram)
            self.assertIn("DONE:", out_put)
            put_addrs = [a for _dst, chg in w_put for a in chg]
            last_hook_pos = max(i for i, a in enumerate(put_addrs) if a in hook_addrs)
            first_cave_pos = next(i for i, a in enumerate(put_addrs) if 0xC0FC98 <= a < 0xC0FF30)
            self.assertLess(last_hook_pos, first_cave_pos)
            self.assertEqual(ram, stock_ram())

            # 6. Guard mismatch refusal (both check and apply)
            bad = stock_ram()
            ga, _ = guards[0]
            bad[ga & ~0xFFF][ga & 0xFFF] ^= 0xFF
            bad_snap = {k: bytearray(v) for k, v in bad.items()}
            out_bchk, _, _ = _run_so_aarch64_unicorn(so_chk, bad, expect_ro=True)
            self.assertIn("verdict: NOT READY", out_bchk)
            out_bapp, _, w_bapp = _run_so_aarch64_unicorn(so_app, bad)
            self.assertIn("nothing is written", out_bapp)
            self.assertEqual(w_bapp, [])
            self.assertEqual(bad, bad_snap)

            # 7. Mid-write DMA failure rollback -> bit-exact stock
            rb = stock_ram()
            out_rb, _, _ = _run_so_aarch64_unicorn(so_app, rb, fail_on_write=len(w_app))
            self.assertIn("every site this run touched was put back", out_rb)
            self.assertEqual(rb, stock_ram())

    def test_arm32_thumb2_vfp_desqueeze_af_and_hdmi_gate(self):
        doc = json.loads((DESIGNS / "desqueeze_af_zv_v1.json").read_text(encoding="utf8"))
        words, _ = _parse_words_h(HELPER / "expected_words_desqueeze_af_zv_v1.h")

        def setup_af_uc(patched: bool):
            mu = _new_thumb_uc()
            # Map aspect index table and both frame tables
            mu.mem_write(0xCAB860, b"".join(struct.pack("<I", v) for v in ASPECT_INDEX_TABLE))
            rows_bytes = b"".join(struct.pack("<4h", *r) for r in FRAME_TABLE_ROWS)
            mu.mem_write(0xE9B3E0, rows_bytes)
            mu.mem_write(0xE9B458, rows_bytes)
            for addr, st, ch in words:
                mu.mem_write(addr, ch if patched else st)
            # Epilogue targets: 0x128702 returns r0 directly; 0x129688 moves r5 -> r0
            STOP = 0x2090000
            mu.mem_write(STOP, b"\x00\xbf\x00\xbf")
            mu.mem_write(0x128702, b"\x00\xbf")
            mu.mem_write(0x129688, b"\x28\x46")  # mov r0, r5
            return mu, STOP

        def run_hook(patched: bool, kind: str, panel_idx: int, dsq: int, rect, panel_wh=(640, 480)) -> int:
            mu, stop = setup_af_uc(patched)
            mu.reg_write(c32.UC_ARM_REG_SP, 0x2088000)
            x, y, w, h = rect
            pw, ph = panel_wh
            if kind == "af":
                hook_va, exit_va = 0x128628, 0x128704
                mu.reg_write(c32.UC_ARM_REG_R0, panel_idx)
                mu.reg_write(c32.UC_ARM_REG_R1, (dsq - 1) & 0xFFFFFFFF)
                mu.reg_write(c32.UC_ARM_REG_D0, struct.unpack("<Q", struct.pack("<d", 640.0))[0])
                mu.reg_write(c32.UC_ARM_REG_D5, struct.unpack("<Q", struct.pack("<d", 0.0))[0])
                mu.reg_write(c32.UC_ARM_REG_D8, struct.unpack("<Q", struct.pack("<d", float(ph)))[0])
                mu.reg_write(c32.UC_ARM_REG_D9, struct.unpack("<Q", struct.pack("<d", float(h)))[0])
                mu.reg_write(c32.UC_ARM_REG_D10, struct.unpack("<Q", struct.pack("<d", float(y)))[0])
                mu.reg_write(c32.UC_ARM_REG_D1, struct.unpack("<Q", struct.pack("<d", float(w) / pw))[0])
                mu.reg_write(c32.UC_ARM_REG_D2, struct.unpack("<Q", struct.pack("<d", float(x) * 640.0 / pw))[0])
            else:
                hook_va, exit_va = 0x1295B4, 0x12968A
                mu.reg_write(c32.UC_ARM_REG_R0, dsq)
                mu.reg_write(c32.UC_ARM_REG_R5, panel_idx)
                mu.reg_write(c32.UC_ARM_REG_D14, struct.unpack("<Q", struct.pack("<d", 640.0))[0])
                mu.reg_write(c32.UC_ARM_REG_D15, struct.unpack("<Q", struct.pack("<d", 0.0))[0])
                mu.reg_write(c32.UC_ARM_REG_D8, struct.unpack("<Q", struct.pack("<d", float(ph)))[0])
                mu.reg_write(c32.UC_ARM_REG_D9, struct.unpack("<Q", struct.pack("<d", float(y)))[0])
                mu.reg_write(c32.UC_ARM_REG_D10, struct.unpack("<Q", struct.pack("<d", float(h)))[0])
                mu.reg_write(c32.UC_ARM_REG_D13, struct.unpack("<Q", struct.pack("<d", float(w) / pw))[0])
                mu.reg_write(c32.UC_ARM_REG_D11, struct.unpack("<Q", struct.pack("<d", float(x) * 640.0 / pw))[0])
            mu.emu_start(hook_va | 1, exit_va, count=300)
            return mu.reg_read(c32.UC_ARM_REG_R0)

        for kind in ("af", "trk"):
            # Panel 1 (rear 3:2 LCD): 16:9 letterbox (0,38,640,404), 3:2 open-gate (0,0,640,480), de-squeezed heights on 720x480 panel
            self.assertEqual(run_hook(True, kind, 1, 4, (0, 38, 640, 404)), 1)
            self.assertEqual(run_hook(True, kind, 1, 4, (0, 0, 640, 480)), 1)
            self.assertEqual(run_hook(True, kind, 1, 4, (0, 120, 640, 240)), 1)
            self.assertEqual(run_hook(True, kind, 1, 4, (0, 136, 640, 208)), 1)
            self.assertEqual(run_hook(True, kind, 1, 4, (0, 140, 640, 200)), 1)
            # Rescaling from 720x480 physical LCD panel into 640x480 coordinate space
            self.assertEqual(run_hook(True, kind, 1, 4, (0, 136, 720, 208), panel_wh=(720, 480)), 1)
            # 2.39:1 / pillarbox fallback (zv_check_2b)
            self.assertEqual(run_hook(True, kind, 1, 4, (80, 140, 480, 200)), 1)
            # 1:1 aspect on rear LCD (table col 2: x=107, w=426)
            self.assertEqual(run_hook(True, kind, 1, 1, (107, 0, 426, 480)), 1)
            # HDMI r0 == 2 rect gate (full 1080p HDMI 1920x1080 rescaled -> 640x480)
            self.assertEqual(run_hook(True, kind, 2, 4, (0, 0, 1920, 1080), panel_wh=(1920, 1080)), 1)
            self.assertEqual(run_hook(True, kind, 2, 4, (150, 0, 1620, 1080), panel_wh=(1920, 1080)), 1)
            self.assertEqual(run_hook(True, kind, 2, 4, (0, 315, 1920, 450), panel_wh=(1920, 1080)), 1)
            # Negative rejections (thumbnail / out-of-bounds / zero)
            self.assertEqual(run_hook(True, kind, 1, 4, (0, 0, 160, 120)), 0)
            self.assertEqual(run_hook(True, kind, 2, 4, (0, 0, 160, 120)), 0)
            self.assertEqual(run_hook(True, kind, 2, 4, (600, 0, 100, 480)), 0)
            self.assertEqual(run_hook(True, kind, 2, 4, (0, 0, 0, 0)), 0)

        # If real cpapp-b.bin is supplied via ZVE1_CPAPP, also verify against full firmware image (including stock HDMI refusal)
        cp_env = os.environ.get("ZVE1_CPAPP")
        if cp_env and Path(cp_env).is_file():
            cp = Path(cp_env).read_bytes()
            for patched in (False, True):
                mu = _new_thumb_uc()
                mu.mem_write(LOAD_BASE, cp)
                if patched:
                    for addr, _st, ch in words:
                        mu.mem_write(addr, ch)
                mu.reg_write(c32.UC_ARM_REG_SP, 0x2088000)
                mu.reg_write(c32.UC_ARM_REG_R0, 2)
                mu.reg_write(c32.UC_ARM_REG_R1, 3)
                mu.reg_write(c32.UC_ARM_REG_D0, struct.unpack("<Q", struct.pack("<d", 640.0))[0])
                mu.reg_write(c32.UC_ARM_REG_D5, struct.unpack("<Q", struct.pack("<d", 0.0))[0])
                mu.reg_write(c32.UC_ARM_REG_D8, struct.unpack("<Q", struct.pack("<d", 480.0))[0])
                mu.reg_write(c32.UC_ARM_REG_D9, struct.unpack("<Q", struct.pack("<d", 480.0))[0])
                mu.reg_write(c32.UC_ARM_REG_D10, struct.unpack("<Q", struct.pack("<d", 0.0))[0])
                mu.reg_write(c32.UC_ARM_REG_D1, struct.unpack("<Q", struct.pack("<d", 1.0))[0])
                mu.reg_write(c32.UC_ARM_REG_D2, struct.unpack("<Q", struct.pack("<d", 0.0))[0])
                mu.emu_start(0x128628 | 1, 0x128702, count=300)
                self.assertEqual(mu.reg_read(c32.UC_ARM_REG_R0), 1 if patched else 0)

    def test_arm32_thumb2_anamorphic_17_18x_lcd_and_hdmi(self):
        words, _ = _parse_words_h(HELPER / "expected_words_anamorphic_17_18x_zv_v1.h")

        def run_lcd_hook(dsq_code: int, asp: int, drv: int, s16_byte: int):
            mu = _new_thumb_uc()
            for addr, _st, ch in words:
                mu.mem_write(addr, ch)
            mu.mem_write(DRV_GLOBAL, struct.pack("<H", drv))
            mu.mem_write(0x1F5C88, bytes([s16_byte]))
            SP, R7, OUT_PTR = 0x2088000, 0x2088100, 0x2089000
            mu.mem_write(R7 + 0x10, struct.pack("<I", OUT_PTR))
            mu.mem_write(0x6BA828, b"\x00\xbf\x00\xbf")
            mu.mem_write(0x6BA866, b"\x00\xbf\x00\xbf")
            hit = []

            def on_land(u, a, _sz, _ud):
                if a in (0x6BA828, 0x6BA866):
                    hit.append(a)
                    u.emu_stop()

            mu.hook_add(uc.UC_HOOK_CODE, on_land)
            mu.reg_write(c32.UC_ARM_REG_SP, SP)
            mu.reg_write(c32.UC_ARM_REG_R7, R7)
            mu.reg_write(c32.UC_ARM_REG_R0, dsq_code)
            mu.reg_write(c32.UC_ARM_REG_R6, asp)
            mu.reg_write(c32.UC_ARM_REG_LR, 0x6BA829)
            mu.emu_start(0x6BA824 | 1, 0x2090000, count=200)
            self.assertEqual(len(hit), 1)
            took_new = 1 if hit[0] == 0x6BA866 else 0
            num = mu.reg_read(c32.UC_ARM_REG_R9)
            den = mu.reg_read(c32.UC_ARM_REG_R6)
            return took_new, num, den

        def run_hdmi_hook(dsq_code: int, asp1: int, asp2: int, drv: int, hdmi_flag: int):
            mu = _new_thumb_uc()
            for addr, _st, ch in words:
                mu.mem_write(addr, ch)
            mu.mem_write(DRV_GLOBAL, struct.pack("<H", drv))
            mu.mem_write(0x1F6272, bytes([hdmi_flag]))
            STUB, VT, OBJ, DSQ_PTR = 0x2004000, 0x2005000, 0x2005800, 0x2005C00
            mu.mem_write(DSQ_PTR, bytes([dsq_code, 0, 0, 0]))
            mu.mem_write(OBJ, struct.pack("<I", VT))
            mu.mem_write(VT + 0x4A8, struct.pack("<I", (STUB + 0x10) | 1))
            mu.mem_write(VT + 0x468, struct.pack("<I", (STUB + 0x20) | 1))
            for off in (0x00, 0x10, 0x20):
                mu.mem_write(STUB + off, b"\x70\x47")
            mu.mem_write(0x1F6268, b"\x00\xbf\x00\xbf")
            mu.mem_write(0x1F62B4, b"\x00\xbf\x00\xbf")
            mu.mem_write(0x1F6314, b"\x00\xbf\x00\xbf")
            hit = []

            def hook_code(u, a, _sz, _ud):
                if a == STUB + 0x00:
                    u.reg_write(c32.UC_ARM_REG_R0, DSQ_PTR)
                elif a == STUB + 0x10:
                    u.reg_write(c32.UC_ARM_REG_R0, asp1)
                elif a == STUB + 0x20:
                    u.reg_write(c32.UC_ARM_REG_R0, asp2)
                elif a in (0x1F6268, 0x1F62B4, 0x1F6314):
                    hit.append(a)
                    u.emu_stop()

            mu.hook_add(uc.UC_HOOK_CODE, hook_code)
            mu.reg_write(c32.UC_ARM_REG_SP, 0x2088000)
            mu.reg_write(c32.UC_ARM_REG_R6, OBJ)
            mu.reg_write(c32.UC_ARM_REG_R1, (STUB + 0x00) | 1)
            mu.reg_write(c32.UC_ARM_REG_LR, 0x1F6269)
            mu.emu_start(0x1F6264 | 1, 0x2090000, count=200)
            self.assertEqual(len(hit), 1)
            kind = {0x1F6268: 0, 0x1F62B4: 1, 0x1F6314: 2}[hit[0]]
            return kind, mu.reg_read(c32.UC_ARM_REG_R4), mu.reg_read(c32.UC_ARM_REG_R5)

        # Stock codes 0, 1 (1.3x), 2 (2.0x) fall back cleanly to Sony's stock paths on both LCD and HDMI
        for code in (0, 1, 2):
            self.assertEqual(run_lcd_hook(code, 2, 0x8C0, 0)[0], 0)
            self.assertEqual(run_hdmi_hook(code, 2, 2, 0x8C0, 3)[0], 0)

        # Open-gate 3:2 (drv=0x8c0/0x820 and SteadyShot Active 0x28c0/0x2820, or S16/H16 active):
        # 1.7x (code 3) -> 20/51, 1.8x (code 4) -> 10/27
        for drv in (0x8C0, 0x820, 0x28C0, 0x2820):
            self.assertEqual(run_lcd_hook(3, 2, drv, 3), (1, 20, 51))
            self.assertEqual(run_lcd_hook(4, 2, drv, 3), (1, 10, 27))
            self.assertEqual(run_hdmi_hook(3, 10, 2, drv, 3), (1, 20, 51))
            self.assertEqual(run_hdmi_hook(4, 10, 2, drv, 3), (1, 10, 27))
        # S16 (0x1f5c88=0) or H16 (0x1f6272=1) forces 3:2 even on non-OG drive mode
        self.assertEqual(run_lcd_hook(3, 2, 0xAE0, 0), (1, 20, 51))
        self.assertEqual(run_lcd_hook(4, 2, 0xAE0, 0), (1, 10, 27))
        self.assertEqual(run_hdmi_hook(3, 10, 2, 0xAE0, 1), (1, 20, 51))
        self.assertEqual(run_hdmi_hook(4, 10, 2, 0xAE0, 1), (1, 10, 27))

        # Stock 16:9 / HFR (drv=0xae0/0x800, S16 off, H16 off): 1.7x -> 45/136, 1.8x -> 5/16
        for drv in (0xAE0, 0x800):
            self.assertEqual(run_lcd_hook(3, 2, drv, 3), (1, 45, 136))
            self.assertEqual(run_lcd_hook(4, 2, drv, 3), (1, 5, 16))
            self.assertEqual(run_hdmi_hook(3, 10, 2, drv, 3), (1, 45, 136))
            self.assertEqual(run_hdmi_hook(4, 10, 2, drv, 3), (1, 5, 16))

        # 17:9 DCI (aspect=5): 1.7x -> 90/289, 1.8x -> 5/17
        self.assertEqual(run_lcd_hook(3, 5, 0x8C0, 3), (1, 90, 289))
        self.assertEqual(run_lcd_hook(4, 5, 0x8C0, 3), (1, 5, 17))
        self.assertEqual(run_hdmi_hook(3, 5, 5, 0x8C0, 3), (1, 90, 289))
        self.assertEqual(run_hdmi_hook(4, 5, 5, 0x8C0, 3), (1, 5, 17))

        # Unsupported aspect on LCD falls back (took_new == 0), on HDMI branches to ret_hdmi_none (2)
        self.assertEqual(run_lcd_hook(3, 9, 0x8C0, 3)[0], 0)
        self.assertEqual(run_hdmi_hook(3, 9, 9, 0x8C0, 3)[0], 2)

        # SetDeSqueeze upper bound at 0x6b6298: cmp r1, #5; it lo (accepts 0..4, rejects >=5)
        set_word = dict((a, ch) for a, _st, ch in words)[0x6B6298]
        self.assertEqual(set_word, bytes.fromhex("052938bf"))
        mu_set = _new_thumb_uc()
        mu_set.mem_write(0x6B6296, b"\x00\x20" + set_word + b"\x01\x20\x70\x47")
        for code, want in ((0, 1), (1, 1), (2, 1), (3, 1), (4, 1), (5, 0)):
            mu_set.reg_write(c32.UC_ARM_REG_R1, code)
            mu_set.reg_write(c32.UC_ARM_REG_LR, 0x2090000)
            mu_set.mem_write(0x2090000, b"\x00\xbf")
            mu_set.emu_start(0x6B6296 | 1, 0x2090000, count=20)
            self.assertEqual(mu_set.reg_read(c32.UC_ARM_REG_R0), want, code)

        # If real cpapp-b.bin is supplied via ZVE1_CPAPP, run full desqueeze_ratio (0x6ba80a) & hdmi_desqueeze_ratio (0x1f6250)
        # for 1.3x (1), 2.0x (2), 1.7x (3), and 1.8x (4) end-to-end
        cp_env = os.environ.get("ZVE1_CPAPP")
        if cp_env and Path(cp_env).is_file():
            cp = Path(cp_env).read_bytes()

            def call_full(fn_kind: str, dsq_code: int, asp1: int, asp2: int, drv: int, w: int, h: int):
                mu = _new_thumb_uc()
                mu.mem_write(LOAD_BASE, cp)
                for addr, _st, ch in words:
                    mu.mem_write(addr, ch)
                mu.mem_write(DRV_GLOBAL, struct.pack("<H", drv))
                STUB, VT, OBJ, DSQ_PTR, OUT_R, SP, STOP = 0x2004000, 0x2005000, 0x2005800, 0x2005C00, 0x2089000, 0x2088000, 0x2090000
                mu.mem_write(STOP, b"\x00\xbf\x00\xbf")
                mu.mem_write(DSQ_PTR, bytes([dsq_code, 0, 0, 0]))
                mu.mem_write(OBJ, struct.pack("<I", VT))
                for slot, idx in ((0x778, 0), (0x4A8, 1), (0x468, 2), (0x6A8, 3)):
                    mu.mem_write(VT + slot, struct.pack("<I", (STUB + 0x10 * idx) | 1))
                    mu.mem_write(STUB + 0x10 * idx, b"\x70\x47")

                def vhook(u, a, _sz, _ud):
                    if a == STUB + 0x00:
                        u.reg_write(c32.UC_ARM_REG_R0, DSQ_PTR)
                    elif a == STUB + 0x10:
                        u.reg_write(c32.UC_ARM_REG_R0, asp1)
                    elif a == STUB + 0x20:
                        u.reg_write(c32.UC_ARM_REG_R0, asp2)
                    elif a == STUB + 0x30:
                        u.reg_write(c32.UC_ARM_REG_R0, 0)

                mu.hook_add(uc.UC_HOOK_CODE, vhook, begin=STUB, end=STUB + 0x40)
                if fn_kind == "lcd":
                    mu.mem_write(OUT_R, b"\xff" * 8)
                    mu.mem_write(SP, struct.pack("<IIIII", 0, 0, OUT_R, OBJ, 2))
                    mu.reg_write(c32.UC_ARM_REG_R0, 0)
                    mu.reg_write(c32.UC_ARM_REG_R1, (h << 16) | w)
                    mu.reg_write(c32.UC_ARM_REG_R2, 0)
                    mu.reg_write(c32.UC_ARM_REG_R3, asp2)
                    entry = 0x6BA80A
                else:
                    mu.mem_write(OUT_R, struct.pack("<4H", 0, 0, w, h))
                    mu.mem_write(SP, struct.pack("<I", OBJ))
                    mu.reg_write(c32.UC_ARM_REG_R0, 0)
                    mu.reg_write(c32.UC_ARM_REG_R1, 0)
                    mu.reg_write(c32.UC_ARM_REG_R2, (h << 16) | w)
                    mu.reg_write(c32.UC_ARM_REG_R3, OUT_R)
                    entry = 0x1F6250
                mu.reg_write(c32.UC_ARM_REG_SP, SP)
                mu.reg_write(c32.UC_ARM_REG_LR, STOP)
                mu.emu_start(entry | 1, STOP, count=400)
                return struct.unpack("<4H", mu.mem_read(OUT_R, 8))

            # Full LCD (800x600) and HDMI (1920x1080) end-to-end across 1.3x, 2.0x, 1.7x, 1.8x
            self.assertEqual(call_full("lcd", 1, 2, 2, 0x8C0, 800, 600)[3], 348)    # stock 1.3x: 800 * 45/104
            self.assertEqual(call_full("lcd", 2, 2, 2, 0x8C0, 800, 600)[3], 300)    # stock 2.0x: 800 * 3/8
            self.assertEqual(call_full("lcd", 3, 2, 2, 0x8C0, 800, 600)[3], 312)    # 1.7x 3:2: 800 * 20/51
            self.assertEqual(call_full("lcd", 4, 2, 2, 0x8C0, 800, 600)[3], 296)    # 1.8x 3:2: 800 * 10/27
            self.assertEqual(call_full("hdmi", 1, 10, 2, 0x8C0, 1920, 1080)[3], 832)  # stock 1.3x
            self.assertEqual(call_full("hdmi", 2, 10, 2, 0x8C0, 1920, 1080)[3], 720)  # stock 2.0x
            self.assertEqual(call_full("hdmi", 3, 10, 2, 0x8C0, 1920, 1080)[3], 752)  # 1.7x 3:2
            self.assertEqual(call_full("hdmi", 4, 10, 2, 0x8C0, 1920, 1080)[3], 712)  # 1.8x 3:2


if __name__ == "__main__":
    unittest.main()
