"""Build and offline-emulate lens_af_bypass_zv_v1 (3rd-Party Lens AF Compatibility Filter Bypass for ZV-E1 2.02).

Ports Erlla Method 05 (scoped 34 B Thumb-2 getter helper + 5 BL call sites) to ZV-E1 2.02 cpapp-b.bin.
100% volatile cpapp-b.bin RAM-only (0 B BK4/Backup_write; cold boot restores stock).

Usage:
  ZV_FW_DEV=<unpacked_0700_part_image_dev> python -I -B contrib/zv-e1/lens_af_bypass/build_lens_af.py
"""
from __future__ import annotations

import hashlib
import os
import struct
import subprocess
import sys
from pathlib import Path

from capstone import CS_ARCH_ARM, CS_MODE_THUMB, Cs
from unicorn import UC_ARCH_ARM, UC_ARCH_ARM64, UC_HOOK_CODE, UC_HOOK_INTR, UC_MODE_ARM, UC_MODE_THUMB, Uc
from unicorn import arm_const as R32
from unicorn import arm64_const as R64

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
CT6 = REPO / "windows/tools/camera_tests/CT6_memory_read_check"
HELPER = CT6 / "helper"
HELPER_ZV = CT6 / "helper_zv"

CP_BASE = 0x108000
CP_SHA256 = "8e1ee4c48ee1c94c9edd6fe71f6633b7ba689d71ca4998feb1a421bf7b49de2a"
SEN_SHA256 = "784e5159c2f4d3c7a108e5c53a3673e037c686e7e5a199d986eadedbb1492f58"

DESIGN = "lens_af_bypass_zv_v1"
HEADER_PATH = HELPER / f"expected_words_{DESIGN}.h"

CAVE_VA = 0xC44480
GETTER_STOCK_VA = 0xA7AE3E
COMPAT_FLAG_VA = 0x1A59D0A
CFG_BASE_VA = 0x11D7300  # [0x11d7300 + 0x17] override/debug byte

# Scoped 34 B helper (+ 2 B nop = 36 B = 9 words):
#   push {r1, r2}
#   movw r0, #0x9d0a; movt r0, #0x1a5; ldrb r0, [r0]; cmp r0, #1; bne done
#   movw r1, #0x7300; movt r1, #0x11d; ldrb r1, [r1, #0x17]; cbnz r1, done
#   movs r0, #0
# done:
#   pop {r1, r2}; bx lr; nop
HELPER_BYTES = bytes.fromhex(
    "06b4"          # push {r1, r2}
    "49f60a50"      # movw r0, #0x9d0a
    "c0f2a510"      # movt r0, #0x1a5
    "0078"          # ldrb r0, [r0]
    "0128"          # cmp r0, #1
    "06d1"          # bne +0xc -> pop {r1, r2}
    "47f20031"      # movw r1, #0x7300
    "c0f21d11"      # movt r1, #0x11d
    "c97d"          # ldrb r1, [r1, #0x17]
    "01b9"          # cbnz r1, +0 -> pop {r1, r2}
    "0020"          # movs r0, #0
    "06bc"          # pop {r1, r2}
    "7047"          # bx lr
    "00bf"          # nop (pad to 36 B)
)
assert len(HELPER_BYTES) == 36

HOOK_SITES = (
    ("info7", 0x3FF9D0),
    ("info8", 0x3FECFE),
    ("info3D", 0x3FEF8A),
    ("info3D_pub1", 0xA73FBC),
    ("info3D_pub2", 0xA74130),
)

GUARD_SPANS = (
    (0x108000, 16),
    (0xA7AE00, 16),
    (0xA7AE3E, 10),
    (0xC44470, 16),
    (0xC444A4, 16),
    (0x3FF9C0, 16),
    (0x3FF9D4, 16),
    (0x3FECEC, 16),
    (0x3FED04, 16),
    (0x3FEF78, 16),
    (0x3FEF90, 16),
    (0xA73FAC, 16),
    (0xA73FC0, 16),
    (0xA74120, 16),
    (0xA74134, 16),
)


def find_fw_dev() -> Path:
    raw = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("ZV_FW_DEV", "")
    if not raw:
        raise SystemExit("Set ZV_FW_DEV or pass unpacked 0700_part_image/dev directory as argv[1].")
    p = Path(raw)
    if not p.is_dir():
        raise SystemExit(f"Firmware directory not found: {p}")
    return p


def encode_thumb_bl(pc: int, target: int) -> bytes:
    off = target - (pc + 4)
    assert -0x1000000 <= off < 0x1000000 and (off & 1) == 0
    s = (off >> 24) & 1
    i1 = (off >> 23) & 1
    i2 = (off >> 22) & 1
    j1 = (~(i1 ^ s)) & 1
    j2 = (~(i2 ^ s)) & 1
    imm10 = (off >> 12) & 0x3FF
    imm11 = (off >> 1) & 0x7FF
    hw1 = 0xF000 | (s << 10) | imm10
    hw2 = 0xD000 | (j1 << 13) | (j2 << 11) | imm11
    return struct.pack("<HH", hw1, hw2)


def compute_patch_words(cp: bytes) -> list[tuple[int, bytes, bytes]]:
    words: list[tuple[int, bytes, bytes]] = []
    # Cave first (WORDS_ORDERED=1 ensures cave is written before hooks and zeroed after hooks)
    for off in range(0, len(HELPER_BYTES), 4):
        va = CAVE_VA + off
        old = cp[va - CP_BASE : va - CP_BASE + 4]
        assert old == b"\x00\x00\x00\x00", f"cave not zero at {hex(va)}"
        words.append((va, old, HELPER_BYTES[off : off + 4]))

    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    for name, va in HOOK_SITES:
        stock_bl = encode_thumb_bl(va, GETTER_STOCK_VA)
        assert cp[va - CP_BASE : va - CP_BASE + 4] == stock_bl, f"not stock BL at {name} {hex(va)}"
        new_bl = encode_thumb_bl(va, CAVE_VA)
        ins = list(md.disasm(new_bl, va))
        assert len(ins) == 1 and ins[0].mnemonic == "bl"
        if va % 4 == 0:
            words.append((va, stock_bl, new_bl))
        else:
            # va % 4 == 2: span two 4-byte aligned words around va
            w0 = va - 2
            w1 = va + 2
            old0 = cp[w0 - CP_BASE : w0 - CP_BASE + 4]
            old1 = cp[w1 - CP_BASE : w1 - CP_BASE + 4]
            new0 = old0[:2] + new_bl[:2]
            new1 = new_bl[2:] + old1[2:]
            words.append((w0, old0, new0))
            words.append((w1, old1, new1))
    return words


def _hx(b: bytes) -> str:
    return ", ".join(f"0x{x:02x}" for x in b)


def generate_header(cp: bytes, words: list[tuple[int, bytes, bytes]]) -> None:
    guards = []
    for va, ln in GUARD_SPANS:
        assert 0 < ln <= 16
        for pva, _, _ in words:
            assert not (va < pva + 4 and pva < va + ln), f"guard {hex(va)} overlaps {hex(pva)}"
        guards.append((va, cp[va - CP_BASE : va - CP_BASE + ln]))

    lines = [
        "/* Generated by contrib/zv-e1/lens_af_bypass/build_lens_af.py from ZV-E1 2.02 cpapp-b.bin. Do not edit. */",
        f'#define WORDS_DESIGN "{DESIGN}"',
        "#define WORDS_ORDERED 1",
        "struct ram_word { u32 address; u8 stock[4]; u8 changed[4]; };",
        "static const struct ram_word ram_words[] = {",
    ]
    for va, old, new in words:
        lines.append(f"    {{ 0x{va:x}, {{ {_hx(old)} }}, {{ {_hx(new)} }} }},")
    lines += [
        "};",
        "struct ram_guard { u32 address; u32 len; u8 bytes[16]; };",
        "static const struct ram_guard ram_guards[] = {",
    ]
    for va, b in guards:
        padded = _hx(b.ljust(16, b"\0"))
        lines.append(f"    {{ 0x{va:x}, {len(b)}, {{ {padded} }} }},")
    lines.append("};")
    HEADER_PATH.write_bytes(("\n".join(lines) + "\n").encode("utf8"))


def compile_libs(sen_path: Path) -> dict[str, Path]:
    cc = [
        sys.executable, "-m", "ziglang", "cc",
        "-target", "aarch64-linux-gnu", "-std=gnu11", "-O1",
        "-Wall", "-Wextra", "-Werror",
        "-fPIC", "-shared", "-nostdlib", "-ffreestanding",
        "-fno-stack-protector", "-fno-builtin", "-fno-asynchronous-unwind-tables",
        "-Wl,-soname,libJit.so", "-Wl,--no-undefined", "-Wl,-z,now", "-g0", "-s",
        "-Wl,-z,max-page-size=4096",
    ]
    built = {}
    for key, lvl in (("laf43", 43), ("laf16", 16), ("laf17", 17)):
        out = HELPER_ZV / f"libJit_zv_{key}.so"
        subprocess.run(
            cc + [f"-DLEVEL={lvl}", f'-DWORDS_H="{HEADER_PATH.name}"',
                  "-I", str(HELPER), str(HELPER / "readcheck.c"), str(sen_path), "-o", str(out)],
            check=True, cwd=HELPER, capture_output=True, text=True,
        )
        built[key] = out
    return built


def audit_elf(path: Path) -> dict:
    elf = path.read_bytes()
    assert len(elf) <= 65520, f"{path.name}: {len(elf)} > 65520"
    assert elf[:4] == b"\x7fELF" and elf[4] == 2 and elf[5] == 1
    e_type, e_machine = struct.unpack_from("<HH", elf, 0x10)
    assert e_type == 3 and e_machine == 183
    e_phoff, = struct.unpack_from("<Q", elf, 0x20)
    e_phentsize, e_phnum = struct.unpack_from("<HH", elf, 0x36)
    loads, dyn_ph = [], None
    for k in range(e_phnum):
        pt, pf, poff, pva, _, pfsz, pmsz, _ = struct.unpack_from("<IIQQQQQQ", elf, e_phoff + k * e_phentsize)
        if pt == 1:
            loads.append((pva, pfsz, pmsz, poff, pf))
        elif pt == 2:
            dyn_ph = (pva, pfsz, poff)
    assert dyn_ph is not None
    va_to_off = lambda va: next(poff + (va - pva) for pva, pfsz, _, poff, _ in loads if pva <= va < pva + pfsz)
    read_cstr = lambda off: elf[off : elf.index(b"\0", off)].decode("ascii")
    dyns = []
    for o in range(dyn_ph[2], dyn_ph[2] + dyn_ph[1], 16):
        t, v = struct.unpack_from("<qQ", elf, o)
        if t == 0:
            break
        dyns.append((t, v))
    dmap = {t: v for t, v in dyns}
    str_off = va_to_off(dmap[5])
    sym_off = va_to_off(dmap[6])
    needed = [read_cstr(str_off + v) for t, v in dyns if t == 1]
    assert needed == ["libsencore.so"], f"{path.name}: DT_NEEDED={needed}"
    assert read_cstr(str_off + dmap[14]) == "libJit.so"
    assert dmap.get(27, 0) == 8
    _, nchain = struct.unpack_from("<II", elf, va_to_off(dmap[4]))
    syms, undef = {}, set()
    for si in range(nchain):
        st_name, _, _, st_shndx, _, _ = struct.unpack_from("<IBBHQQ", elf, sym_off + si * 24)
        nm = read_cstr(str_off + st_name) if st_name else ""
        syms[si] = nm
        if si > 0 and st_shndx == 0:
            undef.add(nm)
    assert undef == {"_Z9dmm_allocjPj", "_Z8dmm_freej", "sen_dma_transfer"}
    relas = []
    for bt, st in ((7, 8), (23, 2)):
        if bt in dmap:
            roff = va_to_off(dmap[bt])
            for j in range(0, dmap[st], 24):
                r_off, r_info, r_add = struct.unpack_from("<QQq", elf, roff + j)
                relas.append((r_off, r_info & 0xFFFFFFFF, r_info >> 32, r_add))
    return {"bytes": elf, "loads": loads, "init_array_va": dmap[25], "syms": syms, "relas": relas}


def run_elf_on_cp_ram(elf_info: dict, ram: bytearray, readonly: bool = False, fail_write_num: int | None = None):
    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    mu.reg_write(R64.UC_ARM64_REG_CPACR_EL1, mu.reg_read(R64.UC_ARM64_REG_CPACR_EL1) | (3 << 20))
    LOAD_BASE, STUB_BASE, BUF_VA, BUF_PHYS, STACK_BASE, STOP_ADDR = (
        0x10000000, 0x20000000, 0x30000000, 0x410000000, 0x40000000, 0x50000000
    )
    for b, sz in ((LOAD_BASE, 0x100000), (STUB_BASE, 0x1000), (BUF_VA, 0x2000), (STACK_BASE, 0x100000), (STOP_ADDR, 0x1000)):
        mu.mem_map(b, sz)
    raw = elf_info["bytes"]
    for pva, pfsz, _, poff, _ in elf_info["loads"]:
        mu.mem_write(LOAD_BASE + pva, raw[poff : poff + pfsz])
    stubs = {"_Z9dmm_allocjPj": STUB_BASE, "_Z8dmm_freej": STUB_BASE + 16, "sen_dma_transfer": STUB_BASE + 32}
    for va in stubs.values():
        mu.mem_write(va, struct.pack("<I", 0xD65F03C0))
    for r_off, r_type, r_sym, r_add in elf_info["relas"]:
        val = (LOAD_BASE + r_add) if r_type == 1027 else stubs[elf_info["syms"][r_sym]]
        mu.mem_write(LOAD_BASE + r_off, struct.pack("<Q", val & 0xFFFFFFFFFFFFFFFF))

    st = {"handles": {}, "next_h": 1, "out": bytearray(), "dma_w": [], "dma_r": 0}

    def alloc(uc, *_):
        h = st["next_h"]
        st["next_h"] += 1
        st["handles"][h] = True
        uc.mem_write(uc.reg_read(R64.UC_ARM64_REG_X1), struct.pack("<I", h))
        uc.reg_write(R64.UC_ARM64_REG_X0, BUF_PHYS)
        uc.reg_write(R64.UC_ARM64_REG_PC, uc.reg_read(R64.UC_ARM64_REG_LR))

    def free(uc, *_):
        h = uc.reg_read(R64.UC_ARM64_REG_X0)
        assert st["handles"].pop(h, False)
        uc.reg_write(R64.UC_ARM64_REG_X0, 0)
        uc.reg_write(R64.UC_ARM64_REG_PC, uc.reg_read(R64.UC_ARM64_REG_LR))

    def dma(uc, *_):
        d = uc.reg_read(R64.UC_ARM64_REG_X0)
        src = uc.reg_read(R64.UC_ARM64_REG_X1)
        dst = uc.reg_read(R64.UC_ARM64_REG_X2)
        n = uc.reg_read(R64.UC_ARM64_REG_X3)
        assert n % 64 == 0 and 0 < n <= 4096
        if d == 0:
            assert dst == BUF_PHYS
            st["dma_r"] += 1
            uc.mem_write(BUF_VA, bytes(ram[src - CP_BASE : src - CP_BASE + n]))
            rc = 0
        else:
            assert d == 1 and not readonly and src == BUF_PHYS
            st["dma_w"].append(dst)
            if fail_write_num is not None and len(st["dma_w"]) == fail_write_num:
                rc = 1
            else:
                ram[dst - CP_BASE : dst - CP_BASE + n] = uc.mem_read(BUF_VA, n)
                rc = 0
        uc.reg_write(R64.UC_ARM64_REG_X0, rc)
        uc.reg_write(R64.UC_ARM64_REG_PC, uc.reg_read(R64.UC_ARM64_REG_LR))

    for fn, a in ((alloc, STUB_BASE), (free, STUB_BASE + 16), (dma, STUB_BASE + 32)):
        mu.hook_add(UC_HOOK_CODE, fn, begin=a, end=a + 3)

    def read_cstr(va: int) -> str:
        bs = bytearray()
        while (b := mu.mem_read(va + len(bs), 1)[0]) != 0:
            bs.append(b)
        return bs.decode("utf8", "replace")

    def svc(uc, *_):
        nr = uc.reg_read(R64.UC_ARM64_REG_X8)
        a = [uc.reg_read(getattr(R64, f"UC_ARM64_REG_X{i}")) for i in range(6)]
        rc = 0
        if nr == 56:
            path = read_cstr(a[1])
            if path.endswith("readcheck_result.txt"):
                rc = 10
            elif path == "/dev/mem":
                if readonly:
                    assert (a[2] & 3) == 0
                rc = 11
            elif path.startswith(("/proc/", "/sys/")) or path in ("/tmp", "/tmp_wbshd"):
                assert (a[2] & 3) == 0
                rc = 12
            else:
                raise AssertionError(f"unexpected open {path}")
        elif nr in (61, 63):
            rc = 0
        elif nr == 64:
            assert a[0] == 10
            st["out"] += uc.mem_read(a[1], a[2])
            rc = a[2]
        elif nr == 222:
            assert a[4] == 11
            if readonly:
                assert a[2] == 1
            rc = BUF_VA
        elif nr not in (57, 175, 215):
            raise AssertionError(f"unexpected syscall {nr}")
        uc.reg_write(R64.UC_ARM64_REG_X0, rc)

    mu.hook_add(UC_HOOK_INTR, svc)
    mu.reg_write(R64.UC_ARM64_REG_SP, STACK_BASE + 0xF0000)
    mu.reg_write(R64.UC_ARM64_REG_LR, STOP_ADDR)
    ctor = struct.unpack("<Q", mu.mem_read(LOAD_BASE + elf_info["init_array_va"], 8))[0]
    mu.emu_start(ctor, STOP_ADDR, count=50_000_000)
    assert not st["handles"]
    return st["out"].decode("utf8", "replace"), st


def _mk_thumb_uc(cp_image: bytes) -> Uc:
    mu = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    mu.mem_map(0x100000, 0x2000000)
    mu.mem_write(CP_BASE, cp_image)
    return mu


def emu_thumb2_lens_af(stock_cp: bytes, patched_cp: bytes) -> int:
    """Verify classifier, scoped getter, info3D filter bypass, and pub1/pub2 branches in Unicorn ARM32 Thumb-2."""
    cases = 0
    STOP = 0x01F00000
    SP = 0x019F0000

    # 1. Classifier 0xa7adfc + scoped helper at CAVE_VA
    for lens_id, cfg_val, exp_flag, exp_scoped in (
        (0x8050, 0, 0, 0),   # Native Sony lens
        (0xC530, 0, 1, 0),   # 3rd-party lens -> classifier sets 1, scoped helper returns 0
        (0xD123, 0, 1, 0),   # 3rd-party lens -> classifier sets 1, scoped helper returns 0
        (0xFFFF, 0, 0, 0),   # Unrecognized / manual -> untouched (0)
        (0xC530, 1, 1, 1),   # Config override == 1 -> preserved as 1
        (0xC530, 2, 0, 0),   # Unknown config == 2 -> preserved as 0
    ):
        mu = _mk_thumb_uc(patched_cp)
        mu.mem_write(CFG_BASE_VA + 0x17, bytes([cfg_val]))
        mu.reg_write(R32.UC_ARM_REG_R0, lens_id)
        mu.reg_write(R32.UC_ARM_REG_SP, SP)
        mu.reg_write(R32.UC_ARM_REG_LR, STOP)
        mu.emu_start(0xA7ADFC | 1, STOP, count=200)
        assert mu.mem_read(COMPAT_FLAG_VA, 1)[0] == exp_flag
        # Now call scoped getter at CAVE_VA preserving r1/r2
        mu.reg_write(R32.UC_ARM_REG_R1, 0xCAFEBABE)
        mu.reg_write(R32.UC_ARM_REG_R2, 0xDEADBEEF)
        mu.reg_write(R32.UC_ARM_REG_LR, STOP)
        mu.emu_start(CAVE_VA | 1, STOP, count=200)
        assert mu.reg_read(R32.UC_ARM_REG_R0) == exp_scoped
        assert mu.reg_read(R32.UC_ARM_REG_R1) == 0xCAFEBABE
        assert mu.reg_read(R32.UC_ARM_REG_R2) == 0xDEADBEEF
        assert mu.reg_read(R32.UC_ARM_REG_SP) == SP
        cases += 1

    # 2. info3D caller (0x3fef8a..0x3fef98) -> info3D_flt (0xa7b166) clears +0x2a..+0x3f on stock, preserves on patched!
    for img, is_patched in ((stock_cp, False), (patched_cp, True)):
        mu = _mk_thumb_uc(img)
        mu.mem_write(COMPAT_FLAG_VA, bytes([1]))  # 3rd-party lens detected
        pkt = 0x01920000
        orig_cap = bytes([0xFF, 0xFF])
        orig_prof = bytes(range(0x10, 0x26))
        mu.mem_write(pkt + 0x21, orig_cap)
        mu.mem_write(pkt + 0x2A, orig_prof)
        # Stub out 0x612d5c (ARM32 bzero(r0, r1) reached via blx #0x612d5c)
        def hook_bzero(uc, *_):
            p = uc.reg_read(R32.UC_ARM_REG_R0)
            n = uc.reg_read(R32.UC_ARM_REG_R1)
            uc.mem_write(p, b"\x00" * n)
            uc.reg_write(R32.UC_ARM_REG_PC, uc.reg_read(R32.UC_ARM_REG_LR))

        mu.hook_add(UC_HOOK_CODE, hook_bzero, begin=0x612D5C, end=0x612D60)
        mu.reg_write(R32.UC_ARM_REG_R4, pkt)
        mu.reg_write(R32.UC_ARM_REG_SP, SP)
        mu.emu_start(0x3FEF8A | 1, 0x3FEF98, count=500)
        got_cap = bytes(mu.mem_read(pkt + 0x21, 2))
        got_prof = bytes(mu.mem_read(pkt + 0x2A, 0x16))
        if is_patched:
            assert got_cap == orig_cap and got_prof == orig_prof
        else:
            assert got_prof == b"\x00" * 0x16
        cases += 1

    # 3. info7 (0x3ff9d0..0x3ff9de) & info8 (0x3fecfe..0x3fed0c) skip filter BL on patched when 3rd-party lens
    for start_va, end_va, flt_va in (
        (0x3FF9D0, 0x3FF9DE, 0xA7AE4A),
        (0x3FECFE, 0x3FED0C, 0xA7AE96),
    ):
        for img, expect_flt in ((stock_cp, True), (patched_cp, False)):
            mu = _mk_thumb_uc(img)
            mu.mem_write(COMPAT_FLAG_VA, bytes([1]))
            hit = []
            mu.hook_add(UC_HOOK_CODE, lambda uc, *_: (hit.append(1), uc.emu_stop()), begin=flt_va, end=flt_va + 1)
            mu.reg_write(R32.UC_ARM_REG_R4, 0x01920000)
            mu.reg_write(R32.UC_ARM_REG_SP, SP)
            mu.emu_start(start_va | 1, end_va, count=200)
            assert bool(hit) == expect_flt
            cases += 1

    # 4. info3D pub1 (0xa73fbc) & pub2 (0xa74130) proceed to publish instead of taking filtered bailout
    for start_va, bail_va, ok_va in (
        (0xA73FBC, 0xA740CE, 0xA73FCA),
        (0xA74130, 0xA7419E, 0xA74136),
    ):
        for img, expect_ok in ((stock_cp, False), (patched_cp, True)):
            mu = _mk_thumb_uc(img)
            mu.mem_write(COMPAT_FLAG_VA, bytes([1]))
            mu.mem_write(0x01930000, struct.pack("<I", 0x01940000))
            mu.reg_write(R32.UC_ARM_REG_SB, 0x01930000)
            mu.reg_write(R32.UC_ARM_REG_SP, SP)
            out = []
            mu.hook_add(UC_HOOK_CODE, lambda uc, *_: (out.append("bail"), uc.emu_stop()), begin=bail_va, end=bail_va + 1)
            mu.hook_add(UC_HOOK_CODE, lambda uc, *_: (out.append("ok"), uc.emu_stop()), begin=ok_va, end=ok_va + 1)
            mu.emu_start(start_va | 1, STOP, count=200)
            assert out == (["ok"] if expect_ok else ["bail"])
            cases += 1

    # 5. Unhooked caller 0x3f96be still sees stock getter return 1
    mu = _mk_thumb_uc(patched_cp)
    mu.mem_write(COMPAT_FLAG_VA, bytes([1]))
    mu.reg_write(R32.UC_ARM_REG_SP, SP)
    mu.emu_start(0x3F96BE | 1, 0x3F96C2, count=100)
    assert mu.reg_read(R32.UC_ARM_REG_R0) == 1
    cases += 1
    return cases


def verify_all(cp: bytes, built: dict[str, Path], words: list[tuple[int, bytes, bytes]]) -> dict:
    e43, e16, e17 = (audit_elf(built[k]) for k in ("laf43", "laf16", "laf17"))
    stock = bytearray(cp)
    want = bytearray(cp)
    for va, _, new in words:
        want[va - CP_BASE : va - CP_BASE + 4] = new

    ram = bytearray(stock)
    rep, st = run_elf_on_cp_ram(e43, ram, readonly=True)
    assert "verdict: READY:" in rep and not st["dma_w"] and ram == stock

    rep, st = run_elf_on_cp_ram(e16, ram)
    assert "DONE: every site holds the target bytes (apply)" in rep and ram == want
    # Verify cave words (0xc44480..0xc444a0) were DMA-written BEFORE hook words
    assert st["dma_w"][0] < 0xC444A4 and st["dma_w"][0] >= 0xC44480

    rep, st = run_elf_on_cp_ram(e16, ram)
    assert "NOTHING TO DO" in rep and not st["dma_w"]

    rep, st = run_elf_on_cp_ram(e43, ram, readonly=True)
    assert "verdict: APPLIED:" in rep and not st["dma_w"]

    rep, st = run_elf_on_cp_ram(e17, ram)
    assert "DONE: every site holds the target bytes (put back)" in rep and ram == stock
    # Verify hooks were unhooked BEFORE cave was zeroed
    assert st["dma_w"][-1] >= 0xC44480

    ref_cases = 0
    for va, _ in GUARD_SPANS:
        bad = bytearray(stock)
        bad[va - CP_BASE] ^= 1
        snap = bytes(bad)
        rep, st = run_elf_on_cp_ram(e16, bad)
        assert "nothing is written" in rep and not st["dma_w"] and bytes(bad) == snap
        ref_cases += 1
    for va, _, _ in words:
        bad = bytearray(stock)
        bad[va - CP_BASE + 2] ^= 1
        snap = bytes(bad)
        rep, st = run_elf_on_cp_ram(e16, bad)
        assert "nothing is written" in rep and not st["dma_w"] and bytes(bad) == snap
        ref_cases += 1

    rb_cases = 0
    for lib, start in ((e16, stock), (e17, want)):
        for n in range(1, len(words) + 1):
            r = bytearray(start)
            rep, _ = run_elf_on_cp_ram(lib, r, fail_write_num=n)
            assert "NOT DONE: a step failed" in rep and r == start
            rb_cases += 1

    t2 = emu_thumb2_lens_af(bytes(stock), bytes(want))
    return {"refusals": ref_cases, "rollbacks": rb_cases, "thumb2": t2, "words": len(words)}


def main() -> None:
    fw_dev = find_fw_dev()
    cp = (fw_dev / "nflasha8_unpacked/cpapp-b.bin").read_bytes()
    sen_path = fw_dev / "nflasha15_unpacked/lib/libsencore.so"
    assert hashlib.sha256(cp).hexdigest() == CP_SHA256
    assert hashlib.sha256(sen_path.read_bytes()).hexdigest() == SEN_SHA256

    words = compute_patch_words(cp)
    generate_header(cp, words)
    built = compile_libs(sen_path)
    stats = verify_all(cp, built, words)
    for p in built.values():
        print(f"  {p.name:20s} {p.stat().st_size:6d} B  sha256={hashlib.sha256(p.read_bytes()).hexdigest()}")
    print(f"SUMMARY: 3 ELF audited | words={stats['words']} refusals={stats['refusals']} rollbacks={stats['rollbacks']} thumb2={stats['thumb2']} | ALL PASS")


if __name__ == "__main__":
    main()
