"""Offline tests & Unicorn emulation for pal25_hevc_422_zv_v1 (ZV-E1 2.02 PAL 25p HEVC 4:2:2 10-bit).

OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE.
"""
from __future__ import annotations

import hashlib
import json
import os
import struct
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CT6 = ROOT / "windows/tools/camera_tests/CT6_memory_read_check"
DES = ROOT / "windows/tools/modding/designs"
HLP = CT6 / "helper"
HZV = CT6 / "helper_zv"
DESIGN_PATH = DES / "pal25_hevc_422_zv_v1.json"
HEADER_PATH = HLP / "expected_mp_pal25_hevc_422_zv_v1.h"
BUILD_SCRIPT = ROOT / "windows/tools/modding/zve1/build_pal25_hevc422_zv.py"

sys.path.insert(0, str(CT6))
import zv_apply  # noqa: E402   (adds the CT1 folder to sys.path)
import ct1_common as c  # noqa: E402
import zv_run  # noqa: E402

try:
    from elftools.elf.elffile import ELFFile
    from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM
    from unicorn import Uc, UC_ARCH_ARM64, UC_HOOK_INTR, UC_MODE_ARM, UC_PROT_EXEC, UC_PROT_READ, UC_PROT_WRITE
    from unicorn import arm64_const as A64

    HAS_EMU = True
except ImportError:
    HAS_EMU = False

EXPECTED_APPFW_SHA256 = "88146fa5f5844b45de9f20ab5f1750aa6e821e10658af37f88ce7d4d76a833f8"
EXPECTED_HASHES = {
    "p36": ("libJit_zv_p36.so", "27c0f7fe02c7eacf0f3c937dc71b0fceb0c65a364b3f120b31e6aa6f0741d75a"),
    "p37": ("libJit_zv_p37.so", "3540acb6175a8fdf499e0f3608c44b0e937cf4eff181be7babfb8c68b283bc5c"),
    "p38": ("libJit_zv_p38.so", "976ed3415512e8906318a65d058568d0ddfc43592cc7af3415a7e1c377fc6d31"),
}

CONV_SLICE = (
    0x3443968,
    0x34439AC,
    bytes.fromhex(
        "e0008052a00200b908000014a0008052fdffff1760008052fbffff1740008052"
        "f9ffff17bf0200b9f35341a9f55b42a9f76343a9f96b44a9fb7345a9fd7bc9a8c0035fd6"
    ),
)
MPR_SLICE = (
    0x344801C,
    0x3448154,
    bytes.fromhex(
        "80008052a07b04b9802340b9000400511f880071e8180054a19200d021602491"
        "205860786100001020a8208b00001fd6a0018052f4ffff17802740b960030034"
        "1f04007160030054b79200f01a0900b0f7b617915a032b91e10317aae0031aaa"
        "42da8452d6920090f97500f0d6c22f918a1f049439e32291e10316aae00319aa"
        "861f0494e10317aae0031aaa42da84521bd00394e10316aae00319aa18d00394"
        "42da8452caffff17a0008052d6ffff17e0008052d4ffff17802740b960030034"
        "1f04007160030054b79200f01a0900b0f7b617915a032b91e10317aae0031aaa"
        "02dc8452d6920090f97500f0d6c22f916a1f049439e32291e10316aae00319aa"
        "661f0494e10317aae0031aaa02dc8452fbcf0394e10316aae00319aaf8cf0394"
        "02dc8452aaffff17bf7b04b9b7ffff1740008052b4ffff17"
    ),
)

AP_BASE = 0x10000000
AP_SPLIT = 0x10001000
AP_END = 0x14B00000
ELF_BASE = 0x20000000
STACK_BASE = 0x21000000
STACK_SIZE = 0x20000


def _find_appfw() -> Path | None:
    if os.environ.get("ZV_APPFW"):
        p = Path(os.environ["ZV_APPFW"])
        if p.is_file():
            return p
    cand = ROOT / "windows/work/extracted/zve1_202/0700_part_image/dev/nflasha15/lib/appFw.so"
    return cand if cand.is_file() else None


def _build_sparse_appfw_pages() -> dict[int, bytearray]:
    design = json.loads(DESIGN_PATH.read_text(encoding="utf8"))
    pages: dict[int, bytearray] = {}

    def put_bytes(off: int, data: bytes) -> None:
        for i, b in enumerate(data):
            addr = off + i
            pg = addr & ~0xFFF
            if pg not in pages:
                pages[pg] = bytearray(0x1000)
            pages[pg][addr & 0xFFF] = b

    for g in design["guards"]:
        put_bytes(int(g["va"], 16), bytes.fromhex(g["bytes"]))
    for p in design["patches"]:
        put_bytes(int(p["va"], 16), bytes.fromhex(p["old"]))
    put_bytes(CONV_SLICE[0], CONV_SLICE[2])
    put_bytes(MPR_SLICE[0], MPR_SLICE[2])
    return pages


def _emulate_elf(
    so_path: Path,
    pages: dict[int, bytearray],
    *,
    include_maps: bool = True,
    split_maps: bool = True,
    fail_mprotect_on: int | None = None,
    fail_mprotect_from: int | None = None,
) -> tuple[str, list[tuple[int, int, int]]]:
    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    mu.reg_write(A64.UC_ARM64_REG_CPACR_EL1, mu.reg_read(A64.UC_ARM64_REG_CPACR_EL1) | (3 << 20))
    mu.mem_map(ELF_BASE, 0x20000)
    mu.mem_map(STACK_BASE, STACK_SIZE)

    for pg, buf in sorted(pages.items()):
        prot = UC_PROT_READ if pg == 0 else (UC_PROT_READ | UC_PROT_EXEC)
        mu.mem_map(AP_BASE + pg, 0x1000, prot)
        mu.mem_write(AP_BASE + pg, bytes(buf))

    init_arr_sec = None
    with so_path.open("rb") as f:
        elf = ELFFile(f)
        for seg in elf.iter_segments():
            if seg["p_type"] == "PT_LOAD":
                mu.mem_write(ELF_BASE + seg["p_vaddr"], seg.data())
        for sec in elf.iter_sections():
            if sec["sh_type"] == "SHT_RELA":
                for rel in sec.iter_relocations():
                    if rel["r_info_type"] == 1027:
                        mu.mem_write(ELF_BASE + rel["r_offset"], struct.pack("<Q", ELF_BASE + rel["r_addend"]))
        sec = elf.get_section_by_name(".init_array")
        if sec is not None:
            init_arr_sec = (sec["sh_addr"], sec["sh_size"])

    init_arr: list[int] = []
    if init_arr_sec is not None:
        raw_ia = bytes(mu.mem_read(ELF_BASE + init_arr_sec[0], init_arr_sec[1]))
        for off in range(0, len(raw_ia), 8):
            val = struct.unpack_from("<Q", raw_ia, off)[0]
            if val:
                init_arr.append(val)

    if not include_maps:
        maps_bytes = b"7f00000000-7f00010000 r-xp 00000000 00:00 1 /usr/lib/libsencore.so\n"
    elif split_maps:
        maps_bytes = (
            f"{AP_BASE:x}-{AP_SPLIT:x} r--p 00000000 00:00 1 /usr/lib/appFw.so\n"
            f"{AP_SPLIT:x}-{AP_END:x} r-xp 00001000 00:00 1 /usr/lib/appFw.so\n"
        ).encode("ascii")
    else:
        maps_bytes = f"{AP_BASE:x}-{AP_END:x} r-xp 00000000 00:00 1 /usr/lib/appFw.so\n".encode("ascii")

    fds: dict[int, tuple[str, int]] = {}
    next_fd = [10]
    result_buf = bytearray()
    mprotect_calls: list[tuple[int, int, int]] = []

    def read_cstr(addr: int) -> str:
        out = bytearray()
        while True:
            b = bytes(mu.mem_read(addr + len(out), 1))[0]
            if b == 0 or len(out) > 256:
                break
            out.append(b)
        return out.decode("ascii", "replace")

    def on_intr(uc, _intno, _ud):
        nr = uc.reg_read(A64.UC_ARM64_REG_X8)
        x0 = uc.reg_read(A64.UC_ARM64_REG_X0)
        x1 = uc.reg_read(A64.UC_ARM64_REG_X1)
        x2 = uc.reg_read(A64.UC_ARM64_REG_X2)

        if nr == 56:  # openat
            path = read_cstr(x1)
            fd = next_fd[0]
            next_fd[0] += 1
            if path.endswith("/proc/self/maps"):
                fds[fd] = ("maps", 0)
            elif path.endswith("/readcheck_result.txt"):
                fds[fd] = ("out", 0)
            else:
                fd = -2
            uc.reg_write(A64.UC_ARM64_REG_X0, fd & 0xFFFFFFFFFFFFFFFF)
        elif nr == 63:  # read
            kind, pos = fds.get(x0, ("none", 0))
            if kind == "maps":
                chunk = maps_bytes[pos : pos + x2]
                uc.mem_write(x1, chunk)
                fds[x0] = ("maps", pos + len(chunk))
                uc.reg_write(A64.UC_ARM64_REG_X0, len(chunk))
            else:
                uc.reg_write(A64.UC_ARM64_REG_X0, 0)
        elif nr == 64:  # write
            kind, _ = fds.get(x0, ("none", 0))
            if kind == "out":
                result_buf.extend(bytes(uc.mem_read(x1, x2)))
            uc.reg_write(A64.UC_ARM64_REG_X0, x2)
        elif nr == 57:  # close
            fds.pop(x0, None)
            uc.reg_write(A64.UC_ARM64_REG_X0, 0)
        elif nr == 175:  # geteuid
            uc.reg_write(A64.UC_ARM64_REG_X0, 0)
        elif nr == 226:  # mprotect
            mprotect_calls.append((x0 - AP_BASE, x1, x2))
            idx = len(mprotect_calls)
            if (fail_mprotect_on is not None and idx == fail_mprotect_on) or (
                fail_mprotect_from is not None and idx >= fail_mprotect_from
            ):
                uc.reg_write(A64.UC_ARM64_REG_X0, (-13) & 0xFFFFFFFFFFFFFFFF)
            else:
                uc_prot = 0
                if x2 & 1:
                    uc_prot |= UC_PROT_READ
                if x2 & 2:
                    uc_prot |= UC_PROT_WRITE
                if x2 & 4:
                    uc_prot |= UC_PROT_EXEC
                uc.mem_protect(x0, x1, uc_prot)
                uc.reg_write(A64.UC_ARM64_REG_X0, 0)
        else:
            uc.reg_write(A64.UC_ARM64_REG_X0, (-38) & 0xFFFFFFFFFFFFFFFF)

    mu.hook_add(UC_HOOK_INTR, on_intr)
    mu.reg_write(A64.UC_ARM64_REG_SP, STACK_BASE + STACK_SIZE - 0x1000)
    sentinel = ELF_BASE + 0x1F000
    mu.mem_write(sentinel, b"\xd5\x03\x20\x1f")
    for fn in init_arr:
        mu.reg_write(A64.UC_ARM64_REG_X0, 0)
        mu.reg_write(A64.UC_ARM64_REG_X30, sentinel)
        mu.emu_start(fn, sentinel, count=500000)

    for pg, buf in pages.items():
        buf[:] = bytes(mu.mem_read(AP_BASE + pg, 0x1000))

    return result_buf.decode("utf8", "replace"), mprotect_calls


def _exec_conv(pages: dict[int, bytearray], entry_off: int) -> int:
    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    pg = CONV_SLICE[0] & ~0xFFF
    mu.mem_map(AP_BASE + pg, 0x2000)
    for k in (pg, pg + 0x1000):
        if k in pages:
            mu.mem_write(AP_BASE + k, bytes(pages[k]))
    mu.mem_map(0x30000000, 0x4000)
    sp = 0x30002000
    x21 = 0x30000100
    ret_addr = 0x30003000
    mu.mem_write(x21, struct.pack("<I", 0xCAFEBABE))
    mu.mem_write(sp + 8, struct.pack("<Q", ret_addr))
    mu.mem_write(ret_addr, b"\xd5\x03\x20\x1f")
    mu.reg_write(A64.UC_ARM64_REG_SP, sp)
    mu.reg_write(A64.UC_ARM64_REG_X21, x21)
    mu.emu_start(AP_BASE + entry_off, ret_addr, count=200)
    return struct.unpack("<I", mu.mem_read(x21, 4))[0]


def _exec_mpr(pages: dict[int, bytearray], entry_off: int, chroma: int) -> int:
    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    for pg in sorted({MPR_SLICE[0] & ~0xFFF, MPR_SLICE[1] & ~0xFFF}):
        mu.mem_map(AP_BASE + pg, 0x1000)
        mu.mem_write(AP_BASE + pg, bytes(pages[pg]))
    mu.mem_map(0x30000000, 0x4000)
    x28 = 0x30000100
    x29 = 0x30001000
    mu.mem_write(x28 + 0x24, struct.pack("<I", chroma))
    mu.mem_write(x29 + 0x478, struct.pack("<I", 0xDEADBEEF))
    mu.reg_write(A64.UC_ARM64_REG_X28, x28)
    mu.reg_write(A64.UC_ARM64_REG_X29, x29)
    mu.emu_start(AP_BASE + entry_off, AP_BASE + 0x3448024, count=200)
    return struct.unpack("<I", mu.mem_read(x29 + 0x478, 4))[0]


class Pal25Hevc422ZvTests(unittest.TestCase):
    def test_pins_levels_and_elf_audit(self):
        for step, (fname, sha) in EXPECTED_HASHES.items():
            self.assertIn(step, zv_run.WRITE_STEPS)
            self.assertEqual(zv_run.WRITE_STEPS[step][:2], (fname, sha))
            self.assertEqual(zv_run.PINS[step], (fname, sha))
            p = HZV / fname
            self.assertTrue(p.is_file(), f"Missing {p}")
            data = p.read_bytes()
            self.assertLess(len(data), 65520)
            self.assertEqual(c.sha256(data), sha)
            self.assertIn(step, zv_run.LEVELS)
            if HAS_EMU:
                md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
                with p.open("rb") as f:
                    elf = ELFFile(f)
                    needed = [
                        t.needed
                        for s in elf.iter_sections()
                        if s["sh_type"] == "SHT_DYNAMIC"
                        for t in s.iter_tags()
                        if t.entry.d_tag == "DT_NEEDED"
                    ]
                    relocs = [
                        rel["r_info_type"]
                        for s in elf.iter_sections()
                        if s["sh_type"] == "SHT_RELA"
                        for rel in s.iter_relocations()
                    ]
                    text = elf.get_section_by_name(".text")
                    insns = list(md.disasm(text.data(), text["sh_addr"]))
                self.assertEqual(needed, [])
                self.assertEqual(set(relocs), {1027})
                if step == "p36":
                    self.assertFalse(any(i.mnemonic in ("dc", "ic") for i in insns))
                else:
                    self.assertTrue(any(i.mnemonic == "dc" for i in insns))
                    self.assertTrue(any(i.mnemonic == "ic" for i in insns))

        self.assertEqual(len(zv_run.LEVELS), len(set(zv_run.LEVELS.values())))
        step_keys_lower = [k.lower() for k in zv_run.WRITE_STEPS]
        self.assertEqual(len(step_keys_lower), len(set(step_keys_lower)))

    def test_design_header_and_no_overlap(self):
        self.assertTrue(BUILD_SCRIPT.is_file())
        design = json.loads(DESIGN_PATH.read_text(encoding="utf8"))
        self.assertEqual(design["design"], "pal25_hevc_422_zv_v1")
        self.assertFalse(design["persistent_writes"])
        self.assertEqual(design["artifact_sha256"]["appFw.so"], EXPECTED_APPFW_SHA256)
        self.assertEqual(len(design["patches"]), 2)
        self.assertEqual(len(design["guards"]), 5)

        hdr = HEADER_PATH.read_text(encoding="utf8")
        self.assertIn('#define MP_DESIGN "pal25_hevc_422_zv_v1"', hdr)

        our_spans = [
            (int(g["va"], 16), g["length"]) for g in design["guards"]
        ] + [
            (int(p["va"], 16), p["length"]) for p in design["patches"]
        ]
        for g in design["guards"]:
            off = int(g["va"], 16)
            self.assertEqual(off % 16, 0)
            self.assertLessEqual(g["length"], 16)
            for p in design["patches"]:
                poff = int(p["va"], 16)
                self.assertFalse(off < poff + p["length"] and poff < off + g["length"])

        for jf in sorted(DES.glob("*.json")):
            if jf == DESIGN_PATH:
                continue
            other = json.loads(jf.read_text(encoding="utf8"))
            for key in ("patches", "sites", "guards"):
                for item in other.get(key, []):
                    if item.get("binary") == "appFw.so" or other.get("target_library") == "appFw.so":
                        o_off = int(item.get("va") or item.get("file_off") or item.get("off"), 16)
                        o_len = int(item.get("length") or (len(item["old"]) // 2))
                        self.assertFalse(any(o_off < s + n and s < o_off + o_len for s, n in our_spans))

    def test_launchers_kit_options_and_apply_cli(self):
        for rel in (
            "macos/pal25_hevc422_check.command",
            "macos/pal25_hevc422_apply.command",
            "macos/pal25_hevc422_putback.command",
            "windows/pal25_hevc422_check.cmd",
            "windows/pal25_hevc422_apply.cmd",
            "windows/pal25_hevc422_putback.cmd",
        ):
            p = ROOT / rel
            self.assertTrue(p.is_file(), rel)
            if rel.endswith(".command"):
                self.assertTrue(os.access(p, os.X_OK), rel)

        ko = json.loads((ROOT / "desktop/kit_options.json").read_text(encoding="utf8"))
        action_args = [a["args"] for a in ko["actions"]]
        self.assertIn(["pal25-hevc422-check"], action_args)
        self.assertIn(["pal25-hevc422"], action_args)
        self.assertIn(["pal25-hevc422-putback"], action_args)
        self.assertIn(["--pal25-hevc422"], [b["args"] for b in ko["boxes"]])
        self.assertIn("--pal25-hevc422", ko["extra"])

        self.assertEqual(zv_apply.plan_for(zv_apply.STEPS["pal25-hevc422"], True), ("p36", "p37"))
        self.assertEqual(zv_apply.plan_for(zv_apply.STEPS["pal25-hevc422-check"], False), ("p36",))
        self.assertEqual(zv_apply.plan_for(zv_apply.STEPS["pal25-hevc422-putback"], False), ("p38",))

        for args in (
            ["pal25-hevc422-check", "--dry-run"],
            ["pal25-hevc422", "--dry-run"],
            ["pal25-hevc422-putback", "--dry-run"],
            ["pal25-hevc422", "--selftest"],
            ["applypal25", "--pal25-hevc422", "--dry-run"],
            ["putbackpal25", "--pal25-hevc422", "--dry-run"],
            ["applypal25", "--pal25-hevc422", "--selftest"],
        ):
            res = subprocess.run([sys.executable, str(CT6 / "zv_apply.py"), *args], capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, f"{args}: {res.stdout}\n{res.stderr}")

        for bad in (
            ["pal25-hevc422-check", "--nr-off", "--dry-run"],
            ["pal25-hevc422", "--pal25-hevc422", "--dry-run"],
            ["nr-off", "--pal25-hevc422", "--dry-run"],
        ):
            res = subprocess.run([sys.executable, str(CT6 / "zv_apply.py"), *bad], capture_output=True, text=True)
            self.assertNotEqual(res.returncode, 0, bad)

    def test_write_result_parsing(self):
        saved = zv_run.WHICH
        try:
            zv_run.use("p36")
            r_ready = zv_run.check_result(
                b"readcheck 1 level 36\neuid 0\n== level 36: check (read-only)\n"
                b"== level 36 verdict: READY: every guard matches stock firmware\n== done, bytes written before this line: 10\n"
            )
            self.assertTrue(r_ready["header_ok"])
            self.assertTrue(r_ready["complete"])
            self.assertTrue(r_ready["s3"]["ok"])
            self.assertEqual(r_ready["s3"]["outcome"], "CHECK READY")

            r_part = zv_run.check_result(
                b"readcheck 1 level 36\neuid 0\n== level 36: check (read-only)\n"
                b"== level 36 verdict: PARTLY APPLIED: some sites\n== done, bytes written before this line: 10\n"
            )
            self.assertFalse(r_part["s3"]["ok"])
            self.assertEqual(r_part["s3"]["outcome"], "CHECK PARTLY APPLIED")

            zv_run.use("p37")
            r_undo = zv_run.check_result(
                b"readcheck 1 level 37\neuid 0\n!! UNDO INCOMPLETE: process memory\n== done, bytes written before this line: 10\n"
            )
            self.assertFalse(r_undo["s3"]["ok"])
            self.assertEqual(r_undo["s3"]["outcome"], "UNDO INCOMPLETE")
        finally:
            zv_run.use(saved)

    @unittest.skipUnless(HAS_EMU, "unicorn/capstone/pyelftools not installed")
    def test_unicorn_elf_lifecycle_refusals_and_rollback(self):
        p36 = HZV / "libJit_zv_p36.so"
        p37 = HZV / "libJit_zv_p37.so"
        p38 = HZV / "libJit_zv_p38.so"

        pages = _build_sparse_appfw_pages()
        snap_stock = {pg: bytes(buf) for pg, buf in pages.items()}

        out, mp = _emulate_elf(p36, pages)
        self.assertEqual(mp, [])
        zv_run.use("p36")
        f = zv_run.check_result(out.encode("utf8"))
        self.assertEqual(f["s3"]["outcome"], "CHECK READY")
        self.assertTrue(f["s3"]["ok"])

        out, mp = _emulate_elf(p37, pages)
        self.assertEqual(len(mp), 4)
        zv_run.use("p37")
        f = zv_run.check_result(out.encode("utf8"))
        self.assertEqual(f["s3"]["outcome"], "DONE")
        self.assertTrue(f["s3"]["ok"])
        snap_applied = {pg: bytes(buf) for pg, buf in pages.items()}

        out, mp = _emulate_elf(p36, pages)
        self.assertEqual(mp, [])
        zv_run.use("p36")
        self.assertEqual(zv_run.check_result(out.encode("utf8"))["s3"]["outcome"], "CHECK APPLIED")

        out, mp = _emulate_elf(p37, pages)
        self.assertEqual(mp, [])
        zv_run.use("p37")
        self.assertEqual(zv_run.check_result(out.encode("utf8"))["s3"]["outcome"], "NOTHING TO DO")

        out, mp = _emulate_elf(p38, pages)
        self.assertEqual(len(mp), 4)
        zv_run.use("p38")
        self.assertEqual(zv_run.check_result(out.encode("utf8"))["s3"]["outcome"], "DONE")
        self.assertEqual({pg: bytes(buf) for pg, buf in pages.items()}, snap_stock)

        out, mp = _emulate_elf(p38, pages)
        self.assertEqual(mp, [])
        self.assertEqual(zv_run.check_result(out.encode("utf8"))["s3"]["outcome"], "NOTHING TO DO")

        # Refusal: /appFw.so missing from /proc/self/maps
        for step, elf_p, want in (("p36", p36, "CHECK NOT READY"), ("p37", p37, "NOTHING WRITTEN"), ("p38", p38, "NOTHING WRITTEN")):
            out, mp = _emulate_elf(elf_p, pages, include_maps=False)
            self.assertEqual(mp, [])
            zv_run.use(step)
            self.assertEqual(zv_run.check_result(out.encode("utf8"))["s3"]["outcome"], want)

        # Refusal: corrupt each guard in turn -> zero mprotect, zero writes
        design = json.loads(DESIGN_PATH.read_text(encoding="utf8"))
        for g in design["guards"]:
            dirty = {pg: bytearray(buf) for pg, buf in snap_stock.items()}
            off = int(g["va"], 16)
            dirty[off & ~0xFFF][off & 0xFFF] ^= 0x01
            out36, mp36 = _emulate_elf(p36, dirty)
            out37, mp37 = _emulate_elf(p37, dirty)
            self.assertEqual(mp36, [])
            self.assertEqual(mp37, [])
            zv_run.use("p36")
            self.assertEqual(zv_run.check_result(out36.encode("utf8"))["s3"]["outcome"], "CHECK NOT READY")
            zv_run.use("p37")
            self.assertEqual(zv_run.check_result(out37.encode("utf8"))["s3"]["outcome"], "NOTHING WRITTEN")

        # Partial state check
        partial = {pg: bytearray(buf) for pg, buf in snap_stock.items()}
        partial[0x3443984 & ~0xFFF][0x3443984 & 0xFFF : (0x3443984 & 0xFFF) + 4] = bytes.fromhex("e0008052")
        out36, _ = _emulate_elf(p36, partial)
        zv_run.use("p36")
        self.assertEqual(zv_run.check_result(out36.encode("utf8"))["s3"]["outcome"], "CHECK PARTLY APPLIED")

        # Rollback on mprotect failure on 2nd site during p37 apply
        rb_pages = {pg: bytearray(buf) for pg, buf in snap_stock.items()}
        out37_rb, _ = _emulate_elf(p37, rb_pages, fail_mprotect_on=3)
        zv_run.use("p37")
        f_rb = zv_run.check_result(out37_rb.encode("utf8"))
        self.assertEqual(f_rb["s3"]["outcome"], "NOT DONE (everything put back)")
        self.assertEqual({pg: bytes(buf) for pg, buf in rb_pages.items()}, snap_stock)

        # Rollback on mprotect failure on 2nd site during p38 putback
        rb_pages2 = {pg: bytearray(buf) for pg, buf in snap_applied.items()}
        out38_rb, _ = _emulate_elf(p38, rb_pages2, fail_mprotect_on=3)
        zv_run.use("p38")
        self.assertEqual(zv_run.check_result(out38_rb.encode("utf8"))["s3"]["outcome"], "NOT DONE (everything put back)")
        self.assertEqual({pg: bytes(buf) for pg, buf in rb_pages2.items()}, snap_applied)

        # Incomplete undo when rollback mprotect also fails
        rb_pages3 = {pg: bytearray(buf) for pg, buf in snap_stock.items()}
        out_inc, _ = _emulate_elf(p37, rb_pages3, fail_mprotect_from=3)
        self.assertEqual(zv_run.check_result(out_inc.encode("utf8"))["s3"]["outcome"], "UNDO INCOMPLETE")
        zv_run.use("check")

    @unittest.skipUnless(HAS_EMU, "unicorn/capstone/pyelftools not installed")
    def test_unicorn_firmware_execution_stock_vs_applied(self):
        pages = _build_sparse_appfw_pages()
        # Stock: XAVC S 4K 4:2:2 10-bit VPC == 2; sibling codecs untouched
        self.assertEqual(_exec_conv(pages, 0x3443984), 2)
        self.assertEqual(_exec_conv(pages, 0x3443974), 5)
        self.assertEqual(_exec_conv(pages, 0x344397C), 3)
        self.assertEqual(_exec_conv(pages, 0x344398C), 0)
        self.assertEqual(_exec_mpr(pages, 0x34480D4, chroma=1), 2)
        self.assertEqual(_exec_mpr(pages, 0x34480D4, chroma=0), 0)
        self.assertEqual(_exec_mpr(pages, 0x3448054, chroma=1), 7)
        self.assertEqual(_exec_mpr(pages, 0x3448054, chroma=0), 5)

        # Apply p37 ELF directly on firmware pages -> VPC == 7, siblings untouched
        _emulate_elf(HZV / "libJit_zv_p37.so", pages)
        self.assertEqual(_exec_conv(pages, 0x3443984), 7)
        self.assertEqual(_exec_conv(pages, 0x3443974), 5)
        self.assertEqual(_exec_conv(pages, 0x344397C), 3)
        self.assertEqual(_exec_conv(pages, 0x344398C), 0)
        self.assertEqual(_exec_mpr(pages, 0x34480D4, chroma=1), 7)
        self.assertEqual(_exec_mpr(pages, 0x34480D4, chroma=0), 0)
        self.assertEqual(_exec_mpr(pages, 0x3448054, chroma=1), 7)
        self.assertEqual(_exec_mpr(pages, 0x3448054, chroma=0), 5)

        # Putback p38 ELF -> VPC == 2 restored
        _emulate_elf(HZV / "libJit_zv_p38.so", pages)
        self.assertEqual(_exec_conv(pages, 0x3443984), 2)
        self.assertEqual(_exec_mpr(pages, 0x34480D4, chroma=1), 2)

    @unittest.skipUnless(HAS_EMU, "unicorn/capstone/pyelftools not installed")
    def test_real_appfw_file_end_to_end_if_present(self):
        appfw = _find_appfw()
        if appfw is None:
            self.skipTest("ZV_APPFW not provided")
        raw = appfw.read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), EXPECTED_APPFW_SHA256)

        needed_pages = {
            0,
            0x3443000,
            0x3447000,
            0x3448000,
        }
        pages = {pg: bytearray(raw[pg : pg + 0x1000]) for pg in needed_pages}
        self.assertEqual(_exec_conv(pages, 0x3443984), 2)
        self.assertEqual(_exec_mpr(pages, 0x34480D4, chroma=1), 2)

        out36, _ = _emulate_elf(HZV / "libJit_zv_p36.so", pages)
        zv_run.use("p36")
        self.assertEqual(zv_run.check_result(out36.encode("utf8"))["s3"]["outcome"], "CHECK READY")

        out37, _ = _emulate_elf(HZV / "libJit_zv_p37.so", pages)
        zv_run.use("p37")
        self.assertEqual(zv_run.check_result(out37.encode("utf8"))["s3"]["outcome"], "DONE")
        self.assertEqual(_exec_conv(pages, 0x3443984), 7)
        self.assertEqual(_exec_mpr(pages, 0x34480D4, chroma=1), 7)
        self.assertEqual(_exec_mpr(pages, 0x34480D4, chroma=0), 0)

        out38, _ = _emulate_elf(HZV / "libJit_zv_p38.so", pages)
        zv_run.use("p38")
        self.assertEqual(zv_run.check_result(out38.encode("utf8"))["s3"]["outcome"], "DONE")
        for pg in needed_pages:
            self.assertEqual(bytes(pages[pg]), raw[pg : pg + 0x1000])
        zv_run.use("check")


if __name__ == "__main__":
    unittest.main()
