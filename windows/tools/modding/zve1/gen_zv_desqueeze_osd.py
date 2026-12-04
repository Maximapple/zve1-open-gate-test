"""ZV-E1 2.02 (zve1_202) clean-room generator for:
  - desqueeze_af_zv_v1      (steps d43 check, d44 apply, d45 putback): cpActAfWindow + cpActTrackingFrame de-squeeze rescaling + HDMI r0==2 rect gate
  - anamorphic_17_18x_zv_v1 (steps d46 check, d47 apply, d48 putback): 1.7x / 1.8x anamorphic de-squeeze ratios alongside 1.3x / 2.0x

Offline-verified volatile RAM patch design only (never flashed; never run on physical hardware).
100% volatile RAM-only (zero flash/NVRAM writes; BKID 0x02cf1744 is read-only checked in appFw.so and never written).

Usage:
  python -B windows/tools/modding/zve1/gen_zv_desqueeze_osd.py --cp <cpapp-b.bin> [--appfw <appFw.so>] [--compile --sencore <libsencore.so>]
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

LOAD_BASE = 0x108000
CPAPP_SHA256 = "8e1ee4c48ee1c94c9edd6fe71f6633b7ba689d71ca4998feb1a421bf7b49de2a"
APPFW_SHA256 = "88146fa5f5844b45de9f20ab5f1750aa6e821e10658af37f88ce7d4d76a833f8"

CAVE_WINDOW = (0x00C43ED0, 0x00C44380)
D_CODE_VA = 0x00C43ED0
D_PRE_GUARD_VA = 0x00C43EC0
X_CODE_VA = 0x00C44110
X_PRE_GUARD_VA = 0x00C44100

DRV_GLOBAL = 0x017F2728  # IMAGER (0x17f1f64) + 0x7c4: current drive mode ID (0x8c0/0x28c0 NTSC, 0x820/0x2820 PAL)
BKID_DSQ = 0x02CF1744
DSQ_SETTING_ID = 0x07C3

REPO = Path(__file__).resolve().parents[4]
DESIGNS_DIR = REPO / "windows/tools/modding/designs"
HELPER_DIR = REPO / "windows/tools/camera_tests/CT6_memory_read_check/helper"
HELPER_ZV_DIR = REPO / "windows/tools/camera_tests/CT6_memory_read_check/helper_zv"


def find_zig_cc():
    """Return command prefix for zig cc (either `sys.executable -m ziglang cc` or sibling `python-zig cc`)."""
    r = subprocess.run([sys.executable, "-c", "import ziglang"], capture_output=True)
    if r.returncode == 0:
        return [sys.executable, "-m", "ziglang", "cc"]
    pz = Path(sys.executable).resolve().parent / "python-zig"
    if pz.is_file():
        return [str(pz), "cc"]
    exe = shutil.which("python-zig")
    if exe:
        return [exe, "cc"]
    zig = shutil.which("zig")
    if zig:
        return [zig, "cc"]
    raise RuntimeError("No zig / python-zig compiler found in current Python environment or PATH")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read_cp(cp: bytes, va: int, n: int) -> bytes:
    off = va - LOAD_BASE
    assert 0 <= off and off + n <= len(cp), f"VA {va:#x}+{n} outside cpapp-b.bin"
    return cp[off : off + n]


def encode_thumb2_bl(src: int, dst: int) -> bytes:
    """Encode 32-bit Thumb-2 BL from src to dst (even Thumb destination address)."""
    assert src % 2 == 0 and dst % 2 == 0
    off = dst - (src + 4)
    assert -(1 << 24) <= off < (1 << 24), f"BL offset out of range: {off:#x}"
    imm = off & 0x1FFFFFF
    s = (imm >> 24) & 1
    i1 = (imm >> 23) & 1
    i2 = (imm >> 22) & 1
    j1 = (i1 ^ 1) ^ s
    j2 = (i2 ^ 1) ^ s
    imm10 = (imm >> 12) & 0x3FF
    imm11 = (imm >> 1) & 0x7FF
    hw1 = 0xF000 | (s << 10) | imm10
    hw2 = 0xD000 | (j1 << 13) | (j2 << 11) | imm11
    return struct.pack("<HH", hw1, hw2)


def assemble_thumb2(zig_cc, asm_src: str, base_addr: int, syms: dict) -> tuple:
    """Assemble Thumb-2 + VFPv3-D16 source at base_addr and extract .text bytes and symbol addresses."""
    with tempfile.TemporaryDirectory() as td:
        td_p = Path(td)
        s_path = td_p / "cave.S"
        ld_path = td_p / "cave.ld"
        elf_path = td_p / "cave.elf"
        s_path.write_text(asm_src, encoding="ascii")
        ld_lines = [f"{k} = {v:#x};" for k, v in syms.items()]
        ld_lines.append(f"SECTIONS {{ . = {base_addr:#x}; .text : {{ *(.text*) }} }}")
        ld_path.write_text("\n".join(ld_lines) + "\n", encoding="ascii")
        subprocess.run(
            zig_cc
            + [
                "-target",
                "arm-linux-gnueabihf",
                "-mthumb",
                "-mcpu=cortex_a9",
                "-mfpu=vfpv3-d16",
                "-nostdlib",
                f"-Wl,-T,{ld_path}",
                "-Wl,-e,0",
                str(s_path),
                "-o",
                str(elf_path),
            ],
            check=True,
        )
        elf = elf_path.read_bytes()

    e_shoff = struct.unpack_from("<I", elf, 32)[0]
    e_shentsize, e_shnum, e_shstrndx = struct.unpack_from("<HHH", elf, 46)
    shdrs = [struct.unpack_from("<10I", elf, e_shoff + i * e_shentsize) for i in range(e_shnum)]
    shstr_off = shdrs[e_shstrndx][4]

    def get_name(table_off: int, idx: int) -> str:
        end = elf.find(b"\x00", table_off + idx)
        return elf[table_off + idx : end].decode("ascii", "ignore")

    text_bytes = None
    symtab = None
    strtab_off = None
    for sh in shdrs:
        name = get_name(shstr_off, sh[0])
        if name == ".text":
            assert sh[3] == base_addr, f".text addr {sh[3]:#x} != {base_addr:#x}"
            text_bytes = elf[sh[4] : sh[4] + sh[5]]
        elif sh[1] == 2:
            symtab = sh
        elif name == ".strtab":
            strtab_off = sh[4]
    assert text_bytes is not None and symtab is not None and strtab_off is not None
    sym_map = {}
    for off in range(0, symtab[5], symtab[9]):
        st_name, st_value = struct.unpack_from("<II", elf, symtab[4] + off)
        if st_name:
            sym_map[get_name(strtab_off, st_name)] = st_value
    return text_bytes, sym_map


def check_appfw_bkid_readonly(appfw: bytes) -> dict:
    """Clean-room read-only verification of BKID 0x02cf1744 in ZV-E1 2.02 appFw.so."""
    assert sha256_bytes(appfw) == APPFW_SHA256, "appFw.so SHA-256 mismatch"
    # Verify BKID 0x02cf1744 and setting ID 0x7c3 in backup metadata tables and lookup/sync calls
    assert struct.unpack_from("<4I", appfw, 0x45D5D80) == (BKID_DSQ, 0, DSQ_SETTING_ID, 1)
    assert struct.unpack_from("<4I", appfw, 0x45FC318) == (BKID_DSQ, 0, DSQ_SETTING_ID, 1)
    assert struct.unpack_from("<4I", appfw, 0x4610978) == (BKID_DSQ, 0, DSQ_SETTING_ID, 1)
    assert struct.unpack_from("<4I", appfw, 0x50D1988) == (DSQ_SETTING_ID, 0, 3, BKID_DSQ)
    # Verify mov w0, #0x1744; movk w0, #0x2cf, lsl #16 at 0x2e7fec0 and 0x2f64700
    for va in (0x2E7FEC0, 0x2F64700):
        w0, w1 = struct.unpack_from("<2I", appfw, va)
        assert (w0, w1) == (0x5282E880, 0x72A059E0), f"appFw.so {va:#x}: {w0:#x} {w1:#x}"
    return {
        "bkid": f"{BKID_DSQ:#010x}",
        "setting_id": f"{DSQ_SETTING_ID:#x}",
        "sync_ref": "0x2e7fec0",
        "save_ref": "0x2f64700",
        "policy": "read-only documented only; NEVER written (zero NVRAM/flash writes)",
    }


def build_desqueeze_af(cp: bytes, zig_cc) -> tuple:
    assert all(b == 0 for b in read_cp(cp, D_PRE_GUARD_VA, 0x1A0)), "D16 cave region not zero"
    # Verify cpapp-b.bin table invariants used by the cave
    assert [struct.unpack_from("<I", read_cp(cp, 0xCAB860 + 4 * i, 4))[0] for i in range(8)] == [2, 1, 0, 3, 0, 3, 0, 4]
    assert struct.unpack("<d", read_cp(cp, 0x128710, 8))[0] == 480.0
    assert struct.unpack("<d", read_cp(cp, 0x128718, 8))[0] == 640.0
    assert struct.unpack("<d", read_cp(cp, 0x129698, 8))[0] == 480.0
    assert struct.unpack("<d", read_cp(cp, 0x1296A0, 8))[0] == 640.0

    asm = r"""
.syntax unified
.thumb
.fpu vfpv3-d16
.text

/* 0x128628: r0 = panel_idx, r1 = dsq - 1, lr = 0x12862d, exit = lr + 0xd6 = 0x128703 */
.global d_hook_af
.thumb_func
d_hook_af:
    push {r4, r5, r6, lr}
    add lr, lr, #0xd6
    str lr, [sp, #12]
    mov r6, r0
    movw r2, #0xb3e0
    movt r2, #0xe9
    movw r3, #480
    vmov s14, r3
    vcvt.f64.s32 d7, s14
    vdiv.f64 d7, d7, d8
    vmul.f64 d4, d7, d10
    vmul.f64 d5, d1, d0
    vmul.f64 d6, d7, d9
    vmov.f64 d0, d2
    vmov.f64 d2, d4
    vmov.f64 d1, d5
    vmov.f64 d3, d6
    bl d_check_common_m1
    pop {r4, r5, r6, pc}

/* 0x1295b4: r0 = dsq, r5 = panel_idx, lr = 0x1295b9, exit = lr + 0xd0 = 0x129689 (r5 = result) */
.global d_hook_trk
.thumb_func
d_hook_trk:
    push {r4, r5, r6, lr}
    add lr, lr, #0xd0
    str lr, [sp, #12]
    mov r6, r5
    subs r1, r0, #1
    mov r0, r6
    movw r2, #0xb458
    movt r2, #0xe9
    movw r3, #480
    vmov s14, r3
    vcvt.f64.s32 d7, s14
    vdiv.f64 d7, d7, d8
    vmul.f64 d4, d7, d9
    vmul.f64 d5, d13, d14
    vmul.f64 d6, d7, d10
    vmov.f64 d0, d11
    vmov.f64 d2, d4
    vmov.f64 d1, d5
    vmov.f64 d3, d6
    bl d_check_common_m1
    str r0, [sp, #4]
    pop {r4, r5, r6, pc}

d_check_common_m1:
    push {lr}
    cmp r1, #7
    bhi 1f
    movw r3, #0xb860
    movt r3, #0xca
    ldr r1, [r3, r1, lsl #2]
    b 2f
1:
    movs r1, #0
2:
    add.w r0, r0, r0, lsl #2
    add.w r0, r2, r0, lsl #3
    add.w r0, r0, r1, lsl #3

    vcvtr.s32.f64 s0, d0
    vcvtr.s32.f64 s2, d2
    vcvtr.s32.f64 s4, d1
    vcvtr.s32.f64 s6, d3
    vmov r1, s0
    vmov r2, s2
    vmov r3, s4
    vmov ip, s6

    cmp r6, #2
    beq zv_check_hdmi

    ldrsh r4, [r0, #0]
    subs r4, r1, r4
    adds r4, r4, #5
    cmp r4, #10
    bhi zv_check_2b

    ldrsh r4, [r0, #4]
    subs r4, r3, r4
    adds r4, r4, #5
    cmp r4, #10
    bhi zv_check_2b

    cmn r2, #5
    blt zv_fail
    cmp ip, #160
    blt zv_fail
    add r4, r2, ip
    movw r5, #485
    cmp r4, r5
    ble zv_ok
    b zv_fail

zv_check_hdmi:
    cmn r1, #5
    blt zv_fail
    cmn r2, #5
    blt zv_fail
    cmp r3, #160
    blt zv_fail
    cmp ip, #160
    blt zv_fail
    add r4, r1, r3
    movw r5, #645
    cmp r4, r5
    bgt zv_fail
    add r4, r2, ip
    movw r5, #485
    cmp r4, r5
    ble zv_ok
    b zv_fail

zv_check_2b:
    subs r4, r1, #60
    cmp r4, #60
    bhi zv_fail
    movw r5, #430
    subs r4, r3, r5
    cmp r4, #70
    bhi zv_fail
    add r4, r3, r1, lsl #1
    subw r4, r4, #632
    cmp r4, #16
    bhi zv_fail
    cmp r2, #100
    blt zv_fail
    cmp ip, #200
    blt zv_fail
    add r4, r2, ip
    movw r5, #380
    cmp r4, r5
    bgt zv_fail

zv_ok:
    movs r0, #1
    pop {pc}
zv_fail:
    movs r0, #0
    pop {pc}
.balign 4
"""
    cave_code, syms = assemble_thumb2(zig_cc, asm, D_CODE_VA, {})
    assert len(cave_code) % 4 == 0 and D_CODE_VA + len(cave_code) <= X_PRE_GUARD_VA
    assert D_CODE_VA >= CAVE_WINDOW[0] and D_CODE_VA + len(cave_code) <= CAVE_WINDOW[1]

    hook_specs = [
        ("d44-af-hook", 0x128628, bytes.fromhex("b0ee423b"), "d_hook_af", "cpActAfWindow de-squeeze + HDMI r0==2 rect gate"),
        ("d44-trk-hook", 0x1295B4, bytes.fromhex("01380728"), "d_hook_trk", "cpActTrackingFrame de-squeeze + HDMI r0==2 rect gate"),
    ]
    guard_specs = [
        (D_PRE_GUARD_VA, 16, "zero padding before D16 cave"),
        (D_CODE_VA + len(cave_code), 16, "zero padding after D16 cave"),
        (0x128618, 16, "cpActAfWindow instructions before 0x128628"),
        (0x12862C, 16, "cpActAfWindow instructions after 0x128628"),
        (0x1295A4, 16, "cpActTrackingFrame instructions before 0x1295b4"),
        (0x1295B8, 16, "cpActTrackingFrame instructions after 0x1295b4"),
    ]

    words = [(D_CODE_VA + off, b"\x00" * 4, cave_code[off : off + 4]) for off in range(0, len(cave_code), 4)]
    patches_json = [{
        "id": "d44-cave",
        "binary": "cp_image",
        "file_off": f"{D_CODE_VA - LOAD_BASE:#x}",
        "ram_address": f"{D_CODE_VA:#x}",
        "length": len(cave_code),
        "old": ("00" * len(cave_code)),
        "new": cave_code.hex(),
        "code": True,
        "note": f"Thumb-2/VFP AF + Tracking + HDMI r0==2 cave ({len(cave_code)} B)",
    }]
    for pid, va, expected_old, sym, note in hook_specs:
        assert va % 4 == 0
        actual = read_cp(cp, va, 4)
        assert actual == expected_old, f"{pid} @ {va:#x}: {actual.hex()} != {expected_old.hex()}"
        ch = encode_thumb2_bl(va, syms[sym] & ~1)
        words.append((va, actual, ch))
        patches_json.append({
            "id": pid,
            "binary": "cp_image",
            "file_off": f"{va - LOAD_BASE:#x}",
            "ram_address": f"{va:#x}",
            "length": 4,
            "old": actual.hex(),
            "new": ch.hex(),
            "code": True,
            "note": note,
        })

    guards = []
    guards_json = []
    for ga, glen, gnote in guard_specs:
        gb = read_cp(cp, ga, glen)
        guards.append((ga, gb))
        guards_json.append({
            "binary": "cp_image",
            "file_off": f"{ga - LOAD_BASE:#x}",
            "ram_address": f"{ga:#x}",
            "length": glen,
            "bytes": gb.hex(),
            "note": gnote,
        })

    doc = {
        "schema_version": 1,
        "design": "desqueeze_af_zv_v1",
        "kind": "ram_words",
        "ordered": True,
        "build": "zve1_202",
        "version_txt": "32000_08.2025101101",
        "camera": "ZV-E1, firmware 2.02",
        "title": "De-Squeeze AF & Tracking Box Fix + HDMI r0==2 Overlays (d43/d44/d45)",
        "status": "offline-emulated only, not yet tested on physical hardware",
        "persistent_writes": False,
        "artifact_sha256": {"cp_image": CPAPP_SHA256},
        "step_check": "d43",
        "step_apply": "d44",
        "step_putback": "d45",
        "cave_range": [f"{D_CODE_VA:#x}", f"{D_CODE_VA + len(cave_code):#x}"],
        "nvram_af_lock_note": f"BKID {BKID_DSQ:#010x} (setting {DSQ_SETTING_ID:#x}) is never written; zero NVRAM/flash writes.",
        "patches": patches_json,
        "guards": guards_json,
    }
    return words, guards, doc


def build_anamorphic_17_18x(cp: bytes, zig_cc) -> tuple:
    assert all(b == 0 for b in read_cp(cp, X_PRE_GUARD_VA, 0x260)), "X16 cave region not zero"
    assert read_cp(cp, 0x1F5C88, 4) == bytes.fromhex("03000000")
    assert read_cp(cp, 0x1F6272, 2) == bytes.fromhex("0324")

    drv_lo = DRV_GLOBAL & 0xFFFF
    drv_hi = (DRV_GLOBAL >> 16) & 0xFFFF
    syms_in = {
        "ret_lcd_calc": 0x6BA866 + 1,
        "ret_hdmi_calc": 0x1F62B4 + 1,
        "ret_hdmi_none": 0x1F6314 + 1,
    }
    asm = f"""
.syntax unified
.thumb
.fpu vfpv3-d16
.text

/* Hooked via BL from 0x6ba824 in desqueeze_ratio (r0 = code; slot 3=1.7x, slot 4=1.8x) */
.global x_hook_lcd
.thumb_func
x_hook_lcd:
    ldr.w r8, [r7, #0x10]
    cmp r0, #3
    beq x_lcd_new
    cmp r0, #4
    beq x_lcd_new
    bx lr
x_lcd_new:
    add sp, #0
    mov r5, r0
    cmp r6, #2
    beq 1f
    cmp r6, #5
    it ne
    bxne lr
    cmp r5, #3
    beq 53f
    mov.w sb, #5
    movs r6, #17
    b.w ret_lcd_calc
53:
    mov.w sb, #90
    movw r6, #289
    b.w ret_lcd_calc
1:
    bl x_is_lcd_3x2
    cmp r5, #3
    beq 23f
    /* 1.8x */
    cbnz r0, 28f
    mov.w sb, #5
    movs r6, #16
    b.w ret_lcd_calc
28:
    mov.w sb, #10
    movs r6, #27
    b.w ret_lcd_calc
23:
    /* 1.7x */
    cbnz r0, 27f
    mov.w sb, #45
    movs r6, #136
    b.w ret_lcd_calc
27:
    mov.w sb, #20
    movs r6, #51
    b.w ret_lcd_calc

/* Hooked via BL from 0x1f6264 in hdmi_desqueeze_ratio */
.global x_hook_hdmi
.thumb_func
x_hook_hdmi:
    push {{lr}}
    mov r0, r6
    blx r1
    ldrb r2, [r0]
    cmp r2, #3
    beq x_hdmi_new
    cmp r2, #4
    beq x_hdmi_new
    pop {{pc}}
x_hdmi_new:
    add sp, #4
    mov r5, r2
    ldr r0, [r6]
    ldr.w r1, [r0, #0x4a8]
    mov r0, r6
    blx r1
    cmp r0, #2
    beq 2f
    cmp r0, #5
    beq 4f
    cmp r0, #0x16
    beq 4f
    ldr r0, [r6]
    ldr.w r1, [r0, #0x468]
    mov r0, r6
    blx r1
    cmp r0, #5
    beq 4f
    cmp r0, #2
    it ne
    bne.w ret_hdmi_none
2:
    bl x_is_hdmi_3x2
    cmp r5, #3
    beq 23f
    /* 1.8x (r4=num, r5=den) */
    cbnz r0, 28f
    movs r4, #5
    movs r5, #16
    b.w ret_hdmi_calc
28:
    movs r4, #10
    movs r5, #27
    b.w ret_hdmi_calc
23:
    /* 1.7x */
    cbnz r0, 27f
    movs r4, #45
    movs r5, #136
    b.w ret_hdmi_calc
27:
    movs r4, #20
    movs r5, #51
    b.w ret_hdmi_calc
4:
    cmp r5, #4
    beq 43f
    movs r4, #90
    movw r5, #289
    b.w ret_hdmi_calc
43:
    movs r4, #5
    movs r5, #17
    b.w ret_hdmi_calc

x_is_lcd_3x2:
    push {{lr}}
    movw r0, #0x5c88
    movt r0, #0x1f
    ldrb r0, [r0]
    cbz r0, 9f
    bl is_drv_3x2
    pop {{pc}}
9:
    movs r0, #1
    pop {{pc}}

x_is_hdmi_3x2:
    push {{lr}}
    movw r0, #0x6272
    movt r0, #0x1f
    ldrb r0, [r0]
    cmp r0, #0x03
    bne 9f
    bl is_drv_3x2
    pop {{pc}}
9:
    movs r0, #1
    pop {{pc}}

is_drv_3x2:
    movw r0, #{drv_lo:#x}
    movt r0, #{drv_hi:#x}
    ldrh r0, [r0]
    ubfx r0, r0, #0, #13
    cmp.w r0, #0x8c0
    it ne
    cmpne.w r0, #0x820
    ite eq
    moveq r0, #1
    movne r0, #0
    bx lr
.balign 4
"""
    cave_code, syms = assemble_thumb2(zig_cc, asm, X_CODE_VA, syms_in)
    assert len(cave_code) % 4 == 0
    assert X_CODE_VA >= CAVE_WINDOW[0] and X_CODE_VA + len(cave_code) <= CAVE_WINDOW[1]

    hook_specs = [
        ("d47-SetDeSqueeze-34", 0x6B6298, bytes.fromhex("032938bf"), bytes.fromhex("052938bf"), None, "Allow codes 3 (1.7x) & 4 (1.8x) alongside 1.3x & 2.0x"),
        ("d47-lcd-hook", 0x6BA824, bytes.fromhex("d7f81080"), None, "x_hook_lcd", "desqueeze_ratio slots 3 (1.7x) & 4 (1.8x)"),
        ("d47-hdmi-hook", 0x1F6264, bytes.fromhex("30468847"), None, "x_hook_hdmi", "hdmi_desqueeze_ratio slots 3 (1.7x) & 4 (1.8x)"),
    ]
    guard_specs = [
        (X_PRE_GUARD_VA, 16, "zero padding before X16 cave"),
        (X_CODE_VA + len(cave_code), 16, "zero padding after X16 cave"),
        (0x1F6260, 4, "hdmi_desqueeze_ratio before 0x1f6264"),
        (0x1F6268, 8, "hdmi_desqueeze_ratio after 0x1f6264"),
        (0x6BA820, 4, "desqueeze_ratio before 0x6ba824"),
        (0x6BA828, 8, "desqueeze_ratio after 0x6ba824"),
        (0x6B6288, 16, "SetDeSqueeze prologue before 0x6b6298"),
        (0x6B629C, 16, "SetDeSqueeze body after 0x6b6298"),
    ]

    words = [(X_CODE_VA + off, b"\x00" * 4, cave_code[off : off + 4]) for off in range(0, len(cave_code), 4)]
    patches_json = [{
        "id": "d47-cave",
        "binary": "cp_image",
        "file_off": f"{X_CODE_VA - LOAD_BASE:#x}",
        "ram_address": f"{X_CODE_VA:#x}",
        "length": len(cave_code),
        "old": ("00" * len(cave_code)),
        "new": cave_code.hex(),
        "code": True,
        "note": f"Thumb-2 1.7x/1.8x anamorphic ratio cave ({len(cave_code)} B)",
    }]
    for pid, va, expected_old, lit_new, sym, note in hook_specs:
        assert va % 4 == 0
        actual = read_cp(cp, va, 4)
        assert actual == expected_old, f"{pid} @ {va:#x}: {actual.hex()} != {expected_old.hex()}"
        ch = lit_new if lit_new is not None else encode_thumb2_bl(va, syms[sym] & ~1)
        words.append((va, actual, ch))
        patches_json.append({
            "id": pid,
            "binary": "cp_image",
            "file_off": f"{va - LOAD_BASE:#x}",
            "ram_address": f"{va:#x}",
            "length": 4,
            "old": actual.hex(),
            "new": ch.hex(),
            "code": True,
            "note": note,
        })

    guards = []
    guards_json = []
    for ga, glen, gnote in guard_specs:
        gb = read_cp(cp, ga, glen)
        guards.append((ga, gb))
        guards_json.append({
            "binary": "cp_image",
            "file_off": f"{ga - LOAD_BASE:#x}",
            "ram_address": f"{ga:#x}",
            "length": glen,
            "bytes": gb.hex(),
            "note": gnote,
        })

    doc = {
        "schema_version": 1,
        "design": "anamorphic_17_18x_zv_v1",
        "kind": "ram_words",
        "ordered": True,
        "build": "zve1_202",
        "version_txt": "32000_08.2025101101",
        "camera": "ZV-E1, firmware 2.02",
        "title": "1.7x / 1.8x Anamorphic De-Squeeze Ratios alongside 1.3x / 2.0x (d46/d47/d48)",
        "status": "offline-emulated only, not yet tested on physical hardware",
        "persistent_writes": False,
        "artifact_sha256": {"cp_image": CPAPP_SHA256},
        "step_check": "d46",
        "step_apply": "d47",
        "step_putback": "d48",
        "cave_range": [f"{X_CODE_VA:#x}", f"{X_CODE_VA + len(cave_code):#x}"],
        "patches": patches_json,
        "guards": guards_json,
    }
    return words, guards, doc


def emit_words_header(path: Path, design_name: str, words: list, guards: list) -> None:
    hx = lambda b: ", ".join(f"0x{x:02x}" for x in b)
    for a, o, n in words:
        assert a % 4 == 0 and len(o) == 4 and len(n) == 4 and o != n
    for ga, gb in guards:
        assert 0 < len(gb) <= 16
        assert not any(ga < a + 4 and a < ga + len(gb) for a, _, _ in words), f"guard {ga:#x} overlaps site"
    assert len({a for a, _, _ in words}) == len(words), "duplicate word site"
    out = [
        f"/* Generated by windows/tools/modding/zve1/gen_zv_desqueeze_osd.py for {design_name} (ZV-E1 2.02). Do not edit. */",
        f"/* {len(words)} ordered 32-bit word site(s), {len(guards)} guard(s). */",
        f'#define WORDS_DESIGN "{design_name}"',
        "#define WORDS_ORDERED 1",
        "struct ram_word { u32 address; u8 stock[4]; u8 changed[4]; };",
        "static const struct ram_word ram_words[] = {",
    ]
    out += [f"    {{ 0x{a:x}, {{ {hx(o)} }}, {{ {hx(n)} }} }}," for a, o, n in words]
    out += [
        "};",
        "struct ram_guard { u32 address; u32 len; u8 bytes[16]; };",
        "static const struct ram_guard ram_guards[] = {",
    ]
    pad16 = lambda gb: hx(gb.ljust(16, b"\x00"))
    out += [f"    {{ 0x{ga:x}, {len(gb)}, {{ {pad16(gb)} }} }}," for ga, gb in guards]
    out += ["};"]
    path.write_bytes(("\n".join(out) + "\n").encode("utf8"))


def check_disjoint_repo(packs: list) -> None:
    """Verify new packs are disjoint from each other and from all existing ZV-E1 designs and headers."""
    ranges = []
    for name, words, guards in packs:
        r = [(a, a + 4) for a, _, _ in words] + [(ga, ga + len(gb)) for ga, gb in guards]
        ranges.append((name, r))
    for i, (na, ra) in enumerate(ranges):
        for nb, rb in ranges[i + 1 :]:
            for sa, ea in ra:
                for sb, eb in rb:
                    assert not (sa < eb and sb < ea), f"cross-pack overlap {na} [{sa:#x}..{ea:#x}) vs {nb} [{sb:#x}..{eb:#x})"

    for p in sorted(DESIGNS_DIR.glob("*.json")):
        if p.name in ("desqueeze_af_zv_v1.json", "anamorphic_17_18x_zv_v1.json"):
            continue
        d = json.loads(p.read_text(encoding="utf8"))
        for key in ("patches", "sites", "guards"):
            for item in d.get(key, []):
                if item.get("binary") not in (None, "cp_image", "cpapp-b.bin", "coprocessor"):
                    continue
                addr_s = item.get("ram_address") or item.get("address")
                if not addr_s:
                    continue
                sb = int(addr_s, 16)
                ln = item.get("length") or (len(item.get("bytes", item.get("old", ""))) // 2)
                eb = sb + ln
                for name, ra in ranges:
                    for sa, ea in ra:
                        assert not (sa < eb and sb < ea), f"{name} overlaps {p.name} ({key}) at {sa:#x}..{ea:#x} vs {sb:#x}..{eb:#x}"

    for h in sorted(HELPER_DIR.glob("expected_*.h")):
        if h.name in ("expected_words_desqueeze_af_zv_v1.h", "expected_words_anamorphic_17_18x_zv_v1.h"):
            continue
        txt = h.read_text(encoding="utf8")
        for m in re.finditer(r"0x([0-9a-fA-F]+)", txt):
            addr = int(m.group(1), 16)
            for name, ra in ranges:
                for sa, ea in ra:
                    if sa - 16 <= addr < ea + 16:
                        # Check exact word/guard collision only for 0xc43ec0..0xc44380 or hook sites
                        assert not (sa <= addr < ea), f"{name} overlaps {h.name} at {addr:#x}"


def compile_steps(zig_cc, sencore: Path) -> dict:
    assert sencore.is_file(), f"libsencore.so not found at {sencore}"
    cflags = [
        "-target", "aarch64-linux-gnu", "-std=gnu11", "-O1", "-Wall", "-Wextra", "-Werror",
        "-fPIC", "-shared", "-nostdlib", "-ffreestanding", "-fno-stack-protector", "-fno-builtin",
        "-fno-asynchronous-unwind-tables", "-Wl,-soname,libJit.so", "-Wl,--no-undefined",
        "-Wl,-z,now", "-g0", "-s", "-Wl,-z,max-page-size=4096",
    ]
    builds = [
        ("d43", 43, "expected_words_desqueeze_af_zv_v1.h"),
        ("d44", 44, "expected_words_desqueeze_af_zv_v1.h"),
        ("d45", 45, "expected_words_desqueeze_af_zv_v1.h"),
        ("d46", 46, "expected_words_anamorphic_17_18x_zv_v1.h"),
        ("d47", 47, "expected_words_anamorphic_17_18x_zv_v1.h"),
        ("d48", 48, "expected_words_anamorphic_17_18x_zv_v1.h"),
    ]
    results = {}
    for step, lvl, hdr in builds:
        out_so = HELPER_ZV_DIR / f"libJit_zv_{step}.so"
        cmd = zig_cc + cflags + [
            f"-DLEVEL={lvl}",
            f'-DWORDS_H="{hdr}"',
            "-I", str(HELPER_DIR),
            str(HELPER_DIR / "readcheck.c"),
            str(sencore),
            "-o", str(out_so),
        ]
        subprocess.run(cmd, check=True)
        blob = out_so.read_bytes()
        results[step] = (out_so.name, sha256_bytes(blob), len(blob))
        assert len(blob) < 65520, f"{out_so.name} too large: {len(blob)}"
    return results


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cp", default=os.environ.get("ZVE1_CPAPP", ""), help="path to ZV-E1 2.02 cpapp-b.bin (read-only)")
    ap.add_argument("--appfw", default=os.environ.get("ZVE1_APPFW", ""), help="optional path to ZV-E1 2.02 appFw.so for BKID 0x02cf1744 read-only check")
    ap.add_argument("--sencore", default=os.environ.get("ZVE1_SENCORE", ""), help="path to ZV-E1 2.02 libsencore.so (for --compile)")
    ap.add_argument("--compile", action="store_true", help="compile libJit_zv_d43..d48.so")
    args = ap.parse_args()

    if not args.cp:
        raise SystemExit("Pass --cp <path/to/cpapp-b.bin> or set ZVE1_CPAPP")
    cp = Path(args.cp).read_bytes()
    assert sha256_bytes(cp) == CPAPP_SHA256, "cpapp-b.bin SHA-256 mismatch"
    zig_cc = find_zig_cc()

    d_words, d_guards, d_doc = build_desqueeze_af(cp, zig_cc)
    x_words, x_guards, x_doc = build_anamorphic_17_18x(cp, zig_cc)

    if args.appfw:
        d_doc["nvram_af_lock_check"] = check_appfw_bkid_readonly(Path(args.appfw).read_bytes())

    check_disjoint_repo([
        ("desqueeze_af_zv_v1", d_words, d_guards),
        ("anamorphic_17_18x_zv_v1", x_words, x_guards),
    ])

    DESIGNS_DIR.mkdir(parents=True, exist_ok=True)
    (DESIGNS_DIR / "desqueeze_af_zv_v1.json").write_bytes((json.dumps(d_doc, indent=1) + "\n").encode("utf8"))
    (DESIGNS_DIR / "anamorphic_17_18x_zv_v1.json").write_bytes((json.dumps(x_doc, indent=1) + "\n").encode("utf8"))
    emit_words_header(HELPER_DIR / "expected_words_desqueeze_af_zv_v1.h", "desqueeze_af_zv_v1", d_words, d_guards)
    emit_words_header(HELPER_DIR / "expected_words_anamorphic_17_18x_zv_v1.h", "anamorphic_17_18x_zv_v1", x_words, x_guards)

    print("desqueeze_af_zv_v1:", len(d_words), "words,", len(d_guards), "guards, cave", d_doc["cave_range"])
    print("anamorphic_17_18x_zv_v1:", len(x_words), "words,", len(x_guards), "guards, cave", x_doc["cave_range"])

    if args.compile:
        if not args.sencore:
            raise SystemExit("--compile requires --sencore <path/to/libsencore.so> or ZVE1_SENCORE")
        built = compile_steps(zig_cc, Path(args.sencore))
        for step, (name, sha, size) in built.items():
            print(f"{sha} {size} {name} ({step})")


if __name__ == "__main__":
    main()
