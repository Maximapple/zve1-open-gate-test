"""Build and offline-emulate read-only CT6 probe helpers for ZV-E1 2.02.

  - am36 (libJit_zv_am36.so): 16-Ratio Aspect Markers (pid=0x400, COUNTERS 0x7df7c10, 0x7e44f74, BKID 0x02cf0325)
  - vs36 (libJit_zv_vs36.so): Variable Shutter (pid=0x60b/0x8bb, cpapp 0x401c, BKID 0x02cf02e6)

STRICTLY READ-ONLY ON CAMERA MEMORY (ZERO camera writes, /dev/mem O_RDONLY only).
OFFLINE-EMULATED ONLY — not yet tested on physical hardware.

Usage:
  ZV_FW_DEV=<unpacked_0700_part_image_dev> python -I -B contrib/zv-e1/ro_probes/build_ro_probes.py
"""
from __future__ import annotations

import hashlib
import os
import shutil
import struct
import subprocess
import sys
from pathlib import Path

from elftools.elf.elffile import ELFFile
from unicorn import UC_ARCH_ARM64, UC_HOOK_CODE, UC_HOOK_INTR, UC_MODE_ARM, Uc
from unicorn import arm64_const as R64

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
CT6 = REPO / "windows/tools/camera_tests/CT6_memory_read_check"
HELPER_ZV = CT6 / "helper_zv"
HEADER_PATH = HERE / "probe_ro_expected.h"
SOURCE_PATH = HERE / "probe_ro_zv.c"

APPFW_SHA256 = "88146fa5f5844b45de9f20ab5f1750aa6e821e10658af37f88ce7d4d76a833f8"
CPAPP_SHA256 = "8e1ee4c48ee1c94c9edd6fe71f6633b7ba689d71ca4998feb1a421bf7b49de2a"
APPFW_DATA_DELTA = 0x10000
APPFW_DATA_VADDR = 0x4B0A8F8
CPAPP_BASE = 0x108000
MAX_SO_BYTES = 65520

LEAK_PATTERNS = tuple(
    bytes.fromhex(h)
    for h in (
        "2f55736572732f",
        "2e70617261646576",
        "63616d6572615f70726976617465",
        "443038443630314635334439",
        "2f746d702f",
    )
)

# 16-Ratio Aspect Markers (am36) addresses in ZV-E1 2.02 appFw.so
AM_GUARDS = (
    ("appfw_elf_hdr", 0x0000000, 16),
    ("counters_getter", 0x25156D8, 16),
    ("aspect_marker_map", 0x358D5F8, 16),
    ("bkid_02cf0325_meta", 0x50FB3A8, 24),
    ("bkid_02cf0c13_meta", 0x50DC5E8, 24),
)
AM_RELOCS = (
    ("t1_pid_0x400_ptr", 0x4B1CF00, 0x547E728),
    ("prop_pid_0x400_ptr", 0x4EB2E18, 0x4FE6240),
    ("prop_0x4fe6240_bss", 0x4FE6240, 0x7E44F74),
    ("bkid_02cf0325_bss", 0x50FB3C0, 0x8630A24),
)
AM_SPANS = (
    ("model_idx", 0x567F480, 4),
    ("table1_pid_0x400", 0x547E728, 0x48),
    ("table1_pid_0x606", 0x54860A0, 0x48),
    ("table1_pid_0x541", 0x54BDB88, 0x48),
    ("counters_0x7df7c10_hdr", 0x7DF7C10, 16),
    ("counters_pid_0x400", 0x7DF8C10, 4),
    ("counters_pid_0x606", 0x7DF9428, 4),
    ("counters_pid_0x541", 0x7DF9114, 8),
    ("prop_0x7e44f74_pid400", 0x7E44F74, 32),
    ("prop_0x7e4accc_pid606", 0x7E4ACCC, 24),
    ("prop_0x7e48eb4_pid541", 0x7E48EB4, 40),
    ("bkid_02cf0325_bss", 0x8630A24, 16),
    ("bkid_02cf0324_bss", 0x868F364, 16),
    ("bkid_02cf0c13_bss", 0x868EED8, 16),
)

# Variable Shutter (vs36) addresses in ZV-E1 2.02 appFw.so + cpapp-b.bin
VS_GUARDS = (
    ("appfw_elf_hdr", 0x0000000, 16),
    ("counters_getter", 0x25156D8, 16),
    ("var_shutter_map", 0x358F040, 16),
    ("bkid_02cf02e6_meta", 0x50FAE68, 24),
    ("bkid_02cf1168_meta", 0x50FB448, 24),
)
VS_RELOCS = (
    ("t1_pid_0x60b_ptr", 0x4B1EFB0, 0x5486438),
    ("t1_pid_0x8bb_ptr", 0x4B21AB0, 0x547D530),
    ("bkid_02cf02e6_bss", 0x50FAE80, 0x863097C),
    ("bkid_02cf1168_bss", 0x50FB460, 0x8630A38),
)
VS_SPANS = (
    ("model_idx", 0x567F480, 4),
    ("table1_pid_0x60b", 0x5486438, 0x48),
    ("table1_pid_0x8bb", 0x547D530, 0x48),
    ("table1_pid_0x5d0", 0x5474640, 0x48),
    ("var_shutter_leaf", 0x55341B8, 0x48),
    ("counters_0x7df7c10_hdr", 0x7DF7C10, 16),
    ("counters_pid_0x60b", 0x7DF943C, 4),
    ("counters_pid_0x8bb", 0x7DF9EFC, 4),
    ("counters_pid_0x5d0", 0x7DF9350, 4),
    ("prop_0x7e4ad84_pid60b", 0x7E4AD84, 16),
    ("prop_0x7e51144_pid8bb", 0x7E51144, 16),
    ("prop_0x7e4a52c_pid5d0", 0x7E4A52C, 16),
    ("bkid_02cf02e6_bss", 0x863097C, 16),
    ("bkid_02cf02e5_bss", 0x868F2A8, 16),
    ("bkid_02cf1167_bss", 0x868F378, 16),
    ("bkid_02cf1168_bss", 0x8630A38, 16),
)
VS_CP_GUARDS = (
    ("cpapp_set_shut_drive", 0x00349718, 16),
    ("cpapp_prop_0x401c", 0x00D76500, 16),
    ("cpapp_cmd_0x401c", 0x010CA438, 24),
)
VS_CP_SPANS = (
    ("cpapp_shut_drive_ram", 0x015B6048, 32),
    ("cpapp_ram_0x19c401c", 0x019C401C, 16),
    ("cpapp_ram_0x1ac401c", 0x01AC401C, 16),
)


def find_fw_dev() -> Path:
    raw = sys.argv[1] if len(sys.argv) > 1 else (os.environ.get("ZV_FW_DEV") or os.environ.get("ZVE1_FW_DEV") or "")
    if not raw:
        raise SystemExit("Set ZV_FW_DEV (or ZVE1_FW_DEV) to unpacked 0700_part_image/dev directory.")
    p = Path(raw)
    if not p.is_dir():
        raise SystemExit(f"Firmware directory not found: {p}")
    return p


def find_zig_cc() -> list[str]:
    r = subprocess.run([sys.executable, "-c", "import ziglang"], capture_output=True)
    if r.returncode == 0:
        return [sys.executable, "-m", "ziglang", "cc"]
    pz = Path(sys.executable).resolve().parent / "python-zig"
    if pz.is_file():
        return [str(pz), "cc"]
    exe = shutil.which("python-zig") or shutil.which("zig")
    if exe:
        return [exe, "cc"]
    raise RuntimeError("No zig / python-zig compiler found")


def _va_to_foff_appfw(va: int) -> int:
    return va - APPFW_DATA_DELTA if va >= APPFW_DATA_VADDR else va


def _fmt_bytes32(bs: bytes) -> str:
    assert len(bs) <= 32
    padded = bs + b"\x00" * (32 - len(bs))
    return ", ".join(f"0x{b:02x}" for b in padded)


def generate_header(appfw: bytes, cpapp: bytes) -> str:
    assert hashlib.sha256(appfw).hexdigest() == APPFW_SHA256
    assert hashlib.sha256(cpapp).hexdigest() == CPAPP_SHA256

    lines = [
        "/* Generated by contrib/zv-e1/ro_probes/build_ro_probes.py from ZV-E1 2.02. Do not edit. */",
        "struct ro_guard { const char *name; unsigned long va; unsigned int len; unsigned char expected[32]; };",
        "struct ro_reloc { const char *name; unsigned long va; unsigned long target_va; };",
        "struct ro_span { const char *name; unsigned long va; unsigned int len; };",
        "",
    ]

    def emit_guards(sym: str, defs: tuple[tuple[str, int, int], ...], src: bytes, va_map) -> None:
        lines.append(f"static const struct ro_guard {sym}[] = {{")
        for name, va, ln in defs:
            fo = va_map(va)
            raw = src[fo : fo + ln]
            assert len(raw) == ln
            lines.append(f'    {{ "{name}", {hex(va)}UL, {ln}U, {{ {_fmt_bytes32(raw)} }} }},')
        lines.append("};")

    def emit_relocs(sym: str, defs: tuple[tuple[str, int, int], ...]) -> None:
        lines.append(f"static const struct ro_reloc {sym}[] = {{")
        for name, va, target_va in defs:
            lines.append(f'    {{ "{name}", {hex(va)}UL, {hex(target_va)}UL }},')
        lines.append("};")

    def emit_spans(sym: str, defs: tuple[tuple[str, int, int], ...]) -> None:
        lines.append(f"static const struct ro_span {sym}[] = {{")
        for name, va, ln in defs:
            lines.append(f'    {{ "{name}", {hex(va)}UL, {ln}U }},')
        lines.append("};")

    lines.append("#if PROBE_KIND == 1")
    emit_guards("am_guards", AM_GUARDS, appfw, _va_to_foff_appfw)
    emit_relocs("am_relocs", AM_RELOCS)
    emit_spans("am_spans", AM_SPANS)
    lines.append("#else")
    emit_guards("vs_guards", VS_GUARDS, appfw, _va_to_foff_appfw)
    emit_relocs("vs_relocs", VS_RELOCS)
    emit_spans("vs_spans", VS_SPANS)
    emit_guards("vs_cp_guards", VS_CP_GUARDS, cpapp, lambda va: va - CPAPP_BASE)
    emit_spans("vs_cp_spans", VS_CP_SPANS)
    lines.append("#endif")
    lines.append("")
    return "\n".join(lines)


def compile_probes(fw_dev: Path) -> dict[str, Path]:
    cc = find_zig_cc()
    sen = fw_dev / "nflasha15_unpacked/lib/libsencore.so"
    assert sen.is_file(), sen
    flags = [
        "-target", "aarch64-linux-gnu", "-std=gnu11", "-O1", "-Wall", "-Wextra", "-Werror",
        "-fPIC", "-shared", "-nostdlib", "-ffreestanding", "-fno-stack-protector",
        "-fno-builtin", "-fno-asynchronous-unwind-tables",
        "-Wl,-soname,libJit.so", "-Wl,--no-undefined", "-Wl,-z,now", "-g0", "-s",
        "-Wl,-z,max-page-size=4096",
        f"-I{HERE}",
    ]
    out = {}
    for step, kind, extra in (
        ("am36", 1, []),
        ("vs36", 2, [str(sen)]),
    ):
        so_path = HELPER_ZV / f"libJit_zv_{step}.so"
        subprocess.run(
            cc + flags + [f"-DPROBE_KIND={kind}", str(SOURCE_PATH), *extra, "-o", str(so_path)],
            cwd=str(HERE),
            check=True,
        )
        raw = so_path.read_bytes()
        assert len(raw) <= MAX_SO_BYTES, f"{so_path.name}: {len(raw)} B > {MAX_SO_BYTES}"
        for pat in LEAK_PATTERNS:
            assert pat not in raw, f"Leak pattern {pat!r} found in {so_path.name}"
        out[step] = so_path
    return out


def static_elf_audit(so_path: Path, expected_needed: list[str]) -> dict[str, object]:
    raw = so_path.read_bytes()
    assert len(raw) <= MAX_SO_BYTES
    assert raw[:4] == b"\x7fELF" and raw[4] == 2
    assert struct.unpack_from("<H", raw, 18)[0] == 183

    with open(so_path, "rb") as f:
        elf = ELFFile(f)
        loads = [seg for seg in elf.iter_segments() if seg["p_type"] == "PT_LOAD"]
        dyn = next((seg for seg in elf.iter_segments() if seg["p_type"] == "PT_DYNAMIC"), None)
        assert dyn is not None
        needed = []
        dynstr_va = None
        tags = list(dyn.iter_tags())
        for t in tags:
            if t.entry.d_tag == "DT_STRTAB":
                dynstr_va = t.entry.d_val
        assert dynstr_va is not None
        str_off = next(s["p_offset"] + (dynstr_va - s["p_vaddr"]) for s in loads if s["p_vaddr"] <= dynstr_va < s["p_vaddr"] + s["p_memsz"])
        dynstr = raw[str_off:]
        for t in tags:
            if t.entry.d_tag == "DT_NEEDED":
                end = dynstr.find(b"\0", t.entry.d_val)
                needed.append(dynstr[t.entry.d_val : end].decode("ascii"))
        assert needed == expected_needed, f"{so_path.name}: DT_NEEDED={needed} != {expected_needed}"

        text_sec = elf.get_section_by_name(".text")
        assert text_sec is not None
        text_bytes = text_sec.data()
        svc_count = sum(
            1 for off in range(0, len(text_bytes) - 3, 4)
            if struct.unpack_from("<I", text_bytes, off)[0] == 0xD4000001
        )
        assert svc_count == 1, f"{so_path.name}: expected 1 svc #0 wrapper, got {svc_count}"
        # Check no immediate mov w8, #68 (0x52800888) or mov x8, #68 (0xd2800888) in .text
        for ins_val in (0x52800888, 0xD2800888):
            assert ins_val.to_bytes(4, "little") not in text_bytes, f"{so_path.name}: pwrite64 imm found"
    return {"size": len(raw), "needed": needed, "svc_count": svc_count}


def emulate_probe_elf(
    so_path: Path,
    appfw_mem: bytearray,
    cp_ram: bytearray | None = None,
    dirty_guard_va: int | None = None,
) -> tuple[str, dict[str, object]]:
    """Run probe constructor in AArch64 Unicorn and return (result_text, audit_stats)."""
    AP_BASE = 0x10000000
    AP_END = AP_BASE + len(appfw_mem)
    ELF_BASE = 0x20000000
    STUB_BASE = 0x30000000
    MMAP_BASE = 0x31000000
    BUF_PHYS = 0x410000000
    BUF_VA = 0x32000000
    AVCAM_PHYS = 0x401000000
    AVCAM_VA = 0x33000000

    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    mu.mem_map(0x21000000, 0x20000)
    mu.mem_map(STUB_BASE, 0x1000)
    mu.mem_map(BUF_VA, 0x4000)
    mu.mem_map(AVCAM_VA, 0x4000)
    mu.mem_write(AVCAM_VA, b"AVCAM_ZVE1_202__" + b"\x00" * 16)

    stub_addrs = {
        "_Z9dmm_allocjPj": STUB_BASE + 0x00,
        "_Z8dmm_freej": STUB_BASE + 0x10,
        "sen_dma_transfer": STUB_BASE + 0x20,
    }
    for va in stub_addrs.values():
        mu.mem_write(va, struct.pack("<I", 0xD65F03C0))

    init_arr = []
    with open(so_path, "rb") as f:
        elf = ELFFile(f)
        loads = [seg for seg in elf.iter_segments() if seg["p_type"] == "PT_LOAD"]
        elf_span = max((seg["p_vaddr"] + seg["p_memsz"] for seg in loads), default=0x40000)
        elf_map_sz = max(0x40000, ((elf_span + 0xFFF) & ~0xFFF) + 0x2000)
        mu.mem_map(ELF_BASE, elf_map_sz)
        for seg in loads:
            mu.mem_write(ELF_BASE + seg["p_vaddr"], seg.data())
        dynsym = elf.get_section_by_name(".dynsym")
        for sec in elf.iter_sections():
            if sec["sh_type"] == "SHT_RELA":
                for rel in sec.iter_relocations():
                    rtype = rel["r_info_type"]
                    target_va = ELF_BASE + rel["r_offset"]
                    if rtype == 1027:  # R_AARCH64_RELATIVE
                        mu.mem_write(target_va, struct.pack("<Q", ELF_BASE + rel["r_addend"]))
                    elif rtype in (1025, 1026) and dynsym is not None:
                        nm = dynsym.get_symbol(rel["r_info_sym"]).name
                        mu.mem_write(target_va, struct.pack("<Q", stub_addrs[nm]))
                    else:
                        raise AssertionError(f"Unexpected relocation {rtype}")
        sec_ia = elf.get_section_by_name(".init_array")
        if sec_ia is not None:
            raw_ia = bytes(mu.mem_read(ELF_BASE + sec_ia["sh_addr"], sec_ia["sh_size"]))
            init_arr = [struct.unpack_from("<Q", raw_ia, i)[0] for i in range(0, len(raw_ia), 8)]
    sentinel = ELF_BASE + elf_map_sz - 0x1000

    app_snap = bytearray(appfw_mem)
    if dirty_guard_va is not None:
        app_snap[dirty_guard_va] ^= 0xFF

    cp_snap = bytearray(cp_ram) if cp_ram is not None else bytearray(0x2700000)
    if cp_ram is not None and dirty_guard_va is not None and dirty_guard_va < 0:
        pass

    maps_bytes = (
        f"{AP_BASE:x}-{AP_BASE + 0x4B00000:x} r-xp 00000000 00:00 1 /usr/lib/appFw.so\n"
        f"{AP_BASE + 0x4B00000:x}-{AP_END:x} rw-p 04af0000 00:00 1 /usr/lib/appFw.so\n"
    ).encode()

    audit = {
        "openat": [],
        "pwrite64": 0,
        "mmap": [],
        "dma_dirs": [],
        "devmem_flags": [],
        "procmem_flags": [],
        "handles": {},
        "next_handle": 1,
        "mapped_buf_vas": [],
    }
    proc_fds = {}
    next_fd = 10
    result_buf = bytearray()
    next_mmap = MMAP_BASE

    def read_cstr(addr: int) -> str:
        out = bytearray()
        while len(out) < 256:
            b = bytes(mu.mem_read(addr + len(out), 1))
            if b == b"\x00":
                break
            out.extend(b)
        return out.decode("utf8", "replace")

    def hook_alloc(uc, address, size, user_data):
        req_size = uc.reg_read(R64.UC_ARM64_REG_X0)
        h_ptr = uc.reg_read(R64.UC_ARM64_REG_X1)
        assert req_size == 4096
        h = audit["next_handle"]
        audit["next_handle"] += 1
        audit["handles"][h] = True
        uc.mem_write(h_ptr, struct.pack("<I", h))
        uc.reg_write(R64.UC_ARM64_REG_X0, BUF_PHYS)
        uc.reg_write(R64.UC_ARM64_REG_PC, uc.reg_read(R64.UC_ARM64_REG_LR))

    def hook_free(uc, address, size, user_data):
        h = uc.reg_read(R64.UC_ARM64_REG_X0)
        assert audit["handles"].get(h) is True
        audit["handles"][h] = False
        uc.reg_write(R64.UC_ARM64_REG_X0, 0)
        uc.reg_write(R64.UC_ARM64_REG_PC, uc.reg_read(R64.UC_ARM64_REG_LR))

    def hook_dma(uc, address, size, user_data):
        direction = uc.reg_read(R64.UC_ARM64_REG_X0)
        src = uc.reg_read(R64.UC_ARM64_REG_X1)
        dst = uc.reg_read(R64.UC_ARM64_REG_X2)
        n = uc.reg_read(R64.UC_ARM64_REG_X3)
        audit["dma_dirs"].append(direction)
        assert direction == 0, f"FORBIDDEN DMA write direction {direction}"
        assert dst == BUF_PHYS and n == 4096
        assert 0xC0000 <= src and src + n <= len(cp_snap)
        mu.mem_write(BUF_VA, bytes(cp_snap[src : src + n]))
        for mva in audit["mapped_buf_vas"]:
            mu.mem_write(mva, bytes(cp_snap[src : src + n]))
        uc.reg_write(R64.UC_ARM64_REG_X0, 0)
        uc.reg_write(R64.UC_ARM64_REG_PC, uc.reg_read(R64.UC_ARM64_REG_LR))

    mu.hook_add(UC_HOOK_CODE, hook_alloc, begin=stub_addrs["_Z9dmm_allocjPj"], end=stub_addrs["_Z9dmm_allocjPj"] + 3)
    mu.hook_add(UC_HOOK_CODE, hook_free, begin=stub_addrs["_Z8dmm_freej"], end=stub_addrs["_Z8dmm_freej"] + 3)
    mu.hook_add(UC_HOOK_CODE, hook_dma, begin=stub_addrs["sen_dma_transfer"], end=stub_addrs["sen_dma_transfer"] + 3)

    def on_intr(uc, _intno, _ud):
        nonlocal next_fd, next_mmap
        nr = uc.reg_read(R64.UC_ARM64_REG_X8)
        x0 = uc.reg_read(R64.UC_ARM64_REG_X0)
        x1 = uc.reg_read(R64.UC_ARM64_REG_X1)
        x2 = uc.reg_read(R64.UC_ARM64_REG_X2)
        x3 = uc.reg_read(R64.UC_ARM64_REG_X3)
        x4 = uc.reg_read(R64.UC_ARM64_REG_X4)
        x5 = uc.reg_read(R64.UC_ARM64_REG_X5)

        if nr == 56:  # openat
            path = read_cstr(x1)
            flags = x2
            audit["openat"].append((path, flags))
            acc = flags & 3
            assert acc != 2, f"FORBIDDEN O_RDWR open on {path}: {hex(flags)}"
            if path == "/tmp_wbshd/readcheck_result.txt":
                assert flags == (1 | 0x40 | 0x80), f"Unexpected result flags {hex(flags)}"
                fd = next_fd; next_fd += 1
                proc_fds[fd] = {"kind": "result"}
                uc.reg_write(R64.UC_ARM64_REG_X0, fd)
            else:
                assert acc == 0, f"FORBIDDEN non-O_RDONLY open on {path}: {hex(flags)}"
                if path == "/dev/mem":
                    audit["devmem_flags"].append(flags)
                    fd = next_fd; next_fd += 1
                    proc_fds[fd] = {"kind": "devmem"}
                    uc.reg_write(R64.UC_ARM64_REG_X0, fd)
                elif path == "/proc/self/mem":
                    audit["procmem_flags"].append(flags)
                    fd = next_fd; next_fd += 1
                    proc_fds[fd] = {"kind": "procmem"}
                    uc.reg_write(R64.UC_ARM64_REG_X0, fd)
                elif path == "/proc/self/maps":
                    fd = next_fd; next_fd += 1
                    proc_fds[fd] = {"data": maps_bytes, "pos": 0}
                    uc.reg_write(R64.UC_ARM64_REG_X0, fd)
                elif path == "/proc/cmdline":
                    fd = next_fd; next_fd += 1
                    proc_fds[fd] = {"data": b"memrsv=0x01000000@0x401000000:ex\n", "pos": 0}
                    uc.reg_write(R64.UC_ARM64_REG_X0, fd)
                else:
                    uc.reg_write(R64.UC_ARM64_REG_X0, 0xFFFFFFFFFFFFFFFE)
        elif nr == 63:  # read
            st = proc_fds.get(x0)
            if st and "data" in st:
                chunk = st["data"][st["pos"] : st["pos"] + x2]
                st["pos"] += len(chunk)
                uc.mem_write(x1, chunk)
                uc.reg_write(R64.UC_ARM64_REG_X0, len(chunk))
            else:
                uc.reg_write(R64.UC_ARM64_REG_X0, 0)
        elif nr == 64:  # write
            assert proc_fds.get(x0, {}).get("kind") == "result", f"write to non-result fd {x0}"
            result_buf.extend(bytes(uc.mem_read(x1, x2)))
            uc.reg_write(R64.UC_ARM64_REG_X0, x2)
        elif nr == 67:  # pread64
            assert proc_fds.get(x0, {}).get("kind") == "procmem"
            off = x3 - AP_BASE
            if 0 <= off and off + x2 <= len(app_snap):
                uc.mem_write(x1, bytes(app_snap[off : off + x2]))
                uc.reg_write(R64.UC_ARM64_REG_X0, x2)
            else:
                uc.reg_write(R64.UC_ARM64_REG_X0, 0xFFFFFFFFFFFFFFF2)
        elif nr == 68:  # pwrite64
            audit["pwrite64"] += 1
            raise AssertionError("FORBIDDEN pwrite64 syscall in read-only probe!")
        elif nr == 222:  # mmap
            prot = x2
            flags = x3
            fd = x4
            off = x5
            audit["mmap"].append((prot, flags, fd, off))
            assert (prot & 2) == 0, f"FORBIDDEN PROT_WRITE mmap: prot={hex(prot)}"
            assert proc_fds.get(fd, {}).get("kind") == "devmem"
            va = next_mmap
            next_mmap += (x1 + 0xFFF) & ~0xFFF
            uc.mem_map(va, (x1 + 0xFFF) & ~0xFFF)
            if off == BUF_PHYS:
                uc.mem_write(va, bytes(uc.mem_read(BUF_VA, 4096)))
                audit["mapped_buf_vas"].append(va)
            elif off == AVCAM_PHYS:
                uc.mem_write(va, bytes(uc.mem_read(AVCAM_VA, 4096)))
            else:
                raise AssertionError(f"Unexpected /dev/mem mmap offset {hex(off)}")
            uc.reg_write(R64.UC_ARM64_REG_X0, va)
        elif nr in (57, 215, 175):
            uc.reg_write(R64.UC_ARM64_REG_X0, 0)
        else:
            raise AssertionError(f"Unexpected syscall {nr}")

    mu.hook_add(UC_HOOK_INTR, on_intr)
    mu.reg_write(R64.UC_ARM64_REG_SP, 0x2101F000)
    mu.mem_write(sentinel, b"\x1f\x20\x03\xd5")
    for fn in init_arr:
        mu.reg_write(R64.UC_ARM64_REG_X0, 0)
        mu.reg_write(R64.UC_ARM64_REG_X30, sentinel)
        mu.emu_start(fn, sentinel, count=800000)

    assert all(not active for active in audit["handles"].values()), "dmm handle leaked"
    assert audit["pwrite64"] == 0
    assert all((f & 3) == 0 for f in audit["devmem_flags"])
    assert all((f & 3) == 0 for f in audit["procmem_flags"])
    assert all(d == 0 for d in audit["dma_dirs"])
    return result_buf.decode("utf8", "replace"), audit


def build_sim_appfw(appfw_raw: bytes | None, base_va: int = 0x10000000) -> bytearray:
    """Build synthetic or real appFw.so memory image (with R_AARCH64_RELATIVE applied at base_va)."""
    if appfw_raw is not None:
        mem = bytearray(0x8700000)
        # Copy PT_LOAD[0] and PT_LOAD[1] file portions at VA offsets
        mem[0 : 0x4AFA87D] = appfw_raw[0 : 0x4AFA87D]
        mem[APPFW_DATA_VADDR : APPFW_DATA_VADDR + 0x1428F78] = appfw_raw[0x4AFA8F8 : 0x4AFA8F8 + 0x1428F78]
        # Apply the relocated pointers probed by am36/vs36
        for _, va, target_va in (*AM_RELOCS, *VS_RELOCS):
            mem[va : va + 8] = struct.pack("<Q", base_va + target_va)
        return mem

    # Minimal synthetic image when ZV_FW_DEV is absent (guards/relocs from probe_ro_expected.h)
    mem = bytearray(0x8700000)
    text = HEADER_PATH.read_text(encoding="utf8")
    import re
    for m in re.finditer(r'\{\s*"[^"]+",\s*(0x[0-9a-fA-F]+)UL,\s*(\d+)U,\s*\{([^}]+)\}\s*\}', text):
        va = int(m.group(1), 16)
        ln = int(m.group(2))
        bs = bytes(int(x, 16) for x in m.group(3).split(","))[:ln]
        if va < 0x108000 or va > 0x2000000 and "cpapp" not in m.group(0):
            # Distinguish cpapp guards (0x349718 / 0xd76500 / 0x10ca438) vs appFw guards
            if va not in (0x00349718, 0x00D76500, 0x010CA438):
                mem[va : va + ln] = bs
    for _, va, target_va in (*AM_RELOCS, *VS_RELOCS):
        mem[va : va + 8] = struct.pack("<Q", base_va + target_va)
    return mem


def build_sim_cpapp(cpapp_raw: bytes | None) -> bytearray:
    mem = bytearray(0x2700000)
    if cpapp_raw is not None:
        mem[CPAPP_BASE : CPAPP_BASE + len(cpapp_raw)] = cpapp_raw
        return mem
    import re
    text = HEADER_PATH.read_text(encoding="utf8")
    for m in re.finditer(r'\{\s*"cpapp_[^"]+",\s*(0x[0-9a-fA-F]+)UL,\s*(\d+)U,\s*\{([^}]+)\}\s*\}', text):
        va = int(m.group(1), 16)
        ln = int(m.group(2))
        bs = bytes(int(x, 16) for x in m.group(3).split(","))[:ln]
        mem[va : va + ln] = bs
    return mem


def main() -> None:
    fw_dev = find_fw_dev()
    appfw = (fw_dev / "nflasha15_unpacked/lib/appFw.so").read_bytes()
    cpapp = (fw_dev / "nflasha8_unpacked/cpapp-b.bin").read_bytes()

    HEADER_PATH.write_text(generate_header(appfw, cpapp), encoding="utf8")
    libs = compile_probes(fw_dev)

    app_mem = build_sim_appfw(appfw)
    cp_mem = build_sim_cpapp(cpapp)

    for step, needed in (("am36", []), ("vs36", ["libsencore.so"])):
        so_path = libs[step]
        st = static_elf_audit(so_path, needed)
        txt, audit = emulate_probe_elf(so_path, app_mem, cp_ram=cp_mem)
        assert "== level 36 verdict: READY:" in txt, txt
        assert "== done, bytes written before this line:" in txt, txt
        txt_bad, _ = emulate_probe_elf(so_path, app_mem, cp_ram=cp_mem, dirty_guard_va=0x25156D8)
        assert "== level 36 verdict: NOT READY:" in txt_bad, txt_bad
        sha = hashlib.sha256(so_path.read_bytes()).hexdigest()
        print(f"{step:6s} {st['size']:5d} B  {sha}  needed={st['needed']}  devmem={audit['devmem_flags']}  procmem={audit['procmem_flags']}  pwrite={audit['pwrite64']}")


if __name__ == "__main__":
    main()
