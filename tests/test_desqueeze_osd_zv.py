"""Offline Unicorn AArch64 ELF, ARM32 Thumb-2/VFP, and lifecycle tests for ZV-E1 in-place `desqueeze_af_zv_v1` (d43..d49).

Status: OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE.
"""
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

import zv_run  # noqa: E402
import zv_apply  # noqa: E402  (also puts CT1 on sys.path)
import ct1_common as c  # noqa: E402

LOAD_BASE = 0x108000

# Documented ZV-E1 2.02 aspect index table (0xcab860) and 15-entry (x, y, w, h) frame tables (0xe9b3e0, 0xe9b458).
ASPECT_INDEX_TABLE = [2, 1, 0, 3, 0, 3, 0, 4]
FRAME_TABLE_ROWS = [
    (0, 0, 640, 428), (36, 0, 568, 428), (106, 0, 428, 428), (0, 60, 640, 360), (0, 71, 640, 338),
    (0, 0, 640, 480), (36, 0, 568, 480), (107, 0, 426, 480), (0, 38, 640, 404), (0, 50, 640, 380),
    (0, 26, 640, 428), (35, 26, 570, 428), (106, 26, 428, 428), (0, 60, 640, 360), (0, 71, 640, 338),
]


def _find_cpapp():
    for var in ("ZVE1_CPAPP_B", "ZVE1_CPAPP"):
        env = os.environ.get(var)
        if env and Path(env).is_file():
            return Path(env)
    cand = ROOT / "windows/work/extracted/zve1_202/0700_part_image/dev/nflasha8_unpacked/cpapp-b.bin"
    return cand if cand.is_file() else None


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
            code_part = line.split("/*", 1)[0]
            nums = re.findall(r"0x[0-9a-fA-F]+", code_part)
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
    """Emulate a compiled libJit_zv_d43..d49.so in Unicorn AArch64 against sparse page-backed cp_ram."""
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

    def cstr(o: int) -> str:
        end = elf.find(b"\0", o, min(len(elf), o + 256))
        assert end >= 0
        return elf[o:end].decode("ascii", "replace")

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
        while len(out) < 256:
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
        elif nr in (61, 63, 175, 215):
            ret = 0
        elif nr == 64:  # write
            assert state["files"][a[0]].endswith("readcheck_result.txt")
            state["out"] += uc_inst.mem_read(a[1], a[2])
            ret = a[2]
        elif nr == 222:  # mmap
            assert state["files"][a[4]] == "/dev/mem" and a[5] == PHYS
            if expect_ro:
                assert a[2] == 1, f"read-only check mapped /dev/mem with prot {a[2]:#x}"
            ret = BUF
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
    # Enforce ZV-E1 2.02 startup MMU (0x108398..0x108780, table 0x12812c):
    #   [0x100000..0xc10000)   RWX (XN=0)
    #   [0xc10000..0x1097000)  UC_PROT_READ (XN=1, Execute-Never!)
    #   [0x1097000..0x2900000) RW (non-exec for data/stack)
    mu.mem_map(0x100000, 0xC10000 - 0x100000, uc.UC_PROT_ALL)
    mu.mem_map(0xC10000, 0x1097000 - 0xC10000, uc.UC_PROT_READ)
    mu.mem_map(0x1097000, 0x2000000 - 0x1097000, uc.UC_PROT_READ | uc.UC_PROT_WRITE)
    mu.mem_map(0x2000000, 0x900000, uc.UC_PROT_ALL)
    cpacr = mu.reg_read(c32.UC_ARM_REG_C1_C0_2)
    mu.reg_write(c32.UC_ARM_REG_C1_C0_2, cpacr | (0xF << 20))
    mu.reg_write(c32.UC_ARM_REG_FPEXC, 0x40000000)
    return mu


class DesqueezeOsdZvTests(unittest.TestCase):
    def test_libraries_are_present_pinned_and_no_level_collision(self):
        for step in ("d43", "d44", "d45", "d46", "d47", "d48", "d49"):
            name, sha, _ = zv_run.WRITE_STEPS[step]
            blob = (zv_run.S3 / name).read_bytes()
            self.assertEqual(c.sha256(blob), sha, step)
            self.assertLess(len(blob), 65520, step)
        levels = [v for k, v in zv_run.LEVELS.items() if k in zv_run.WRITE_STEPS]
        self.assertEqual(len(levels), len(set(levels)))

    def test_designs_headers_alignment_zero_tail_and_disjoint(self):
        ours = []
        our_files = {
            "desqueeze_af_zv_gate_v1.json",
            "desqueeze_af_zv_body_v1.json",
            "desqueeze_af_zv_commit_v1.json",
        }
        for name, header_name in (
            ("desqueeze_af_zv_gate_v1", "expected_words_desqueeze_af_zv_gate_v1.h"),
            ("desqueeze_af_zv_body_v1", "expected_words_desqueeze_af_zv_body_v1.h"),
            ("desqueeze_af_zv_commit_v1", "expected_words_desqueeze_af_zv_commit_v1.h"),
        ):
            doc = json.loads((DESIGNS / f"{name}.json").read_text(encoding="utf8"))
            self.assertFalse(doc["persistent_writes"])
            self.assertEqual(doc["summary"]["tail_bytes_used"], 0)
            words, guards = _parse_words_h(HELPER / header_name)
            self.assertEqual(len(words), len(doc["sites"]))
            self.assertEqual(len(guards), len(doc["guards"]))
            for addr, st, ch in words:
                self.assertEqual(addr % 4, 0, hex(addr))
                self.assertEqual(len(st), 4)
                self.assertEqual(len(ch), 4)
                self.assertNotEqual(st, ch)
                # Strictly in-place inside cpActAfWindow / cpActTrackingFrame, zero .text-tail & zero .rodata
                self.assertLess(addr + 4, 0x00C0FC98, hex(addr))
                ours.append((addr, addr + 4, name))
            for ga, gb in guards:
                self.assertTrue(0 < len(gb) <= 16, hex(ga))
                self.assertFalse(any(ga < a + 4 and a < ga + len(gb) for a, _, _ in words))
                self.assertLess(ga + len(gb), 0x00C0FC98, hex(ga))

        chk_words, chk_guards = _parse_words_h(HELPER / "expected_words_desqueeze_af_zv_check_v1.h")
        self.assertEqual(len(chk_words), 86)
        self.assertEqual(len(chk_guards), 4)

        for p in sorted(DESIGNS.glob("*.json")):
            if p.name in our_files:
                continue
            other = json.loads(p.read_text(encoding="utf8"))
            for key in ("sites", "patches", "guards"):
                for item in other.get(key) or []:
                    if item.get("binary") not in (None, "cp_image", "cpapp-b.bin", "coprocessor"):
                        continue
                    addr_s = item.get("ram_address") or item.get("address")
                    if not addr_s:
                        continue
                    sb = int(addr_s, 16)
                    ln = item.get("length") or (len(item.get("bytes", item.get("old", ""))) // 2) or 4
                    eb = sb + ln
                    for sa, ea, nm in ours:
                        self.assertFalse(sa < eb and sb < ea, f"{nm} overlaps {p.name} ({key}) at {sa:#x}")

    def test_cli_composition_launchers_and_desktop_options(self):
        self.assertEqual(zv_apply.STEPS["desqueeze-af-check"], ("d43",))
        self.assertEqual(zv_apply.STEPS["desqueeze-af"], ("d43", "d44", "d46", "d48"))
        self.assertEqual(zv_apply.STEPS["desqueeze-af-putback"], ("d49", "d47", "d45"))

        run = lambda *args: subprocess.run(
            [sys.executable, "-I", "-B", str(CT6 / "zv_apply.py"), *args, "--dry-run"],
            capture_output=True, text=True, encoding="utf8", errors="replace",
        )
        steps_of = lambda out: [ln.split()[1] for ln in out.splitlines() if ln[:4].strip().rstrip(".").isdigit() and len(ln.split()) > 1]

        r_chk = run("desqueeze-af-check")
        self.assertEqual(r_chk.returncode, 0, r_chk.stderr)
        self.assertEqual(steps_of(r_chk.stdout), ["d43"])

        r_dsq = run("dsqmenu", "--desqueeze-af")
        self.assertEqual(r_dsq.returncode, 0, r_dsq.stderr)
        self.assertEqual(steps_of(r_dsq.stdout), ["d36", "d37", "d43", "d44", "d46", "d48"])

        r_dsq_pb = run("dsqmenu-putback", "--desqueeze-af")
        self.assertEqual(r_dsq_pb.returncode, 0, r_dsq_pb.stderr)
        self.assertEqual(steps_of(r_dsq_pb.stdout), ["d49", "d47", "d45", "d38"])

        r_app = run("apply", "--desqueeze-af")
        self.assertEqual(r_app.returncode, 0, r_app.stderr)
        self.assertEqual(steps_of(r_app.stdout), ["check", "L13", "L5", "L16", "M19", "S16", "C19", "d43", "d44", "d46", "d48"])

        r_pb = run("putback", "--desqueeze-af")
        self.assertEqual(r_pb.returncode, 0, r_pb.stderr)
        self.assertEqual(steps_of(r_pb.stdout), ["d49", "d47", "d45", "C20", "S17", "M20", "L17", "L6", "L14"])

        self.assertNotEqual(run("desqueeze-af-check", "--desqueeze-af").returncode, 0)

        r_st = subprocess.run(
            [sys.executable, "-I", "-B", str(CT6 / "zv_apply.py"), "desqueeze-af", "--selftest"],
            capture_output=True, text=True, encoding="utf8", errors="replace",
        )
        self.assertEqual(r_st.returncode, 0, r_st.stdout + r_st.stderr)

        for name in ("desqueeze_af_apply", "desqueeze_af_putback"):
            mac_p = ROOT / "macos" / (name + ".command")
            self.assertTrue(mac_p.is_file(), name)
            self.assertTrue(os.access(mac_p, os.X_OK), name)
            self.assertTrue((ROOT / "windows" / (name + ".cmd")).is_file(), name)

        kit = json.loads((ROOT / "desktop/kit_options.json").read_text(encoding="utf8"))
        actions = [tuple(a["args"]) for a in kit["actions"]]
        for form in ("desqueeze-af", "desqueeze-af-putback"):
            self.assertIn((form,), actions)
        box_args = [tuple(b["args"]) for b in kit["boxes"]]
        self.assertIn(("--desqueeze-af",), box_args)
        self.assertIn("--desqueeze-af", kit["extra"])

    def test_aarch64_unicorn_helpers_d43_to_d49(self):
        w_chk, g_chk = _parse_words_h(HELPER / "expected_words_desqueeze_af_zv_check_v1.h")
        w_gate, g_gate = _parse_words_h(HELPER / "expected_words_desqueeze_af_zv_gate_v1.h")
        w_body, g_body = _parse_words_h(HELPER / "expected_words_desqueeze_af_zv_body_v1.h")
        w_comm, g_comm = _parse_words_h(HELPER / "expected_words_desqueeze_af_zv_commit_v1.h")
        sos = {s: zv_run.S3 / zv_run.WRITE_STEPS[s][0] for s in ("d43", "d44", "d45", "d46", "d47", "d48", "d49")}

        def stock_ram():
            ram = {}
            for ga, gb in g_chk:
                for i, b in enumerate(gb):
                    a = ga + i
                    ram.setdefault(a & ~0xFFF, bytearray(0x1000))[a & 0xFFF] = b
            for wa, st, _ch in w_chk:
                for i, b in enumerate(st):
                    a = wa + i
                    ram.setdefault(a & ~0xFFF, bytearray(0x1000))[a & 0xFFF] = b
            return ram

        def snapshot(ram):
            return {k: bytearray(v) for k, v in ram.items()}

        # 1. Read-only check d43 on stock -> READY, 0 writes
        ram = stock_ram()
        out, _, wr = _run_so_aarch64_unicorn(sos["d43"], ram, expect_ro=True)
        self.assertEqual(wr, [])
        self.assertIn("verdict: READY", out)
        self.assertEqual(ram, stock_ram())

        # 2. Out-of-order d46 (body) on stock MUST refuse because bypass gates are not armed
        out_ooo, _, wr_ooo = _run_so_aarch64_unicorn(sos["d46"], ram)
        self.assertEqual(wr_ooo, [])
        self.assertIn("nothing is written", out_ooo)
        self.assertEqual(ram, stock_ram())

        # 3. Step 1 apply d44 (gate)
        out_g, _, wr_g = _run_so_aarch64_unicorn(sos["d44"], ram)
        self.assertIn("DONE:", out_g)
        self.assertEqual(len(wr_g), 2)
        after_gate = snapshot(ram)

        # 4. Step 2 apply d46 (body while gated), plus idempotent re-run while gated
        out_b, _, wr_b = _run_so_aarch64_unicorn(sos["d46"], ram)
        self.assertIn("DONE:", out_b)
        self.assertEqual(len(wr_b), 84)
        after_body = snapshot(ram)
        out_bid, _, wr_bid = _run_so_aarch64_unicorn(sos["d46"], ram)
        self.assertIn("NOTHING TO DO", out_bid)
        self.assertEqual(wr_bid, [])

        # 5. Step 3 apply d48 (commit)
        out_c, _, wr_c = _run_so_aarch64_unicorn(sos["d48"], ram)
        self.assertIn("DONE:", out_c)
        self.assertEqual(len(wr_c), 2)
        after_commit = snapshot(ram)

        # 6. d43 check after full apply -> APPLIED, 0 writes
        out_chk2, _, wr_chk2 = _run_so_aarch64_unicorn(sos["d43"], ram, expect_ro=True)
        self.assertEqual(wr_chk2, [])
        self.assertIn("verdict: APPLIED", out_chk2)

        # 7. Idempotency: re-running d48 while committed writes 0 bytes (NOTHING TO DO); d46 while committed refuses (not gated)
        o_id, _, w_id = _run_so_aarch64_unicorn(sos["d48"], ram)
        self.assertIn("NOTHING TO DO", o_id)
        self.assertEqual(w_id, [])
        o_bref, _, w_bref = _run_so_aarch64_unicorn(sos["d46"], ram)
        self.assertIn("nothing is written", o_bref)
        self.assertEqual(w_bref, [])

        # 8. Out-of-order d47 (body putback) while committed MUST refuse because gates are committed, not bypassed
        out_pbooo, _, wr_pbooo = _run_so_aarch64_unicorn(sos["d47"], ram)
        self.assertEqual(wr_pbooo, [])
        self.assertIn("nothing is written", out_pbooo)

        # 9. Reverse putback: d49 (commit putback) -> d47 (body putback) -> d45 (gate putback) -> bit-exact stock
        for s, n_wr in (("d49", 2), ("d47", 84), ("d45", 2)):
            o_pb, _, w_pb = _run_so_aarch64_unicorn(sos[s], ram)
            self.assertIn("DONE:", o_pb)
            self.assertEqual(len(w_pb), n_wr)
        self.assertEqual(ram, stock_ram())

        # 10. Guard refusal & mid-write failure rollback across all 6 write helpers
        for s, base_img, guards, rows, fail_pts in (
            ("d44", stock_ram(), g_gate, w_gate, (1, 2)),
            ("d45", after_gate, g_gate, w_gate, (1, 2)),
            ("d46", after_gate, g_body, w_body, (1, 42, 84)),
            ("d47", after_body, g_body, w_body, (1, 42, 84)),
            ("d48", after_body, g_comm, w_comm, (1, 2)),
            ("d49", after_commit, g_comm, w_comm, (1, 2)),
        ):
            for ga, _gb in guards:
                bad = snapshot(base_img)
                bad[ga & ~0xFFF][ga & 0xFFF] ^= 1
                snap = snapshot(bad)
                o, _, w = _run_so_aarch64_unicorn(sos[s], bad)
                self.assertEqual(w, [])
                self.assertEqual(bad, snap)
                self.assertIn("nothing is written", o)
            for k in fail_pts:
                rb = snapshot(base_img)
                o, _, _ = _run_so_aarch64_unicorn(sos[s], rb, fail_on_write=k)
                self.assertEqual(rb, base_img, f"{s} rollback at {k}")
                self.assertIn("every site this run touched was put back", o)

    def test_rodata_xn_enforced(self):
        """Confirm Unicorn ARM32 enforces XN=1 (UC_PROT_READ) on .rodata >= 0xc10000 with UC_ERR_FETCH_PROT."""
        mu = _new_thumb_uc()
        with self.assertRaises(uc.UcError) as ctx:
            mu.emu_start(0xC43ED0 | 1, 0x2090000, count=10)
        self.assertEqual(ctx.exception.errno, uc.UC_ERR_FETCH_PROT)

    def test_arm32_thumb2_vfp_desqueeze_af_inplace_and_hdmi_gate(self):
        w_gate, _ = _parse_words_h(HELPER / "expected_words_desqueeze_af_zv_gate_v1.h")
        w_body, _ = _parse_words_h(HELPER / "expected_words_desqueeze_af_zv_body_v1.h")
        w_comm, _ = _parse_words_h(HELPER / "expected_words_desqueeze_af_zv_commit_v1.h")

        def setup_uc(mode: str):
            mu = _new_thumb_uc()
            mu.mem_write(0xCAB860, b"".join(struct.pack("<I", v) for v in ASPECT_INDEX_TABLE))
            rows_bytes = b"".join(struct.pack("<4h", *r) for r in FRAME_TABLE_ROWS)
            mu.mem_write(0xE9B3E0, rows_bytes)
            mu.mem_write(0xE9B458, rows_bytes)
            # Epilogue instructions in cpActAfWindow & cpActTrackingFrame
            mu.mem_write(0x128700, b"\x01\x20\x00\xbf")  # movs r0, #1; nop (af_exit=0x128702)
            mu.mem_write(0x129686, b"\x01\x25\x28\x46")  # movs r5, #1; mov r0, r5 (trk_exit=0x129688)
            for a, st, _ in w_body:
                mu.mem_write(a, st)
            for a, st, _ in w_gate:
                mu.mem_write(a, st)
            if mode in ("gated", "committed"):
                for a, _, ch in w_gate:
                    mu.mem_write(a, ch)
            if mode == "committed":
                for a, _, ch in w_body:
                    mu.mem_write(a, ch)
                for a, _, ch in w_comm:
                    mu.mem_write(a, ch)
            return mu

        def run_hook(mode: str, kind: str, panel_idx: int, dsq: int, rect, panel_wh=(640, 480)) -> int:
            mu = setup_uc(mode)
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
            # Bypass gate returns 1 safely without touching body
            self.assertEqual(run_hook("gated", kind, 1, 4, (0, 0, 160, 120)), 1)
            # Committed in-place body tests
            self.assertEqual(run_hook("committed", kind, 1, 4, (0, 38, 640, 404)), 1)
            self.assertEqual(run_hook("committed", kind, 1, 4, (0, 0, 640, 480)), 1)
            self.assertEqual(run_hook("committed", kind, 1, 4, (0, 120, 640, 240)), 1)
            self.assertEqual(run_hook("committed", kind, 1, 4, (0, 136, 640, 208)), 1)
            self.assertEqual(run_hook("committed", kind, 1, 4, (0, 140, 640, 200)), 1)
            self.assertEqual(run_hook("committed", kind, 1, 4, (0, 136, 720, 208), panel_wh=(720, 480)), 1)
            self.assertEqual(run_hook("committed", kind, 1, 4, (80, 140, 480, 200)), 1)
            self.assertEqual(run_hook("committed", kind, 1, 1, (107, 0, 426, 480)), 1)
            self.assertEqual(run_hook("committed", kind, 2, 4, (0, 0, 1920, 1080), panel_wh=(1920, 1080)), 1)
            self.assertEqual(run_hook("committed", kind, 2, 4, (150, 0, 1620, 1080), panel_wh=(1920, 1080)), 1)
            self.assertEqual(run_hook("committed", kind, 2, 4, (0, 315, 1920, 450), panel_wh=(1920, 1080)), 1)
            self.assertEqual(run_hook("committed", kind, 1, 4, (0, 0, 160, 120)), 0)
            self.assertEqual(run_hook("committed", kind, 2, 4, (0, 0, 160, 120)), 0)
            self.assertEqual(run_hook("committed", kind, 2, 4, (600, 0, 100, 480)), 0)
            self.assertEqual(run_hook("committed", kind, 2, 4, (0, 0, 0, 0)), 0)

        cp_path = _find_cpapp()
        if cp_path is not None:
            cp = cp_path.read_bytes()
            for patched in (False, True):
                mu = _new_thumb_uc()
                mu.mem_write(LOAD_BASE, cp)
                if patched:
                    for a, _, ch in w_body:
                        mu.mem_write(a, ch)
                    for a, _, ch in w_comm:
                        mu.mem_write(a, ch)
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


if __name__ == "__main__":
    unittest.main()
