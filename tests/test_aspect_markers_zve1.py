# SPDX-License-Identifier: GPL-3.0-only
"""Offline Unicorn and lifecycle tests for Full 16-Ratio Movie Aspect Markers on Sony ZV-E1 (firmware 2.02).

Covers 100% volatile RAM-only appFw.so step modules:
  - aspect_bkclamp_zve1_v1 (AB36/AB37/AB38): Backup_write@PLT + 8 clamp for BKID 0x02CF0323 / 0x02CF0324
  - aspect16_zve1_v1 (AS36/AS37/AS38): unlocks val=15 (16:9) Aspect Marker across guard, HAITA, menu row[8]

Variable Shutter (HIGH_RES_SS) is already 100% enabled in stock ZV-E1 2.02 firmware.
OFFLINE-EMULATED ONLY — not yet tested on physical hardware.
"""
from __future__ import annotations

import hashlib
import json
import struct
import subprocess
import sys
import unittest
from pathlib import Path

from elftools.elf.elffile import ELFFile
from unicorn import UC_ARCH_ARM64, UC_HOOK_CODE, UC_HOOK_INTR, UC_MODE_ARM, Uc
from unicorn import arm64_const as A

ROOT = Path(__file__).resolve().parents[1]
CT6 = ROOT / "windows/tools/camera_tests/CT6_memory_read_check"
sys.path.insert(0, str(CT6))
sys.path.insert(0, str(CT6.parent / "CT1_usb_first_contact"))
import zv_run as F  # noqa: E402

CONTRIB = ROOT / "contrib/zv-e1/aspect_markers"
DESIGNS = ROOT / "windows/tools/modding/designs"
S3 = CT6 / "helper_zv"
LIB_MAX = 65520
SEG1_VA_START = 0x04B0A8F8
SEG1_DELTA = 0x10000

STUB = 0x017DEAB0
HOOK_VA = STUB + 8
STUB_PAGE = 0x0567D000
STUB_GOT = 0x0567DD18
THREAD_RET = 0x03479270
WRAPPER_RETS = (0x02F13248, 0x02F13DF8, 0x02F24EC0, 0x02FAA4F0, 0x02FAA864)
SLOT_WRK = 0x09691FC0
SLOT_THR = 0x09691FC8
BKID_CENTER = 0x02CF0323
BKID_MR_CENTER = 0x02CF0324

# Real ZV-E1 2.02 appFw.so bytes around 0x0272FEAC..0x0272FF44 (verified SHA-256)
GUARD_FN_VA = 0x0272FEAC
GUARD_FN_BYTES = bytes.fromhex(
    "e00313aa342a1a9477000694150040b9e00313aa33291a94bf3e007141030054"
    "e00314aab074c797b52f40f96e000694f60300aa71000694b60306a9c0c08052"
    "b53f00f9b5230191bfd30139a07300b9e00315aabfd701391f2a1a9467000694"
    "011040b9e00313aa9fbefd97e00315aa1c291a94e00313aaf322d897e00314aa"
    "a274c797f35341a9f55b42a9f71b40f9fd7bc8a8c0035fd6"
)
STOCK_PLT_BYTES = bytes.fromhex("f0f401f0118e46f91062349120021fd6")


def _build_appfw_pages(design: dict, patched: bool = False) -> dict[int, bytearray]:
    pages: dict[int, bytearray] = {}

    def put_bytes(off: int, data: bytes) -> None:
        for i, b in enumerate(data):
            p = (off + i) & ~0xFFF
            if p not in pages:
                pages[p] = bytearray(b"\x00" * 0x1000)
            pages[p][(off + i) & 0xFFF] = b

    for g in design["guards"]:
        put_bytes(int(g["file_off"], 16), bytes.fromhex(g["expected"]))
    for p in design["patches"]:
        put_bytes(int(p["file_off"], 16), bytes.fromhex(p["new" if patched else "old"]))
    return pages


def _read_appfw(pages: dict[int, bytearray], off: int, n: int) -> bytes:
    return bytes(pages[(off + i) & ~0xFFF][(off + i) & 0xFFF] for i in range(n))


def _patch_snippet(base: int, raw: bytes, patches: list[dict]) -> bytes:
    buf = bytearray(raw)
    for p in patches:
        va = int(p["va"], 16)
        new_b = bytes.fromhex(p["new"])
        if base <= va < base + len(buf):
            buf[va - base:va - base + len(new_b)] = new_b
    return bytes(buf)


def _emulate_pb_elf(so_path: Path, pages: dict[int, bytearray], fail_on_pwrite_idx: int | None = None) -> tuple[str, int]:
    AP_BASE = 0x10000000
    SEG0_END = AP_BASE + 0x04AFA87D
    SEG1_BEG = AP_BASE + SEG1_VA_START
    SEG1_END = AP_BASE + 0x09691DB8
    ELF_BASE = 0x20000000
    STACK_TOP = 0x210F0000
    STOP_ADDR = 0x22000000

    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    mu.reg_write(A.UC_ARM64_REG_CPACR_EL1, mu.reg_read(A.UC_ARM64_REG_CPACR_EL1) | (3 << 20))
    mu.mem_map(ELF_BASE, 0x40000)
    mu.mem_map(0x21000000, 0x100000)
    mu.mem_map(STOP_ADDR, 0x1000)
    mu.mem_write(STOP_ADDR, b"\xc0\x03\x5f\xd6")

    raw = so_path.read_bytes()
    with so_path.open("rb") as f:
        ef = ELFFile(f)
        for seg in ef.iter_segments():
            if seg["p_type"] == "PT_LOAD":
                mu.mem_write(ELF_BASE + seg["p_vaddr"], raw[seg["p_offset"]:seg["p_offset"] + seg["p_filesz"]])
        rela = ef.get_section_by_name(".rela.dyn")
        if rela:
            for r in rela.iter_relocations():
                if r["r_info_type"] == 1027:
                    mu.mem_write(ELF_BASE + r["r_offset"], struct.pack("<Q", ELF_BASE + r["r_addend"]))
        ia_sec = ef.get_section_by_name(".init_array")
        ia = mu.mem_read(ELF_BASE + ia_sec["sh_addr"], ia_sec["sh_size"])
        inits = [struct.unpack_from("<Q", ia, i)[0] for i in range(0, len(ia), 8) if struct.unpack_from("<Q", ia, i)[0]]

    maps_bytes = (
        f"{AP_BASE:x}-{SEG0_END:x} r-xp 00000000 00:00 1 /usr/lib/appFw.so\n"
        f"{SEG1_BEG:x}-{SEG1_END:x} rw-p 04afa8f8 00:00 1 /usr/lib/appFw.so\n"
    ).encode("ascii")
    fds: dict[int, tuple[str, int]] = {}
    nxt = [10]
    out = bytearray()
    pwrite_calls = [0]

    def cstr(ptr: int) -> str:
        buf = bytearray()
        for i in range(256):
            b = bytes(mu.mem_read(ptr + i, 1))
            if b == b"\x00":
                break
            buf.extend(b)
        return buf.decode("utf-8", "replace")

    def on_intr(uc, intno, _):
        if intno != 2:
            uc.emu_stop()
            return
        nr = uc.reg_read(A.UC_ARM64_REG_X8)
        a0 = uc.reg_read(A.UC_ARM64_REG_X0)
        a1 = uc.reg_read(A.UC_ARM64_REG_X1)
        a2 = uc.reg_read(A.UC_ARM64_REG_X2)
        a3 = uc.reg_read(A.UC_ARM64_REG_X3)
        if nr == 56:  # openat
            path = cstr(a1)
            fd = nxt[0]
            nxt[0] += 1
            fds[fd] = (path, 0)
            uc.reg_write(A.UC_ARM64_REG_X0, fd)
        elif nr == 57:  # close
            uc.reg_write(A.UC_ARM64_REG_X0, 0)
        elif nr == 63:  # read
            path, pos = fds.get(a0, ("", 0))
            if path.endswith("/proc/self/maps"):
                chunk = maps_bytes[pos:pos + a2]
                fds[a0] = (path, pos + len(chunk))
                uc.mem_write(a1, chunk)
                uc.reg_write(A.UC_ARM64_REG_X0, len(chunk))
            else:
                uc.reg_write(A.UC_ARM64_REG_X0, 0)
        elif nr == 64:  # write
            out.extend(bytes(uc.mem_read(a1, a2)))
            uc.reg_write(A.UC_ARM64_REG_X0, a2)
        elif nr == 67:  # pread64
            off = a3 - AP_BASE
            foff = off if off < SEG1_VA_START else off - SEG1_DELTA
            uc.mem_write(a1, _read_appfw(pages, foff, a2))
            uc.reg_write(A.UC_ARM64_REG_X0, a2)
        elif nr == 68:  # pwrite64
            idx = pwrite_calls[0]
            pwrite_calls[0] += 1
            if fail_on_pwrite_idx is not None and idx == fail_on_pwrite_idx:
                uc.reg_write(A.UC_ARM64_REG_X0, (-5) & 0xFFFFFFFFFFFFFFFF)
                return
            off = a3 - AP_BASE
            foff = off if off < SEG1_VA_START else off - SEG1_DELTA
            data = bytes(uc.mem_read(a1, a2))
            for i, b in enumerate(data):
                pages[(foff + i) & ~0xFFF][(foff + i) & 0xFFF] = b
            uc.reg_write(A.UC_ARM64_REG_X0, a2)
        elif nr == 175:  # geteuid
            uc.reg_write(A.UC_ARM64_REG_X0, 0)
        else:
            uc.reg_write(A.UC_ARM64_REG_X0, (-38) & 0xFFFFFFFFFFFFFFFF)

    mu.hook_add(UC_HOOK_INTR, on_intr)
    for init_va in inits:
        mu.reg_write(A.UC_ARM64_REG_SP, STACK_TOP)
        mu.reg_write(A.UC_ARM64_REG_X30, STOP_ADDR)
        mu.emu_start(init_va, STOP_ADDR, count=2_000_000)
    return out.decode("utf-8", "replace"), pwrite_calls[0]


class TestAspectMarkersZve1(unittest.TestCase):
    def test_pins_elf_size_needed_and_non_collision(self):
        for code in ("AB36", "AB37", "AB38", "AS36", "AS37", "AS38"):
            name, sha, _ = F.WRITE_STEPS[code]
            p = S3 / name
            self.assertTrue(p.is_file(), name)
            raw = p.read_bytes()
            self.assertLessEqual(len(raw), LIB_MAX, name)
            self.assertEqual(hashlib.sha256(raw).hexdigest(), sha, name)
            with p.open("rb") as f:
                ef = ELFFile(f)
                dyn = ef.get_section_by_name(".dynamic")
                needed = [t.needed for t in dyn.iter_tags() if t.entry.d_tag == "DT_NEEDED"] if dyn else []
                self.assertEqual(needed, [], name)

        d_ab = json.loads((DESIGNS / "aspect_bkclamp_zve1_v1.json").read_text(encoding="utf8"))
        d_as = json.loads((DESIGNS / "aspect16_zve1_v1.json").read_text(encoding="utf8"))
        self.assertFalse(d_ab["persistent_writes"])
        self.assertFalse(d_as["persistent_writes"])
        self.assertIn("OFFLINE-EMULATED ONLY", d_ab["status"])
        self.assertIn("OFFLINE-EMULATED ONLY", d_as["status"])
        self.assertEqual(set(d_ab["bkids"]), {hex(BKID_CENTER), hex(BKID_MR_CENTER)})

        # Disjoint cave/slot check against known ZV-E1 branches
        cave_lo = min(int(p["va"], 16) for p in d_ab["patches"] if "cave" in p["id"])
        cave_hi = max(int(p["va"], 16) + p["len"] for p in d_ab["patches"] if "cave" in p["id"])
        self.assertGreaterEqual(cave_lo, 0x017D7010)
        self.assertLessEqual(cave_hi, 0x017D7BF8)
        self.assertEqual([int(s, 16) for s in d_ab["rw_slots"]], [SLOT_WRK, SLOT_THR])

    def test_compiled_so_lifecycle_refusal_and_rollback(self):
        for prefix, design_name in (("AB", "aspect_bkclamp_zve1_v1"), ("AS", "aspect16_zve1_v1")):
            design = json.loads((DESIGNS / f"{design_name}.json").read_text(encoding="utf8"))
            so36 = S3 / F.WRITE_STEPS[f"{prefix}36"][0]
            so37 = S3 / F.WRITE_STEPS[f"{prefix}37"][0]
            so38 = S3 / F.WRITE_STEPS[f"{prefix}38"][0]

            pages = _build_appfw_pages(design, patched=False)
            stock_snap = {k: bytes(v) for k, v in pages.items()}

            # 36 check stock -> READY, 0 pwrites
            txt, pw = _emulate_pb_elf(so36, pages)
            self.assertEqual(pw, 0)
            self.assertIn("== level 36 verdict: READY:", txt)
            self.assertTrue(txt.rstrip().endswith("bytes written before this line: 0") or "== done," in txt)

            # Guard refusal -> 0 pwrites
            bad_pages = _build_appfw_pages(design, patched=False)
            g0 = design["guards"][1]
            g_foff = int(g0["file_off"], 16)
            bad_pages[g_foff & ~0xFFF][g_foff & 0xFFF] ^= 0xFF
            txt_bad, pw_bad = _emulate_pb_elf(so37, bad_pages)
            self.assertEqual(pw_bad, 0)
            self.assertIn("!! refused:", txt_bad)

            # Partial-fault rollback on 2nd write -> bit-exact stock
            fault_pages = _build_appfw_pages(design, patched=False)
            txt_flt, _ = _emulate_pb_elf(so37, fault_pages, fail_on_pwrite_idx=1)
            self.assertIn("NOT DONE:", txt_flt)
            for k, v in stock_snap.items():
                self.assertEqual(bytes(fault_pages[k]), v)

            # 37 apply -> DONE + 36 APPLIED + 37 idempotent NOTHING TO DO
            txt_app, pw_app = _emulate_pb_elf(so37, pages)
            self.assertGreater(pw_app, 0)
            self.assertIn("DONE: every site holds the target bytes (apply)", txt_app)
            for p in design["patches"]:
                foff = int(p["file_off"], 16)
                self.assertEqual(_read_appfw(pages, foff, p["len"]).hex(), p["new"])

            txt_chk2, pw_chk2 = _emulate_pb_elf(so36, pages)
            self.assertEqual(pw_chk2, 0)
            self.assertIn("== level 36 verdict: APPLIED:", txt_chk2)

            txt_idem, pw_idem = _emulate_pb_elf(so37, pages)
            self.assertEqual(pw_idem, 0)
            self.assertIn("NOTHING TO DO:", txt_idem)

            # 38 putback -> DONE + bit-exact stock
            txt_pb, _ = _emulate_pb_elf(so38, pages)
            self.assertIn("DONE: every site holds the target bytes (put back)", txt_pb)
            for k, v in stock_snap.items():
                self.assertEqual(bytes(pages[k]), v)

    def test_aspect16_guard_haita_and_menu_row_emulation(self):
        d_as = json.loads((DESIGNS / "aspect16_zve1_v1.json").read_text(encoding="utf8"))

        # Check guard function 0x0272FEAC..0x0272FF40:
        # Stock resets val==15 by calling 0x269F990; applied skips 0x269F990 and returns cleanly.
        for patched, val, want_reset in ((False, 15, True), (False, 14, False), (True, 15, False), (True, 14, False)):
            code = _patch_snippet(GUARD_FN_VA, GUARD_FN_BYTES, d_as["patches"]) if patched else GUARD_FN_BYTES
            mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
            base_map = GUARD_FN_VA & ~0xFFF
            mu.mem_map(base_map, 0x3000)
            mu.mem_write(GUARD_FN_VA, code)
            for pg in (0x0190D000, 0x01D38000, 0x0269F000, 0x028B0000, 0x02DBA000):
                mu.mem_map(pg, 0x1000)
            for fn_va in (0x02DBA780, 0x02DBA38C, 0x0190D190, 0x0190D1B4, 0x01D38AF0, 0x028B0090, 0x028B00A4, 0x0269F990):
                mu.mem_write(fn_va, b"\xc0\x03\x5f\xd6")
            mu.mem_map(0x09000000, 0x4000)
            mu.reg_write(A.UC_ARM64_REG_SP, 0x09001000)
            mu.reg_write(A.UC_ARM64_REG_X29, 0x09001000)
            mu.reg_write(A.UC_ARM64_REG_X19, 0x09002000)
            mu.reg_write(A.UC_ARM64_REG_X20, 0x09002100)
            mu.mem_write(0x09002200, struct.pack("<I", val))  # ASP_val pointer
            mu.mem_write(0x09002300 + 0x10, struct.pack("<I", 0))  # stock reset default 0
            stop = 0x09003000
            mu.mem_write(stop, b"\xc0\x03\x5f\xd6")
            mu.reg_write(A.UC_ARM64_REG_X30, stop)
            mu.mem_write(0x09001008, struct.pack("<Q", stop))

            reset_called = [False]

            def on_code(uc, addr, _sz, _):
                if addr in (0x02DBA780, 0x02DBA38C, 0x0190D190, 0x0190D1B4, 0x01D38AF0):
                    uc.reg_write(A.UC_ARM64_REG_PC, uc.reg_read(A.UC_ARM64_REG_LR))
                elif addr == 0x028B0090:
                    uc.reg_write(A.UC_ARM64_REG_X0, 0x09002200)
                    uc.reg_write(A.UC_ARM64_REG_PC, uc.reg_read(A.UC_ARM64_REG_LR))
                elif addr == 0x028B00A4:
                    uc.reg_write(A.UC_ARM64_REG_X0, 0x09002300)
                    uc.reg_write(A.UC_ARM64_REG_PC, uc.reg_read(A.UC_ARM64_REG_LR))
                elif addr == 0x0269F990:
                    reset_called[0] = True
                    uc.reg_write(A.UC_ARM64_REG_PC, uc.reg_read(A.UC_ARM64_REG_LR))

            mu.hook_add(UC_HOOK_CODE, on_code)
            mu.emu_start(GUARD_FN_VA, stop, count=200)
            self.assertEqual(reset_called[0], want_reset, (patched, val))

    def test_backup_write_clamp_and_chaining(self):
        d_ab = json.loads((DESIGNS / "aspect_bkclamp_zve1_v1.json").read_text(encoding="utf8"))

        def setup_bk_uc(chain_stub0: bool = False):
            mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
            # Map .rela.dyn cave, PLT stub, GOT page, callers, .bss scratch, stack
            for pg in (0x017D7000, 0x017DE000, STUB_PAGE, 0x02F13000, 0x02F24000,
                       0x02FAA000, 0x03479000, 0x09691000, 0x0A000000):
                mu.mem_map(pg, 0x2000)
            mu.mem_write(STUB, STOCK_PLT_BYTES)
            pages = _build_appfw_pages(d_ab, patched=False)
            if chain_stub0:
                # Simulate camid/bkclamp3 hooking STUB+0 -> private trampoline -> STUB+4
                tramp_va = 0x017D7E00
                # add x12, x12, #1; adrp x16, STUB_PAGE; b STUB+4
                d_b = ((STUB + 4 - (tramp_va + 8)) // 4) & 0x3FFFFFF
                d_pg = ((STUB_PAGE - ((tramp_va + 4) & ~0xFFF)) >> 12)
                adrp_i = 0x90000000 | ((d_pg & 3) << 29) | (((d_pg >> 2) & 0x7FFFF) << 5) | 16
                tramp_insns = struct.pack("<3I", 0x9100058C, adrp_i, 0x14000000 | d_b)
                mu.mem_write(tramp_va, tramp_insns)
                d_s0 = ((tramp_va - STUB) // 4) & 0x3FFFFFF
                mu.mem_write(STUB, struct.pack("<I", 0x14000000 | d_s0))
                # Inject modified STUB+0 into pages before running AB37 to verify AB37 succeeds!
                pages[STUB & ~0xFFF][STUB & 0xFFF:(STUB & 0xFFF) + 4] = struct.pack("<I", 0x14000000 | d_s0)

            txt, _ = _emulate_pb_elf(S3 / F.WRITE_STEPS["AB37"][0], pages)
            self.assertIn("DONE: every site holds the target bytes (apply)", txt)
            # Copy applied cave + HOOK_VA into live emulation memory
            for p in d_ab["patches"]:
                va = int(p["va"], 16)
                mu.mem_write(va, bytes.fromhex(p["new"]))
            fake_target = 0x0A001000
            mu.mem_write(fake_target, b"\xc0\x03\x5f\xd6")  # ret
            mu.mem_write(STUB_GOT, struct.pack("<Q", fake_target))
            return mu, fake_target

        mu, fake_target = setup_bk_uc(chain_stub0=False)
        caller_buf = 0x0A000100
        observed: list[tuple[int, int]] = []

        def on_target(uc, addr, _sz, _):
            if addr == fake_target:
                x2 = uc.reg_read(A.UC_ARM64_REG_X2)
                low = uc.mem_read(x2, 8) if x2 else b""
                observed.append((x2, struct.unpack("<Q", low)[0] if low else 0))

        mu.hook_add(UC_HOOK_CODE, on_target, begin=fake_target, end=fake_target + 4)

        def call_bw(bkid: int, val_u64: int, lr_va: int, is_null: bool = False):
            observed.clear()
            if not is_null:
                mu.mem_write(caller_buf, struct.pack("<Q", val_u64))
            mu.reg_write(A.UC_ARM64_REG_X0, bkid >> 16)
            mu.reg_write(A.UC_ARM64_REG_W1, bkid)
            mu.reg_write(A.UC_ARM64_REG_X2, 0 if is_null else caller_buf)
            mu.reg_write(A.UC_ARM64_REG_X12, 0)
            mu.reg_write(A.UC_ARM64_REG_X30, lr_va)
            mu.emu_start(STUB, fake_target, count=400)
            # Stop at fake_target; step once or read regs
            return mu.reg_read(A.UC_ARM64_REG_X2), mu.reg_read(A.UC_ARM64_REG_X17), mu.reg_read(A.UC_ARM64_REG_X16)

        # 1. Clamp BKID_APP_SETTING_CENTER & MR on all WRAPPER_RETS & THREAD_RET when val == 15 (0x0F)
        for lr in WRAPPER_RETS + (THREAD_RET,):
            exp_slot = SLOT_THR if lr == THREAD_RET else SLOT_WRK
            for bkid in (BKID_CENTER, BKID_MR_CENTER):
                x2_out, x17, x16 = call_bw(bkid, 0x112233445566770F, lr)
                self.assertEqual(x2_out, exp_slot)
                self.assertEqual(x17, fake_target)
                self.assertEqual(x16, STUB_GOT)
                # Clamped byte in private slot, caller buffer completely untouched
                self.assertEqual(struct.unpack("<Q", mu.mem_read(exp_slot, 8))[0], 0x1122334455667700)
                self.assertEqual(struct.unpack("<Q", mu.mem_read(caller_buf, 8))[0], 0x112233445566770F)

        # 2. Stock values (0..14) on BKID_CENTER pass through UNCLAMPED
        for v in (0, 1, 8, 14):
            x2_out, _, _ = call_bw(BKID_CENTER, 0x5500 | v, WRAPPER_RETS[0])
            self.assertEqual(x2_out, caller_buf)

        # 3. Non-target BKIDs pass through UNCLAMPED even with val=15
        for bkid in (0x02CF0322, 0x02CF0325, 0x02CF1315, 0x010704FD):
            x2_out, _, _ = call_bw(bkid, 0x0F, THREAD_RET)
            self.assertEqual(x2_out, caller_buf)

        # 4. Unknown caller LR passes through UNCLAMPED
        x2_out, _, _ = call_bw(BKID_CENTER, 0x0F, 0x02F13004)
        self.assertEqual(x2_out, caller_buf)

        # 5. NULL x2 passes through safely
        x2_out, _, _ = call_bw(BKID_CENTER, 0, THREAD_RET, is_null=True)
        self.assertEqual(x2_out, 0)

        # 6. Chaining with STUB+0 hook succeeds and clamps cleanly
        mu_c, fake_target_c = setup_bk_uc(chain_stub0=True)
        mu_c.mem_write(caller_buf, struct.pack("<Q", 0xAABBCCDDEEFF000F))
        mu_c.reg_write(A.UC_ARM64_REG_X0, BKID_CENTER >> 16)
        mu_c.reg_write(A.UC_ARM64_REG_W1, BKID_CENTER)
        mu_c.reg_write(A.UC_ARM64_REG_X2, caller_buf)
        mu_c.reg_write(A.UC_ARM64_REG_X12, 0)
        mu_c.reg_write(A.UC_ARM64_REG_X30, THREAD_RET)
        mu_c.emu_start(STUB, fake_target_c, count=400)
        self.assertEqual(mu_c.reg_read(A.UC_ARM64_REG_X12), 1)
        self.assertEqual(mu_c.reg_read(A.UC_ARM64_REG_X2), SLOT_THR)
        self.assertEqual(struct.unpack("<Q", mu_c.mem_read(SLOT_THR, 8))[0], 0xAABBCCDDEEFF0000)

    def test_cli_selftest_dry_run_desktop_launchers_and_docs(self):
        ui = json.loads((ROOT / "desktop/kit_options.json").read_text(encoding="utf8"))
        act_args = [tuple(a["args"]) for a in ui["actions"]]
        for flag in ("--aspect-markers-check", "--aspect-markers-only", "--aspect-markers-putback"):
            self.assertIn((flag,), act_args)
        box_args = [tuple(b["args"]) for b in ui["boxes"]]
        self.assertIn(("--aspect-markers",), box_args)
        self.assertIn("--aspect-markers", ui["extra"])

        for rel in (
            "macos/aspect_markers_check.command",
            "macos/aspect_markers_apply.command",
            "macos/aspect_markers_putback.command",
            "windows/aspect_markers_check.cmd",
            "windows/aspect_markers_apply.cmd",
            "windows/aspect_markers_putback.cmd",
        ):
            self.assertTrue((ROOT / rel).is_file(), rel)

        readme = (ROOT / "README.md").read_text(encoding="utf8")
        c_readme = (CONTRIB / "README.md").read_text(encoding="utf8")
        self.assertIn("OFFLINE-EMULATED ONLY", readme)
        self.assertIn("OFFLINE-EMULATED ONLY", c_readme)
        self.assertIn("HIGH_RES_SS", c_readme)

        for cmd in (
            ["--aspect-markers-check", "--selftest"],
            ["--aspect-markers-only", "--selftest"],
            ["--aspect-markers-putback", "--selftest"],
            ["aspect-markers-check", "--dry-run"],
            ["aspect-markers", "--dry-run"],
            ["aspect-markers-putback", "--dry-run"],
            ["apply", "--aspect-markers", "--selftest"],
            ["putback", "--aspect-markers", "--dry-run"],
        ):
            r = subprocess.run(
                [sys.executable, "-I", "-B", str(CT6 / "zv_apply.py"), *cmd],
                capture_output=True, text=True, encoding="utf8", errors="replace", timeout=60,
            )
            self.assertEqual(r.returncode, 0, f"{cmd}: {r.stderr[-400:]}")


if __name__ == "__main__":
    unittest.main()
