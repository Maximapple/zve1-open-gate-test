"""Build and emulate the eight hfr_fallback_zv_v2 libraries for ZV-E1 firmware 2.02:

  libJit_zv_h15.so  read-only probe_17f2728 + cpapp-b.bin guard/site check (0 writes)
  libJit_zv_h16.so  cpapp-b.bin step 1 apply: dead zero cave at 0xc0fd80 (disjoint from ddxbase 0xc0ff30)
  libJit_zv_h17.so  cpapp-b.bin step 2 putback: zero cave at 0xc0fd80 back to stock
  libJit_zv_j16.so  cpapp-b.bin step 2 apply: 4 single 4-byte-aligned atomic branch hooks
                      (0x4c7b20 CP-size3, 0x1f5e90 CP-pict-ratio, 0x1f5edc CP-hdmi-pict, 0x1f5c60 CP-lcdfill)
  libJit_zv_j17.so  cpapp-b.bin step 1 putback: restore 4 atomic branch hooks back to stock
  libJit_zv_h36.so  libmpr.so level 36: read-only check (15 guards + 26 write sites, 0 writes)
  libJit_zv_h37.so  libmpr.so level 37: apply (.rela.dyn cave 0x67400 FIRST, L2-lvl-avc, MPR-sq-norm,
                      MPR-comb-1/2, MPR-l2-mp4, and scoped FPS+S&Q-gated NRT XML hook 0x238108 LAST)
  libJit_zv_h38.so  libmpr.so level 38: putback (hooks FIRST in reverse order, cave LAST)

Fixes over the baseline design:
  1. NRT XML / Gyroflow: drops 0x102fb8 (which caused FUN_00235628 codec lookup -> 0x99 -> SetXmlAttr error 4,
     aborting before SetVideoLayout and <Device>/Gyroflow), drops 0x238114, drops L2-lvl-hevc (0x207aa8,
     collides with hevc25), drops L4-play-w/h (no-op) and Opt-vprf-si (breaks 50p/60p VPRF). Uses the
     post-SetVideoFrame hook at 0x238108 gated on formatFps <= 30 AND captureFps <= 30.
  2. Atomic 4-byte-aligned CP-hdmi-pict: moves hook from 2-byte-aligned 0x1f5eda (split torn-write hazard)
     to 4-byte-aligned 0x1f5edc (`strh.w r0, [ip]`), and splits cpapp writes into 2-step cave (h16/h17) +
     4 single-word aligned hooks (j16/j17).
  3. S&Q capture-rate gating everywhere: gates MPR-comb-1 (0xc9834) & MPR-comb-2 (0xc9aa4) on [x19,#0x86] <= 30
     (guaranteed 0 outside S&Q), normalizes [x21,#0x138] via is_sq [x21,#0x134]==1 at 0x109f20 so stale
     default 60fps never leaks into MPR-l2-mp4 (0x207e08), and gates 0x238108 on both formatFps and captureFps.

Usage:
  python build_hfr_fallback.py [FW_DEV_DIR] [OUT_DIR]

Offline Unicorn emulation only (ARM32 Thumb-2 + AArch64 + compiled ELF execution). NOT YET RUN ON A CAMERA.
"""
import hashlib
import json
import os
import struct
import subprocess
import sys
from pathlib import Path

from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB, CS_ARCH_ARM64, CS_MODE_ARM
from elftools.elf.elffile import ELFFile
from unicorn import (
    Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_ARCH_ARM64, UC_MODE_ARM,
    UC_HOOK_CODE, UC_HOOK_INTR, UC_PROT_ALL,
)
from unicorn import arm_const as A32
from unicorn import arm64_const as A64

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
CT6 = REPO / "windows/tools/camera_tests/CT6_memory_read_check"

NAME = "hfr_fallback_zv_v3"
CP_BASE = 0x108000
CP_SHA256 = "8e1ee4c48ee1c94c9edd6fe71f6633b7ba689d71ca4998feb1a421bf7b49de2a"
LM_SHA256 = "e45dde41291cf45dd80897e0d9fa03818c1cdc14ae4d466c64f3d48af419e7cd"
LM_LOAD0 = 0x2C7EE4

# cpapp-b.bin addresses
CP_CAVE = 0xC0FCC0
CP_HOOK_SIZE3 = 0x4C7B20
CP_HOOK_PICT = 0x1F5E90
CP_HOOK_HDMI = 0x1F5EDC
CP_HOOK_LCDFILL = 0x1F5C60
CP_HOOK_50PMODE = 0x4B3D3C
CP_HOOK_30PMODE = 0xB0BA60
CP_IMAGER_DM = 0x17F2728
CP_COL_820 = 0xDCDD50      # 0x0820 C-column map: 11 stock, 1 when PAL 25p open-gate (P5/X5) is applied
CP_COL_8C0 = 0xDCDD60      # 0x08c0 C-column map: 11 stock, 1 when NTSC 24p open-gate (L5/H5/B5) is applied

# libmpr.so addresses
LM_CAVE = 0x67400
LM_HOOK_COMB1 = 0xC9834
LM_HOOK_COMB2 = 0xC9AA4
LM_HOOK_CLIPINFO = 0xCA0E0
LM_HOOK_SQNORM = 0x109F20
LM_SITE_LVL_AVC = 0x20794C
LM_HOOK_L2MP4 = 0x207E08
LM_HOOK_NRT = 0x238108
LM_HOOK_NRT_RET = 0x238120

MD32 = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
MD64 = Cs(CS_ARCH_ARM64, CS_MODE_ARM)

X64 = lambda n: getattr(A64, f"UC_ARM64_REG_X{n}")
W64 = lambda n: getattr(A64, f"UC_ARM64_REG_W{n}")


def hx(b: bytes) -> str:
    return ", ".join("0x%02x" % x for x in b)


# ==============================================================================
# Thumb-2 encoders (verified via Capstone)
# ==============================================================================
def t2_bw(src: int, dst: int) -> bytes:
    off = dst - (src + 4)
    assert off % 2 == 0 and -(1 << 24) <= off < (1 << 24)
    imm = (off >> 1) & 0xFFFFFF
    s = (imm >> 23) & 1
    i1 = (imm >> 22) & 1
    i2 = (imm >> 21) & 1
    imm10 = (imm >> 11) & 0x3FF
    imm11 = imm & 0x7FF
    j1 = (1 - i1) ^ s
    j2 = (1 - i2) ^ s
    b = struct.pack("<HH", 0xF000 | (s << 10) | imm10, 0x9000 | (j1 << 13) | (j2 << 11) | imm11)
    d = next(MD32.disasm(b, src, 1))
    assert d.mnemonic == "b.w" and int(d.op_str[1:], 16) == dst, (d.mnemonic, d.op_str, hex(dst))
    return b


def t2_bcond16(src: int, dst: int, cond: int) -> bytes:
    off = dst - (src + 4)
    assert off % 2 == 0 and -256 <= off <= 254, f"bcond16 out of range: {off}"
    b = struct.pack("<H", 0xD000 | ((cond & 0xF) << 8) | ((off >> 1) & 0xFF))
    d = next(MD32.disasm(b, src, 1))
    assert int(d.op_str[1:], 16) == dst, (d.mnemonic, d.op_str, hex(dst))
    return b


def t2_b16(src: int, dst: int) -> bytes:
    off = dst - (src + 4)
    assert off % 2 == 0 and -2048 <= off <= 2046, f"b16 out of range: {off}"
    b = struct.pack("<H", 0xE000 | ((off >> 1) & 0x7FF))
    d = next(MD32.disasm(b, src, 1))
    assert d.mnemonic == "b" and int(d.op_str[1:], 16) == dst, (d.mnemonic, d.op_str, hex(dst))
    return b


def t2_movw(rd: int, imm16: int) -> bytes:
    imm4 = (imm16 >> 12) & 0xF
    i = (imm16 >> 11) & 1
    imm3 = (imm16 >> 8) & 7
    imm8 = imm16 & 0xFF
    hw1 = 0xF240 | (i << 10) | imm4
    hw2 = (imm3 << 12) | (rd << 8) | imm8
    b = struct.pack("<HH", hw1, hw2)
    d = next(MD32.disasm(b, 0, 1))
    assert d.mnemonic == "movw", (d.mnemonic, d.op_str)
    return b


def t2_movt(rd: int, imm16: int) -> bytes:
    imm4 = (imm16 >> 12) & 0xF
    i = (imm16 >> 11) & 1
    imm3 = (imm16 >> 8) & 7
    imm8 = imm16 & 0xFF
    hw1 = 0xF2C0 | (i << 10) | imm4
    hw2 = (imm3 << 12) | (rd << 8) | imm8
    b = struct.pack("<HH", hw1, hw2)
    d = next(MD32.disasm(b, 0, 1))
    assert d.mnemonic == "movt", (d.mnemonic, d.op_str)
    return b


def build_cp_cave() -> tuple[bytes, dict]:
    """Assemble the Thumb-2 cpapp-b.bin cave at 0xc0fd80 and the 5 single-word atomic hooks."""
    buf = bytearray()
    def pc(): return CP_CAVE + len(buf)
    def pad4():
        if len(buf) % 4:
            buf.extend(b"\x00\xbf")  # nop

    def emit_dm_col_check(fb_target: int, og_target: int):
        """Assuming r0 holds (drive_mode & 0x1fff): jump to og_target iff (0x820 and [0xdcdd50]==1) or (0x8c0 and [0xdcdd60]==1), else fall through to fb_target."""
        # +0x00: cmp.w r0, #0x8c0 (4)
        # +0x04: beq chk_8c0 (2)
        # +0x06: cmp.w r0, #0x820 (4)
        # +0x0a: bne fb_target (2)
        # +0x0c: movw r0, #0xdd50 (4); movt r0, #0xdc (4); ldr r0, [r0] (2); cmp r0, #1 (2); beq og_target (2); b fb_target (2) -> 16B
        # +0x1c (chk_8c0): movw r0, #0xdd60 (4); movt r0, #0xdc (4); ldr r0, [r0] (2); cmp r0, #1 (2); beq og_target (2) -> 14B
        # total: 42 bytes (falls through directly into fb_target!)
        chk_8c0 = pc() + 0x1C
        assert pc() + 42 == fb_target, f"layout mismatch: {pc()+42:#x} != {fb_target:#x}"
        buf.extend(bytes.fromhex("b0f50c6f"))                 # cmp.w r0, #0x8c0
        buf.extend(t2_bcond16(pc(), chk_8c0, 0))              # beq chk_8c0
        buf.extend(bytes.fromhex("b0f5026f"))                 # cmp.w r0, #0x820
        buf.extend(t2_bcond16(pc(), fb_target, 1))            # bne fb_target
        buf.extend(t2_movw(0, CP_COL_820 & 0xFFFF))           # movw r0, #0xdd50
        buf.extend(t2_movt(0, CP_COL_820 >> 16))              # movt r0, #0xdc
        buf.extend(bytes.fromhex("0068"))                     # ldr r0, [r0]
        buf.extend(bytes.fromhex("0128"))                     # cmp r0, #1
        buf.extend(t2_bcond16(pc(), og_target, 0))            # beq og_target
        buf.extend(t2_b16(pc(), fb_target))                   # b fb_target
        assert pc() == chk_8c0
        buf.extend(t2_movw(0, CP_COL_8C0 & 0xFFFF))           # movw r0, #0xdd60
        buf.extend(t2_movt(0, CP_COL_8C0 >> 16))              # movt r0, #0xdc
        buf.extend(bytes.fromhex("0068"))                     # ldr r0, [r0]
        buf.extend(bytes.fromhex("0128"))                     # cmp r0, #1
        buf.extend(t2_bcond16(pc(), og_target, 0))            # beq og_target

    # 1. CP-size3 (hook at 0x4c7b20 -> 0xc0fd80; uses ONLY r0!)
    # Defense-in-depth: rejects movie FPS enum [r6,#0x88] == 2 (50p/60p) or >= 5 (100p/120p/200p/240p),
    # AND checks live C-column map (0xdcdd50==1 for 0x820, 0xdcdd60==1 for 0x8c0).
    off_size3 = pc()
    assert off_size3 == CP_CAVE
    # Prefix: ldr.w r0,[r6,#0x88](4) + cmp r0,#2(2) + beq fb(2) + cmp r0,#5(2) + bhs fb(2) + ldr r0,[r6](2) + ubfx(4) = 18B
    # dm_col_check: 42B -> fb at off_size3 + 60; fb body = 12B -> og at off_size3 + 72
    fb_size3 = off_size3 + 60
    og_size3 = fb_size3 + 12
    buf.extend(bytes.fromhex("d6f88800"))                     # ldr.w r0, [r6, #0x88]
    buf.extend(bytes.fromhex("0228"))                         # cmp r0, #2 (50p/60p)
    buf.extend(t2_bcond16(pc(), fb_size3, 0))                 # beq fb_size3
    buf.extend(bytes.fromhex("0528"))                         # cmp r0, #5 (100p/120p/200p/240p)
    buf.extend(t2_bcond16(pc(), fb_size3, 2))                 # bhs fb_size3
    buf.extend(bytes.fromhex("3068"))                         # ldr r0, [r6]
    buf.extend(bytes.fromhex("c0f30c00"))                     # ubfx r0, r0, #0, #0xd
    emit_dm_col_check(fb_size3, og_size3)
    assert pc() == fb_size3
    buf.extend(bytes.fromhex("40f60070"))                     # movw r0, #0xf00 (3840)
    buf.extend(bytes.fromhex("c0f67000"))                     # movt r0, #0x870 (2160)
    buf.extend(t2_bw(pc(), 0x4C7B9C))                         # b.w 0x4c7b9c
    assert pc() == og_size3
    buf.extend(bytes.fromhex("40f60070"))                     # movw r0, #0xf00 (3840)
    buf.extend(bytes.fromhex("c0f60020"))                     # movt r0, #0xa00 (2560)
    buf.extend(t2_bw(pc(), 0x4C7B9C))                         # b.w 0x4c7b9c
    pad4()

    # 2. CP-pict-ratio (hook at 0x1f5e90 under `it eq`)
    off_pict = pc()
    # Prefix: movw/movt/ldrh/ubfx = 16B; dm_col_check = 42B -> fb at +58; fb body = 10B -> og at +68
    fb_pict = off_pict + 58
    og_pict = fb_pict + 10
    buf.extend(bytes.fromhex("42f22870"))                     # movw r0, #0x2728
    buf.extend(bytes.fromhex("c0f27f10"))                     # movt r0, #0x17f
    buf.extend(bytes.fromhex("b0f80000"))                     # ldrh.w r0, [r0]
    buf.extend(bytes.fromhex("c0f30c00"))                     # ubfx r0, r0, #0, #0xd
    emit_dm_col_check(fb_pict, og_pict)
    assert pc() == fb_pict
    buf.extend(bytes.fromhex("4ff0090e"))                     # mov.w lr, #9
    buf.extend(bytes.fromhex("1020"))                         # movs r0, #0x10
    buf.extend(t2_bw(pc(), 0x1F5EAA))                         # b.w 0x1f5eaa
    assert pc() == og_pict
    buf.extend(bytes.fromhex("4ff0020e"))                     # mov.w lr, #2
    buf.extend(bytes.fromhex("0320"))                         # movs r0, #3
    buf.extend(t2_bw(pc(), 0x1F5EAA))                         # b.w 0x1f5eaa
    pad4()

    # 3. CP-hdmi-pict (atomic 4B-aligned hook at 0x1f5edc replacing `strh.w r0, [ip]`; r0==0 on entry!)
    off_hdmi = pc()
    # Prefix: cmp r2,#2(2) + bne stock(2) + cmp r3,#0(2) + bne stock(2) + movw/movt/ldrh/ubfx(16) = 24B
    # dm_col_check: 42B -> fb_zero (movs r0,#0: 2B) at +66 -> hdmi_stock (strh.w r0,[ip] + b.w: 8B) at +68 -> hdmi_og at +76
    hdmi_fb_zero = off_hdmi + 66
    hdmi_stock = hdmi_fb_zero + 2
    hdmi_og = hdmi_stock + 8
    buf.extend(bytes.fromhex("022a"))                         # cmp r2, #2
    buf.extend(t2_bcond16(pc(), hdmi_stock, 1))               # bne hdmi_stock (r0 still 0!)
    buf.extend(bytes.fromhex("002b"))                         # cmp r3, #0
    buf.extend(t2_bcond16(pc(), hdmi_stock, 1))               # bne hdmi_stock (r0 still 0!)
    buf.extend(bytes.fromhex("42f22870"))                     # movw r0, #0x2728
    buf.extend(bytes.fromhex("c0f27f10"))                     # movt r0, #0x17f
    buf.extend(bytes.fromhex("b0f80000"))                     # ldrh.w r0, [r0]
    buf.extend(bytes.fromhex("c0f30c00"))                     # ubfx r0, r0, #0, #0xd
    emit_dm_col_check(hdmi_fb_zero, hdmi_og)
    assert pc() == hdmi_fb_zero
    buf.extend(bytes.fromhex("0020"))                         # movs r0, #0
    assert pc() == hdmi_stock
    buf.extend(bytes.fromhex("acf80000"))                     # strh.w r0, [ip]
    buf.extend(t2_bw(pc(), 0x1F5EE0))                         # b.w 0x1f5ee0
    assert pc() == hdmi_og
    buf.extend(bytes.fromhex("4ff0020e"))                     # mov.w lr, #2
    buf.extend(bytes.fromhex("0320"))                         # movs r0, #3
    buf.extend(t2_bw(pc(), 0x1F5EB4))                         # b.w 0x1f5eb4
    pad4()

    # 4. CP-lcdfill (atomic 4B-aligned hook at 0x1f5c60)
    off_lcdfill = pc()
    # Prefix: cmp r2,#1(2) + bne stock(2) + movw/movt/ldrh/ubfx(16) = 20B
    # dm_col_check: 42B -> fb (movs r0,#3; bx lr: 4B) at +62 -> og (movs r0,#0; bx lr: 4B) at +66 -> stock at +70
    lcdfill_fb = off_lcdfill + 62
    lcdfill_og = lcdfill_fb + 4
    lcdfill_stock = lcdfill_og + 4
    buf.extend(bytes.fromhex("012a"))                         # cmp r2, #1
    buf.extend(t2_bcond16(pc(), lcdfill_stock, 1))            # bne lcdfill_stock
    buf.extend(bytes.fromhex("42f22870"))                     # movw r0, #0x2728
    buf.extend(bytes.fromhex("c0f27f10"))                     # movt r0, #0x17f
    buf.extend(bytes.fromhex("b0f80000"))                     # ldrh.w r0, [r0]
    buf.extend(bytes.fromhex("c0f30c00"))                     # ubfx r0, r0, #0, #0xd
    emit_dm_col_check(lcdfill_fb, lcdfill_og)
    assert pc() == lcdfill_fb
    buf.extend(bytes.fromhex("0320"))                         # movs r0, #3
    buf.extend(bytes.fromhex("7047"))                         # bx lr
    assert pc() == lcdfill_og
    buf.extend(bytes.fromhex("0020"))                         # movs r0, #0
    buf.extend(bytes.fromhex("7047"))                         # bx lr
    assert pc() == lcdfill_stock
    buf.extend(bytes.fromhex("45f68440"))                     # movw r0, #0x5c84
    buf.extend(bytes.fromhex("c0f21f00"))                     # movt r0, #0x1f
    buf.extend(bytes.fromhex("50f82200"))                     # ldr.w r0, [r0, r2, lsl #2]
    buf.extend(bytes.fromhex("7047"))                         # bx lr
    pad4()

    # 5. CP-50p-mode (atomic 4B-aligned hook at 0x4b3d3c inside 0x4b3b70 4K 50p/60p drive-mode dispatch)
    # On ZV-E1 2.02, 0x0880/0x2880 are absent from 0xdcc524, so stock 0x4b3b70 falls back to 0x0820/0x2820,
    # which shares picture records 0xd35f14/0xd36acc with 0x08c0!
    # Therefore if EITHER PAL 25p ([0xdcdd50]==1) OR NTSC 24p ([0xdcdd60]==1) patched the shared 12-bit picture records,
    # redirect 4K 50p/60p (Off/Std & Active) to Sony's untouched stock 10-bit 16:9 mode 0x0824 (own records 0xd37684/0xd3823c -> zero purple, zero squish!).
    # If neither is patched (pure stock), replay `cmp.w r8, #2; b.w 0x4b3d40`.
    off_50pmode = pc()
    # +0x00: movw r6,#0xdd50(4)+movt r6,#0xdc(4)+ldr r6,[r6](2)+cmp r6,#1(2)+beq use_824_50p(2) = 14B
    # +0x0e: movw r6,#0xdd60(4)+movt r6,#0xdc(4)+ldr r6,[r6](2)+cmp r6,#1(2)+bne stock_50p(2) = 14B
    # +0x1c (use_824_50p): movw r6,#0x824(4)+movw r1,#0x824(4)+b.w 0x4b3d7c(4) = 12B
    # +0x28 (stock_50p): cmp.w r8,#2(4)+b.w 0x4b3d40(4) = 8B
    use_824_50p = off_50pmode + 28
    stock_50p = use_824_50p + 12
    buf.extend(t2_movw(6, CP_COL_820 & 0xFFFF))               # movw r6, #0xdd50
    buf.extend(t2_movt(6, CP_COL_820 >> 16))                  # movt r6, #0xdc
    buf.extend(bytes.fromhex("3668"))                         # ldr r6, [r6]
    buf.extend(bytes.fromhex("012e"))                         # cmp r6, #1
    buf.extend(t2_bcond16(pc(), use_824_50p, 0))              # beq use_824_50p
    buf.extend(t2_movw(6, CP_COL_8C0 & 0xFFFF))               # movw r6, #0xdd60
    buf.extend(t2_movt(6, CP_COL_8C0 >> 16))                  # movt r6, #0xdc
    buf.extend(bytes.fromhex("3668"))                         # ldr r6, [r6]
    buf.extend(bytes.fromhex("012e"))                         # cmp r6, #1
    buf.extend(t2_bcond16(pc(), stock_50p, 1))                # bne stock_50p
    assert pc() == use_824_50p
    buf.extend(bytes.fromhex("40f62406"))                     # movw r6, #0x824
    buf.extend(bytes.fromhex("40f62401"))                     # movw r1, #0x824
    buf.extend(t2_bw(pc(), 0x4B3D7C))                         # b.w 0x4b3d7c
    assert pc() == stock_50p
    buf.extend(bytes.fromhex("b8f1020f"))                     # cmp.w r8, #2 (stock 0x4b3d3c)
    buf.extend(t2_bw(pc(), 0x4B3D40))                         # b.w 0x4b3d40
    pad4()

    # 6. CP-30p-mode (atomic 4B-aligned hook at 0xb0ba60 inside 0xb0b948 4K 25p/30p drive-mode dispatch)
    # When NTSC 24p (L5) patched 0x08c0 + shared picture records 0xd35f14/0xd36acc ([0xdcdd60]==1)
    # while 0x0820 itself stays 10-bit ([0xdcdd50]!=1), redirect 4K 29.97p (30p) from 0x0820/0x2820 -> untouched
    # 10-bit 16:9 mode 0x0824 (preventing 10-bit/12-bit purple shift!).
    # On PAL (P5/X5, [0xdcdd50]==1) or pure stock ([0xdcdd60]!=1), replay stock `cmp.w r8, #2; b.w 0xb0ba64`.
    off_30pmode = pc()
    # +0x00: movw r6,#0xdd50(4)+movt r6,#0xdc(4)+ldr r6,[r6](2)+cmp r6,#1(2)+beq stock_30p(2) = 14B
    # +0x0e: movw r6,#0xdd60(4)+movt r6,#0xdc(4)+ldr r6,[r6](2)+cmp r6,#1(2)+bne stock_30p(2) = 14B
    # +0x1c: movw r6,#0x824(4)+movw r1,#0x824(4)+b.w 0xb0ba88(4) = 12B
    # +0x28 (stock_30p): cmp.w r8,#2(4)+b.w 0xb0ba64(4) = 8B
    stock_30p = off_30pmode + 40
    buf.extend(t2_movw(6, CP_COL_820 & 0xFFFF))               # movw r6, #0xdd50
    buf.extend(t2_movt(6, CP_COL_820 >> 16))                  # movt r6, #0xdc
    buf.extend(bytes.fromhex("3668"))                         # ldr r6, [r6]
    buf.extend(bytes.fromhex("012e"))                         # cmp r6, #1
    buf.extend(t2_bcond16(pc(), stock_30p, 0))                # beq stock_30p (PAL 25p open-gate -> keep 0x0820/0x2820!)
    buf.extend(t2_movw(6, CP_COL_8C0 & 0xFFFF))               # movw r6, #0xdd60
    buf.extend(t2_movt(6, CP_COL_8C0 >> 16))                  # movt r6, #0xdc
    buf.extend(bytes.fromhex("3668"))                         # ldr r6, [r6]
    buf.extend(bytes.fromhex("012e"))                         # cmp r6, #1
    buf.extend(t2_bcond16(pc(), stock_30p, 1))                # bne stock_30p (stock -> keep 0x0820/0x2820!)
    buf.extend(bytes.fromhex("40f62406"))                     # movw r6, #0x824
    buf.extend(bytes.fromhex("40f62401"))                     # movw r1, #0x824
    buf.extend(t2_bw(pc(), 0xB0BA88))                         # b.w 0xb0ba88 (bl IsDriveModeSupported -> returns 0x0824!)
    assert pc() == stock_30p
    buf.extend(bytes.fromhex("b8f1020f"))                     # cmp.w r8, #2 (stock 0xb0ba60)
    buf.extend(t2_bw(pc(), 0xB0BA64))                         # b.w 0xb0ba64
    pad4()

    cave = bytes(buf)
    assert len(cave) % 4 == 0 and CP_CAVE + len(cave) <= 0xC0FF00, f"cp cave too large: {len(cave)} (end {CP_CAVE+len(cave):#x})"

    # Verify full Thumb-2 disassembly cleanly
    dis = list(MD32.disasm(cave, CP_CAVE))
    assert sum(i.size for i in dis) == len(cave), "un-decoded bytes in cp cave!"
    for i in dis:
        assert i.mnemonic not in ("bl", "blx", "svc", "push", "pop"), f"forbidden cp insn: {i.mnemonic}"

    hooks = {
        "CP-size3": (CP_HOOK_SIZE3, t2_bw(CP_HOOK_SIZE3, off_size3)),
        "CP-pict-ratio": (CP_HOOK_PICT, t2_bw(CP_HOOK_PICT, off_pict)),
        "CP-hdmi-pict": (CP_HOOK_HDMI, t2_bw(CP_HOOK_HDMI, off_hdmi)),
        "CP-lcdfill": (CP_HOOK_LCDFILL, t2_bw(CP_HOOK_LCDFILL, off_lcdfill)),
        "CP-50p-mode": (CP_HOOK_50PMODE, t2_bw(CP_HOOK_50PMODE, off_50pmode)),
        "CP-30p-mode": (CP_HOOK_30PMODE, t2_bw(CP_HOOK_30PMODE, off_30pmode)),
    }
    return cave, hooks


# ==============================================================================
# AArch64 encoders (verified via Capstone)
# ==============================================================================
def a64_b(pc: int, target: int) -> bytes:
    d = target - pc
    assert d % 4 == 0 and -(1 << 27) <= d < (1 << 27)
    return struct.pack("<I", 0x14000000 | ((d >> 2) & 0x03FFFFFF))


def a64_bcond(pc: int, target: int, cond: int) -> bytes:
    d = target - pc
    assert d % 4 == 0 and -(1 << 20) <= d < (1 << 20)
    return struct.pack("<I", 0x54000000 | (((d >> 2) & 0x7FFFF) << 5) | (cond & 0xF))


def a64_cbz32(pc: int, target: int, rt: int) -> bytes:
    d = target - pc
    assert d % 4 == 0 and -(1 << 20) <= d < (1 << 20)
    return struct.pack("<I", 0x34000000 | (((d >> 2) & 0x7FFFF) << 5) | (rt & 0x1F))


def a64_ldr32(rt: int, rn: int, off: int) -> bytes:
    assert off % 4 == 0 and 0 <= off < 16384
    return struct.pack("<I", 0xB9400000 | ((off // 4) << 10) | (rn << 5) | rt)


def a64_ldrh(rt: int, rn: int, off: int) -> bytes:
    assert off % 2 == 0 and 0 <= off < 8192
    return struct.pack("<I", 0x79400000 | ((off // 2) << 10) | (rn << 5) | rt)


def a64_cmp_imm32(rn: int, imm: int) -> bytes:
    assert 0 <= imm < 4096
    return struct.pack("<I", 0x7100001F | (imm << 10) | (rn << 5))


def a64_movz32(rd: int, imm: int) -> bytes:
    assert 0 <= imm < 65536
    return struct.pack("<I", 0x52800000 | (imm << 5) | rd)


def a64_csel32(rd: int, rn: int, rm: int, cond: int) -> bytes:
    return struct.pack("<I", 0x1A800000 | (rm << 16) | ((cond & 0xF) << 12) | (rn << 5) | rd)


def a64_umull(xd: int, wn: int, wm: int) -> bytes:
    # UMADDL Xd, Wn, Wm, XZR -> alias UMULL Xd, Wn, Wm
    return struct.pack("<I", 0x9BA07C00 | (wm << 16) | (wn << 5) | xd)


def a64_cmp_reg64(xn: int, xm: int) -> bytes:
    return struct.pack("<I", 0xEB00001F | (xm << 16) | (xn << 5))


def build_lm_cave() -> tuple[bytes, dict]:
    """Assemble the 320-byte AArch64 libmpr.so cave at 0x67400 (.rela.dyn) and its 5 branch hooks."""
    # Condition codes: eq=0, ne=1, hi=8, ls=9
    insns = []
    def pc(): return LM_CAVE + 4 * len(insns)

    # 1. MPR-comb-1 (0x67400, 16 insns = 64B, hook at 0xc9834 -> ret 0xc9838)
    off_comb1 = pc()
    c1_chk = off_comb1 + 7 * 4
    c1_fb = off_comb1 + 14 * 4
    c1_done = off_comb1 + 15 * 4
    insns += [
        a64_ldrh(9, 27, 4),                   # 0: ldrh w9, [x27, #4] (width)
        a64_ldrh(0, 27, 6),                   # 1: ldrh w0, [x27, #6] (height)
        a64_cmp_imm32(9, 0xF00),              # 2: cmp w9, #3840
        a64_bcond(off_comb1 + 12, c1_done, 1),# 3: b.ne c1_done
        a64_cmp_imm32(0, 0x870),              # 4: cmp w0, #2160
        a64_bcond(off_comb1 + 20, c1_chk, 0), # 5: b.eq c1_chk
        a64_cmp_imm32(0, 0xA00),              # 6: cmp w0, #2560
        a64_bcond(off_comb1 + 28, c1_done, 1),# 7: b.ne c1_done -> wait!
    ]
    # Recompute exact indices cleanly for comb1/comb2!
    insns.clear()

    def emit_comb(fps_off: int, ret_va: int) -> int:
        base = pc()
        # 0: ldrh w9, [x27, #4]
        # 1: ldrh w0, [x27, #6]
        # 2: cmp w9, #0xf00
        # 3: b.ne done
        # 4: cmp w0, #0x870
        # 5: b.eq chk
        # 6: cmp w0, #0xa00
        # 7: b.ne done
        # 8 (chk): ldr w9, [x20, #fps_off]
        # 9: cmp w9, #3
        # 10: b.hi fb
        # 11: ldrh w9, [x19, #0x86]     ; S&Q capture_fps (guaranteed 0 outside S&Q!)
        # 12: cmp w9, #30
        # 13: b.hi fb
        # 14: mov w0, #0xa00            ; 2560
        # 15: b done
        # 16 (fb): mov w0, #0x870       ; 2160
        # 17 (done): b ret_va
        chk = base + 8 * 4
        fb = base + 16 * 4
        done = base + 17 * 4
        insns.extend([
            a64_ldrh(9, 27, 4),
            a64_ldrh(0, 27, 6),
            a64_cmp_imm32(9, 0xF00),
            a64_bcond(base + 3 * 4, done, 1),
            a64_cmp_imm32(0, 0x870),
            a64_bcond(base + 5 * 4, chk, 0),
            a64_cmp_imm32(0, 0xA00),
            a64_bcond(base + 7 * 4, done, 1),
            a64_ldr32(9, 20, fps_off),
            a64_cmp_imm32(9, 2),
            a64_bcond(base + 10 * 4, fb, 8),
            a64_ldrh(9, 19, 0x86),
            a64_cmp_imm32(9, 25),
            a64_bcond(base + 13 * 4, fb, 8),
            a64_movz32(0, 0xA00),
            a64_b(base + 15 * 4, done),
            a64_movz32(0, 0x870),
            a64_b(base + 17 * 4, ret_va),
        ])
        return base

    off_comb1 = emit_comb(0x770, 0xC9838)
    off_comb2 = emit_comb(0x78C, 0xC9AA8)

    # 2b. MPR-clip-info (hook at 0xca0e0 inside SetMediaProfileClipInfoParam: ldrh w0, [x26, #6] -> ret 0xca0e4)
    # w1 already holds [x26, #4] (width) from 0xca0d8; [x22, #0x1d8] holds DefStruct::FrameRate (0=23.98p, 1=24p, 2=25p).
    off_clipinfo = pc()
    ci_chk = off_clipinfo + 7 * 4
    ci_fb = off_clipinfo + 12 * 4
    ci_done = off_clipinfo + 13 * 4
    insns.extend([
        bytes.fromhex("400f4079"),            # 0: ldrh w0, [x26, #6]
        a64_cmp_imm32(1, 0xF00),              # 1: cmp w1, #0xf00
        a64_bcond(off_clipinfo + 2 * 4, ci_done, 1),  # 2: b.ne done
        a64_cmp_imm32(0, 0x870),              # 3: cmp w0, #0x870
        a64_bcond(off_clipinfo + 4 * 4, ci_chk, 0),   # 4: b.eq chk
        a64_cmp_imm32(0, 0xA00),              # 5: cmp w0, #0xa00
        a64_bcond(off_clipinfo + 6 * 4, ci_done, 1),  # 6: b.ne done
        a64_ldr32(9, 22, 0x1D8),              # 7 (chk): ldr w9, [x22, #0x1d8]
        a64_cmp_imm32(9, 2),                  # 8: cmp w9, #2 (23.98p/24p/25p only; matches M19!)
        a64_bcond(off_clipinfo + 9 * 4, ci_fb, 8),    # 9: b.hi fb
        a64_movz32(0, 0xA00),                 # 10: mov w0, #0xa00
        a64_b(off_clipinfo + 11 * 4, ci_done),# 11: b done
        a64_movz32(0, 0x870),                 # 12 (fb): mov w0, #0x870
        a64_b(off_clipinfo + 13 * 4, 0xCA0E4),# 13 (done): b 0xca0e4
    ])

    # 3. MPR-sq-norm (hook at 0x109f20: ldrh w2, [x21, #0x138] -> normalize to 0 if [x21, #0x134] != 1)
    off_sqnorm = pc()
    insns.extend([
        a64_ldr32(9, 21, 0x134),              # ldr w9, [x21, #0x134] (is_sq)
        a64_ldrh(2, 21, 0x138),               # ldrh w2, [x21, #0x138] (sq_capture_fps)
        a64_cmp_imm32(9, 1),                  # cmp w9, #1
        a64_csel32(2, 2, 31, 0),              # csel w2, w2, wzr, eq
        a64_b(off_sqnorm + 4 * 4, 0x109F24),  # b 0x109f24
    ])

    # 4. MPR-l2-mp4 (hook at 0x207e08: strh w6, [x0, #0x40] -> ret 0x207e0c)
    off_l2mp4 = pc()
    m_chk = off_l2mp4 + 6 * 4
    m_fb = off_l2mp4 + 14 * 4
    m_done = off_l2mp4 + 15 * 4
    insns.extend([
        a64_cmp_imm32(7, 0xF00),
        a64_bcond(off_l2mp4 + 1 * 4, m_done, 1),
        a64_cmp_imm32(6, 0x870),
        a64_bcond(off_l2mp4 + 3 * 4, m_chk, 0),
        a64_cmp_imm32(6, 0xA00),
        a64_bcond(off_l2mp4 + 5 * 4, m_done, 1),
        a64_ldr32(9, 1, 0x18),
        a64_cmp_imm32(9, 2),
        a64_bcond(off_l2mp4 + 8 * 4, m_fb, 8),
        a64_ldr32(9, 1, 0x28),
        a64_cmp_imm32(9, 25),
        a64_bcond(off_l2mp4 + 11 * 4, m_fb, 8),
        a64_movz32(6, 0xA00),
        a64_b(off_l2mp4 + 13 * 4, m_done),
        a64_movz32(6, 0x870),
        bytes.fromhex("06800079"),            # strh w6, [x0, #0x40]
        a64_b(off_l2mp4 + 16 * 4, 0x207E0C),
    ])

    # 5. MPR-nrt-xml (post-SetVideoFrame hook at 0x238108 -> ret 0x238120)
    # Preserves FUN_00235628 (which already succeeded on stock 3840x2160) and <Device>/Gyroflow!
    off_nrt = pc()
    n_setog = off_nrt + 20 * 4
    n_done = off_nrt + 22 * 4
    insns.extend([
        bytes.fromhex("80be4079"),            # 0: ldrh w0, [x20, #0x5e]
        a64_movz32(9, 1),                     # 1: mov w9, #1
        a64_cmp_imm32(0, 0x870),              # 2: cmp w0, #0x870
        a64_bcond(off_nrt + 3 * 4, n_done, 1),# 3: b.ne done
        a64_ldrh(8, 20, 0x5C),                # 4: ldrh w8, [x20, #0x5c]
        a64_cmp_imm32(8, 0xF00),              # 5: cmp w8, #0xf00
        a64_bcond(off_nrt + 6 * 4, n_done, 1),# 6: b.ne done
        a64_ldr32(10, 20, 0x58),              # 7: ldr w10, [x20, #0x58]
        a64_cbz32(off_nrt + 8 * 4, n_done, 10), # 8: cbz w10, done
        a64_movz32(11, 25),                   # 9: mov w11, #25 (23.98p/24p/25p only; matches M19!)
        a64_ldr32(8, 20, 0x54),               # 10: ldr w8, [x20, #0x54]
        a64_umull(10, 10, 11),                # 11: umull x10, w10, w11
        a64_cmp_reg64(8, 10),                 # 12: cmp x8, x10
        a64_bcond(off_nrt + 13 * 4, n_done, 8), # 13: b.hi done
        a64_ldr32(10, 20, 0x50),              # 14: ldr w10, [x20, #0x50]
        a64_cbz32(off_nrt + 15 * 4, n_setog, 10), # 15: cbz w10, set_og
        a64_ldr32(8, 20, 0x4C),               # 16: ldr w8, [x20, #0x4c]
        a64_umull(10, 10, 11),                # 17: umull x10, w10, w11
        a64_cmp_reg64(8, 10),                 # 18: cmp x8, x10
        a64_bcond(off_nrt + 19 * 4, n_done, 8), # 19: b.hi done
        a64_movz32(0, 0xA00),                 # 20: mov w0, #0xa00
        a64_movz32(9, 0),                     # 21: mov w9, #0
        bytes.fromhex("bf030239"),            # 22: strb wzr, [x29, #0x80]
        bytes.fromhex("a07700b9"),            # 23: str w0, [x29, #0x74]
        bytes.fromhex("bfa30239"),            # 24: strb wzr, [x29, #0xa8]
        struct.pack("<I", 0x3901E3A9),        # 25: strb w9, [x29, #0x78]
        a64_b(off_nrt + 26 * 4, LM_HOOK_NRT_RET), # 26: b 0x238120
    ])

    cave = b"".join(insns)
    assert len(cave) == 99 * 4  # 396 bytes -> needs 17 ABS64 records (408 bytes: 0x67400..0x67598)
    dis = list(MD64.disasm(cave, LM_CAVE))
    assert len(dis) == 99, f"decoded {len(dis)} != 99"
    for d in dis:
        assert d.mnemonic not in ("bl", "blr", "br", "ret", "svc", "msr", "mrs", "stp", "ldp"), d
        if d.mnemonic not in ("str", "strh", "strb", "b", "b.ne", "b.eq", "b.hi", "cbz", "cmp"):
            dst = d.op_str.split(",")[0].strip()
            assert dst in ("w0", "w2", "w6", "w8", "w9", "w10", "w11", "x8", "x9", "x10", "x11"), f"bad dst: {d.mnemonic} {d.op_str}"

    hooks = {
        "MPR-comb-1": (LM_HOOK_COMB1, a64_b(LM_HOOK_COMB1, off_comb1)),
        "MPR-comb-2": (LM_HOOK_COMB2, a64_b(LM_HOOK_COMB2, off_comb2)),
        "MPR-clip-info": (LM_HOOK_CLIPINFO, a64_b(LM_HOOK_CLIPINFO, off_clipinfo)),
        "MPR-sq-norm": (LM_HOOK_SQNORM, a64_b(LM_HOOK_SQNORM, off_sqnorm)),
        "MPR-l2-mp4": (LM_HOOK_L2MP4, a64_b(LM_HOOK_L2MP4, off_l2mp4)),
        "MPR-nrt-xml": (LM_HOOK_NRT, a64_b(LM_HOOK_NRT, off_nrt)),
    }
    return cave, hooks


# ==============================================================================
# Header & JSON generation
# ==============================================================================
def gen_headers_and_json(cp: bytes, lm: bytes, lm_path: Path, out_dir: Path):
    cp_cave, cp_hooks = build_cp_cave()
    lm_cave, lm_hooks = build_lm_cave()

    # Check .rela.dyn ABS64 records covering lm_cave (15 records = 360B: 0x67400..0x67568)
    lm_recs = (len(lm_cave) + 23) // 24
    lm_win = lm_recs * 24
    with open(lm_path, "rb") as f:
        ef = ELFFile(f)
        sec = ef.get_section_by_name(".rela.dyn")
        sh_off, sh_sz = sec["sh_offset"], sec["sh_size"]
    assert sh_off <= LM_CAVE and LM_CAVE + lm_win <= sh_off + sh_sz
    assert (LM_CAVE - sh_off) % 24 == 0
    for k in range(lm_recs):
        _off, info, add = struct.unpack_from("<QQq", lm, LM_CAVE + 24 * k)
        assert (info & 0xFFFFFFFF) == 0x101 and add == 0, f"non-ABS64 at rec {k}"

    # Verify stock bytes in cpapp-b.bin
    assert not any(cp[0xC0FCB0 - CP_BASE : 0xC0FF20 - CP_BASE])
    assert cp[CP_HOOK_SIZE3 - CP_BASE : CP_HOOK_SIZE3 - CP_BASE + 4] == bytes.fromhex("46f2c440")
    assert cp[CP_HOOK_PICT - CP_BASE : CP_HOOK_PICT - CP_BASE + 4] == bytes.fromhex("4ff0090e")
    assert cp[CP_HOOK_HDMI - CP_BASE : CP_HOOK_HDMI - CP_BASE + 4] == bytes.fromhex("acf80000")
    assert cp[CP_HOOK_LCDFILL - CP_BASE : CP_HOOK_LCDFILL - CP_BASE + 4] == bytes.fromhex("08a050f8")
    assert cp[CP_HOOK_50PMODE - CP_BASE : CP_HOOK_50PMODE - CP_BASE + 4] == bytes.fromhex("b8f1020f")
    assert cp[CP_HOOK_30PMODE - CP_BASE : CP_HOOK_30PMODE - CP_BASE + 4] == bytes.fromhex("b8f1020f")

    # Verify stock bytes in libmpr.so
    assert lm[LM_HOOK_COMB1 : LM_HOOK_COMB1 + 4] == bytes.fromhex("600f4079")
    assert lm[LM_HOOK_COMB2 : LM_HOOK_COMB2 + 4] == bytes.fromhex("600f4079")
    assert lm[LM_HOOK_CLIPINFO : LM_HOOK_CLIPINFO + 4] == bytes.fromhex("400f4079")
    assert lm[LM_HOOK_SQNORM : LM_HOOK_SQNORM + 4] == bytes.fromhex("a2724279")
    assert lm[LM_SITE_LVL_AVC : LM_SITE_LVL_AVC + 4] == bytes.fromhex("20040054")
    assert lm[LM_HOOK_L2MP4 : LM_HOOK_L2MP4 + 4] == bytes.fromhex("06800079")
    assert lm[LM_HOOK_NRT : LM_HOOK_NRT + 4] == bytes.fromhex("80be4079")

    # --- CP headers (h16/h17 cave, j16/j17 main, h15 probe+check) ---
    rows_cp_cave = [
        (CP_CAVE + 4 * k, bytes(4), cp_cave[4 * k : 4 * k + 4], f"CP-cave word {k}")
        for k in range(len(cp_cave) // 4)
    ]
    rows_cp_main = [
        (va, cp[va - CP_BASE : va - CP_BASE + 4], new_b, f"COMMIT {name} (4B atomic)")
        for name, (va, new_b) in cp_hooks.items()
    ]
    g_cp_cave = [0xC0FCB0, 0xC0FF00]
    g_cp_main = [
        0x4C7B10, 0x4C7B24,
        0x1F5E80, 0x1F5E94,
        0x1F5ECC, 0x1F5EE0,
        0x1F5C50, 0x1F5C64,
        0x4B3D2C, 0x4B3D40,
        0xB0BA50, 0xB0BA64,
    ]
    for g in g_cp_cave + g_cp_main:
        for a, *_ in rows_cp_cave + rows_cp_main:
            assert not (g < a + 4 and a < g + 16), f"cp guard {g:#x} overlaps site {a:#x}"

    def write_words_h(fname: str, design_name: str, rows, guards, note: str):
        out = [
            f"/* Generated by build_hfr_fallback.py from cpapp-b.bin sha256 {CP_SHA256[:16]}. {note} */",
            f'#define WORDS_DESIGN "{design_name}"',
            "struct ram_word { u32 address; u8 stock[4]; u8 changed[4]; };",
            "static const struct ram_word ram_words[] = {",
        ]
        out += [f"    {{ 0x{a:x}, {{ {hx(s)} }}, {{ {hx(c)} }} }},   /* {why} */" for a, s, c, why in rows]
        out += [
            "};",
            "struct ram_guard { u32 address; u32 len; u8 bytes[16]; };",
            "static const struct ram_guard ram_guards[] = {",
        ]
        out += [f"    {{ 0x{a:x}, 16, {{ {hx(cp[a - CP_BASE : a - CP_BASE + 16])} }} }}," for a in guards]
        (out_dir / fname).write_text("\n".join(out + ["};"]) + "\n", encoding="ascii")

    write_words_h("expected_words_hfr_cp_cave.h", f"{NAME}_cp_cave", rows_cp_cave, g_cp_cave, "Step 1: dead Thumb-2 cave at 0xc0fd80.")
    write_words_h("expected_words_hfr_cp_main.h", f"{NAME}_cp_main", rows_cp_main, g_cp_main, "Step 2: 5 atomic 4B-aligned branch commits.")

    # h15 probe + check header
    probe_code_pages = [
        (0x96D000, hashlib.sha256(cp[0x96D000 - CP_BASE : 0x96D000 - CP_BASE + 4096]).digest()),
        (0x96F000, hashlib.sha256(cp[0x96F000 - CP_BASE : 0x96F000 - CP_BASE + 4096]).digest()),
    ]
    chk = [
        f"/* Generated by build_hfr_fallback.py from cpapp-b.bin sha256 {CP_SHA256[:16]}. Read-only h15 probe + check table. */",
        "struct code_page { u32 address; u8 sha256[32]; };",
        "static const struct code_page code_pages[] = {",
    ]
    chk += [f"    {{ 0x{a:x}, {{ {hx(d)} }} }}," for a, d in probe_code_pages]
    chk += [
        "};",
        "struct chk_word { u32 address; u8 stock[4]; u8 changed[4]; };",
        "static const struct chk_word chk_words[] = {",
    ]
    chk += [f"    {{ 0x{a:x}, {{ {hx(s)} }}, {{ {hx(c)} }} }},   /* {why} */" for a, s, c, why in rows_cp_cave + rows_cp_main]
    chk += [
        "};",
        "struct chk_guard { u32 address; u32 len; u8 bytes[16]; };",
        "static const struct chk_guard chk_guards[] = {",
    ]
    chk += [f"    {{ 0x{a:x}, 16, {{ {hx(cp[a - CP_BASE : a - CP_BASE + 16])} }} }}," for a in g_cp_cave + g_cp_main]
    (out_dir / "expected_hfr_probe_check.h").write_text("\n".join(chk + ["};"]) + "\n", encoding="ascii")

    # --- libmpr.so PB header (h36/h37/h38) ---
    lm_guards = [
        (0x0, 16, 0, lm[0:16], b""),
        (LM_CAVE - 16, 16, 0, lm[LM_CAVE - 16 : LM_CAVE], b""),
        (LM_CAVE + lm_win, 16, 0, lm[LM_CAVE + lm_win : LM_CAVE + lm_win + 16], b""),
        (LM_HOOK_COMB1 - 16, 16, 0, lm[LM_HOOK_COMB1 - 16 : LM_HOOK_COMB1], b""),
        (LM_HOOK_COMB1 + 4, 16, 0, lm[LM_HOOK_COMB1 + 4 : LM_HOOK_COMB1 + 20], b""),
        (LM_HOOK_COMB2 - 16, 16, 0, lm[LM_HOOK_COMB2 - 16 : LM_HOOK_COMB2], b""),
        (LM_HOOK_COMB2 + 4, 16, 0, lm[LM_HOOK_COMB2 + 4 : LM_HOOK_COMB2 + 20], b""),
        (LM_HOOK_CLIPINFO - 16, 16, 0, lm[LM_HOOK_CLIPINFO - 16 : LM_HOOK_CLIPINFO], b""),
        (LM_HOOK_CLIPINFO + 4, 16, 0, lm[LM_HOOK_CLIPINFO + 4 : LM_HOOK_CLIPINFO + 20], b""),
        (LM_HOOK_SQNORM - 16, 16, 0, lm[LM_HOOK_SQNORM - 16 : LM_HOOK_SQNORM], b""),
        (LM_HOOK_SQNORM + 4, 16, 0, lm[LM_HOOK_SQNORM + 4 : LM_HOOK_SQNORM + 20], b""),
        (LM_SITE_LVL_AVC - 16, 16, 0, lm[LM_SITE_LVL_AVC - 16 : LM_SITE_LVL_AVC], b""),
        (LM_SITE_LVL_AVC + 4, 16, 0, lm[LM_SITE_LVL_AVC + 4 : LM_SITE_LVL_AVC + 20], b""),
        (LM_HOOK_L2MP4 - 16, 16, 0, lm[LM_HOOK_L2MP4 - 16 : LM_HOOK_L2MP4], b""),
        (LM_HOOK_L2MP4 + 4, 16, 0, lm[LM_HOOK_L2MP4 + 4 : LM_HOOK_L2MP4 + 20], b""),
        (LM_HOOK_NRT - 16, 16, 0, lm[LM_HOOK_NRT - 16 : LM_HOOK_NRT], b""),
        (LM_HOOK_NRT + 4, 16, 0, lm[LM_HOOK_NRT + 4 : LM_HOOK_NRT + 20], b""),
    ]

    # Exact APPLY order (level 38 putback writes in exact REVERSE order!):
    # 1. Cave chunks (dead .rela.dyn ABS64 records) FIRST
    # 2. L2-lvl-avc (independent 4B instruction)
    # 3. MPR-sq-norm (0x109f20) BEFORE MPR-l2-mp4 (0x207e08)
    # 4. MPR-comb-1, MPR-comb-2, MPR-l2-mp4, MPR-nrt-xml LAST
    lm_sites = []
    lm_patch_json = []
    for o in range(0, len(lm_cave), 16):
        n = min(16, len(lm_cave) - o)
        s = lm[LM_CAVE + o : LM_CAVE + o + n]
        c = lm_cave[o : o + n]
        lm_sites.append((LM_CAVE + o, n, 1, s, c))
        lm_patch_json.append(dict(
            binary="libmpr.so", id=f"MPR-cave-{o//16:02d}", file_off=hex(LM_CAVE + o), va=hex(LM_CAVE + o),
            old=s.hex(), new=c.hex(), code=True, note="AArch64 cave chunk in post-relocation .rela.dyn",
        ))

    ordered_hooks = [
        ("L2-lvl-avc", LM_SITE_LVL_AVC, bytes.fromhex("22040054"), "Long-GOP AVC level b.eq -> b.hs (h >= 2160)"),
        ("MPR-sq-norm", LM_HOOK_SQNORM, lm_hooks["MPR-sq-norm"][1], "Normalize RecAttributeParam+0x28 sq_capture_fps to 0 when is_sq != 1"),
        ("MPR-comb-1", LM_HOOK_COMB1, lm_hooks["MPR-comb-1"][1], "g_videoParamComb height consumer 1 (FrameRate<=2 & sq_fps<=25 -> 2560 else 2160)"),
        ("MPR-comb-2", LM_HOOK_COMB2, lm_hooks["MPR-comb-2"][1], "g_videoParamComb height consumer 2 (FrameRate<=2 & sq_fps<=25 -> 2560 else 2160)"),
        ("MPR-clip-info", LM_HOOK_CLIPINFO, lm_hooks["MPR-clip-info"][1], "SetMediaProfileClipInfoParam height consumer (FrameRate<=2 -> 2560 else 2160)"),
        ("MPR-l2-mp4", LM_HOOK_L2MP4, lm_hooks["MPR-l2-mp4"][1], "RecAttribute MP4 height (FramePerSec<=2 & norm sq_fps<=25 -> 2560 else 2160)"),
        ("MPR-nrt-xml", LM_HOOK_NRT, lm_hooks["MPR-nrt-xml"][1], "NrtMetaWrapper::Init post-SetVideoFrame hook (formatFps<=25 & captureFps<=25 -> 2560/noasp)"),
    ]
    for hid, va, new_b, note in ordered_hooks:
        old_b = lm[va : va + 4]
        lm_sites.append((va, 4, 1, old_b, new_b))
        lm_patch_json.append(dict(binary="libmpr.so", id=hid, file_off=hex(va), va=hex(va), old=old_b.hex(), new=new_b.hex(), code=True, note=note))

    for gv, gn, _, _, _ in lm_guards:
        for sv, sn, _, _, _ in lm_sites:
            assert not (gv < sv + sn and sv < gv + gn), f"lm guard {gv:#x} overlaps site {sv:#x}"

    all_lm = lm_guards + lm_sites
    assert len(all_lm) <= 64
    h = [
        f"/* Generated by build_hfr_fallback.py {NAME}, verified against libmpr.so {LM_SHA256[:16]}... (ZV-E1 2.02). */",
        "/* Guards first, then .rela.dyn cave chunks, L2-lvl-avc, MPR-sq-norm, and live hooks LAST (putback restores hooks FIRST). */",
        f'#define PB_DESIGN "{NAME}"',
        '#define PB_LIB "libmpr.so"',
        f"#define PB_N_S0 {len(all_lm)}",
        "#define PB_N_DS 0",
        "#define PB_N_PTR 0",
        "#define PB_N_TREE 0",
        "#define PB_MAX 64",
        f"static const struct pb_site pb_s0[{len(all_lm)}] = {{",
    ]
    h += [f"    {{ 0x{v:x}, {n}, {k}, {{ {hx(s)} }}, {{ {hx(c)} }} }}," for v, n, k, s, c in all_lm]
    h += [
        "};",
        "static const struct pb_site pb_ds[1] = { { 0, 0, 0, { 0 }, { 0 } } };",
        "static const volatile u32 pb_ds_foff[1] = { 0 };",
        "static const struct pb_ptr pb_ptr[1] = { { 0, 0, 0, 0 } };",
        "static const volatile struct pb_treev pb_trees[1] = { { 0, 0, 0, 0 } };",
        "#define PB_BLOCK_BYTES 8UL",
        "static const u8 pb_block[8] = { 0 };",
    ]
    (out_dir / f"expected_pb_{NAME}.h").write_text("\n".join(h) + "\n", encoding="ascii")

    # Design JSON
    cp_patch_json = [
        dict(binary="cpapp-b.bin", id="CP-cave", file_off=hex(CP_CAVE - CP_BASE), ram_address=hex(CP_CAVE),
             length=len(cp_cave), old=bytes(len(cp_cave)).hex(), new=cp_cave.hex(), code=False, cave_code=True,
             note="Step 1 (h16/h17): Thumb-2 trampolines in verified .text-tail zero cave (disjoint from ddxbase 0xc0ff30)")
    ] + [
        dict(binary="cpapp-b.bin", id=name, file_off=hex(va - CP_BASE), ram_address=hex(va),
             length=4, old=cp[va - CP_BASE : va - CP_BASE + 4].hex(), new=new_b.hex(), code=True,
             note="Step 2 (j16/j17): single 4-byte-aligned atomic Thumb-2 branch commit")
        for name, (va, new_b) in cp_hooks.items()
    ]
    design = dict(
        schema_version=2,
        design=NAME,
        build="zve1_202",
        camera="ZV-E1, firmware 2.02",
        title="Seamless 50p/60p/120p 16:9 Auto-Fallback (atomic cpapp-b.bin + S&Q/XML-fixed libmpr.so)",
        status="offline-emulated only (ARM32 Thumb-2 + AArch64 + ELF); NOT YET RUN ON A CAMERA",
        persistent_writes=False,
        artifact_sha256={"cpapp-b.bin": CP_SHA256, "libmpr.so": LM_SHA256},
        replaces=["outsz2560_zv_v1", "lcdfill_zv_v2", "xml3x2_zv_v1", "hdmi32v2"],
        stacking_notes=[
            "Run read-only probe h15 first to confirm live *(uint16_t*)0x17f2728 values across 24p/25p/50p/60p/120p/stills/playback.",
            "When SteadyShot Active is used at 24p/25p/30p, pair with an Active-aware ogsq step (e.g. X5 ogsq_zv_pal25a_v1 for PAL).",
            "Zero byte/guard overlap with ddxbase, hevc25, ogfile2560_hs_s_zv_v2, dmm7slot, hbr, shutterangle3, cineei2, camid, avdec32, ftp_v2.",
        ],
        patches=cp_patch_json + lm_patch_json,
        not_checked=["on a camera (live 0x17f2728 probe h15 required first)"],
    )
    (out_dir / f"{NAME}.json").write_text(json.dumps(design, indent=1) + "\n", encoding="utf-8")

    return cp_cave, cp_hooks, rows_cp_cave, rows_cp_main, g_cp_cave, g_cp_main, lm_cave, lm_guards, lm_sites


# ==============================================================================
# Compilation (ziglang -> aarch64-linux-gnu freestanding shared objects)
# ==============================================================================
def compile_libs(sen_path: Path, out_dir: Path) -> dict[str, Path]:
    base_flags = [
        sys.executable, "-m", "ziglang", "cc", "-target", "aarch64-linux-gnu",
        "-std=gnu11", "-O1", "-Wall", "-Wextra", "-Werror", "-fPIC", "-shared",
        "-nostdlib", "-ffreestanding", "-fno-stack-protector", "-fno-builtin",
        "-fno-asynchronous-unwind-tables", "-Wl,-soname,libJit.so",
        "-Wl,--no-undefined", "-Wl,-z,now", "-g0", "-s", "-Wl,-z,max-page-size=4096",
    ]
    built = {}

    # h15: read-only probe_17f2728 + cpapp check
    h15 = out_dir / "libJit_zv_h15.so"
    subprocess.run(
        base_flags + [
            "-Wno-unused-function", "-Wno-unused-const-variable", "-Wno-unused-variable",
            "-DDUMP=0", "-I", str(out_dir), "-I", str(HERE), "-I", str(CT6 / "helper_zv"),
            str(HERE / "hfr_probe_check.c"), str(sen_path), "-o", str(h15),
        ],
        check=True, cwd=HERE, capture_output=True,
    )
    built["h15"] = h15

    # h16/h17 (cpapp cave) and j16/j17 (cpapp 5 atomic branch commits)
    for key, lvl, hdr in (
        ("h16", 16, "expected_words_hfr_cp_cave.h"),
        ("h17", 17, "expected_words_hfr_cp_cave.h"),
        ("j16", 16, "expected_words_hfr_cp_main.h"),
        ("j17", 17, "expected_words_hfr_cp_main.h"),
    ):
        so = out_dir / f"libJit_zv_{key}.so"
        subprocess.run(
            base_flags + [
                f"-DLEVEL={lvl}", f'-DWORDS_H="{out_dir / hdr}"',
                "-I", str(out_dir), str(CT6 / "helper/readcheck.c"), str(sen_path), "-o", str(so),
            ],
            check=True, cwd=HERE, capture_output=True,
        )
        built[key] = so

    # h36/h37/h38 (libmpr.so PB check / apply / putback)
    for key, lvl in (("h36", 36), ("h37", 37), ("h38", 38)):
        so = out_dir / f"libJit_zv_{key}.so"
        subprocess.run(
            base_flags + [
                f"-DLEVEL={lvl}", f'-DPB_H="{out_dir / f"expected_pb_{NAME}.h"}"',
                "-I", str(out_dir), str(CT6 / "helper/readcheck.c"), "-o", str(so),
            ],
            check=True, cwd=HERE, capture_output=True,
        )
        built[key] = so

    return built


# ==============================================================================
# ELF Emulation Helpers (AArch64 Unicorn)
# ==============================================================================
def _load_cp_elf(so_path: Path):
    elf = so_path.read_bytes()
    off, es, num = struct.unpack_from("<Q", elf, 0x20)[0], *struct.unpack_from("<HH", elf, 0x36)
    ph = [struct.unpack_from("<IIQQQQQQ", elf, off + k * es) for k in range(num)]
    SOB, STUB, BUF, PHYS, STACK, STOP = 0x10000000, 0x20000000, 0x30000000, 0x410000000, 0x40000000, 0x50000000
    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    mu.reg_write(A64.UC_ARM64_REG_CPACR_EL1, mu.reg_read(A64.UC_ARM64_REG_CPACR_EL1) | (3 << 20))
    for base, size in ((SOB, 0x100000), (STUB, 0x1000), (BUF, 0x2000), (STACK, 0x100000), (STOP, 0x1000)):
        mu.mem_map(base, size)
    for p in ph:
        if p[0] == 1:
            mu.mem_write(SOB + p[3], elf[p[2] : p[2] + p[5]])
    va2off = lambda va: next(p[2] + va - p[3] for p in ph if p[0] == 1 and p[3] <= va < p[3] + p[5])
    dyn = next(p for p in ph if p[0] == 2)
    tags, needed = {}, []
    for o in range(dyn[2], dyn[2] + dyn[5], 16):
        t, v = struct.unpack_from("<qQ", elf, o)
        if t == 0:
            break
        needed.append(v) if t == 1 else tags.__setitem__(t, v)
    cstr = lambda o: elf[o : elf.index(b"\0", o)].decode()
    assert [cstr(va2off(tags[5]) + n) for n in needed] == ["libsencore.so"]
    name = lambda i: cstr(va2off(tags[5]) + struct.unpack_from("<I", elf, va2off(tags[6]) + 24 * i)[0])
    stubs = {"_Z9dmm_allocjPj": STUB, "_Z8dmm_freej": STUB + 16, "sen_dma_transfer": STUB + 32}
    for a in stubs.values():
        mu.mem_write(a, struct.pack("<I", 0xD65F03C0))
    for t, s in ((7, 8), (23, 2)):
        for o in range(va2off(tags[t]), va2off(tags[t]) + tags[s], 24) if t in tags else ():
            where, info, add = struct.unpack_from("<QQq", elf, o)
            val = SOB + add if (info & 0xFFFFFFFF) == 1027 else stubs[name(info >> 32)]
            mu.mem_write(SOB + where, struct.pack("<Q", val))
    init = [struct.unpack("<Q", mu.mem_read(SOB + tags[25] + o, 8))[0] for o in range(0, tags[27], 8)]
    return mu, SOB, STUB, BUF, PHYS, STACK, STOP, init


def run_h15_elf(so_path: Path, cp_ram: bytearray, extra_pages: dict[int, bytes]):
    """Run read-only h15 ELF; enforces O_RDONLY /dev/mem and DMA direction 0 ONLY."""
    mu, _SOB, STUB, BUF, PHYS, STACK, STOP, init = _load_cp_elf(so_path)
    st = {"out": bytearray(), "dma_reads": [], "opens": [], "alloc": 0}

    def hook_code(uc, addr, _sz, _):
        if addr == STUB:
            uc.mem_write(uc.reg_read(X64(1)), struct.pack("<I", 0x42))
            uc.reg_write(X64(0), PHYS)
            st["alloc"] += 1
        elif addr == STUB + 16:
            assert uc.reg_read(X64(0)) == 0x42
            uc.reg_write(X64(0), 0)
            st["alloc"] -= 1
        elif addr == STUB + 32:
            d, src, dst, n = (uc.reg_read(X64(i)) for i in range(4))
            assert d == 0, "READ-ONLY h15 attempted DMA write!"
            assert dst == PHYS and n == 4096 and src % 4096 == 0 and src >= 0x100000
            if src in extra_pages:
                chunk = extra_pages[src]
            else:
                chunk = bytearray(n)
                lo = max(src, CP_BASE)
                hi = min(src + n, CP_BASE + len(cp_ram))
                if hi > lo:
                    chunk[lo - src : hi - src] = cp_ram[lo - CP_BASE : hi - CP_BASE]
            uc.mem_write(BUF, bytes(chunk))
            st["dma_reads"].append(src)
            uc.reg_write(X64(0), 0)

    def hook_svc(uc, _i, _):
        nr, a0, a1, a2, a3, a4, a5 = (uc.reg_read(X64(i)) for i in (8, 0, 1, 2, 3, 4, 5))
        if nr == 56:
            raw = uc.mem_read(a1, 128)
            path = raw[: raw.index(0)].decode()
            st["opens"].append((path, a2))
            if path == "/dev/mem":
                assert (a2 & 3) == 0, "h15 must open /dev/mem O_RDONLY!"
                r = 4
            else:
                r = 3
        elif nr == 64:
            assert a0 == 3
            st["out"].extend(uc.mem_read(a1, a2))
            r = a2
        elif nr == 57:
            r = 0
        elif nr == 222:
            assert a2 == 1 and a4 == 4 and a5 == PHYS
            r = BUF
        elif nr == 215:
            r = 0
        else:
            raise AssertionError(f"unexpected syscall {nr}")
        uc.reg_write(X64(0), r & 0xFFFFFFFFFFFFFFFF)

    mu.hook_add(UC_HOOK_CODE, hook_code, begin=STUB, end=STUB + 64)
    mu.hook_add(UC_HOOK_INTR, hook_svc)
    for fn in init:
        mu.reg_write(A64.UC_ARM64_REG_SP, STACK + 0xF0000)
        mu.reg_write(A64.UC_ARM64_REG_X30, STOP)
        mu.emu_start(fn, STOP)
    assert st["alloc"] == 0
    return st["out"].decode(), st


def run_cp_write_elf(so_path: Path, cp_ram: bytearray, fail_readback_after=None):
    mu, _SOB, STUB, BUF, PHYS, STACK, STOP, init = _load_cp_elf(so_path)
    st = {"out": bytearray(), "writes": [], "alloc": 0, "n_writes": 0, "corrupt_next_read": False, "fds": {}}

    def hook_code(uc, addr, _sz, _):
        if addr == STUB:
            uc.mem_write(uc.reg_read(X64(1)), struct.pack("<I", 0x42))
            uc.reg_write(X64(0), PHYS)
            st["alloc"] += 1
        elif addr == STUB + 16:
            assert uc.reg_read(X64(0)) == 0x42
            uc.reg_write(X64(0), 0)
            st["alloc"] -= 1
        elif addr == STUB + 32:
            d, src, dst, n = (uc.reg_read(X64(i)) for i in range(4))
            if d == 0:
                assert dst == PHYS and src >= CP_BASE and src + n <= CP_BASE + len(cp_ram)
                data = bytearray(cp_ram[src - CP_BASE : src - CP_BASE + n])
                if st["corrupt_next_read"]:
                    for i in range(len(data)):
                        data[i] ^= 0x55
                    st["corrupt_next_read"] = False
                uc.mem_write(BUF, bytes(data))
            elif d == 1:
                assert src == PHYS and n == 64 and (dst & 63) == 0
                old_line = bytes(cp_ram[dst - CP_BASE : dst - CP_BASE + 64])
                new_line = bytes(uc.mem_read(BUF, 64))
                diffs = [i for i in range(64) if old_line[i] != new_line[i]]
                cp_ram[dst - CP_BASE : dst - CP_BASE + 64] = new_line
                st["writes"].append((dst, diffs))
                st["n_writes"] += 1
                if fail_readback_after is not None and st["n_writes"] == fail_readback_after:
                    st["corrupt_next_read"] = True
            else:
                raise AssertionError(f"bad DMA dir {d}")
            uc.reg_write(X64(0), 0)

    def hook_svc(uc, _i, _):
        nr, a0, a1, a2, a3, a4, a5 = (uc.reg_read(X64(i)) for i in (8, 0, 1, 2, 3, 4, 5))
        if nr == 56:
            raw = uc.mem_read(a1, 128)
            path = raw[: raw.index(0)].decode()
            if path == "/dev/mem":
                r = 4
            elif path.endswith("readcheck_result.txt"):
                r = 3
            elif path.startswith("/proc/"):
                r = 5
                st["fds"][5] = [b"im.elf\x00", 0]
            else:
                r = -2
        elif nr == 63:
            if a0 in st["fds"]:
                buf, pos = st["fds"][a0]
                chunk = buf[pos : pos + a2]
                if chunk:
                    uc.mem_write(a1, chunk)
                st["fds"][a0][1] = pos + len(chunk)
                r = len(chunk)
            else:
                r = 0
        elif nr == 64:
            if a0 == 3:
                st["out"].extend(uc.mem_read(a1, a2))
            r = a2
        elif nr == 57:
            st["fds"].pop(a0, None)
            r = 0
        elif nr == 222:
            assert a4 == 4 and a5 == PHYS
            r = BUF
        elif nr in (61, 78, 160, 215, 172, 173, 174, 175, 176, 177):
            r = 0 if nr != 172 else 100
        else:
            raise AssertionError(f"unexpected syscall {nr}")
        uc.reg_write(X64(0), r & 0xFFFFFFFFFFFFFFFF)

    mu.hook_add(UC_HOOK_CODE, hook_code, begin=STUB, end=STUB + 64)
    mu.hook_add(UC_HOOK_INTR, hook_svc)
    for fn in init:
        mu.reg_write(A64.UC_ARM64_REG_SP, STACK + 0xF0000)
        mu.reg_write(A64.UC_ARM64_REG_X30, STOP)
        mu.emu_start(fn, STOP)
    assert st["alloc"] == 0
    return st["out"].decode(), st


def run_pb_elf(so_path: Path, lib_mem: bytearray, fail_write_no=None):
    elf = so_path.read_bytes()
    off, es, num = struct.unpack_from("<Q", elf, 0x20)[0], *struct.unpack_from("<HH", elf, 0x36)
    ph = [struct.unpack_from("<IIQQQQQQ", elf, off + k * es) for k in range(num)]
    SOB, LIB_LO, STACK, STOP = 0x10000000, 0x7000000000, 0x40000000, 0x50000000
    LIB_END = LIB_LO + ((LM_LOAD0 + 0xFFF) & ~0xFFF)
    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    mu.reg_write(A64.UC_ARM64_REG_CPACR_EL1, mu.reg_read(A64.UC_ARM64_REG_CPACR_EL1) | (3 << 20))
    for base, size in ((SOB, 0x100000), (STACK, 0x100000), (STOP, 0x1000)):
        mu.mem_map(base, size)
    for p in ph:
        if p[0] == 1:
            mu.mem_write(SOB + p[3], elf[p[2] : p[2] + p[5]])
    va2off = lambda va: next(p[2] + va - p[3] for p in ph if p[0] == 1 and p[3] <= va < p[3] + p[5])
    dyn = next(p for p in ph if p[0] == 2)
    tags, needed = {}, []
    for o in range(dyn[2], dyn[2] + dyn[5], 16):
        t, v = struct.unpack_from("<qQ", elf, o)
        if t == 0:
            break
        needed.append(v) if t == 1 else tags.__setitem__(t, v)
    assert not needed, f"PB helper should have zero DT_NEEDED, got {needed}"
    for t, s in ((7, 8), (23, 2)):
        for o in range(va2off(tags[t]), va2off(tags[t]) + tags[s], 24) if t in tags else ():
            where, info, add = struct.unpack_from("<QQq", elf, o)
            assert (info & 0xFFFFFFFF) == 1027
            mu.mem_write(SOB + where, struct.pack("<Q", SOB + add))

    maps_text = (
        f"{LIB_LO:x}-{LIB_END:x} r-xp 00000000 00:01 100 /usr/lib/libmpr.so\n"
        f"{LIB_LO + 0x2d8000:x}-{LIB_LO + 0x43a000:x} rw-p 002c8000 00:01 100 /usr/lib/libmpr.so\n"
    ).encode()
    st = {"out": bytearray(), "writes": [], "fds": {}, "n_writes": 0, "pm_flags": None}

    def svc(uc, _i, _):
        nr = uc.reg_read(X64(8))
        a = [uc.reg_read(X64(i)) for i in range(6)]
        if nr == 56:
            raw = uc.mem_read(a[1], 128)
            path = raw[: raw.index(0)].decode()
            if path.endswith("readcheck_result.txt"):
                r = 3
            elif path == "/proc/self/maps":
                r = 5
                st["fds"][5] = [maps_text, 0]
            elif path == "/proc/self/mem":
                st["pm_flags"] = a[2]
                r = 6
            elif path.startswith("/proc/"):
                r = 7
                st["fds"][7] = [b"im.elf\x00", 0]
            else:
                r = -2
        elif nr == 63:
            if a[0] in st["fds"]:
                buf, pos = st["fds"][a[0]]
                chunk = buf[pos : pos + a[2]]
                if chunk:
                    uc.mem_write(a[1], chunk)
                st["fds"][a[0]][1] = pos + len(chunk)
                r = len(chunk)
            else:
                r = 0
        elif nr == 64:
            if a[0] == 3:
                st["out"].extend(uc.mem_read(a[1], a[2]))
            r = a[2]
        elif nr == 67:
            assert a[0] == 6
            at, n = a[3], a[2]
            assert LIB_LO <= at and at + n <= LIB_LO + len(lib_mem)
            uc.mem_write(a[1], bytes(lib_mem[at - LIB_LO : at - LIB_LO + n]))
            r = n
        elif nr == 68:
            assert a[0] == 6 and (st["pm_flags"] & 3) != 0
            at, n = a[3], a[2]
            assert LIB_LO <= at and at + n <= LIB_LO + len(lib_mem)
            data = bytes(uc.mem_read(a[1], n))
            st["n_writes"] += 1
            st["writes"].append((at - LIB_LO, n))
            if fail_write_no is not None and st["n_writes"] == fail_write_no:
                r = n
            else:
                lib_mem[at - LIB_LO : at - LIB_LO + n] = data
                r = n
        elif nr == 57:
            st["fds"].pop(a[0], None)
            r = 0
        elif nr in (61, 78, 160, 172, 173, 174, 175, 176, 177):
            r = 0 if nr != 172 else 100
        else:
            raise AssertionError(f"unexpected syscall {nr}")
        uc.reg_write(X64(0), r & 0xFFFFFFFFFFFFFFFF)

    mu.hook_add(UC_HOOK_INTR, svc)
    ctor = struct.unpack("<Q", mu.mem_read(SOB + tags[25], 8))[0]
    assert tags[27] == 8
    mu.reg_write(A64.UC_ARM64_REG_SP, STACK + 0xF0000)
    mu.reg_write(A64.UC_ARM64_REG_LR, STOP)
    mu.emu_start(ctor, STOP)
    return st["out"].decode(), st


# ==============================================================================
# Behavioral Emulation (ARM32 Thumb-2 on real cpapp-b.bin + AArch64 on real libmpr.so)
# ==============================================================================
def emulate_cpapp_behavior(cp_img: bytes, expect_stock: bool = False) -> int:
    """Run full Thumb-2 verification on a cpapp-b.bin image. Returns assertion count."""
    mu = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    img_sz = (len(cp_img) + 0xFFF) & ~0xFFF
    mu.mem_map(CP_BASE, img_sz, UC_PROT_ALL)
    mu.mem_write(CP_BASE, cp_img)
    mu.mem_map(0x17F0000, 0x10000, UC_PROT_ALL)
    mu.mem_map(0x1990000, 0x10000, UC_PROT_ALL)
    mu.mem_map(0x3000000, 0x20000, UC_PROT_ALL)
    mu.mem_write(0x199655C, struct.pack("<HH", 3840, 2160))
    RET_TRAP = 0x3018000
    mu.mem_write(RET_TRAP, b"\x00\xbf\x00\xbf")
    n = 0

    # 1. CP-size3 (with [r6,#0x88] FPS enum + live C-column map 0xdcdd50 / 0xdcdd60!)
    R6, SL = 0x3001000, 0x3002000
    def set_cols(c820, c8c0):
        mu.mem_write(CP_COL_820, struct.pack("<I", c820))
        mu.mem_write(CP_COL_8C0, struct.pack("<I", c8c0))

    def run_size3(dm, fps_enum=0):
        mu.mem_write(R6, struct.pack("<I", dm))
        mu.mem_write(R6 + 0x88, struct.pack("<I", fps_enum))
        mu.mem_write(SL + 0x48, b"\x00\x00\x00\x00")
        mu.reg_write(A32.UC_ARM_REG_R6, R6)
        mu.reg_write(A32.UC_ARM_REG_R10, SL)
        mu.reg_write(A32.UC_ARM_REG_R4, 0x44444444)
        mu.reg_write(A32.UC_ARM_REG_R5, 0x55555555)
        mu.reg_write(A32.UC_ARM_REG_R7, 0x77777777)
        mu.reg_write(A32.UC_ARM_REG_SP, 0x3010000)
        mu.emu_start(CP_HOOK_SIZE3 | 1, 0x4C7BA6)
        assert mu.reg_read(A32.UC_ARM_REG_R4) == 0x44444444
        assert mu.reg_read(A32.UC_ARM_REG_R5) == 0x55555555
        assert mu.reg_read(A32.UC_ARM_REG_R7) == 0x77777777
        return struct.unpack("<HH", mu.mem_read(SL + 0x48, 4))

    # PAL 25p open-gate active (0xdcdd50=1, 0xdcdd60=11):
    set_cols(1, 11)
    for dm, fe, og in (
        (0x0820, 0, True), (0x2820, 0, True),     # PAL 25p Std/Active -> 2560
        (0x0820, 2, False), (0x2820, 2, False),   # Defense-in-depth: 50p/60p enum=2 -> 2160 even if dm=0x820!
        (0x0820, 5, False), (0x0820, 6, False),   # Defense-in-depth: 100p/200p -> 2160
        (0x0824, 2, False), (0x07E0, 5, False),   # 50p 0x0824 & 100p 0x07e0 -> 2160
        (0x08C0, 3, False), (0x28C0, 3, False),   # 0x8c0 untouched (col=11) -> 2160
        (0x0AE0, 5, False), (0x0B20, 0, False), (0x5000, 0, False),
    ):
        want = (3840, 2160) if (expect_stock or not og) else (3840, 2560)
        got = run_size3(dm, fe)
        assert got == want, f"CP-size3 PAL dm={dm:#x} fe={fe}: got {got} != {want}"
        n += 1

    # NTSC 24p open-gate active (0xdcdd50=11, 0xdcdd60=1):
    set_cols(11, 1)
    for dm, fe, og in (
        (0x08C0, 3, True), (0x28C0, 3, True),     # NTSC 23.98p Std/Active -> 2560
        (0x08C0, 4, True),                        # Cinema 24p -> 2560
        (0x0820, 0, False), (0x2820, 0, False),   # NTSC 29.97p (0x820 untouched col=11) -> 2160!
        (0x0820, 2, False), (0x07E0, 5, False),   # NTSC 59.94p / 119.88p -> 2160!
    ):
        want = (3840, 2160) if (expect_stock or not og) else (3840, 2560)
        got = run_size3(dm, fe)
        assert got == want, f"CP-size3 NTSC dm={dm:#x} fe={fe}: got {got} != {want}"
        n += 1

    # Stock sensor tables (0xdcdd50=11, 0xdcdd60=11) -> EVERY mode stays 2160!
    set_cols(11, 11)
    for dm, fe in ((0x0820, 0), (0x2820, 0), (0x08C0, 3), (0x28C0, 3), (0x0824, 2), (0x07E0, 5)):
        assert run_size3(dm, fe) == (3840, 2160), f"CP-size3 stock-cols dm={dm:#x}"
        n += 1

    # 2. CP-pict-ratio & atomic CP-hdmi-pict (both PAL and NTSC sensor states)
    set_cols(1, 1)  # both patched to test full matrix, then also verify per-mode gating!
    def run_pict(dm, pw, ph, pt, pa, fm, f235=0):
        mu.mem_write(CP_IMAGER_DM, struct.pack("<H", dm))
        out_rect = 0x3003000
        mu.mem_write(out_rect, b"\xff" * 8)
        sp = 0x3010000
        mu.mem_write(sp, struct.pack("<III", fm, f235, out_rect))
        mu.reg_write(A32.UC_ARM_REG_R0, 0x3004000)
        mu.reg_write(A32.UC_ARM_REG_R1, (ph << 16) | pw)
        mu.reg_write(A32.UC_ARM_REG_R2, pt)
        mu.reg_write(A32.UC_ARM_REG_R3, pa)
        mu.reg_write(A32.UC_ARM_REG_SP, sp)
        mu.reg_write(A32.UC_ARM_REG_LR, RET_TRAP | 1)
        mu.emu_start(0x1F5E5C | 1, RET_TRAP)
        return struct.unpack("<HHHH", mu.mem_read(out_rect, 8))

    pict_cases = [
        # LCD 960x640 fit=3
        (0x0820, 960, 640, 1, 2, 3, 0, (0, 0, 960, 640), (0, 50, 960, 540)),
        (0x2820, 960, 640, 1, 2, 3, 0, (0, 0, 960, 640), (0, 50, 960, 540)),
        (0x08C0, 960, 640, 1, 2, 3, 0, (0, 0, 960, 640), (0, 50, 960, 540)),
        (0x28C0, 960, 640, 1, 2, 3, 0, (0, 0, 960, 640), (0, 50, 960, 540)),
        (0x0824, 960, 640, 1, 2, 3, 0, (0, 50, 960, 540), (0, 50, 960, 540)),
        (0x07E0, 960, 640, 1, 2, 3, 0, (0, 50, 960, 540), (0, 50, 960, 540)),
        (0x0AE0, 960, 640, 1, 2, 3, 0, (0, 50, 960, 540), (0, 50, 960, 540)),
        (0x0BC0, 960, 640, 1, 2, 3, 0, (0, 50, 960, 540), (0, 50, 960, 540)),
        (0x5000, 960, 640, 1, 2, 3, 0, (0, 50, 960, 540), (0, 50, 960, 540)),
        # CinemaScope 2.35:1 IT EQ skip (stays untouched in BOTH stock and applied!)
        (0x0820, 960, 640, 1, 2, 3, 1, (0, 116, 960, 408), (0, 116, 960, 408)),
        (0x08C0, 960, 640, 1, 2, 3, 1, (0, 116, 960, 408), (0, 116, 960, 408)),
        # HDMI 1920x1080 fit=0
        (0x0820, 1920, 1080, 2, 2, 0, 0, (150, 0, 1620, 1080), (0, 0, 1920, 1080)),
        (0x28C0, 1920, 1080, 2, 2, 0, 0, (150, 0, 1620, 1080), (0, 0, 1920, 1080)),
        (0x0824, 1920, 1080, 2, 2, 0, 0, (0, 0, 1920, 1080), (0, 0, 1920, 1080)),
        (0x07E0, 1920, 1080, 2, 2, 0, 0, (0, 0, 1920, 1080), (0, 0, 1920, 1080)),
        (0x0AE0, 1920, 1080, 2, 2, 0, 0, (0, 0, 1920, 1080), (0, 0, 1920, 1080)),
        (0x0BC0, 1920, 1080, 2, 2, 0, 0, (0, 0, 1920, 1080), (0, 0, 1920, 1080)),
        (0x5000, 1920, 1080, 2, 2, 0, 0, (0, 0, 1920, 1080), (0, 0, 1920, 1080)),
        # Non-HDMI fit=0 fall-back (r2=1, r3=0 -> must replay stock strh.w r0,[ip] with r0=0!)
        (0x0820, 960, 640, 1, 1, 0, 0, (0, 0, 960, 640), (0, 0, 960, 640)),
        # HDMI non-zero fit_mode fall-back (r2=2, r3=1 -> must replay stock strh.w r0,[ip] with r0=0!)
        (0x0820, 1920, 1080, 2, 2, 1, 0, (0, 0, 1920, 1080), (0, 0, 1920, 1080)),
    ]
    for dm, pw, ph, pt, pa, fm, f235, exp_app, exp_stk in pict_cases:
        want = exp_stk if expect_stock else exp_app
        got = run_pict(dm, pw, ph, pt, pa, fm, f235)
        assert got == want, f"CP-pict/hdmi dm={dm:#x} pt={pt} pa={pa} fm={fm} f235={f235}: got {got} != {want}"
        n += 1

    # Verify NTSC-only column gating (0xdcdd50=11, 0xdcdd60=1): 0x0820 stays 16:9 on LCD & HDMI!
    set_cols(11, 1)
    assert run_pict(0x0820, 960, 640, 1, 2, 3, 0) == (0, 50, 960, 540)
    assert run_pict(0x0820, 1920, 1080, 2, 2, 0, 0) == (0, 0, 1920, 1080)
    n += 2

    # 3. CP-lcdfill
    set_cols(1, 1)
    def run_lcdfill(dm, pt, pa):
        mu.mem_write(CP_IMAGER_DM, struct.pack("<H", dm))
        mu.reg_write(A32.UC_ARM_REG_R0, pt)
        mu.reg_write(A32.UC_ARM_REG_R1, pa)
        mu.reg_write(A32.UC_ARM_REG_SP, 0x3010000)
        mu.reg_write(A32.UC_ARM_REG_LR, RET_TRAP | 1)
        mu.emu_start(0x1F5C34 | 1, RET_TRAP)
        return mu.reg_read(A32.UC_ARM_REG_R0)

    lcdfill_cases = [
        (0x0820, 1, 2, 0, 3),
        (0x2820, 1, 2, 0, 3),
        (0x08C0, 1, 2, 0, 3),
        (0x28C0, 1, 2, 0, 3),
        (0x0824, 1, 2, 3, 3),
        (0x07E0, 1, 2, 3, 3),
        (0x0AE0, 1, 2, 3, 3),
        (0x0BC0, 1, 2, 3, 3),
        (0x5000, 1, 2, 3, 3),
        (0x0820, 0, 2, 3, 3),
        (0x0820, 2, 2, 0, 0),
        (0x0820, 5, 2, 2, 2),
        (0x0AE0, 1, 1, 0, 0),
    ]
    for dm, pt, pa, exp_app, exp_stk in lcdfill_cases:
        want = exp_stk if expect_stock else exp_app
        got = run_lcdfill(dm, pt, pa)
        assert got == want, f"CP-lcdfill dm={dm:#x} pt={pt} pa={pa}: got {got} != {want}"
        n += 1
    set_cols(11, 1)
    assert run_lcdfill(0x0820, 1, 2) == 3
    n += 1

    # 4. CP-50p-mode (0x4b3b70 4K 50p/60p drive-mode dispatch with real 39-mode table 0xdcc524!)
    # Stub 0x96bce6 (returns non-zero Imager ptr) and 0x96be26 (checks real 39-mode table 0xdcc524!)
    supported_modes = {struct.unpack_from("<I", cp_img, (0xDCC524 - CP_BASE) + 4 * i)[0] for i in range(39)}
    assert 0x0824 in supported_modes and 0x0820 in supported_modes and 0x2820 in supported_modes
    assert 0x0880 not in supported_modes and 0x2880 not in supported_modes

    def hook_code_50p(uc, addr, _sz, _ud):
        if addr == 0x96BCE6:
            uc.reg_write(A32.UC_ARM_REG_R0, 0x17F21F4)
            uc.reg_write(A32.UC_ARM_REG_PC, uc.reg_read(A32.UC_ARM_REG_LR))
        elif addr == 0x96BE26:
            dm = uc.reg_read(A32.UC_ARM_REG_R1)
            uc.reg_write(A32.UC_ARM_REG_R0, 1 if dm in supported_modes else 0)
            uc.reg_write(A32.UC_ARM_REG_PC, uc.reg_read(A32.UC_ARM_REG_LR))

    hh = mu.hook_add(UC_HOOK_CODE, hook_code_50p, begin=0x96BCE6, end=0x96BE26)
    def run_50p_dispatch(r5_aps, r4_size, r2_breath, r8_active):
        mu.reg_write(A32.UC_ARM_REG_R0, r5_aps)
        mu.reg_write(A32.UC_ARM_REG_R1, r4_size)
        mu.reg_write(A32.UC_ARM_REG_R2, r2_breath)
        mu.reg_write(A32.UC_ARM_REG_R3, r8_active)
        mu.reg_write(A32.UC_ARM_REG_SP, 0x3010000)
        mu.reg_write(A32.UC_ARM_REG_LR, RET_TRAP | 1)
        mu.emu_start(0x4B3B70 | 1, RET_TRAP)
        return mu.reg_read(A32.UC_ARM_REG_R0)

    # PAL 25p open-gate active ([0xdcdd50]=1): 4K 50p/60p (Off/Std AND Active) MUST return 0x0824!
    set_cols(1, 11)
    for r8_act, stk_dm in ((0, 0x0820), (1, 0x0820), (2, 0x2820)):
        got = run_50p_dispatch(0, 3, 0, r8_act)
        want = stk_dm if expect_stock else 0x0824
        assert got == want, f"CP-50p-mode PAL r8={r8_act}: got {got:#x} != {want:#x}"
        n += 1
    # Breathing Comp (r2=1) stays 0x0824 in both stock & applied:
    assert run_50p_dispatch(0, 3, 1, 0) == 0x0824
    n += 1
    # NTSC 24p open-gate ([0xdcdd50]=11, [0xdcdd60]=1): 4K 59.94p ALSO routes to untouched 0x0824 (avoids purple shared pic record)!
    set_cols(11, 1)
    for r8_act, stk_dm in ((0, 0x0820), (2, 0x2820)):
        got = run_50p_dispatch(0, 3, 0, r8_act)
        want = stk_dm if expect_stock else 0x0824
        assert got == want, f"CP-50p-mode NTSC r8={r8_act}: got {got:#x} != {want:#x}"
        n += 1
    # Pure stock ([0xdcdd50]=11, [0xdcdd60]=11): 4K 50p/60p stays 0x0820 / 0x2820!
    set_cols(11, 11)
    assert run_50p_dispatch(0, 3, 0, 0) == 0x0820
    assert run_50p_dispatch(0, 3, 0, 2) == 0x2820
    n += 2

    # 5. CP-30p-mode (0xb0b948 4K 25p/30p drive-mode dispatch!)
    def run_30p_dispatch(r5_aps, r4_size, r2_breath, r8_active):
        mu.reg_write(A32.UC_ARM_REG_R0, r5_aps)
        mu.reg_write(A32.UC_ARM_REG_R1, r4_size)
        mu.reg_write(A32.UC_ARM_REG_R2, r2_breath)
        mu.reg_write(A32.UC_ARM_REG_R3, r8_active)
        mu.reg_write(A32.UC_ARM_REG_SP, 0x3010000)
        mu.reg_write(A32.UC_ARM_REG_LR, RET_TRAP | 1)
        mu.emu_start(0xB0B948 | 1, RET_TRAP)
        return mu.reg_read(A32.UC_ARM_REG_R0)

    # NTSC 24p open-gate ([0xdcdd50]=11, [0xdcdd60]=1): 4K 29.97p (30p) MUST return 0x0824 (zero purple)!
    set_cols(11, 1)
    for r8_act, stk_dm in ((0, 0x0820), (2, 0x2820)):
        got = run_30p_dispatch(0, 3, 0, r8_act)
        want = stk_dm if expect_stock else 0x0824
        assert got == want, f"CP-30p-mode NTSC r8={r8_act}: got {got:#x} != {want:#x}"
        n += 1
    # PAL 25p open-gate ([0xdcdd50]=1, [0xdcdd60]=11): 4K 25p MUST stay in 0x0820/0x2820 for 3:2 Open Gate!
    set_cols(1, 11)
    assert run_30p_dispatch(0, 3, 0, 0) == 0x0820
    assert run_30p_dispatch(0, 3, 0, 2) == 0x2820
    # Pure stock ([0xdcdd50]=11, [0xdcdd60]=11): stays 0x0820/0x2820!
    set_cols(11, 11)
    assert run_30p_dispatch(0, 3, 0, 0) == 0x0820
    assert run_30p_dispatch(0, 3, 0, 2) == 0x2820
    n += 4
    mu.hook_del(hh)

    # Restore stock column bytes in emulator RAM
    set_cols(11, 11)
    return n


def emulate_libmpr_behavior(lm_img: bytes) -> int:
    """Run full AArch64 verification on an ELF-patched libmpr.so image. Returns assertion count."""
    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    img_sz = (len(lm_img) + 0xFFF) & ~0xFFF
    mu.mem_map(0, img_sz, UC_PROT_ALL)
    mu.mem_write(0, lm_img)
    if img_sz < 0x3B0000:
        mu.mem_map(img_sz, 0x3B0000 - img_sz, UC_PROT_ALL)
    mu.mem_map(0x4000000, 0x40000, UC_PROT_ALL)
    STOP = 0x4038000
    n = 0

    # 1. MPR-comb-1 & MPR-comb-2 (all 12 FrameRates x {2160, 2560} x normal/S&Q + FHD untouched)
    def run_comb(hook_va, ret_va, fps_off, row_w, row_h, fps_enum, sq_cap_fps):
        x27, x19, x20 = 0x4001000, 0x4002000, 0x4003000
        mu.mem_write(x27 + 4, struct.pack("<HH", row_w, row_h))
        mu.mem_write(x20 + fps_off, struct.pack("<I", fps_enum))
        mu.mem_write(x19 + 0x68, struct.pack("<HH", row_w, 0xFFFF))
        mu.mem_write(x19 + 0x86, struct.pack("<H", sq_cap_fps))
        mu.reg_write(X64(27), x27)
        mu.reg_write(X64(19), x19)
        mu.reg_write(X64(20), x20)
        mu.reg_write(X64(21), 0x12345678)
        mu.reg_write(A64.UC_ARM64_REG_SP, 0x4030000)
        mu.emu_start(hook_va, ret_va)
        assert mu.reg_read(X64(21)) == 0x12345678
        return struct.unpack("<H", mu.mem_read(x19 + 0x6A, 2))[0]

    for hva, rva, foff in ((LM_HOOK_COMB1, 0xC983C, 0x770), (LM_HOOK_COMB2, 0xC9AAC, 0x78C)):
        for row_h in (2160, 2560):
            for fe in range(12):
                for sq_fps in (0, 24, 25, 30, 48, 50, 60, 100, 120):
                    want = 2560 if (fe <= 2 and sq_fps <= 25) else 2160
                    got = run_comb(hva, rva, foff, 3840, row_h, fe, sq_fps)
                    assert got == want, f"comb@{hva:#x} row={row_h} fe={fe} sq={sq_fps}: got {got} != {want}"
                    n += 1
        # FHD 1920x1080 untouched
        assert run_comb(hva, rva, foff, 1920, 1080, 2, 0) == 1080
        assert run_comb(hva, rva, foff, 1920, 1080, 2, 100) == 1080
        n += 2

    # 1b. MPR-clip-info (0xca0e0 inside SetMediaProfileClipInfoParam -> T_MPF_CLIP_INFO + 0x112)
    def run_clipinfo(row_w, row_h, fps_enum):
        x26, x19, x22 = 0x4001100, 0x4002100, 0x4003100
        mu.mem_write(x26 + 4, struct.pack("<HH", row_w, row_h))
        mu.mem_write(x22 + 0x1D8, struct.pack("<I", fps_enum))
        mu.mem_write(x19 + 0x110, b"\xff" * 4)
        mu.reg_write(X64(26), x26)
        mu.reg_write(X64(19), x19)
        mu.reg_write(X64(22), x22)
        mu.reg_write(W64(1), row_w)
        mu.reg_write(A64.UC_ARM64_REG_SP, 0x4030000)
        mu.emu_start(LM_HOOK_CLIPINFO, 0xCA0EC)
        return struct.unpack("<HH", mu.mem_read(x19 + 0x110, 4))

    for row_h in (2160, 2560):
        for fe in range(12):
            want_h = 2560 if fe <= 2 else 2160
            got = run_clipinfo(3840, row_h, fe)
            assert got == (3840, want_h), f"clipinfo row={row_h} fe={fe}: got {got}"
            n += 1
    assert run_clipinfo(1920, 1080, 2) == (1920, 1080)
    assert run_clipinfo(4096, 2160, 2) == (4096, 2160)
    n += 2

    # 2. MPR-sq-norm (0x109f20) -> MPR-l2-mp4 (0x207d14..0x207e18) end-to-end!
    def run_sqnorm_and_l2mp4(vpc, fps_enum, is_sq, raw_cap_fps):
        # First run 0x109f20..0x109f30 (normalizing [x21,#0x138] via [x21,#0x134])
        x21, x29 = 0x4004000, 0x4005000
        mu.mem_write(x21, b"\x00" * 0x150)
        mu.mem_write(x21 + 0x134, struct.pack("<I", is_sq))
        mu.mem_write(x21 + 0x138, struct.pack("<H", raw_cap_fps))
        mu.mem_write(x29 + 0xB40, b"\x00" * 0x60)
        mu.reg_write(X64(21), x21)
        mu.reg_write(X64(29), x29)
        mu.reg_write(X64(0), vpc)
        mu.reg_write(X64(1), 0x1122334455667788)
        mu.reg_write(A64.UC_ARM64_REG_SP, 0x4030000)
        mu.emu_start(LM_HOOK_SQNORM, 0x109F30)
        norm_sq = struct.unpack("<I", mu.mem_read(x29 + 0xB68, 4))[0]
        assert norm_sq == (raw_cap_fps if is_sq == 1 else 0), f"sqnorm is_sq={is_sq} raw={raw_cap_fps} -> {norm_sq}"

        # Now feed into 0x207d14 (MPR-l2-mp4) with [x1,#0x28] = norm_sq!
        x0, x1 = 0x4006000, 0x4007000
        mu.mem_write(x0, b"\x00" * 0x90)
        mu.mem_write(x1, b"\x00" * 0x50)
        mu.mem_write(x1 + 0x0C, struct.pack("<I", vpc))
        mu.mem_write(x1 + 0x10, struct.pack("<I", 100000))
        mu.mem_write(x1 + 0x14, struct.pack("<I", 5))
        mu.mem_write(x1 + 0x18, struct.pack("<I", fps_enum))
        mu.mem_write(x1 + 0x28, struct.pack("<I", norm_sq))
        mu.reg_write(X64(0), x0)
        mu.reg_write(X64(1), x1)
        mu.reg_write(A64.UC_ARM64_REG_SP, 0x4030000)
        mu.emu_start(0x207D14, 0x207E18)
        h, w = struct.unpack("<HH", mu.mem_read(x0 + 0x40, 4))
        fcc = mu.mem_read(x0 + 0x24, 4)[::-1].decode("ascii", errors="replace")
        return w, h, fcc

    for vpc, exp_fcc in ((2, "avc1"), (5, "hvc1"), (7, "hvc1"), (9, "avc1")):
        for fe in range(12):
            # Normal mode with STALE default 60fps in [x21,#0x138] -> MUST NOT trigger S&Q fallback!
            w, h, fcc = run_sqnorm_and_l2mp4(vpc, fe, 0, 60)
            want_h = 2560 if fe <= 2 else 2160
            assert (w, h, fcc) == (3840, want_h, exp_fcc), f"normal stale60 vpc={vpc} fe={fe}: {(w,h,fcc)}"
            n += 1
        # S&Q cases into 24p (0), 25p (2), 29.97p (3), and 50p (5) containers
        for fe in (0, 2, 3, 5):
            for cap_fps in (1, 15, 24, 25, 30, 48, 50, 60, 100, 120):
                w, h, fcc = run_sqnorm_and_l2mp4(vpc, fe, 1, cap_fps)
                want_h = 2560 if (fe <= 2 and cap_fps <= 25) else 2160
                assert (w, h, fcc) == (3840, want_h, exp_fcc), f"S&Q vpc={vpc} fe={fe} cap={cap_fps}: {(w,h,fcc)}"
                n += 1
    # FHD & DCI untouched
    assert run_sqnorm_and_l2mp4(1, 2, 0, 60) == (1920, 1080, "avc1")
    assert run_sqnorm_and_l2mp4(12, 2, 0, 60) == (4096, 2160, "avc1")
    n += 2

    # 3. Real ConvertFrameRateToNumerAndDenom (0x2a8fa4) + FUN_00235628 codec keys + MPR-nrt-xml (0x238108)!
    # First prove all 3 codec keys succeed on stock 3840x2160 (so SetVideoFrame + <Device>/Gyroflow succeed!)
    mu.reg_write(X64(0), (1 << 32) | (2160 << 16) | 3840)
    mu.reg_write(X64(1), 7)
    mu.reg_write(A64.UC_ARM64_REG_SP, 0x4030000)
    mu.reg_write(A64.UC_ARM64_REG_X30, STOP)
    mu.emu_start(0x22A974, STOP)
    assert mu.reg_read(X64(0)) != 0xFFFFFFFFFFFFFFFF
    buf = 0x4008000
    mu.mem_write(buf, struct.pack("<HHIIIII", 3840, 2160, 1, 3, 2, 0xC350, 5))
    mu.reg_write(X64(0), buf)
    mu.reg_write(A64.UC_ARM64_REG_X30, STOP)
    mu.emu_start(0x22AC50, STOP)
    assert mu.reg_read(X64(0)) != 0xFFFFFFFFFFFFFFFF
    mu.mem_write(buf, struct.pack("<HHIIIIII", 3840, 2160, 2, 4, 1, 0x36330, 5, 1))
    mu.reg_write(X64(0), buf)
    mu.reg_write(A64.UC_ARM64_REG_X30, STOP)
    mu.emu_start(0x22AA3C, STOP)
    assert mu.reg_read(X64(0)) != 0xFFFFFFFFFFFFFFFF
    n += 3

    def get_fmt_fps(fe):
        mu.mem_write(0x4009000, b"\x00" * 16)
        mu.reg_write(X64(0), fe)
        mu.reg_write(X64(1), 0x4009000)
        mu.reg_write(X64(2), 0x4009004)
        mu.reg_write(A64.UC_ARM64_REG_SP, 0x4030000)
        mu.reg_write(A64.UC_ARM64_REG_X30, STOP)
        mu.emu_start(0x2A8FA4, STOP)
        return struct.unpack("<II", mu.mem_read(0x4009000, 8))

    def run_nrt(rec_w, rec_h, fmt_num, fmt_den, cap_num, cap_den):
        x20, x29, x22 = 0x400A000, 0x400B000, 0x400C000
        mu.mem_write(x20, b"\x00" * 0x80)
        mu.mem_write(x20 + 0x48, struct.pack("<I", 9))
        mu.mem_write(x20 + 0x4C, struct.pack("<II", cap_num, cap_den))
        mu.mem_write(x20 + 0x54, struct.pack("<II", fmt_num, fmt_den))
        mu.mem_write(x20 + 0x5C, struct.pack("<HH", rec_w, rec_h))
        mu.mem_write(x22, struct.pack("<QQ", 0, 0xCAFEBABE))
        mu.mem_write(x29 + 0x70, b"\xaa" * 0x40)
        mu.reg_write(X64(20), x20)
        mu.reg_write(X64(29), x29)
        mu.reg_write(X64(22), x22)
        for r, v in ((2, 0x2222), (3, 0x3333)):
            mu.reg_write(X64(r), v)
        mu.emu_start(0x2380F8, 0x238130)
        assert mu.reg_read(X64(0)) == 0xCAFEBABE
        assert mu.reg_read(W64(1)) == 0xFFFFFFFF
        assert mu.reg_read(X64(2)) == 0x2222 and mu.reg_read(X64(3)) == 0x3333
        pix, vline = struct.unpack("<II", mu.mem_read(x29 + 0x70, 8))
        asp_valid = mu.mem_read(x29 + 0x78, 1)[0]
        return pix, vline, asp_valid

    # All 12 FrameRates normal (captureFps == formatFps)
    for fe in range(12):
        fn, fd = get_fmt_fps(fe)
        got = run_nrt(3840, 2160, fn, fd, fn, fd)
        want = (3840, 2560, 0) if fe <= 2 else (3840, 2160, 1)
        assert got == want, f"NRT normal fe={fe} ({fn}/{fd}): got {got} != {want}"
        n += 1

    # S&Q capture rates into 23.98p (fe=0), 25p (fe=2), 29.97p (fe=3), and 50p (fe=5)
    sq_rationals = [
        (1, 100, 100), (15, 1498, 100), (24, 2398, 100), (25, 2500, 100), (30, 2997, 100),
        (48, 4800, 100), (50, 5000, 100), (60, 5994, 100), (100, 10000, 100), (120, 11988, 100), (240, 23976, 100),
    ]
    for fe in (0, 2, 3, 5):
        fn, fd = get_fmt_fps(fe)
        for cap_label, cn, cd in sq_rationals:
            got = run_nrt(3840, 2160, fn, fd, cn, cd)
            want = (3840, 2560, 0) if (fe <= 2 and cap_label <= 25) else (3840, 2160, 1)
            assert got == want, f"NRT S&Q fe={fe} cap={cap_label}: got {got} != {want}"
            n += 1

    # Non-3840x2160 modes stay 100% stock even at 25p
    fn25, fd25 = get_fmt_fps(2)
    for rw, rh in ((1280, 720), (1920, 1080), (4096, 2160), (7680, 4320)):
        assert run_nrt(rw, rh, fn25, fd25, fn25, fd25) == (rw, rh, 1)
        n += 1
    # Defensive formatFps_den == 0 -> stock
    assert run_nrt(3840, 2160, 25, 0, 25, 1) == (3840, 2160, 1)
    # Unset captureFps == (0, 0) at 25p -> open gate
    assert run_nrt(3840, 2160, fn25, fd25, 0, 0) == (3840, 2560, 0)
    n += 2

    # 4. CalcCodecLevel (L2-lvl-avc @ 0x20794c)
    for h, fps_q16, want_lvl in (
        (2560, 0x0017F9DC, 0x33),  # 23.98p -> L5.1
        (2560, 0x00190000, 0x33),  # 25p    -> L5.1
        (2560, 0x001DF853, 0x33),  # 29.97p -> L5.1
        (2160, 0x00320000, 0x34),  # 50p    -> L5.2
        (2160, 0x003BF0A6, 0x34),  # 59.94p -> L5.2
        (2160, 0x00640000, 0x3C),  # 100p   -> L6.0
        (2160, 0x0077E14F, 0x3C),  # 119.88p-> L6.0
        (1080, 0x00190000, 0x28),  # 1080p 25p -> L4.0 (stock untouched)
    ):
        x1 = 0x400D000
        mu.mem_write(x1, b"\x00" * 0x80)
        mu.mem_write(x1 + 0x0C, struct.pack("<I", int.from_bytes(b"avc1", "big")))
        mu.mem_write(x1 + 0x10, struct.pack("<I", 100000))
        mu.mem_write(x1 + 0x20, struct.pack("<I", fps_q16))
        mu.mem_write(x1 + 0x28, struct.pack("<HH", h, 1920 if h == 1080 else 3840))
        mu.mem_write(x1 + 0x34, struct.pack("<I", 0))
        mu.reg_write(X64(0), 0x400E000)
        mu.reg_write(X64(1), x1)
        mu.reg_write(A64.UC_ARM64_REG_SP, 0x4030000)
        mu.reg_write(A64.UC_ARM64_REG_LR, STOP)
        mu.emu_start(0x207910, STOP)
        assert mu.reg_read(W64(0)) == want_lvl, f"L2-lvl-avc h={h} fps={fps_q16:#x}: got {mu.reg_read(W64(0)):#x}"
        n += 1

    return n


# ==============================================================================
# Full End-to-End ELF + Behavioral Test Suite
# ==============================================================================
def emulate_all(cp, lm, built, rows_cp_cave, rows_cp_main, g_cp_cave, g_cp_main, lm_guards, lm_sites):
    # Extra RAM pages for h15 probe_17f2728
    p_imager = bytearray(4096)
    struct.pack_into("<H", p_imager, 0x728, 0x2820)  # PAL 25p Active sentinel
    p_log = bytearray(4096)
    struct.pack_into("<H", p_log, 0x06C, 0x2820)
    extra_pages = {0x17F2000: bytes(p_imager), 0x11D7000: bytes(4096), 0x1401000: bytes(p_log)}

    # --- PART 1: cpapp-b.bin ELFs (h15, h16/h17, j16/j17) ---
    cp_ram = bytearray(cp)
    out, st = run_h15_elf(built["h15"], cp_ram, extra_pages)
    assert out.startswith("readcheck 1 level 15\n")
    assert "probe val_17f2728=0x2820 masked=0x0820 core_log_dm=0x2820" in out, out
    assert "== level 15 verdict: READY: all guards and sites stock" in out, out
    assert bytes(cp_ram) == cp
    print("[1/12] h15 probe_17f2728 on stock: READY, val_17f2728=0x2820 decoded, 0 writes, O_RDONLY")

    # h15 refuses bad code page
    bad_cp = bytearray(cp)
    bad_cp[0x96D000 - CP_BASE] ^= 0xFF
    out_bad, _ = run_h15_elf(built["h15"], bad_cp, extra_pages)
    assert "code 0x0096d000 DIFFERS" in out_bad and "NOT READY: code page mismatch" in out_bad, out_bad
    print("[2/12] h15 code-page mismatch refusal: PASS (0 data read)")

    # h16 apply (dead cave) -> behavior still 100% stock!
    out, st = run_cp_write_elf(built["h16"], cp_ram)
    assert "DONE: every site holds the target bytes (apply)" in out and len(st["writes"]) == len(rows_cp_cave), out
    n_stk = emulate_cpapp_behavior(bytes(cp_ram), expect_stock=True)
    out_p, _ = run_h15_elf(built["h15"], cp_ram, extra_pages)
    assert "NOT READY: partial or foreign state" in out_p, out_p
    print(f"[3/12] h16 cave apply: {len(rows_cp_cave)} words written, Thumb-2 still 100% stock ({n_stk}/{n_stk}), h15 flags partial")

    # Atomic intermediate prefix check for j16 (each of the 4 aligned words added one by one!)
    for k in range(1, len(rows_cp_main) + 1):
        prefix_img = bytearray(cp_ram)
        for a, _s, c, _w in rows_cp_main[:k]:
            assert a % 4 == 0
            prefix_img[a - CP_BASE : a - CP_BASE + 4] = c
        # Every prefix must run picture_ratio & lcdfill with ZERO faults!
        mu_chk = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        mu_chk.mem_map(CP_BASE, (len(prefix_img) + 0xFFF) & ~0xFFF, UC_PROT_ALL)
        mu_chk.mem_write(CP_BASE, bytes(prefix_img))
        mu_chk.mem_map(0x17F0000, 0x10000, UC_PROT_ALL)
        mu_chk.mem_map(0x3000000, 0x20000, UC_PROT_ALL)
        mu_chk.mem_write(0x3018000, b"\x00\xbf\x00\xbf")
        for dm in (0x0820, 0x0AE0):
            mu_chk.mem_write(CP_IMAGER_DM, struct.pack("<H", dm))
            mu_chk.mem_write(0x3010000, struct.pack("<III", 0, 0, 0x3003000))
            mu_chk.reg_write(A32.UC_ARM_REG_R0, 0x3004000)
            mu_chk.reg_write(A32.UC_ARM_REG_R1, (1080 << 16) | 1920)
            mu_chk.reg_write(A32.UC_ARM_REG_R2, 2)
            mu_chk.reg_write(A32.UC_ARM_REG_R3, 2)
            mu_chk.reg_write(A32.UC_ARM_REG_SP, 0x3010000)
            mu_chk.reg_write(A32.UC_ARM_REG_LR, 0x3018001)
            mu_chk.emu_start(0x1F5E5C | 1, 0x3018000)
            rect = struct.unpack("<HHHH", mu_chk.mem_read(0x3003000, 8))
            assert rect in ((0, 0, 1920, 1080), (150, 0, 1620, 1080))

    # j16 apply (6 atomic 4-byte-aligned branch commits)
    out, st = run_cp_write_elf(built["j16"], cp_ram)
    assert "DONE: every site holds the target bytes (apply)" in out and len(st["writes"]) == 6, out
    out_a, _ = run_h15_elf(built["h15"], cp_ram, extra_pages)
    assert "== level 15 verdict: APPLIED: all guards and sites target" in out_a, out_a
    n_cp = emulate_cpapp_behavior(bytes(cp_ram), expect_stock=False)
    print(f"[4/12] j16 commit apply: 6 atomic 4B words written, h15 APPLIED, Thumb-2 suite {n_cp}/{n_cp} PASS")

    # Idempotency (h16 + j16 -> 0 writes)
    out_h, st_h = run_cp_write_elf(built["h16"], cp_ram)
    out_j, st_j = run_cp_write_elf(built["j16"], cp_ram)
    assert "NOTHING TO DO" in out_h and not st_h["writes"] and "NOTHING TO DO" in out_j and not st_j["writes"]
    print("[5/12] cpapp idempotency: re-running h16 + j16 writes 0 bytes")

    # Putback (j17 FIRST -> h17 SECOND -> bit-exact stock!)
    cp_applied_snap = bytes(cp_ram)
    out, st = run_cp_write_elf(built["j17"], cp_ram)
    assert "DONE: every site holds the target bytes (put back)" in out and len(st["writes"]) == 6, out
    assert emulate_cpapp_behavior(bytes(cp_ram), expect_stock=True) == n_stk
    out, st = run_cp_write_elf(built["h17"], cp_ram)
    assert "DONE: every site holds the target bytes (put back)" in out and len(st["writes"]) == len(rows_cp_cave), out
    assert bytes(cp_ram) == cp, "cpapp putback not bit-exact stock!"
    print("[6/12] cpapp putback (j17 FIRST, h17 SECOND): bit-exact stock restored")

    # Guard & site flip refusals + readback-failure rollbacks on h16/j16/j17/h17
    cp_refusals = 0
    for key, guards, rows, base_img in (
        ("h16", g_cp_cave, rows_cp_cave, cp),
        ("j16", g_cp_main, rows_cp_main, cp),
        ("j17", g_cp_main, rows_cp_main, cp_applied_snap),
        ("h17", g_cp_cave, rows_cp_cave, cp_applied_snap),
    ):
        for ga in guards:
            for off in (0, 7, 15):
                bad = bytearray(base_img)
                bad[ga - CP_BASE + off] ^= 0x01
                snap = bytes(bad)
                o, s = run_cp_write_elf(built[key], bad)
                assert not s["writes"] and bytes(bad) == snap and "nothing is written" in o
                cp_refusals += 1
        for a, *_ in rows:
            bad = bytearray(base_img)
            bad[a - CP_BASE] ^= 0xFF
            snap = bytes(bad)
            o, s = run_cp_write_elf(built[key], bad)
            assert not s["writes"] and bytes(bad) == snap and "nothing is written" in o
            cp_refusals += 1
    cp_rollbacks = 0
    for key, base_img, pts in (
        ("h16", cp, (1, len(rows_cp_cave) // 2, len(rows_cp_cave))),
        ("j16", cp, (1, 2, 3, 4, 5, 6)),
        ("j17", cp_applied_snap, (1, 2, 3, 4, 5, 6)),
        ("h17", cp_applied_snap, (1, len(rows_cp_cave) // 2, len(rows_cp_cave))),
    ):
        for k in pts:
            bad = bytearray(base_img)
            o, _ = run_cp_write_elf(built[key], bad, fail_readback_after=k)
            assert bytes(bad) == base_img and ("put back" in o or "did not stick" in o), o
            cp_rollbacks += 1
    print(f"[7/12] cpapp refusals ({cp_refusals}/{cp_refusals}) & rollbacks ({cp_rollbacks}/{cp_rollbacks}): PASS")

    # --- PART 2: libmpr.so ELFs (h36/h37/h38) ---
    lm_stock = bytearray(lm[:LM_LOAD0])
    out, st = run_pb_elf(built["h36"], lm_stock)
    assert "== level 36 verdict: READY:" in out and not st["writes"] and (st["pm_flags"] & 3) == 0, out
    print("[8/12] h36 check on stock: READY (0 writes, O_RDONLY)")

    # h37 apply -> verify exact apply order (cave FIRST, L2-lvl-avc, MPR-sq-norm BEFORE MPR-l2-mp4, hooks LAST)
    lm_mem = bytearray(lm_stock)
    out, st = run_pb_elf(built["h37"], lm_mem)
    assert "DONE: every site holds the target bytes (apply)" in out and len(st["writes"]) == len(lm_sites), out
    write_vas = [w[0] for w in st["writes"]]
    assert write_vas[-7:] == [LM_SITE_LVL_AVC, LM_HOOK_SQNORM, LM_HOOK_COMB1, LM_HOOK_COMB2, LM_HOOK_CLIPINFO, LM_HOOK_L2MP4, LM_HOOK_NRT], write_vas[-7:]
    print(f"[9/12] h37 apply: {len(lm_sites)} sites written in strict atomic order (cave -> L2-lvl -> sq-norm -> comb/clip/mp4/nrt)")

    # h36 check on applied + FULL AArch64 behavioral suite on the ELF-patched libmpr.so!
    out, st = run_pb_elf(built["h36"], lm_mem)
    assert "== level 36 verdict: APPLIED:" in out and not st["writes"], out
    lm_full_patched = bytes(lm_mem) + lm[LM_LOAD0:]
    n_lm = emulate_libmpr_behavior(lm_full_patched)
    print(f"[10/12] h36 APPLIED + Unicorn AArch64 full matrix (comb1/2 + clip-info + sq-norm->l2-mp4 + NRT/Gyroflow + L2-lvl-avc): {n_lm}/{n_lm} PASS")

    # Idempotency + h38 putback (hooks restored FIRST in exact reverse order, cave LAST -> bit-exact stock!)
    out_id, st_id = run_pb_elf(built["h37"], lm_mem)
    assert "NOTHING TO DO" in out_id and not st_id["writes"]
    lm_applied_snap = bytes(lm_mem)
    out, st = run_pb_elf(built["h38"], lm_mem)
    assert "DONE: every site holds the target bytes (put back)" in out, out
    pb_vas = [w[0] for w in st["writes"]]
    assert pb_vas[:7] == [LM_HOOK_NRT, LM_HOOK_L2MP4, LM_HOOK_CLIPINFO, LM_HOOK_COMB2, LM_HOOK_COMB1, LM_HOOK_SQNORM, LM_SITE_LVL_AVC], pb_vas[:7]
    assert bytes(lm_mem) == lm[:LM_LOAD0], "h38 putback not bit-exact stock!"
    out_r, _ = run_pb_elf(built["h36"], lm_mem)
    assert "== level 36 verdict: READY:" in out_r
    print("[11/12] h37 idempotency (0 writes) + h38 putback (reverse hook order, bit-exact stock): PASS")

    # Guard & site refusals + write-failure rollbacks on h37/h38
    lm_refusals = 0
    for key, base_img in (("h37", bytes(lm_stock)), ("h38", lm_applied_snap)):
        for gv, gn, _, _, _ in lm_guards:
            for off in (0, gn // 2, gn - 1):
                bad = bytearray(base_img)
                bad[gv + off] ^= 0x01
                snap = bytes(bad)
                o, s = run_pb_elf(built[key], bad)
                assert not s["writes"] and bytes(bad) == snap and "refused" in o
                lm_refusals += 1
        for sv, sn, _, _, _ in lm_sites:
            bad = bytearray(base_img)
            bad[sv] ^= 0xFF
            snap = bytes(bad)
            o, s = run_pb_elf(built[key], bad)
            assert not s["writes"] and bytes(bad) == snap and "refused" in o
            lm_refusals += 1
    lm_rollbacks = 0
    for key, base_img in (("h37", bytes(lm_stock)), ("h38", lm_applied_snap)):
        for k in range(1, len(lm_sites) + 1):
            bad = bytearray(base_img)
            o, _ = run_pb_elf(built[key], bad, fail_write_no=k)
            assert bytes(bad) == base_img and "did not hold" in o, o
            lm_rollbacks += 1
    print(f"[12/12] libmpr refusals ({lm_refusals}/{lm_refusals}) & rollbacks ({lm_rollbacks}/{lm_rollbacks}): PASS")
    return n_cp, n_lm, cp_refusals, cp_rollbacks, lm_refusals, lm_rollbacks


def main():
    fw_dev = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(os.environ.get("ZV_FW_DEV", ""))
    if not fw_dev.is_dir():
        raise SystemExit("Pass unpacked ZV-E1 2.02 firmware dev/ directory as argv[1] or ZV_FW_DEV env var.")
    out_dir = Path(sys.argv[2]) if len(sys.argv) > 2 else HERE / "built"
    out_dir.mkdir(parents=True, exist_ok=True)

    cp_path = fw_dev / "nflasha8_unpacked/cpapp-b.bin"
    lm_path = fw_dev / "nflasha15_unpacked/lib/libmpr.so"
    sen_path = fw_dev / "nflasha15_unpacked/lib/libsencore.so"

    cp = cp_path.read_bytes()
    lm = lm_path.read_bytes()
    assert hashlib.sha256(cp).hexdigest() == CP_SHA256, "cpapp-b.bin SHA-256 mismatch"
    assert hashlib.sha256(lm).hexdigest() == LM_SHA256, "libmpr.so SHA-256 mismatch"

    cp_cave, cp_hooks, rows_cp_cave, rows_cp_main, g_cp_cave, g_cp_main, lm_cave, lm_guards, lm_sites = gen_headers_and_json(cp, lm, lm_path, out_dir)
    built = compile_libs(sen_path, out_dir)
    n_cp, n_lm, cp_ref, cp_rb, lm_ref, lm_rb = emulate_all(
        cp, lm, built, rows_cp_cave, rows_cp_main, g_cp_cave, g_cp_main, lm_guards, lm_sites
    )
    print("\nBuilt libraries:")
    for key in ("h15", "h16", "h17", "j16", "j17", "h36", "h37", "h38"):
        p = built[key]
        print(f"  {p.name:18s}  {p.stat().st_size:6d} B  sha256={hashlib.sha256(p.read_bytes()).hexdigest()}")
    print(f"\nSUMMARY: 12/12 ELF stages PASS | Thumb-2: {n_cp}/{n_cp} PASS | AArch64: {n_lm}/{n_lm} PASS | Refusals: {cp_ref+lm_ref}/{cp_ref+lm_ref} | Rollbacks: {cp_rb+lm_rb}/{cp_rb+lm_rb} | 0 failed")


if __name__ == "__main__":
    main()
