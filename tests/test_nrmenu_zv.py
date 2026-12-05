"""Offline AArch64 Unicorn emulation and consistency tests for nrmenu_zv_v1 (n36/n37/n38)."""
from __future__ import annotations

import hashlib
import io
import json
import re
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from elftools.elf.elffile import ELFFile
from unicorn import UC_ARCH_ARM64, UC_HOOK_CODE, UC_HOOK_INTR, UC_MODE_ARM, Uc
from unicorn.arm64_const import (
    UC_ARM64_REG_CPACR_EL1,
    UC_ARM64_REG_LR,
    UC_ARM64_REG_PC,
    UC_ARM64_REG_SP,
    UC_ARM64_REG_W0,
    UC_ARM64_REG_W1,
    UC_ARM64_REG_W2,
    UC_ARM64_REG_W3,
    UC_ARM64_REG_X0,
    UC_ARM64_REG_X1,
    UC_ARM64_REG_X2,
    UC_ARM64_REG_X3,
    UC_ARM64_REG_X4,
    UC_ARM64_REG_X5,
    UC_ARM64_REG_X8,
)

ROOT = Path(__file__).resolve().parents[1]
CT6 = ROOT / "windows/tools/camera_tests/CT6_memory_read_check"
sys.path.insert(0, str(CT6))
import zv_apply  # noqa: E402
import ct1_common as c  # noqa: E402
import zv_run  # noqa: E402

DESIGN = ROOT / "windows/tools/modding/designs/nrmenu_zv_v1.json"
DSQ_DESIGN = ROOT / "windows/tools/modding/designs/dsqmenu_zv_v1.json"
HEADER = CT6 / "helper/expected_pb_nrmenu_zv_v1.h"

RW_DELTA = 0x10000
LINE_NRV = 0x019967C0
LINE_NRS = 0x02040940

# Verified ZV-E1 2.02 playback resolution helpers (appFw.so 0x2518808..0x2518850 & 0x2d0f19c..0x2d0f1ec)
STOCK_IS4K_BASE = 0x2518808
STOCK_IS4K_HEX = (
    "1fdc0171e0c79f1ac0035fd600e001511fdc1f71e0879f1ac0035fd6"
    "1fc02171e0179f1ac0035fd600c42151e10982521f00016be0879f1ac0035fd6"
    "011883521f00016be0d79f1a"
)
STOCK_CLASSIFY_BASE = 0x2D0F19C
STOCK_CLASSIFY_HEX = (
    "60008052420200343ffc1d71e38680524080437a00008052a90100545fbc2171"
    "e3df81522080437a20008052090100545fc0217100e081522000407ae0079f1a"
    "00080011c0035fd660008052c0035fd6"
)


def _align_up(val: int, align: int = 0x1000) -> int:
    return (val + align - 1) & ~(align - 1)


def _align_dn(val: int, align: int = 0x1000) -> int:
    return val & ~(align - 1)


def _build_mem_image(design: dict) -> tuple[bytearray, bytearray, dict[int, int]]:
    """Build sparse appFw seg0 (0x0..0x3b20000) and seg1 (0x54b0000..0x5520000) buffers."""
    seg0_base, seg0_size = 0x0, 0x3B20000
    seg1_base, seg1_size = 0x54B0000, 0x70000
    seg0 = bytearray(seg0_size)
    seg1 = bytearray(seg1_size)

    def wr(va: int, data: bytes) -> None:
        if va < seg0_size:
            seg0[va:va + len(data)] = data
        else:
            off = va - seg1_base
            assert 0 <= off and off + len(data) <= seg1_size, hex(va)
            seg1[off:off + len(data)] = data

    for g in design["s0_guards"]:
        wr(int(g["va"], 16), bytes.fromhex(g["bytes"]))
    for p in design["s0_patches"]:
        wr(int(p["va"], 16), bytes.fromhex(p["old"]))
    for g in design["ds_guards"]:
        wr(int(g["va"], 16), bytes.fromhex(g["bytes"]))
    for p in design["ds_patches"]:
        wr(int(p["va"], 16), bytes.fromhex(p["old"]))
    for lb in design["label_slots"]:
        wr(int(lb["va"], 16), bytes.fromhex(lb["old"]))
    # Pointer slots hold virtual targets relative to appFw load base (added when mapped)
    ptr_targets = {int(ptr["va"], 16): int(ptr["old_target"], 16) for ptr in design["pointers"]}
    return seg0, seg1, ptr_targets


def _run_pb_elf(lib_path: Path, seg0: bytearray, seg1: bytearray, ptr_targets: dict[int, int],
                tree_vals: dict[int, int], extra_maps: dict[int, bytes] | None = None) -> tuple[str, int]:
    """Load an ARM64 shared library under Unicorn, invoke .init_array, and capture stdout + rc."""
    raw = lib_path.read_bytes()
    ef = ELFFile(io.BytesIO(raw))

    uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    uc.reg_write(UC_ARM64_REG_CPACR_EL1, 3 << 20)

    lib_base = 0x40000000
    app_base = 0x10000000
    seg1_va = app_base + 0x54B0000
    seg1_size = len(seg1)

    max_v = max(s["p_vaddr"] + s["p_memsz"] for s in ef.iter_segments() if s["p_type"] == "PT_LOAD")
    uc.mem_map(lib_base, _align_up(max_v + 0x10000))
    for s in ef.iter_segments():
        if s["p_type"] == "PT_LOAD":
            uc.mem_write(lib_base + s["p_vaddr"], s.data())

    # Apply R_AARCH64_RELATIVE (1027) relocations in the helper .so
    rela = ef.get_section_by_name(".rela.dyn")
    if rela is not None:
        for rel in rela.iter_relocations():
            if rel["r_info_type"] == 1027:
                uc.mem_write(lib_base + rel["r_offset"], struct.pack("<Q", lib_base + rel["r_addend"]))

    # Map appFw seg0 (sparse mapped pages via 0x0..0x3b20000 backing + 64KB chunk or exact regions)
    uc.mem_map(app_base, _align_up(len(seg0)))
    uc.mem_write(app_base, bytes(seg0))
    uc.mem_map(seg1_va, _align_up(seg1_size))
    uc.mem_write(seg1_va, bytes(seg1))
    for va, tgt in ptr_targets.items():
        # ptr_targets stores current resolved address relative to 0 (or already updated block addr if >= lib/mmap)
        val = (app_base + tgt) if tgt < 0x10000000 else tgt
        uc.mem_write(app_base + va, struct.pack("<Q", val))

    # Map red-black tree nodes for event_container (0x75ca3d8)
    tree_base = 0x60000000
    uc.mem_map(app_base + 0x75CA000, 0x2000)
    uc.mem_map(tree_base, 0x2000)
    node_addrs = {0x2160070: tree_base + 0x100, 0x2160071: tree_base + 0x200}
    uc.mem_write(app_base + 0x75CA3D8 + 0x10, struct.pack("<Q", node_addrs[0x2160070]))
    # Node 0x2160070 (left=0, right=0x2160071)
    uc.mem_write(node_addrs[0x2160070] + 0x10, struct.pack("<QQII", 0, node_addrs[0x2160071], 0x2160070, tree_vals[0x2160070]))
    # Node 0x2160071 (left=0, right=0)
    uc.mem_write(node_addrs[0x2160071] + 0x10, struct.pack("<QQII", 0, 0, 0x2160071, tree_vals[0x2160071]))

    # Track anonymous mmaps for pb_make_block + data page (and restore any prior maps)
    new_mmaps: list[tuple[int, int]] = []
    if extra_maps:
        for addr, blob in extra_maps.items():
            uc.mem_map(addr, len(blob))
            uc.mem_write(addr, blob)
            new_mmaps.append((addr, len(blob)))
    mmap_next = [max([0x70000000] + [a + len(b) + 0x1000 for a, b in (extra_maps or {}).items()])]
    mapped_regions: list[tuple[int, int]] = [
        (app_base, app_base + len(seg0)),
        (seg1_va, seg1_va + seg1_size),
        (tree_base, tree_base + 0x2000),
    ]

    maps_text = (
        f"{app_base:x}-{app_base + 0x4afa87d:x} r-xp 00000000 00:00 0 /usr/lib/appFw.so\n"
        f"{app_base + 0x54b0000:x}-{app_base + 0x5520000:x} rw-p 054a0000 00:00 0 /usr/lib/appFw.so\n"
    ).encode("ascii")

    fds: dict[int, dict] = {}
    next_fd = [10]
    out_chunks: list[bytes] = []
    halt_addr = 0x50000000
    uc.mem_map(halt_addr, 0x1000)

    stack_base = 0x51000000
    uc.mem_map(stack_base, 0x20000)
    uc.reg_write(UC_ARM64_REG_SP, stack_base + 0x1F000)

    # Read-only pread64/pwrite64 simulation across Unicorn mapped memory
    def _rd_va(addr: int, size: int) -> bytes:
        return bytes(uc.mem_read(addr, size))

    def _wr_va(addr: int, data: bytes) -> None:
        uc.mem_write(addr, data)

    def _hook_intr(uc_, intno, _):
        if intno != 2:
            return
        nr = uc_.reg_read(UC_ARM64_REG_X8)
        x0 = uc_.reg_read(UC_ARM64_REG_X0)
        x1 = uc_.reg_read(UC_ARM64_REG_X1)
        x2 = uc_.reg_read(UC_ARM64_REG_X2)
        x3 = uc_.reg_read(UC_ARM64_REG_X3)
        x4 = uc_.reg_read(UC_ARM64_REG_X4)

        if nr == 56:  # openat(dirfd, path, flags, mode)
            raw_p = bytearray()
            while True:
                b = bytes(uc_.mem_read(x1 + len(raw_p), 1))
                if b == b"\x00" or len(raw_p) > 256:
                    break
                raw_p.extend(b)
            path = raw_p.decode("latin1")
            if path in ("/proc/self/maps", "/proc/self/mem") or path.endswith("readcheck_result.txt"):
                fd = next_fd[0]
                next_fd[0] += 1
                fds[fd] = {"path": path, "pos": 0, "flags": x2}
                uc_.reg_write(UC_ARM64_REG_X0, fd)
            else:
                uc_.reg_write(UC_ARM64_REG_X0, (-2) & 0xFFFFFFFFFFFFFFFF)
        elif nr == 57:  # close(fd)
            fds.pop(x0, None)
            uc_.reg_write(UC_ARM64_REG_X0, 0)
        elif nr == 63:  # read(fd, buf, count)
            info = fds.get(x0)
            if info and info["path"] == "/proc/self/maps":
                pos = info["pos"]
                chunk = maps_text[pos:pos + x2]
                uc_.mem_write(x1, chunk)
                info["pos"] += len(chunk)
                uc_.reg_write(UC_ARM64_REG_X0, len(chunk))
            else:
                uc_.reg_write(UC_ARM64_REG_X0, 0)
        elif nr == 64:  # write(fd, buf, count)
            data = bytes(uc_.mem_read(x1, x2))
            if x0 in (1, 2):
                out_chunks.append(data)
            elif x0 in fds and fds[x0]["path"].endswith("readcheck_result.txt"):
                out_chunks.append(data)
            uc_.reg_write(UC_ARM64_REG_X0, x2)
        elif nr == 67:  # pread64(fd, buf, count, offset)
            if x0 in fds and fds[x0]["path"] == "/proc/self/mem":
                try:
                    data = _rd_va(x3, x2)
                    uc_.mem_write(x1, data)
                    uc_.reg_write(UC_ARM64_REG_X0, len(data))
                except Exception:
                    uc_.reg_write(UC_ARM64_REG_X0, (-14) & 0xFFFFFFFFFFFFFFFF)
            else:
                uc_.reg_write(UC_ARM64_REG_X0, (-9) & 0xFFFFFFFFFFFFFFFF)
        elif nr == 68:  # pwrite64(fd, buf, count, offset)
            if x0 in fds and fds[x0]["path"] == "/proc/self/mem" and (fds[x0]["flags"] & 3) != 0:
                try:
                    data = bytes(uc_.mem_read(x1, x2))
                    _wr_va(x3, data)
                    uc_.reg_write(UC_ARM64_REG_X0, len(data))
                except Exception:
                    uc_.reg_write(UC_ARM64_REG_X0, (-14) & 0xFFFFFFFFFFFFFFFF)
            else:
                uc_.reg_write(UC_ARM64_REG_X0, (-1) & 0xFFFFFFFFFFFFFFFF)
        elif nr == 222:  # mmap(addr, len, prot, flags, fd, off)
            size = _align_up(x1 or 0x1000)
            addr = mmap_next[0]
            mmap_next[0] += size + 0x1000
            uc_.mem_map(addr, size)
            mapped_regions.append((addr, addr + size))
            new_mmaps.append((addr, size))
            uc_.reg_write(UC_ARM64_REG_X0, addr)
        elif nr == 215:  # munmap
            uc_.reg_write(UC_ARM64_REG_X0, 0)
        elif nr in (48, 83, 175, 178):  # faccessat / mkdirat / geteuid / gettid
            uc_.reg_write(UC_ARM64_REG_X0, 0 if nr == 175 else 1000 if nr == 178 else (-2 & 0xFFFFFFFFFFFFFFFF))
        elif nr in (93, 94):  # exit / exit_group
            uc_.emu_stop()
        else:
            uc_.reg_write(UC_ARM64_REG_X0, (-38) & 0xFFFFFFFFFFFFFFFF)

    uc.hook_add(UC_HOOK_INTR, _hook_intr)

    # Locate relocated .init_array function pointer (populated by R_AARCH64_RELATIVE above)
    init_arr = ef.get_section_by_name(".init_array")
    assert init_arr is not None
    (init_fn,) = struct.unpack("<Q", uc.mem_read(lib_base + init_arr["sh_addr"], 8))
    assert init_fn >= lib_base, hex(init_fn)
    uc.reg_write(UC_ARM64_REG_LR, halt_addr)
    uc.emu_start(init_fn, halt_addr, count=10_000_000)

    # Read back mutated buffers + pointer targets
    seg0[:] = bytes(uc.mem_read(app_base, len(seg0)))
    seg1[:] = bytes(uc.mem_read(seg1_va, seg1_size))
    for va in list(ptr_targets):
        (val,) = struct.unpack("<Q", uc.mem_read(app_base + va, 8))
        ptr_targets[va] = (val - app_base) if app_base <= val < app_base + 0x10000000 else val
    for k in (0x2160070, 0x2160071):
        (tree_vals[k],) = struct.unpack("<I", uc.mem_read(node_addrs[k] + 0x24, 4))
    if extra_maps is not None:
        for addr, sz in new_mmaps:
            extra_maps[addr] = bytes(uc.mem_read(addr, sz))

    return b"".join(out_chunks).decode("utf8", "replace"), 0


class NrMenuDesignAndWiringTest(unittest.TestCase):
    def test_libraries_are_present_and_pinned(self):
        for step in ("n36", "n37", "n38"):
            name, sha, _ = zv_run.WRITE_STEPS[step]
            self.assertEqual(c.sha256((zv_run.S3 / name).read_bytes()), sha, step)
        self.assertEqual(len(set(zv_run.LEVELS.values())), len(zv_run.LEVELS))
        self.assertEqual(zv_run.LEVELS["n36"], 4036)

    def test_design_header_sync_and_no_forbidden_refs(self):
        design = json.loads(DESIGN.read_text(encoding="utf8"))
        text = HEADER.read_text(encoding="utf8")
        self.assertIn('#define PB_DESIGN "nrmenu_zv_v1"', text)
        self.assertFalse(design["persistent_writes"])
        block = bytes.fromhex(design["block"]["image"])
        self.assertEqual(hashlib.sha256(block).hexdigest(), design["block"]["sha256"])
        body = re.search(r"pb_block\[PB_BLOCK_BYTES\] = \{(.*?)\n\};", text, re.S).group(1)
        self.assertEqual(bytes(int(x, 16) for x in re.findall(r"0x([0-9a-f]{2})", body)), block)
        for addr in (0x01D4E804, 0x01D61B60):
            self.assertNotIn(addr.to_bytes(4, "little"), block, hex(addr))
        for bad_s in (b"/dev/pcidma", b"/setting/mode", b"ld.so.preload"):
            self.assertNotIn(bad_s, block, bad_s)

    def test_disjoint_from_dsqmenu(self):
        nr = json.loads(DESIGN.read_text(encoding="utf8"))
        dsq = json.loads(DSQ_DESIGN.read_text(encoding="utf8"))
        dsq_ranges = []
        for k in ("patches", "label_slots"):
            for it in dsq.get(k, []):
                off = int(it["file_off"], 16)
                ln = len(bytes.fromhex(it["old"])) if isinstance(it["old"], str) else int(it.get("length", 4))
                dsq_ranges.append((off, off + ln, it.get("va")))
        for ptr in dsq.get("pointers", []):
            off = int(ptr["file_off"], 16)
            dsq_ranges.append((off, off + 8, ptr.get("va")))
        ours = []
        for k in ("s0_patches", "ds_patches"):
            for it in nr[k]:
                off = int(it["file_off"], 16)
                ours.append((off, off + len(bytes.fromhex(it["old"])), it["va"]))
        for it in nr["label_slots"]:
            off = int(it["file_off"], 16)
            ours.append((off, off + 4, it["va"]))
        for ptr in nr["pointers"]:
            off = int(ptr["file_off"], 16)
            ours.append((off, off + 8, ptr["va"]))
        for os_, oe, ova in ours:
            for ds, de, dva in dsq_ranges:
                self.assertFalse(os_ < de and ds < oe, f"{ova} overlaps {dva}")
        dsq_trees = {(t["container"], t["key"]) for t in dsq.get("trees", [])}
        for t in nr["trees"]:
            self.assertNotIn((t["container"], t["key"]), dsq_trees)

    def test_zv_apply_plans_launchers_and_ui(self):
        self.assertEqual(zv_apply.STEPS["nrmenu-check"], ("n36",))
        self.assertEqual(zv_apply.STEPS["nrmenu"], ("n36", "n37"))
        self.assertEqual(zv_apply.STEPS["nrmenu-putback"], ("n38",))
        self.assertEqual(zv_apply.plan_for(zv_apply.STEPS["nrmenu"], True), ("n36", "n37"))
        self.assertEqual(zv_apply.plan_for(zv_apply.STEPS["apply"] + ("n36", "n37"), True)[0], "check")
        for name in ("nrmenu_apply", "nrmenu_putback"):
            self.assertTrue((ROOT / "macos" / f"{name}.command").is_file(), name)
            self.assertTrue((ROOT / "windows" / f"{name}.cmd").is_file(), name)
        ui = json.loads((ROOT / "desktop/kit_options.json").read_text(encoding="utf8"))
        self.assertIn(("nrmenu",), [tuple(a["args"]) for a in ui["actions"]])
        self.assertIn(("nrmenu-putback",), [tuple(a["args"]) for a in ui["actions"]])
        self.assertIn(("--nr-menu",), [tuple(b["args"]) for b in ui["boxes"]])
        self.assertIn("--nr-menu", ui["extra"])
        r = subprocess.run([sys.executable, "-I", "-B", str(CT6 / "zv_apply.py"), "nrmenu", "--selftest"],
                           capture_output=True, text=True, check=False)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        for cli in (["nrmenu-check", "--dry-run"], ["nrmenu-putback", "--dry-run"], ["apply", "--nr-menu", "--dry-run"], ["putback", "--nr-menu", "--dry-run"]):
            dr = subprocess.run([sys.executable, "-I", "-B", str(CT6 / "zv_apply.py"), *cli],
                                capture_output=True, text=True, check=False)
            self.assertEqual(dr.returncode, 0, dr.stdout + dr.stderr)


class NrMenuBlockAndHelperEmulationTest(unittest.TestCase):
    def _emulate_block(self) -> None:
        design = json.loads(DESIGN.read_text(encoding="utf8"))
        blob = bytes.fromhex(design["block"]["image"])
        entries = {k: int(v, 16) for k, v in design["block"]["entries"].items()}

        uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
        uc.reg_write(UC_ARM64_REG_CPACR_EL1, 3 << 20)

        code_base = 0x20000000
        data_base = 0x20020000
        app_base = 0x10000000
        libobj_base = 0x30000000
        stubs_base = 0x21000000
        stack_base = 0x22000000
        halt_addr = 0x23000000
        dmm_phys = 0x410000000

        for addr, sz in ((code_base, 0x10000), (data_base, 0x2000), (stubs_base, 0x4000),
                         (stack_base, 0x10000), (halt_addr, 0x1000), (libobj_base, 0x300000)):
            uc.mem_map(addr, sz)
        # Map sparse appFw region for system_mode, dlsym, and label rows/leaf
        uc.mem_map(app_base + 0x17DD000, 0x3000)
        uc.mem_map(app_base + 0x28A6000, 0x2000)
        uc.mem_map(app_base + 0x54C7000, 0x1000)
        uc.mem_map(app_base + 0x550D000, 0x1000)
        uc.mem_map(0x410000000, 0x2000)  # simulated /dev/mem physical DMM buffer

        uc.mem_write(code_base, blob)
        uc.mem_write(code_base + 8, struct.pack("<QQ", app_base, data_base))

        # Populate stock label IDs from design
        for lb in design["label_slots"]:
            uc.mem_write(app_base + int(lb["va"], 16), bytes.fromhex(lb["old"]))

        # Populate libObj guards and ResourceManager impl->table pointer
        g_inst = [0xF0000BA0, 0xF944D000, 0xF100001F, 0xF0000BA0, 0x9126A000, 0x9A9F1000, 0xD65F03C0]
        g_mktext = [0xA9BB7BFD, 0x910003FD, 0xA90153F3, 0xAA0003F4, 0xAA0103E0, 0xA9025BF5, 0xAA0103F5, 0xAA0203F6]
        uc.mem_write(libobj_base + 0x174428, struct.pack("<7I", *g_inst))
        uc.mem_write(libobj_base + 0x123A58, struct.pack("<8I", *g_mktext))
        impl_addr, table_addr = stubs_base + 0x2000, stubs_base + 0x2400
        uc.mem_write(libobj_base + 0x2EB9A0, struct.pack("<Q", impl_addr))
        uc.mem_write(impl_addr + 0x20, struct.pack("<Q", table_addr))

        # Patch APPFW_DLSYM & APPFW_SYSTEM_MODE trampolines -> BR / RET stubs
        stub_dlsym = stubs_base + 0x100
        stub_sysmode = stubs_base + 0x200
        stub_alloc = stubs_base + 0x300
        stub_free = stubs_base + 0x400
        stub_xfer = stubs_base + 0x500
        stub_mktext = libobj_base + 0x123A58

        # Place RET instructions at each stub so Unicorn code hook intercepts cleanly
        RET = b"\xc0\x03\x5f\xd6"
        for sa in (stub_dlsym, stub_sysmode, stub_alloc, stub_free, stub_xfer):
            uc.mem_write(sa, RET)

        # Write small trampoline inside appFw offsets? Wait: APPFW_DLSYM & APPFW_SYSTEM_MODE are called directly!
        uc.mem_write(app_base + 0x17DE7C0, RET)
        uc.mem_write(app_base + 0x28A6740, RET)

        sysmode_slot = stubs_base + 0x1000
        sysmode_val = [2]  # 2 = movie mode
        uc.mem_write(sysmode_slot, struct.pack("<I", sysmode_val[0]))

        # Simulated coprocessor NR 64-byte lines
        cp_lines = {
            LINE_NRV: bytearray(64),
            LINE_NRS: bytearray(64),
        }
        calls: dict[str, int] = {"alloc": 0, "free": 0, "xfer": 0, "mktext": 0}
        mktext_ids = iter(range(0x01000100, 0x01000200))
        dmm_va = [0x60000000]

        def _hook_code(uc_, addr, size, _):
            if addr == app_base + 0x17DE7C0:  # dlsym(handle, name)
                np = uc_.reg_read(UC_ARM64_REG_X1)
                raw_n = bytes(uc_.mem_read(np, 64)).split(b"\x00", 1)[0].decode("ascii")
                sym_map = {
                    "_ZN2ux6resmgr15ResourceManager15sys_getInstanceEv": libobj_base + 0x174428,
                    "_Z9dmm_allocjPj": stub_alloc,
                    "_Z8dmm_freej": stub_free,
                    "sen_dma_transfer": stub_xfer,
                }
                uc_.reg_write(UC_ARM64_REG_X0, sym_map.get(raw_n, 0))
            elif addr == app_base + 0x28A6740:  # system_mode() -> u32*
                uc_.mem_write(sysmode_slot, struct.pack("<I", sysmode_val[0]))
                uc_.reg_write(UC_ARM64_REG_X0, sysmode_slot)
            elif addr == stub_mktext:
                calls["mktext"] += 1
                uc_.reg_write(UC_ARM64_REG_X0, next(mktext_ids))
                uc_.reg_write(UC_ARM64_REG_PC, uc_.reg_read(UC_ARM64_REG_LR))
            elif addr == stub_alloc:
                calls["alloc"] += 1
                hp = uc_.reg_read(UC_ARM64_REG_X1)
                uc_.mem_write(hp, struct.pack("<I", 0xCAFE))
                uc_.reg_write(UC_ARM64_REG_X0, dmm_phys)
            elif addr == stub_free:
                calls["free"] += 1
                uc_.reg_write(UC_ARM64_REG_X0, 0)
            elif addr == stub_xfer:
                calls["xfer"] += 1
                d = uc_.reg_read(UC_ARM64_REG_W0)
                src = uc_.reg_read(UC_ARM64_REG_X1)
                dst = uc_.reg_read(UC_ARM64_REG_X2)
                ln = uc_.reg_read(UC_ARM64_REG_W3)
                if d == 0 and src in cp_lines:
                    uc_.mem_write(dst, bytes(cp_lines[src][:ln]))
                    uc_.reg_write(UC_ARM64_REG_X0, 0)
                elif d == 1 and dst in cp_lines:
                    cp_lines[dst][:ln] = bytes(uc_.mem_read(src, ln))
                    uc_.reg_write(UC_ARM64_REG_X0, 0)
                else:
                    uc_.reg_write(UC_ARM64_REG_X0, 1)

        fds: dict[int, tuple[str, int]] = {}
        nfd = [30]

        def _hook_intr(uc_, intno, _):
            if intno != 2:
                return
            nr = uc_.reg_read(UC_ARM64_REG_X8)
            x0, x1, x2, x3 = (uc_.reg_read(r) for r in (UC_ARM64_REG_X0, UC_ARM64_REG_X1, UC_ARM64_REG_X2, UC_ARM64_REG_X3))
            if nr == 56:
                raw_p = bytes(uc_.mem_read(x1, 32)).split(b"\x00", 1)[0].decode("ascii")
                fd = nfd[0]
                nfd[0] += 1
                fds[fd] = (raw_p, x2)
                uc_.reg_write(UC_ARM64_REG_X0, fd)
            elif nr == 57:
                fds.pop(x0, None)
                uc_.reg_write(UC_ARM64_REG_X0, 0)
            elif nr == 68:  # pwrite64 -> /proc/self/mem
                data = bytes(uc_.mem_read(x1, x2))
                uc_.mem_write(x3, data)
                uc_.reg_write(UC_ARM64_REG_X0, len(data))
            elif nr == 222:  # mmap /dev/mem physical buffer -> dmm_phys
                x5 = uc_.reg_read(UC_ARM64_REG_X5)
                uc_.reg_write(UC_ARM64_REG_X0, x5)
            elif nr == 215:
                uc_.reg_write(UC_ARM64_REG_X0, 0)

        uc.hook_add(UC_HOOK_CODE, _hook_code)
        uc.hook_add(UC_HOOK_INTR, _hook_intr)

        def call(name: str, arg0: int = 0) -> int:
            uc.reg_write(UC_ARM64_REG_SP, stack_base + 0xF000)
            uc.reg_write(UC_ARM64_REG_X0, arg0)
            uc.reg_write(UC_ARM64_REG_LR, halt_addr)
            uc.emu_start(code_base + entries[name], halt_addr, count=200_000)
            return uc.reg_read(UC_ARM64_REG_W0)

        # 1. Availability: 0 in movie/stills (shooting), 1 in playback
        sysmode_val[0] = 2
        self.assertEqual(call("nr_avail"), 0)
        self.assertEqual(call("nr_cond"), 1)
        self.assertEqual(calls["mktext"], 6)
        sysmode_val[0] = 5
        self.assertEqual(call("nr_avail"), 1)
        # Labels updated to runtime 0x01xxxxxx IDs (once only)
        self.assertEqual(calls["mktext"], 6)
        for lb in design["label_slots"]:
            (v,) = struct.unpack("<I", uc.mem_read(app_base + int(lb["va"], 16), 4))
            self.assertEqual(v >> 24, 1, lb["note"])

        # 2. Cycle all 5 states in movie mode & check coprocessor line words
        sysmode_val[0] = 2
        expected = [
            (3100, 0, 0x00000000, 0x00000000),
            (3101, 1, 0x00000100, 0x00000100),
            (3102, 2, 0x00000100, 0x01000100),
            (3103, 3, 0x00000100, 0x00000000),
            (3104, 4, 0x00000000, 0x00000100),
        ]
        for alias, state, want_nrv, want_nrs in expected:
            call("nr_set", state)
            self.assertEqual(call("nr_get"), state)  # staged preview value
            self.assertEqual(call("nr_commit", alias), 1)
            self.assertEqual(struct.unpack_from("<I", cp_lines[LINE_NRV], 9 * 4)[0], want_nrv)
            self.assertEqual(struct.unpack_from("<I", cp_lines[LINE_NRS], 6 * 4)[0], want_nrs)
            self.assertEqual(call("nr_get"), state)  # live coprocessor readback

        self.assertEqual(calls["alloc"], calls["free"])

        # 3. Guard refusal if adjacent coprocessor word (+8 on LINE_NRV) is non-zero
        struct.pack_into("<I", cp_lines[LINE_NRV], 8 * 4, 0xDEADBEEF)
        prev_nrs = struct.unpack_from("<I", cp_lines[LINE_NRS], 6 * 4)[0]
        self.assertEqual(call("nr_commit", 3100), 0)
        self.assertEqual(struct.unpack_from("<I", cp_lines[LINE_NRS], 6 * 4)[0], prev_nrs)

    def test_pb_block_behavior(self):
        self._emulate_block()

    def test_playback_2560_height_classifier_stock_vs_patched(self):
        design = json.loads(DESIGN.read_text(encoding="utf8"))

        def run_pair(base: int, stock_hex: str, fn_start: int, regs_list: list[tuple[int, int, int]]) -> tuple[list[int], list[int]]:
            def _exec(patched: bool) -> list[int]:
                uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
                uc.reg_write(UC_ARM64_REG_CPACR_EL1, 3 << 20)
                buf = bytearray(bytes.fromhex(stock_hex))
                if patched:
                    for p in design["s0_patches"]:
                        va = int(p["va"], 16)
                        if base <= va < base + len(buf):
                            new_b = bytes.fromhex(p["new"])
                            buf[va - base:va - base + len(new_b)] = new_b
                uc.mem_map(_align_dn(base), 0x2000)
                uc.mem_write(base, bytes(buf))
                halt = 0x50000000
                uc.mem_map(halt, 0x1000)
                sp = 0x51000000
                uc.mem_map(sp, 0x4000)
                out = []
                for w0, w1, w2 in regs_list:
                    uc.reg_write(UC_ARM64_REG_SP, sp + 0x2000)
                    uc.reg_write(UC_ARM64_REG_W0, w0)
                    uc.reg_write(UC_ARM64_REG_W1, w1)
                    uc.reg_write(UC_ARM64_REG_W2, w2)
                    uc.reg_write(UC_ARM64_REG_LR, halt)
                    uc.emu_start(fn_start, halt, count=1000)
                    out.append(uc.reg_read(UC_ARM64_REG_W0))
                return out

            return _exec(False), _exec(True)

        # 0x2518824: is_4k_height(height) for 2160, 2560, 2561, 1920
        s_4k, p_4k = run_pair(STOCK_IS4K_BASE, STOCK_IS4K_HEX, 0x2518824, [(2160, 0, 0), (2560, 0, 0), (2561, 0, 0), (1920, 0, 0)])
        self.assertEqual(s_4k, [1, 0, 0, 0])
        self.assertEqual(p_4k, [1, 1, 0, 0])

        # 0x2d0f19c: classify_video_resolution(unused, width, height) -> 0=HD, 1=FHD, 2=4K, 3=>4K
        s_cls, p_cls = run_pair(
            STOCK_CLASSIFY_BASE,
            STOCK_CLASSIFY_HEX,
            STOCK_CLASSIFY_BASE,
            [(0, 1920, 1080), (0, 3840, 2160), (0, 3840, 2560), (0, 3840, 2561), (0, 4224, 2816)],
        )
        self.assertEqual(s_cls, [1, 2, 3, 3, 3])
        self.assertEqual(p_cls, [1, 2, 2, 3, 3])

    def test_pb_helper_lifecycle_apply_and_putback(self):
        design = json.loads(DESIGN.read_text(encoding="utf8"))
        seg0, seg1, ptr_targets = _build_mem_image(design)
        # Simulate live ASLR R_AARCH64_RELATIVE pointer relocation at +0x58 inside seg1 leaf 1015
        seg1[0x550D958 - 0x54B0000 : 0x550D960 - 0x54B0000] = struct.pack("<Q", 0x7F66110180)
        tree_vals = {0x2160070: 1001, 0x2160071: 1001}

        n36 = zv_run.S3 / zv_run.WRITE_STEPS["n36"][0]
        n37 = zv_run.S3 / zv_run.WRITE_STEPS["n37"][0]
        n38 = zv_run.S3 / zv_run.WRITE_STEPS["n38"][0]

        # 1. Check on stock -> READY
        out, _ = _run_pb_elf(n36, seg0, seg1, dict(ptr_targets), dict(tree_vals))
        self.assertIn("verdict: READY", out, out)

        # 2. Mutated guard -> n37 refuses without touching sites
        bad_seg0 = bytearray(seg0)
        bad_seg0[0x3ABC204] ^= 0xFF
        ref_ptrs = dict(ptr_targets)
        ref_tree = dict(tree_vals)
        out, _ = _run_pb_elf(n37, bad_seg0, bytearray(seg1), ref_ptrs, ref_tree)
        self.assertIn("refused", out, out)
        self.assertEqual(ref_tree, tree_vals)
        self.assertEqual(ref_ptrs, ptr_targets)

        # 3. Clean apply -> DONE, all sites + pointers + trees patched (code block + data page mapped)
        orig_seg0, orig_seg1 = bytearray(seg0), bytearray(seg1)
        live_maps: dict[int, bytes] = {}
        out, _ = _run_pb_elf(n37, seg0, seg1, ptr_targets, tree_vals, live_maps)
        self.assertIn("DONE: every site holds the target bytes", out, out)
        self.assertEqual(tree_vals, {0x2160070: 1014, 0x2160071: 1014})

        # 4. Simulate runtime mktext label IDs (0x01xxxxxx) -> n36 reports APPLIED
        seg1_base = 0x54B0000
        for idx, lb in enumerate(design["label_slots"]):
            off = int(lb["va"], 16) - seg1_base
            seg1[off:off + 4] = struct.pack("<I", 0x01000100 + idx)
        out, _ = _run_pb_elf(n36, seg0, seg1, dict(ptr_targets), dict(tree_vals), dict(live_maps))
        self.assertIn("verdict: APPLIED", out, out)

        # 5. Putback -> DONE, restores all patched sites AND runtime labels back to exact stock bytes
        out, _ = _run_pb_elf(n38, seg0, seg1, ptr_targets, tree_vals, live_maps)
        self.assertIn("DONE: every site holds the target bytes (put back)", out, out)
        self.assertEqual(seg0, orig_seg0)
        self.assertEqual(seg1, orig_seg1)
        self.assertEqual(tree_vals, {0x2160070: 1001, 0x2160071: 1001})

        # 6. Check after putback -> READY (block stays mapped as designed, zero target sites remain)
        out, _ = _run_pb_elf(n36, seg0, seg1, dict(ptr_targets), dict(tree_vals), dict(live_maps))
        self.assertIn("verdict: READY", out, out)


if __name__ == "__main__":
    unittest.main()
