#!/usr/bin/env python3
"""Offline Unicorn ARM64 + ARMv7-Thumb emulation of the ZV-E1 2.02 playback libraries
(P29 apply, P30 put back: readcheck.c levels 29 and 30 with avdec32_zv_v2, 6 code pages +
1 data page with 4 data guards) plus direct ARM64 execution of all 6 patched av-cam.bin
code pages (produced by running the compiled P29 ELF).

Usage:
  python3 -B emu_zv_playback.py

Self-contained: extracts the 6 reference code pages directly from
helper/expected_ad_avdec32_zv_v2.h so the full compiled-ELF and decoder emulation runs
offline without needing extracted firmware files on disk. If extracted ZV-E1 2.02 firmware
files are available (via ZV_FW_ROOT, ZV_AVCAM_PATH / ZV_CPAPP_PATH / ZV_MAIN_DMM_PATH /
ZV_CP_DMM_PATH, or the standard work/extracted/zve1_202 layout), full binary SHA-256,
DmmCfg.bin pool checks, and ARMv7-Thumb cpapp-b.bin layout checks run as well.

Hardware-verified on one PAL ZV-E1 2.02 on 2026-12-03 (P29 apply/re-apply, smooth 3:2 rear-LCD
playback of a 3840x2560 clip, P30 putback/re-putback, stock check READY). NTSC 24p/30p, HEVC
4:2:0/4:2:2 3:2 clips, and HDMI playback are not yet hardware-tested; 4224x2816 clips remain
unsupported by 4K pools.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import struct
import sys
from pathlib import Path

from unicorn import (
    Uc,
    UC_ARCH_ARM,
    UC_ARCH_ARM64,
    UC_HOOK_CODE,
    UC_HOOK_INTR,
    UC_HOOK_MEM_WRITE,
    UC_MODE_ARM,
    UC_MODE_THUMB,
)
from unicorn import arm64_const as R
from unicorn import arm_const as A

HERE = Path(__file__).resolve().parent
CT6 = HERE.parent
REPO_ROOT = HERE.parents[4]
DESIGNS = HERE.parents[2] / "modding/designs"
HELPER = CT6 / "helper"

KVA = 0xFFFFFFC001000000
AVCAM_PHYS = 0x401000000
ALIGN = 0x200000
PAGE = 0x1000
CP_BASE = 0x108000
ELF_BASE = 0x40000000
STACK_BASE = 0x50000000
STACK_SIZE = 0x40000
MAP_BASE = 0x60000000
DATA_VA = 0x78000000
SENTINEL = 0x5FFF0000
RESULT_PATH = "/tmp_wbshd/readcheck_result.txt"
PIPT, VIPT, AIVIVT, VPIPT = 0x8444C004, 0x84448004, 0x84444004, 0x84440004
MASK64 = (1 << 64) - 1
ALLOWED_SYSCALLS = {56, 57, 61, 63, 64, 67, 175, 215, 222}


def design() -> dict:
    return json.loads((DESIGNS / "avdec32_zv_v2.json").read_text(encoding="utf8"))


def parse_header_pages(header_path: Path, expected_npages: int) -> list[bytes]:
    text = header_path.read_text(encoding="utf8")
    m = re.search(r"ad_code_files\[AD_NPAGES\]\[4096\]\s*=\s*\{(.*)\};\s*$", text, re.S)
    assert m, "ad_code_files array not found in header"
    blocks = re.findall(r"\{([^{}]+)\}", m.group(1))
    assert len(blocks) == expected_npages, f"expected {expected_npages} pages, found {len(blocks)}"
    pages = []
    for blk in blocks:
        vals = [int(x, 16) for x in re.findall(r"0x[0-9a-fA-F]{2}", blk)]
        assert len(vals) == 4096
        pages.append(bytes(vals))
    return pages


def build_synthetic_avcam(d: dict, header_path: Path) -> bytearray:
    """Build a bytearray covering all 6 code pages and the data page with its guards."""
    code_pages = [int(p, 16) for p in d["code_pages"]]
    data_page = int(d["data_page"], 16)
    size = max(max(code_pages), data_page) + 0x2000
    buf = bytearray([0x5A]) * size
    page_blobs = parse_header_pages(header_path, len(code_pages))
    for p, blob in zip(code_pages, page_blobs):
        buf[p : p + PAGE] = blob
    for s in d["data_sites"]:
        off = int(s["file_off"], 16)
        b = bytes.fromhex(s["old"])
        buf[off : off + len(b)] = b
    for g in d["data_guards"]:
        off = int(g["file_off"], 16)
        b = bytes.fromhex(g["bytes"])
        buf[off : off + len(b)] = b
    return buf


def system_instructions(lib: bytes) -> list[tuple[int, str, int | None]]:
    """(address in emulator, kind, register) of every system-class instruction in executable segments."""
    phoff = struct.unpack_from("<Q", lib, 0x20)[0]
    phentsize, phnum = struct.unpack_from("<HH", lib, 0x36)
    out = []
    for i in range(phnum):
        ptype, flags, off, vaddr, _pa, filesz, _ms, _al = struct.unpack_from("<IIQQQQQQ", lib, phoff + i * phentsize)
        if ptype != 1 or not (flags & 1):
            continue
        for k in range(0, filesz - 3, 4):
            w = struct.unpack_from("<I", lib, off + k)[0]
            if (w & 0xFFC00000) != 0xD5000000 or w == 0xD503201F:
                continue
            a = ELF_BASE + vaddr + k
            if (w & 0xFFFFFFE0) == 0xD50B7B20:
                out.append((a, "dc", w & 31))
            elif (w & 0xFFFFFFE0) == 0xD50B7520:
                out.append((a, "ic", w & 31))
            elif w == 0xD5033B9F:
                out.append((a, "dsb", None))
            elif w == 0xD5033FDF:
                out.append((a, "isb", None))
            elif (w & 0xFFFFFFE0) == 0xD53B0020:
                out.append((a, "ctr", w & 31))
            else:
                out.append((a, f"other {w:08x}", None))
    return out


class MultiPagePRun:
    """Self-contained Unicorn ARM64 ELF runner for readcheck.c multi-page levels 29 & 30."""

    def __init__(
        self,
        lib: bytes,
        av: bytes,
        ctr: int = PIPT,
        res_cursor: int = MAP_BASE + 0x5000,
        stale=(),
        kview_fail: bool = False,
        deny_res_at: int = -1,
        deny_fixed: bool = False,
        deny_data: bool = False,
    ):
        self.lib = lib
        self.av = bytearray(av)
        self.av0 = bytes(av)
        self.ctr = ctr
        self.res_cursor = res_cursor
        self.stale = {AVCAM_PHYS + o for o in stale}
        self.kview_fail = kview_fail
        self.deny_res_at = deny_res_at
        self.deny_fixed = deny_fixed
        self.deny_data = deny_data

        self.uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
        self.bad = None
        self.events = []
        self.calls = []
        self.writes = {}
        self.fds = {}
        self.next_fd = 10
        self.res_list = []       # list of (base, length)
        self.res_count = 0
        self.pieces = {}         # va -> (length, phys)
        self.code_vas = {}       # avcam_page_off -> va
        self.devmem_opened = False
        self.files = {
            "/proc/version": b"Linux version 4.9.0-zve1\n",
            "/proc/cmdline": b"console=ttyS0\n",
            "/proc/mounts": b"tmpfs /tmp_wbshd tmpfs rw 0 0\n",
            "/proc/iomem": b"401000000-401ffffff : av-cam.bin\n",
            "/proc/modules": b"liro 16384 0 - Live 0xffffff8000000000\n",
            "/proc/self/status": b"Name:\tusbapp\nUid:\t0\t0\t0\t0\n",
            "/proc/self/maps": b"40000000-40010000 r-xp 00000000 00:00 0\n",
            "/proc/cpuinfo": b"processor\t: 0\nCPU implementer\t: 0x41\nCPU part\t: 0xd04\n\n",
            "/dev/mem": b"",
        }
        self.dirs = {"/tmp_wbshd", "/sys/module/liro/parameters", "/proc/driver/pcie"}
        self.init_fn = self._load_elf()

        self.uc.mem_map(STACK_BASE, STACK_SIZE)
        self.uc.mem_map(SENTINEL, PAGE)
        self.uc.mem_write(SENTINEL, struct.pack("<I", 0xD503201F))

        for a, kind, rt in system_instructions(lib):
            self.uc.hook_add(UC_HOOK_CODE, self.on_sysins, user_data=(kind, rt), begin=a, end=a)
        self.uc.hook_add(UC_HOOK_MEM_WRITE, self.on_mem_write, begin=MAP_BASE, end=DATA_VA + 0x100000)
        self.uc.hook_add(UC_HOOK_INTR, self.on_svc)

    def _load_elf(self) -> int:
        b = self.lib
        phoff = struct.unpack_from("<Q", b, 0x20)[0]
        phentsize, phnum = struct.unpack_from("<HH", b, 0x36)
        max_end = 0
        dyn_info = {}
        for i in range(phnum):
            pt, fl, off, va, _pa, fsz, msz, _al = struct.unpack_from("<IIQQQQQQ", b, phoff + i * phentsize)
            if pt == 1:
                max_end = max(max_end, va + msz)
            elif pt == 2:
                for doff in range(off, off + fsz, 16):
                    tag, val = struct.unpack_from("<QQ", b, doff)
                    if tag == 0:
                        break
                    dyn_info[tag] = val
        map_sz = (max_end + PAGE - 1) & ~(PAGE - 1)
        self.uc.mem_map(ELF_BASE, map_sz)
        for i in range(phnum):
            pt, fl, off, va, _pa, fsz, msz, _al = struct.unpack_from("<IIQQQQQQ", b, phoff + i * phentsize)
            if pt == 1 and fsz:
                self.uc.mem_write(ELF_BASE + va, b[off : off + fsz])
        if 7 in dyn_info and 8 in dyn_info:
            rela_va, rela_sz = dyn_info[7], dyn_info[8]
            for off in range(0, rela_sz, 24):
                r_off, r_info, r_addend = struct.unpack_from("<QQq", self.uc.mem_read(ELF_BASE + rela_va + off, 24))
                r_type = r_info & 0xFFFFFFFF
                assert r_type == 1027, f"unsupported reloc type {r_type}"
                self.uc.mem_write(ELF_BASE + r_off, struct.pack("<Q", (ELF_BASE + r_addend) & MASK64))
        assert 25 in dyn_info and dyn_info.get(27, 0) == 8, "expected single DT_INIT_ARRAY constructor"
        return struct.unpack("<Q", self.uc.mem_read(ELF_BASE + dyn_info[25], 8))[0]

    def cstr(self, addr: int) -> str:
        raw = bytes(self.uc.mem_read(addr, 256))
        return raw.split(b"\x00", 1)[0].decode("utf8", "replace")

    def piece(self, va: int):
        for base, (length, phys) in self.pieces.items():
            if base <= va < base + length:
                return base, length, phys
        return None

    def phys_read(self, phys: int, n: int) -> bytes:
        out = bytearray(self.av[phys - AVCAM_PHYS : phys - AVCAM_PHYS + n])
        for base, (length, p0) in self.pieces.items():
            lo, hi = max(p0, phys), min(p0 + length, phys + n)
            if lo < hi:
                out[lo - phys : hi - phys] = self.uc.mem_read(base + lo - p0, hi - lo)
        return bytes(out)

    def unmap_piece(self, base: int):
        length, phys = self.pieces.pop(base)
        self.av[phys - AVCAM_PHYS : phys - AVCAM_PHYS + length] = self.uc.mem_read(base, length)

    def on_sysins(self, uc, address, size, ud):
        kind, rt = ud
        if kind in ("dc", "ic"):
            self.events.append((kind, uc.reg_read(getattr(R, f"UC_ARM64_REG_X{rt}"))))
            uc.reg_write(R.UC_ARM64_REG_PC, address + 4)
        elif kind in ("dsb", "isb"):
            self.events.append((kind,))
            uc.reg_write(R.UC_ARM64_REG_PC, address + 4)
        elif kind == "ctr":
            self.events.append(("ctr",))
            uc.reg_write(getattr(R, f"UC_ARM64_REG_X{rt}"), self.ctr)
            uc.reg_write(R.UC_ARM64_REG_PC, address + 4)
        else:
            self.bad = f"unexpected system instruction: {kind}"
            uc.emu_stop()

    def on_mem_write(self, uc, access, addr, size, value, _):
        p = self.piece(addr)
        if p:
            self.events.append(("w", p[2] + addr - p[0] - AVCAM_PHYS, size, value & MASK64, addr))

    def on_svc(self, uc, intno, _):
        if intno != 2:
            self.bad = f"unexpected interrupt {intno}"
            uc.emu_stop()
            return
        x = lambda n: uc.reg_read(getattr(R, f"UC_ARM64_REG_X{n}"))
        nr = x(8)
        if nr not in ALLOWED_SYSCALLS:
            self.bad = f"disallowed syscall {nr}"
            uc.emu_stop()
            return
        ret = -38
        if nr == 175:  # geteuid
            ret = 0
        elif nr == 56:  # openat
            path = self.cstr(x(1))
            flags = x(2) & 0xFFFFFFFF
            self.calls.append(("openat", path, hex(flags)))
            if path == RESULT_PATH:
                self.writes[path] = bytearray()
                self.fds[self.next_fd] = ("W", path, 0)
                ret, self.next_fd = self.next_fd, self.next_fd + 1
            elif path == "/dev/mem":
                if flags != 2:
                    self.bad = f"/dev/mem opened with unexpected flags {flags:#x}"
                    ret = -22
                else:
                    self.devmem_opened = True
                    self.fds[self.next_fd] = ("M", path, 0)
                    ret, self.next_fd = self.next_fd, self.next_fd + 1
            elif path in self.files:
                self.fds[self.next_fd] = ("R", path, 0)
                ret, self.next_fd = self.next_fd, self.next_fd + 1
            elif path in self.dirs:
                self.fds[self.next_fd] = ("D", path, 0)
                ret, self.next_fd = self.next_fd, self.next_fd + 1
            else:
                ret = -2
        elif nr == 57:  # close
            self.fds.pop(x(0), None)
            ret = 0
        elif nr == 61:  # getdents64
            ret = 0
        elif nr == 63:  # read
            fd, buf, cnt = x(0), x(1), x(2)
            ent = self.fds.get(fd)
            if not ent or ent[0] != "R":
                ret = -9
            else:
                data = self.files[ent[1]]
                pos = ent[2]
                chunk = data[pos : pos + cnt]
                if chunk:
                    uc.mem_write(buf, chunk)
                self.fds[fd] = ("R", ent[1], pos + len(chunk))
                ret = len(chunk)
        elif nr == 64:  # write
            fd, buf, cnt = x(0), x(1), x(2)
            ent = self.fds.get(fd)
            if not ent or ent[0] != "W":
                self.bad = f"write on unexpected fd {fd}"
                ret = -9
            else:
                self.writes[ent[1]].extend(uc.mem_read(buf, cnt))
                ret = cnt
        elif nr == 67:  # pread64
            fd, buf, n, off = x(0), x(1), x(2), x(3)
            ent = self.fds.get(fd)
            if not ent or ent[0] != "M":
                self.bad = "pread64 on non-/dev/mem fd"
                ret = -9
            elif self.kview_fail:
                ret = -14
            elif not (AVCAM_PHYS <= off and off + n <= AVCAM_PHYS + len(self.av)):
                self.bad = f"pread64 outside av-cam.bin: {off:#x}"
                ret = -14
            else:
                data = bytearray(self.phys_read(off, n))
                for k in range(n):
                    if off + k in self.stale:
                        data[k] = self.av0[off + k - AVCAM_PHYS]
                uc.mem_write(buf, bytes(data))
                ret = n
        elif nr == 222:  # mmap
            addr, length, prot, flags, fd, off = x(0), x(1), x(2), x(3), x(4), x(5)
            ent = self.fds.get(fd)
            devmem = bool(ent) and ent[0] == "M"
            if addr == 0 and prot == 0 and flags == 0x22 and fd == MASK64 and off == 0 and length == ALIGN + PAGE:
                if self.res_count == self.deny_res_at:
                    ret = -12
                else:
                    base = self.res_cursor
                    self.res_cursor += ALIGN + 0x10000
                    uc.mem_map(base, length, 0)
                    self.res_list.append((base, length))
                    self.res_count += 1
                    ret = base
            elif prot == 3 and flags == 0x11 and devmem and length == PAGE and not (addr & 0xFFF):
                owner = next((r for r in self.res_list if r[0] <= addr and addr + PAGE <= r[0] + r[1]), None)
                if owner is None:
                    self.bad = f"MAP_FIXED outside reservation: {addr:#x}"
                    ret = -22
                elif self.deny_fixed:
                    ret = -22
                else:
                    uc.mem_unmap(addr, PAGE)
                    uc.mem_map(addr, PAGE, 3)
                    uc.mem_write(addr, self.phys_read(off, PAGE))
                    self.pieces[addr] = (PAGE, off)
                    self.code_vas[off - AVCAM_PHYS] = addr
                    ret = addr
            elif addr == 0 and prot == 3 and flags == 1 and devmem and length == PAGE and not (off & 0xFFF):
                if self.deny_data:
                    ret = -1
                else:
                    uc.mem_map(DATA_VA, PAGE, 3)
                    uc.mem_write(DATA_VA, self.phys_read(off, PAGE))
                    self.pieces[DATA_VA] = (PAGE, off)
                    ret = DATA_VA
            else:
                self.bad = f"unexpected mmap: addr={addr:#x} len={length:#x} prot={prot} flags={flags:#x}"
                ret = -22
        elif nr == 215:  # munmap
            addr, length = x(0), x(1)
            if addr in self.pieces and self.pieces[addr][0] == length and addr == DATA_VA:
                self.unmap_piece(addr)
                uc.mem_unmap(addr, length)
                ret = 0
            elif (addr, length) in self.res_list:
                self.res_list.remove((addr, length))
                for b in [b for b in list(self.pieces) if addr <= b < addr + length]:
                    self.unmap_piece(b)
                uc.mem_unmap(addr, length)
                ret = 0
            else:
                self.bad = f"unexpected munmap {addr:#x} {length:#x}"
                ret = -22
        uc.reg_write(R.UC_ARM64_REG_X0, ret & MASK64)

    def go(self):
        self.uc.reg_write(R.UC_ARM64_REG_SP, STACK_BASE + STACK_SIZE - 0x100)
        self.uc.reg_write(R.UC_ARM64_REG_LR, SENTINEL)
        self.uc.emu_start(self.init_fn, SENTINEL, count=2_000_000)
        for b in list(self.pieces):
            self.unmap_piece(b)
        return self


# ---------------- Direct Unicorn ARM64 decoder page emulators ----------------

def emu_pcie_read_image_pool(av: bytes, w: int, h: int) -> int:
    """Page 0x1c4000: vdt_flow_pcie_read_image.cpp (0x1c424c..0x1c4284)."""
    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    mu.mem_map(0x1C4000, PAGE)
    mu.mem_write(0x1C4000, av[0x1C4000:0x1C5000])
    mu.mem_map(0x1000000, 0x4000)
    x19, x25 = 0x1000000, 0x1002000
    mu.mem_write(x19 + 0x336, struct.pack("<HH", w, h))
    mu.reg_write(R.UC_ARM64_REG_X19, x19)
    mu.reg_write(R.UC_ARM64_REG_X25, x25)
    mu.emu_start(0x1C424C, 0x1C4284, count=100)
    assert mu.reg_read(R.UC_ARM64_REG_PC) == 0x1C4284
    return struct.unpack("<I", mu.mem_read(x25 + 0x54, 4))[0]


def emu_output_format(av: bytes, w: int, h: int, bit_depth_flag: int) -> int:
    """Page 0x215000: imola_common_api_dec_handler.cpp OutputFormat (0x21531c..0x2153a8)."""
    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    mu.mem_map(0x215000, PAGE)
    mu.mem_write(0x215000, av[0x215000:0x216000])
    mu.mem_map(0x1000000, 0x4000)
    x21, x22, x23, sub = 0x1000000, 0x1001000, 0x1002000, 0x1003000
    mu.mem_write(x21 + 0x10, struct.pack("<Q", sub))
    mu.mem_write(sub + 0x5C, struct.pack("<HH", w, h))
    mu.mem_write(x23 + 0x48, struct.pack("<I", bit_depth_flag))
    mu.mem_write(x22 + 0x29, b"\xff")
    mu.reg_write(R.UC_ARM64_REG_X21, x21)
    mu.reg_write(R.UC_ARM64_REG_X22, x22)
    mu.reg_write(R.UC_ARM64_REG_X23, x23)
    mu.emu_start(0x21531C, 0x2153A8, count=100)
    assert mu.reg_read(R.UC_ARM64_REG_PC) == 0x2153A8
    return mu.mem_read(x22 + 0x29, 1)[0]


def emu_extent_query(av: bytes, w: int, h: int) -> tuple[int, int]:
    """Page 0x233000 site 1: imola_dec_state extent query (0x23305c..0x23309c)."""
    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    mu.mem_map(0x233000, PAGE)
    mu.mem_write(0x233000, av[0x233000:0x234000])
    mu.reg_write(R.UC_ARM64_REG_W9, w)
    mu.reg_write(R.UC_ARM64_REG_W10, h)
    mu.emu_start(0x23305C, 0x23309C, count=100)
    assert mu.reg_read(R.UC_ARM64_REG_PC) == 0x23309C
    return mu.reg_read(R.UC_ARM64_REG_W2), mu.reg_read(R.UC_ARM64_REG_W8)


def emu_extent_log(av: bytes, w: int, h: int) -> tuple[int, int]:
    """Page 0x233000 site 2: imola_dec_state extent log (0x233128..0x233160)."""
    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    mu.mem_map(0x233000, PAGE)
    mu.mem_write(0x233000, av[0x233000:0x234000])
    mu.reg_write(R.UC_ARM64_REG_W9, w)
    mu.reg_write(R.UC_ARM64_REG_W10, h)
    mu.reg_write(R.UC_ARM64_REG_W23, 0x21C001)
    mu.emu_start(0x233128, 0x233160, count=100)
    assert mu.reg_read(R.UC_ARM64_REG_PC) == 0x233160
    return mu.reg_read(R.UC_ARM64_REG_W8), mu.reg_read(R.UC_ARM64_REG_W9)


def emu_yc_unit_type_helper(av: bytes, w: int, h: int) -> tuple[int, int]:
    """Page 0x233000 site 3: full imola_dec_state::yc_unit_type helper (0x23349c..0x2334ec)."""
    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    mu.mem_map(0x233000, PAGE)
    mu.mem_write(0x233000, av[0x233000:0x234000])
    mu.mem_map(0x1000000, 0x60000)
    obj = 0x1000000
    sentinel = 0x233000
    mu.reg_write(R.UC_ARM64_REG_X0, obj)
    mu.reg_write(R.UC_ARM64_REG_W1, w)
    mu.reg_write(R.UC_ARM64_REG_W2, h)
    mu.reg_write(R.UC_ARM64_REG_LR, sentinel)
    mu.emu_start(0x23349C, sentinel, count=100)
    assert mu.reg_read(R.UC_ARM64_REG_PC) == sentinel
    pool_id = mu.reg_read(R.UC_ARM64_REG_W0)
    max_bufs = struct.unpack("<I", mu.mem_read(obj + 0x57244, 4))[0]
    return pool_id, max_bufs


def emu_live_yc_unit_type(av: bytes, w: int, h: int) -> tuple[int, int]:
    """Page 0x236000: imola_dec_state live yc_unit_type (0x236994..0x2369cc)."""
    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    mu.mem_map(0x236000, PAGE)
    mu.mem_write(0x236000, av[0x236000:0x237000])
    mu.reg_write(R.UC_ARM64_REG_W22, w)
    mu.reg_write(R.UC_ARM64_REG_W23, h)
    mu.reg_write(R.UC_ARM64_REG_W24, 0x21C001)
    mu.emu_start(0x236994, 0x2369CC, count=100)
    assert mu.reg_read(R.UC_ARM64_REG_PC) == 0x2369CC
    return mu.reg_read(R.UC_ARM64_REG_W8), mu.reg_read(R.UC_ARM64_REG_W9)


def emu_play_property_notify_yc_compress(av: bytes, w: int, h: int, bit_depth_flag: int) -> int:
    """Page 0x238000: imola_dec_state PLAY_PROPERTY_NOTIFY ycCompress (0x238734..0x2387b8)."""
    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    mu.mem_map(0x238000, PAGE)
    mu.mem_write(0x238000, av[0x238000:0x239000])
    mu.mem_map(0x22E000, PAGE)
    mu.mem_write(0x22E450, struct.pack("<I", 0xD65F03C0))  # ret (x23 already points to info struct)
    mu.mem_map(0x1000000, 0x4000)
    x23, x25 = 0x1000000, 0x1002000
    mu.mem_write(x23 + 0x48, struct.pack("<I", bit_depth_flag))
    mu.mem_write(x23 + 0x5C, struct.pack("<HH", w, h))
    mu.reg_write(R.UC_ARM64_REG_X23, x23)
    mu.reg_write(R.UC_ARM64_REG_X25, x25)
    mu.reg_write(R.UC_ARM64_REG_W0, 1)
    mu.emu_start(0x238734, 0x2387B8, count=200)
    assert mu.reg_read(R.UC_ARM64_REG_PC) == 0x2387B8
    return mu.mem_read(x25 + 0x28, 1)[0]


def emu_get_aspect_ratio_page(page_23a000: bytes, w: int, h: int) -> tuple[int, bool]:
    """Page 0x23a000: full ARM64 imola_dec_state::get_aspect_ratio (0x23aaa8..0x23abf4)."""
    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    for addr in (0x23A000, 0x277000, 0x434000, 0x437000, 0x1000000, 0x1010000):
        mu.mem_map(addr, PAGE)
    mu.mem_write(0x23A000, page_23a000)
    ret_insn = struct.pack("<I", 0xD65F03C0)
    mu.mem_write(0x277CDC, ret_insn)
    mu.mem_write(0x277D1C, ret_insn)
    mu.mem_write(0x1000000, struct.pack("<Q", 0x1000100))
    mu.mem_write(0x1000100, struct.pack("<I", 0x1234))

    logged = {"called": False}

    def on_log(uc, address, size, _):
        logged["called"] = True

    mu.hook_add(UC_HOOK_CODE, on_log, begin=0x277D1C, end=0x277D20)
    sentinel = 0x23A000
    mu.reg_write(R.UC_ARM64_REG_SP, 0x1010E00)
    mu.reg_write(R.UC_ARM64_REG_X0, 0x1000000)
    mu.reg_write(R.UC_ARM64_REG_W1, w)
    mu.reg_write(R.UC_ARM64_REG_W2, h)
    mu.reg_write(R.UC_ARM64_REG_LR, sentinel)
    mu.emu_start(0x23AAA8, sentinel, count=500)
    assert mu.reg_read(R.UC_ARM64_REG_PC) == sentinel
    return mu.reg_read(R.UC_ARM64_REG_W0) & 0xFF, logged["called"]


def emu_zv_cpapp_layout(
    cp_bytes: bytes,
    s16_json: dict | None,
    panel_w: int,
    panel_h: int,
    panel_code: int,
    pic_aspect: int,
    cinemascope: int = 0,
) -> tuple[int, tuple[int, int, int, int]]:
    """Execute real ARMv7-Thumb ZV-E1 cpapp-b.bin fit_mode (0x1f5c34) -> pic_ratio (0x1f5e5c)."""
    img = bytearray(cp_bytes)
    if s16_json is not None:
        for s in s16_json["sites"]:
            a = int(s["ram_address"], 16)
            assert img[a - CP_BASE : a - CP_BASE + 4] == bytes.fromhex(s["old"])
            img[a - CP_BASE : a - CP_BASE + 4] = bytes.fromhex(s["new"])
    mu = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    mu.mem_map(0x1F5000, 0x2000)
    mu.mem_write(0x1F5000, bytes(img[0x1F5000 - CP_BASE : 0x1F7000 - CP_BASE]))
    mu.mem_map(0x2000000, 0x10000)
    sentinel = 0x200F000
    mu.mem_write(sentinel, b"\x70\x47")

    # fit_mode(panel_code, pic_aspect)
    mu.reg_write(A.UC_ARM_REG_SP, 0x2004000)
    mu.reg_write(A.UC_ARM_REG_LR, sentinel | 1)
    mu.reg_write(A.UC_ARM_REG_R0, panel_code)
    mu.reg_write(A.UC_ARM_REG_R1, pic_aspect)
    mu.emu_start(0x1F5C34 | 1, sentinel, count=200)
    fit = mu.reg_read(A.UC_ARM_REG_R0)

    # pic_ratio(sender, panel_w|(panel_h<<16), panel_code, pic_aspect, fit, cinemascope, out_ptr)
    out_ptr = 0x2005000
    mu.mem_write(out_ptr, b"\xee" * 8)
    mu.mem_write(0x2004000, struct.pack("<III", fit, cinemascope, out_ptr))
    mu.reg_write(A.UC_ARM_REG_SP, 0x2004000)
    mu.reg_write(A.UC_ARM_REG_LR, sentinel | 1)
    mu.reg_write(A.UC_ARM_REG_R0, 0x2006000)
    mu.reg_write(A.UC_ARM_REG_R1, (panel_h << 16) | panel_w)
    mu.reg_write(A.UC_ARM_REG_R2, panel_code)
    mu.reg_write(A.UC_ARM_REG_R3, pic_aspect)
    mu.emu_start(0x1F5E5C | 1, sentinel, count=500)
    rect = struct.unpack("<HHHH", mu.mem_read(out_ptr, 8))
    return fit, rect


def parse_dmm_pools(data: bytes) -> dict[int, list[int]]:
    p = data.find(struct.pack("<II", 0x369, 0))
    assert p != -1
    start = p
    while start >= 16:
        mid, z, key, ff = struct.unpack_from("<4I", data, start - 16)
        if z == 0 and ff == 0xFFFFFFFF and mid < 0x4000 and key < 0x4000:
            start -= 16
        else:
            break
    end = p
    id_to_key = {}
    while end + 16 <= len(data):
        mid, z, key, ff = struct.unpack_from("<4I", data, end)
        if z == 0 and ff == 0xFFFFFFFF and mid < 0x4000 and key < 0x4000:
            id_to_key[mid] = key
            end += 16
        else:
            break
    out: dict[int, list[int]] = {}
    for mid, key in id_to_key.items():
        sizes = []
        for off in range(0x140, start - 20, 4):
            w0, w1, w2, w3, w4 = struct.unpack_from("<5I", data, off)
            if w0 == 0 and 1 <= w1 <= 32 and w2 == key and 0x100 <= w3 <= 0x40000000 and (w4 & 0xFFFF0000) == 0:
                sizes.append(w3)
        out[mid] = sizes
    return out


def sync_runs_for_page(events, va: int, offs: list[int]) -> list[int]:
    vas = [va + (o - (o & ~0xFFF)) for o in offs]
    pat = [("dc", v) for v in vas] + [("dsb",)] + [("ic", v) for v in vas] + [("dsb",), ("isb",)]
    return [i for i in range(len(events) - len(pat) + 1) if events[i : i + len(pat)] == pat]


def _resolve_fw_path(env_key: str, rel_variants: list[str]) -> Path | None:
    if os.environ.get(env_key):
        p = Path(os.environ[env_key])
        return p if p.is_file() else None
    roots = []
    if os.environ.get("ZV_FW_ROOT"):
        roots.append(Path(os.environ["ZV_FW_ROOT"]))
    roots.append(HERE.parents[2] / "work/extracted/zve1_202")
    for root in roots:
        for rel in rel_variants:
            p = root / rel
            if p.is_file():
                return p
    return None


def cases(ok):
    d = design()
    hdr = HELPER / "expected_ad_avdec32_zv_v2.h"
    code_pages = [int(p, 16) for p in d["code_pages"]]
    code = [(int(s["file_off"], 16), bytes.fromhex(s["old"]), bytes.fromhex(s["new"])) for s in d["code_sites"]]
    data = [(int(s["file_off"], 16), bytes.fromhex(s["old"]), bytes.fromhex(s["new"])) for s in d["data_sites"]]
    guards = [(int(g["file_off"], 16), bytes.fromhex(g["bytes"])) for g in d["data_guards"]]
    lib = {L: (HERE / f"libJit_zv_P{L}.so").read_bytes() for L in (29, 30)}
    code_offs = {o for o, _, _ in code}
    data_offs = {o for o, _, _ in data}

    av = bytes(build_synthetic_avcam(d, hdr))

    def put(blob: bytes, sites, which: int) -> bytes:
        b = bytearray(blob)
        for o, old, new in sites:
            b[o : o + 4] = new if which else old
        return bytes(b)

    av_all = put(put(av, code, 1), data, 1)
    av_pre_aspect = put(av, [(o, old, new) for o, old, new in code if (o & ~0xFFF) != 0x23A000], 1)

    def run(L: int, mem: bytes, **kw):
        r = MultiPagePRun(lib[L], mem, **kw).go()
        return r, bytes(r.writes.get(RESULT_PATH, b"")).decode("utf8", "replace")

    def stores(r):
        return [e for e in r.events if e[0] == "w"]

    def shape_ok(r):
        return (
            all(e[2] == 4 and not (e[1] & 3) and e[1] in (code_offs | data_offs) for e in stores(r))
            and set(r.code_vas.keys()) == set(code_pages)
            and all((r.code_vas[p] - (KVA + p)) % ALIGN == 0 for p in code_pages)
            and not r.pieces
            and not r.res_list
        )

    # 1. System-instruction allowlist
    kinds29 = sorted({k for _, k, _ in system_instructions(lib[29])})
    kinds30 = sorted({k for _, k, _ in system_instructions(lib[30])})
    ok(
        kinds29 == ["ctr", "dc", "dsb", "ic", "isb"] and kinds30 == kinds29,
        f"P29 and P30 contain only allowed system instructions ({', '.join(kinds29)})",
    )

    # 2. Stock -> P29 apply (PIPT and VIPT)
    r, t = run(29, av, ctr=PIPT)
    sw = stores(r)
    cw_idx = [i for i, e in enumerate(r.events) if e[0] == "w" and e[1] in code_offs]
    probes_ok = all(
        any(idx < cw_idx[0] for idx in sync_runs_for_page(r.events, r.code_vas[p], sorted(o for o in code_offs if (o & ~0xFFF) == p)))
        for p in code_pages
    )
    post_sync_ok = all(
        any(
            idx > max(i for i in cw_idx if (r.events[i][1] & ~0xFFF) == p)
            for idx in sync_runs_for_page(r.events, r.code_vas[p], sorted(o for o in code_offs if (o & ~0xFFF) == p))
        )
        for p in code_pages
    )
    ok(
        not r.bad
        and bytes(r.av) == av_all
        and "DONE: every site holds the target bytes (apply)" in t
        and "all 6 code pages + data guards match avdec32_zv_v2" in t
        and "probe passed on all 6 code pages" in t
        and len(sw) == 10
        and shape_ok(r)
        and probes_ok
        and post_sync_ok,
        "P29 on stock (PIPT): 10 code words (6 pages, 2 MB aligned) + 4 data guards checked, cache probes & syncs verified",
    )
    av_p29_out = bytes(r.av)

    r, t = run(29, av, ctr=VIPT)
    ok(
        not r.bad
        and bytes(r.av) == av_all
        and ": VIPT" in t
        and "DONE: every site holds the target bytes (apply)" in t
        and shape_ok(r),
        "P29 with CTR_EL0=0x84448004 (VIPT): applies cleanly",
    )

    for name, ctr in (("AIVIVT", AIVIVT), ("VPIPT", VPIPT)):
        r, t = run(29, av, ctr=ctr)
        ok(
            not r.bad and bytes(r.av) == av and not stores(r) and not r.devmem_opened and "unsupported icache" in t,
            f"P29 with CTR_EL0={name}: refused before opening /dev/mem",
        )

    # 3. Idempotency & partial-apply resumption
    r, t = run(29, av_all, ctr=VIPT)
    ok(
        not r.bad and bytes(r.av) == av_all and not stores(r) and "NOTHING TO DO" in t,
        "P29 re-run on already-patched av-cam.bin: NOTHING TO DO, 0 stores",
    )

    r, t = run(29, av_pre_aspect, ctr=VIPT)
    sw_up = [e[1] for e in stores(r)]
    ok(
        not r.bad
        and bytes(r.av) == av_all
        and sw_up == [0x23AAD8, 0x23AAE8, 0x23AAF4]
        and "DONE: every site holds the target bytes (apply)" in t,
        "P29 partial resume: writes only the 3 remaining 0x23a000 get_aspect_ratio words",
    )

    # 4. P30 put-back & idempotency
    r, t = run(30, av_all, ctr=VIPT)
    cw30 = [i for i, e in enumerate(r.events) if e[0] == "w" and e[1] in code_offs]
    post_sync30_ok = all(
        any(
            idx > max(i for i in cw30 if (r.events[i][1] & ~0xFFF) == p)
            for idx in sync_runs_for_page(r.events, r.code_vas[p], sorted(o for o in code_offs if (o & ~0xFFF) == p))
        )
        for p in code_pages
    )
    ok(
        not r.bad
        and bytes(r.av) == av
        and "DONE: every site holds the target bytes (put back)" in t
        and len(stores(r)) == 10
        and shape_ok(r)
        and post_sync30_ok,
        "P30 put-back: restores all 10 code words across 6 pages to exact stock byte-for-byte with cache syncs",
    )

    r, t = run(30, av, ctr=VIPT)
    ok(
        not r.bad and bytes(r.av) == av and not stores(r) and "NOTHING TO DO" in t,
        "P30 on stock: NOTHING TO DO, 0 stores",
    )

    # 5. Guard & site refusals (0 stores)
    for p in code_pages:
        bad = bytearray(av)
        bad[p] ^= 1
        r, t = run(29, bytes(bad), ctr=VIPT)
        ok(
            not r.bad
            and bytes(r.av) == bytes(bad)
            and not stores(r)
            and "is not as in the file" in t
            and not r.pieces
            and not r.res_list,
            f"P29 refuses 1-bit flip on code page {p:#x} (0 stores)",
        )

    bad = bytearray(av)
    bad[0x23AAD8:0x23AADC] = b"\x1f\x20\x03\xd5"
    r, t = run(29, bytes(bad), ctr=VIPT)
    ok(
        not r.bad and bytes(r.av) == bytes(bad) and not stores(r) and "holds neither set of bytes" in t,
        "P29 refuses unexpected instruction at 0x23aad8 (0 stores)",
    )

    for g_off, _ in guards:
        bad = bytearray(av)
        bad[g_off] ^= 1
        r, t = run(29, bytes(bad), ctr=VIPT)
        ok(
            not r.bad and bytes(r.av) == bytes(bad) and not stores(r) and "guard mismatch" in t,
            f"P29 refuses corrupted data guard at {g_off:#x} (0 stores)",
        )

    # 6. Stale kernel view write failure -> full rollback to exact stock
    r, t = run(29, av, ctr=VIPT, stale=[0x23AAF4])
    ok(
        not r.bad
        and bytes(r.av) == av
        and "NOT DONE: a write failed; every touched site was put back" in t
        and not r.pieces
        and not r.res_list,
        "P29 stale kernel view at 0x23aaf4: rolls back all touched sites across all 6 pages to exact stock",
    )

    # 7. Direct Unicorn ARM64 execution of ALL 6 patched av-cam.bin pages (stock vs compiled-ELF P29 output)
    # Page 1 (0x1c4000): vdt_flow_pcie_read_image
    pcie_cases = [
        (3840, 2560, 0x489, 0x488),
        (3840, 2160, 0x488, 0x488),
        (4096, 2160, 0x488, 0x488),
        (1920, 1080, 0x487, 0x487),
        (7680, 4320, 0x489, 0x489),
    ]
    for w, h, exp_s, exp_p in pcie_cases:
        gs, gp = emu_pcie_read_image_pool(av, w, h), emu_pcie_read_image_pool(av_p29_out, w, h)
        ok(
            gs == exp_s and gp == exp_p,
            f"[0x1c4264] vdt_flow_pcie_read_image({w}x{h}): stock {gs:#x} -> P29 {gp:#x}",
        )

    # Page 2 (0x215000): imola_common_api_dec_handler OutputFormat
    ofmt_cases = [
        (3840, 2560, 1, 14, 13),  # 10-bit 3:2 -> 5/4 EBC (13)
        (3840, 2560, 0, 10, 10),  # 8-bit untouched
        (3840, 2160, 1, 14, 13),  # 10-bit 16:9 4K -> 5/4 EBC (13)
        (3840, 2160, 0, 10, 10),  # 8-bit 16:9 4K untouched
        (1920, 1080, 1, 14, 13),  # 10-bit FHD -> 5/4 EBC (13)
        (1920, 1080, 0, 10, 10),  # 8-bit FHD untouched
        (7680, 4320, 1, 13, 13),  # 8K already 13
    ]
    for w, h, bd, exp_s, exp_p in ofmt_cases:
        gs, gp = emu_output_format(av, w, h, bd), emu_output_format(av_p29_out, w, h, bd)
        ok(
            gs == exp_s and gp == exp_p,
            f"[0x2153a0] OutputFormat({w}x{h}, {'10b' if bd else '8b'}): stock {gs} -> P29 {gp}",
        )

    # Page 3 (0x233000) & Page 4 (0x236000): all 4 imola_dec_state YC pool cutoffs
    yc_cases = [
        (3840, 2560, (0x498, 8), (0x369, 15)),
        (3840, 2160, (0x369, 15), (0x369, 15)),
        (4096, 2160, (0x369, 15), (0x369, 15)),
        (1920, 1080, (0x36A, 20), (0x36A, 20)),
        (7680, 4320, (0x498, 8), (0x498, 8)),
    ]
    for tag, fn in [
        ("[0x23307c] extent_query", emu_extent_query),
        ("[0x233140] extent_log", emu_extent_log),
        ("[0x2334c8] yc_unit_type_helper", emu_yc_unit_type_helper),
        ("[0x2369ac] live_yc_unit_type", emu_live_yc_unit_type),
    ]:
        all_match = True
        detail = []
        for w, h, exp_s, exp_p in yc_cases:
            gs, gp = fn(av, w, h), fn(av_p29_out, w, h)
            if gs != exp_s or gp != exp_p:
                all_match = False
                detail.append(f"{w}x{h}: got {gs}->{gp}, want {exp_s}->{exp_p}")
        ok(
            all_match,
            f"{tag}: all 5 resolutions match (3840x2560 0x498/8 -> 0x369/15; 16:9/FHD/8K preserved)"
            + (f" DIFF: {detail}" if detail else ""),
        )

    # Page 5 (0x238000): PLAY_PROPERTY_NOTIFY ycCompress
    ycc_cases = [
        (3840, 2560, 1, 6, 5),
        (3840, 2560, 0, 6, 6),
        (3840, 2160, 1, 6, 5),
        (3840, 2160, 0, 6, 6),
        (1920, 1080, 1, 6, 5),
        (1920, 1080, 0, 6, 6),
        (7680, 4320, 1, 5, 5),
    ]
    for w, h, bd, exp_s, exp_p in ycc_cases:
        gs = emu_play_property_notify_yc_compress(av, w, h, bd)
        gp = emu_play_property_notify_yc_compress(av_p29_out, w, h, bd)
        ok(
            gs == exp_s and gp == exp_p,
            f"[0x238754] PLAY_PROPERTY_NOTIFY ycCompress({w}x{h}, {'10b' if bd else '8b'}): stock {gs} -> P29 {gp}",
        )

    # Page 6 (0x23a000): get_aspect_ratio (0x23aaa8)
    stock_23a = av[0x23A000:0x23B000]
    patched_23a = av_p29_out[0x23A000:0x23B000]
    aspect_cases = [
        (3840, 2560, (6, True), (1, False)),
        (3840, 2160, (2, False), (2, False)),
        (4096, 2160, (5, False), (5, False)),
        (1920, 1080, (2, False), (2, False)),
        (1440, 1080, (2, False), (2, False)),
        (2048, 1080, (5, False), (5, False)),
        (1280, 720, (2, False), (2, False)),
        (640, 480, (0, False), (0, False)),
        (7680, 4320, (2, False), (6, True)),
    ]
    for w, h, exp_s, exp_p in aspect_cases:
        gs = emu_get_aspect_ratio_page(stock_23a, w, h)
        gp = emu_get_aspect_ratio_page(patched_23a, w, h)
        ok(
            gs == exp_s and gp == exp_p,
            f"[0x23a000] get_aspect_ratio({w}x{h}): stock {gs} -> avdec32_zv_v2 {gp}",
        )

    # Intermediate single-store safety on page 0x23a000
    sites_23a = [(o, n) for o, _, n in code if (o & ~0xFFF) == 0x23A000]
    exp_apply = [(6, True), (6, True), (2, False), (1, False)]
    inter_ok = True
    for k in range(4):
        pg = bytearray(stock_23a)
        for o, n in sites_23a[:k]:
            pg[o - 0x23A000 : o - 0x23A000 + 4] = n
        if emu_get_aspect_ratio_page(bytes(pg), 3840, 2560) != exp_apply[k]:
            inter_ok = False
        if emu_get_aspect_ratio_page(bytes(pg), 3840, 2160) != (2, False):
            inter_ok = False
    ok(inter_ok, "[0x23a000] get_aspect_ratio single-store intermediate states safe for 3840x2560 and 3840x2160")

    # 8. Optional real firmware checks if ZV-E1 2.02 firmware is unpacked locally
    av_path = _resolve_fw_path(
        "ZV_AVCAM_PATH",
        [
            "0700_part_image/dev/nflasha3/av-cam.bin",
            "0700_part_image/dev/nflasha3_unpacked/av-cam.bin",
        ],
    )
    cp_path = _resolve_fw_path(
        "ZV_CPAPP_PATH",
        [
            "0700_part_image/dev/nflasha8/cpapp-b.bin",
            "0700_part_image/dev/nflasha8_unpacked/cpapp-b.bin",
        ],
    )
    main_dmm_path = _resolve_fw_path("ZV_MAIN_DMM_PATH", ["0800_appli/setting/DmmCfg.bin"])
    cp_dmm_path = _resolve_fw_path(
        "ZV_CP_DMM_PATH",
        [
            "0700_part_image/dev/nflasha8/DmmCfg.bin",
            "0700_part_image/dev/nflasha8_unpacked/DmmCfg.bin",
        ],
    )

    if av_path:
        av_real = av_path.read_bytes()
        ok(
            hashlib.sha256(av_real).hexdigest() == d["artifact_sha256"],
            "real ZV-E1 2.02 av-cam.bin SHA-256 matches avdec32_zv_v2.json",
        )
        ok(
            all(av_real[p : p + PAGE] == av[p : p + PAGE] for p in code_pages),
            "all 6 embedded header code pages match real av-cam.bin byte-for-byte",
        )
        ok(
            all(av_real[o : o + len(b)] == b for o, b in guards) and av_real[0xBEE2D8:0xBEE2DC] == bytes.fromhex("0a1ee010"),
            "all 4 data guards match real av-cam.bin (row 0 at 0xbee2d8 is already 7690x4320)",
        )
        stock_8k_alloc = (
            av_real[0x213B88:0x213B8C] == bytes.fromhex("828f8052")
            and av_real[0x213B94:0x213B98] == bytes.fromhex("948f8052")
            and av_real[0x213C04:0x213C08] == bytes.fromhex("c28f8052")
            and av_real[0x213C10:0x213C14] == bytes.fromhex("d58f8052")
        )
        ok(stock_8k_alloc, "stock ZV-E1 2.02 already uses 0x47c/0x47e (8K decode/ES pools) at 0x213b88..0x213c10")
        ok(
            av_real[0x322490:0x3224B0] == struct.pack("<8I", 10, 5, 4, 5, 4, 5, 6, 8),
            "stock ZV-E1 ycCompress table at 0x322490 natively maps ycCompress=5 -> 5/4",
        )

    if main_dmm_path and cp_dmm_path:
        main_pools = parse_dmm_pools(main_dmm_path.read_bytes())
        cp_pools = parse_dmm_pools(cp_dmm_path.read_bytes())
        ebc_54_bytes = 3840 * 2560 * 5 // 4  # 12,288,000 B
        ebc_64_bytes = 3840 * 2560 * 6 // 4  # 14,745,600 B
        ok(
            main_pools[0x47C] == [536182784] and main_pools[0x47E] == [135036928],
            "ZV-E1 Main DmmCfg: 0x47c = 1 x 536.18 MB, 0x47e = 1 x 135.04 MB",
        )
        ok(
            main_pools[0x369] == [13271040] * 4
            and cp_pools[0x369] == [13271040] * 8
            and main_pools[0x488] == [13271040] * 4
            and main_pools[0x489] == [30824400] * 1
            and ebc_54_bytes <= 13271040 < ebc_64_bytes,
            f"ZV-E1 DmmCfg YC pools: 0x369 = 12x13.27MB (4M+8CP), 0x488 = 4x13.27MB; 5/4 EBC ({ebc_54_bytes:,} B) fits, 6/4 ({ebc_64_bytes:,} B) overflows",
        )

    if cp_path:
        cp_real = cp_path.read_bytes()
        s16_path = DESIGNS / "lcdfill_zv_v2.json"
        s16 = json.loads(s16_path.read_text(encoding="utf8")) if s16_path.is_file() else None
        ok(
            emu_zv_cpapp_layout(cp_real, None, 1920, 1080, 2, 6) == (0, (0, 0, 1920, 1080)),
            "cpapp-b stock bug reproduced: aspect=6 on 16:9 HDMI stretches 3:2 full-panel (0, 0, 1920, 1080)",
        )
        for tag, s16_cfg in [("stock cpapp-b", None)] + ([("S16 lcdfill applied", s16)] if s16 else []):
            ok(
                emu_zv_cpapp_layout(cp_real, s16_cfg, 720, 480, 1, 1) == (0, (0, 0, 720, 480)),
                f"ZV-E1 3:2 LCD 720x480 aspect=1 ({tag}): exact 3:2 fill (0, 0, 720, 480)",
            )
            ok(
                emu_zv_cpapp_layout(cp_real, s16_cfg, 1024, 680, 1, 1) == (0, (0, 0, 1024, 680)),
                f"ZV-E1 3:2 LCD 1024x680 aspect=1 ({tag}): exact 3:2 fill (0, 0, 1024, 680)",
            )
            ok(
                emu_zv_cpapp_layout(cp_real, s16_cfg, 1920, 1080, 2, 1) == (2, (150, 0, 1620, 1080)),
                f"ZV-E1 16:9 HDMI 1920x1080 aspect=1 ({tag}): exact 3:2 pillarbox (150, 0, 1620, 1080)",
            )
            ok(
                emu_zv_cpapp_layout(cp_real, s16_cfg, 800, 600, 0, 1) == (3, (0, 33, 800, 534)),
                f"ZV-E1 4:3 panel 800x600 aspect=1 ({tag}): exact 3:2 letterbox (0, 33, 800, 534)",
            )
        ok(
            emu_zv_cpapp_layout(cp_real, None, 720, 480, 1, 2) == (3, (0, 38, 720, 404)),
            "ZV-E1 3:2 LCD 720x480 stock 16:9 clip (aspect=2, stock cpapp-b): exact 16:9 letterbox (0, 38, 720, 404)",
        )
        ok(
            emu_zv_cpapp_layout(cp_real, None, 1920, 1080, 2, 2) == (0, (0, 0, 1920, 1080)),
            "ZV-E1 16:9 HDMI 1920x1080 stock 16:9 clip (aspect=2): exact 16:9 fill (0, 0, 1920, 1080)",
        )


def main() -> int:
    fail = []
    passed = 0

    def ok(cond: bool, text: str):
        nonlocal passed
        print(("PASS  " if cond else "FAIL  ") + text)
        if cond:
            passed += 1
        else:
            fail.append(text)

    cases(ok)
    print(f"\nSUMMARY: {passed} passed, {len(fail)} failed — {'ALL PASS' if not fail else 'FAILED'}")
    return 1 if fail else 0


if __name__ == "__main__":
    sys.exit(main())
