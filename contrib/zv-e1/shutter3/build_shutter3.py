"""Build and emulate shutterangle3_zv_v1 (cleaned-up dual-plane 180-deg OSD + unified shutter hook for ZV-E1 2.02):
  libJit_zv_u36.so  readcheck.c level 36: read-only check (all guards + cave + 13 hooks, 0 writes)
  libJit_zv_u37.so  readcheck.c level 37: apply (cave chunks FIRST, 13 hooks LAST)
  libJit_zv_u38.so  readcheck.c level 38: put back (13 hooks FIRST, cave chunks LAST; bit-exact restore)

Based on OpenGate Studio's shutter_angle_zv_202 design (GPL-3.0) with safety upgrades for ZV-E1 2.02:
  1. Lock-free OSD formatter & key-gate check: reads pure leaf globals ADDR_GET_SYSMODE (0x028bf4a8) and
     ADDR_GET_FLEX_TV_MANUAL (0x028b05b8) via single atomic 32-bit loads with ZERO calls to ADDR_LOCK_ACQUIRE
     (0x02dba780) inside 0x0248cb6c (26 UI callers) or 0x01f7c718 (raw key path).
  2. Thread-safe static OSD token pointer: passes static read-only tbl_angles_osd[idx] directly to
     ADDR_OSD_TOKEN_SET_STR (0x01953bbc) instead of staging through a shared mutable buffer.
  3. Dual-plane OSD on ZV-E1: clears [x19+0x3c]=0 and sets sentinel [x19+0x3f]=0x41 ('A') in 0x0248cc54 so
     Linux UX view_mp_shutter_speed draws "180°" via stock "${v1}" (0x0200a0c2), while fill_mp_descriptor
     (0x01991d80) & send_rect_if_changed (0x01991f6c) return HIDDEN (3) for view_mp_shutter_speed ONLY
     ([x0+0x208]==5 && [x0+0x2b7]==0x41) so RTOS suppresses "1/50" underneath. When hidden or toggled off,
     hook_view_mp_update explicitly hides child widget (x19+0x5a0, setMode(3)) so stock RTOS returns cleanly.
  4. Alternative to shutterangle (h36-h38) and shutterangle2 (j36-j38): shares RX cave 0x017d2000 (guards
     refuse with 0 writes if another shutter step is applied). Disjoint from cineei2 (0x017d4000 / 0x09691e00),
     dsq, hevc25, xml3x2, ddxbase, and sihevc.

Offline emulation only; NEVER RUN ON A CAMERA.

Usage:
  python build_shutter3.py [--verify-only]
"""
from __future__ import annotations

import hashlib
import json
import os
import struct
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Tuple

from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM
from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_CODE, UC_HOOK_INTR
from unicorn import arm64_const as A

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
CT6 = REPO / "windows/tools/camera_tests/CT6_memory_read_check"
HELPER = CT6 / "helper"
HELPER_ZV = CT6 / "helper_zv"
DESIGNS = REPO / "windows/tools/modding/designs"
FWDEV = Path.home() / ".paradev/zve1fw/out/firmware.tar_unpacked/0700_part_image/dev"

NAME = "shutterangle3_zv_v1"
ZV_SHA256 = "88146fa5f5844b45de9f20ab5f1750aa6e821e10658af37f88ce7d4d76a833f8"
APPFW_MAPPED = 0x4AFB000

# Disjoint from cineei2 (0x017d4000 RX, 0x09691e00 RW), dsq, lcdcycle (0x017d6000)
RX_CAVE_BASE = 0x017D2000
RX_CAVE_LIMIT = 0x017D2C00  # 3,072 B max (192 x 16B chunks + 13 hooks + 1 guard <= 256 PB_MAX)
RW_STATE_BASE = 0x09691F00
RW_STATE_SIZE = 256

OFF_MAGIC      = 0x00
OFF_ENABLED    = 0x04
OFF_ANGLE_IDX  = 0x08
OFF_GUARD      = 0x0C
OFF_LAST_FPS   = 0x10
OFF_TGT_NUMER  = 0x14
OFF_TGT_DENOM  = 0x18
OFF_ACT_NUMER  = 0x1C
OFF_ACT_DENOM  = 0x20
OFF_MODE_OK    = 0x24
OFF_TOGGLE_CNT = 0x28
OFF_APPLY_CNT  = 0x2C
OFF_LAST_KEY   = 0x30
OFF_OSD_CNT    = 0x34

STATE_MAGIC = 0x5A565333  # 'ZVS3'
DEFAULT_ANGLE_IDX = 6     # 180°
TOGGLE_KEY_C1        = 0x02150000
TOGGLE_KEY_C1_OFF    = 0x02150001
TOGGLE_KEY_C1_REPEAT = 0x02150002
KEY_NONE             = 0x20000001
KEY_CUR_SHUTTER      = 0x037F
OSD_SENTINEL         = 0x41        # 'A' in unused pad byte [x1_out + 0x3f]
OSD_RAW_STR_PAT      = 0x0200A0C2  # ZV-E1 2.02 string_english_horizontal.uxc[194] == "${v1}"
OSD_HALIGN_CENTER    = 0x02066026  # ZV-E1 2.02 lang_cmn.uxc[0x26] == HorizontalAlign::CENTER (matches LV1..3)
OSD_FOOTER_PAT       = 0x0200A0B3  # ZV-E1 2.02 FooterTouchSettingBeltSingleValue "${v1}" template

# ZV-E1 2.02 verified firmware addresses (appFw.so)
ADDR_SET_SHUT_SEQ        = 0x0268E8D0
RET_BYPASS_MODE_SYNC     = 0x01D68CA4
RET_BYPASS_ABS_A         = 0x01C44BB8
RET_BYPASS_ABS_B         = 0x01C44C40
ADDR_MOVIE_FPS_SYNC      = 0x0266CF54
ADDR_FILE_FORMAT_SYNC    = 0x026F482C
ADDR_SQ_FPS_SYNC         = 0x026B15F0
ADDR_KEY_REMAP_BL        = 0x01F7C718
ADDR_KEY_REMAP_FN        = 0x01910CD8
ADDR_OSD_FORMAT          = 0x0248CC54
ADDR_OSD_FORMAT_EPILOGUE = 0x0248CD1C
ADDR_OSD_VIEW_MP         = 0x01990FB0
ADDR_OSD_VIEW_MP_JOIN    = 0x01991008
ADDR_VIEW_MP_UPDATE      = 0x01991080
ADDR_VIEW_MP_UPDATE_DRAW = 0x01991088
ADDR_VIEW_MP_UPDATE_RET  = 0x01991130
ADDR_MP_DESC_MODE_BL     = 0x01991D80
ADDR_MP_SYNC_MODE_BL     = 0x01991F6C
ADDR_OSD_LV1             = 0x0224484C
ADDR_OSD_LV1_JOIN        = 0x022447D4
ADDR_OSD_LV2             = 0x0224A048
ADDR_OSD_LV2_JOIN        = 0x02249FD0
ADDR_OSD_LV3             = 0x02250C58
ADDR_OSD_LV3_JOIN        = 0x02250BE0
ADDR_TOKEN_LIST_CLEAR    = 0x0192A608  # pure 10-insn leaf: clears 5-slot token list
ADDR_FOOTER_TOUCH_SHUTTER = 0x02493EC0  # No1313_FooterTouchSettingBeltSingleValue shutter branch (0x59c)
ADDR_FOOTER_TOUCH_RET     = 0x02493EB0  # stock epilogue of 0x02493e1c

ADDR_WIDGET_GET_MODE     = 0x017DD820
ADDR_WIDGET_SET_MODE     = 0x017E0310
ADDR_MEMSET_PLT          = 0x017DD2F0  # PLT stub for memset (called by ADDR_BUILD_VALID_LIST)
ADDR_BUILD_VALID_LIST    = 0x02D13E28
ADDR_BUILD_VALID_LIST_RET= 0x02D13EE8
# Note: 0x01CAC648 (is_2398p) and 0x01CAC670 (is_24p) are deliberately NOT passed as w3/w4
# to ADDR_BUILD_VALID_LIST: on ZV-E1 2.02, w3|w4 != 0 inserts cinema speeds 1/24, 1/48, 1/96
# (f1a==1 in table 0x045b0f98), which ZV-E1's 23.98p stepper does not step through.
ADDR_GET_FLEX_TV_MANUAL  = 0x028B05B8  # pure leaf: returns &flex_tv_manual (0x7e4b238)
ADDR_GET_SYSMODE         = 0x028BF4A8  # pure leaf: returns &sysmode (0x7e5b370)
ADDR_SYSMODE_IS_SQ       = 0x02D0E364
ADDR_GET_CUR_SHUTTER     = 0x028AADA4
ADDR_GET_EXP_MODE        = 0x028B06A8
ADDR_GET_LIMIT_MODE      = 0x028D4DDC
ADDR_GET_FILE_FORMAT     = 0x028AD6B4
ADDR_GET_FILE_FORMAT_ATTR= 0x028AD6C8
ADDR_GET_MOVIE_FPS_BASE  = 0x028AD704
ADDR_GET_SQ_FPS          = 0x028A9B60
ADDR_MODEL_NOTIFY        = 0x0259EC3C
ADDR_LOCK_ACQUIRE        = 0x02DBA780
ADDR_LOCK_RELEASE        = 0x02DBA38C
ADDR_CTRL_LOCK           = 0x025B4624
ADDR_CTRL_UNLOCK         = 0x025B4634
ADDR_OSD_TOKEN_SLOT      = 0x019ACB68
ADDR_OSD_TOKEN_SET_STR   = 0x01953BBC

ANGLES_MDEG = [
    360000, 300000, 270000, 240000, 216000, 210000, 180000, 172800, 150000,
    144000, 120000, 90000, 86400, 72000, 45000, 30000, 22500, 11250, 5600,
]

ANGLES_OSD = [
    "360\u00b0", "300\u00b0", "270\u00b0", "240\u00b0",
    "216\u00b0", "210\u00b0", "180\u00b0", "172.8\u00b0",
    "150\u00b0", "144\u00b0", "120\u00b0", "90\u00b0",
    "86.4\u00b0", "72\u00b0", "45\u00b0", "30\u00b0",
    "22.5\u00b0", "11.25\u00b0", "5.6\u00b0",
]

MOVIE_FPS_X100 = [5994, 5000, 2997, 2500, 2398, 11988, 10000, 2398, 2400]
SQ_FPS_LIST = [240, 200, 120, 100, 60, 50, 30, 25, 15, 12, 8, 6, 4, 3, 2, 1]

COND = {
    "eq": 0x0, "ne": 0x1, "hs": 0x2, "cs": 0x2, "lo": 0x3, "cc": 0x3,
    "mi": 0x4, "pl": 0x5, "vs": 0x6, "vc": 0x7, "hi": 0x8, "ls": 0x9,
    "ge": 0xA, "lt": 0xB, "gt": 0xC, "le": 0xD, "al": 0xE,
}

X = lambda n: getattr(A, f"UC_ARM64_REG_X{n}")
W = lambda n: getattr(A, f"UC_ARM64_REG_W{n}")


def _reg(name: str) -> Tuple[int, int]:
    if name in ("sp", "xzr"):
        return 31, 1
    if name in ("wsp", "wzr"):
        return 31, 0
    if name[0] in ("x", "X"):
        return int(name[1:]), 1
    if name[0] in ("w", "W"):
        return int(name[1:]), 0
    raise ValueError(f"bad reg {name}")


class Asm:
    def __init__(self, base: int):
        self.base = base
        self.buf = bytearray()
        self.labels: Dict[str, int] = {}
        self.fixups: List[Tuple[int, str, str, dict]] = []

    def pc(self) -> int:
        return self.base + len(self.buf)

    def align(self, n: int) -> None:
        while len(self.buf) % n:
            self.buf.append(0)

    def label(self, name: str) -> int:
        assert name not in self.labels, f"duplicate label {name}"
        self.labels[name] = self.pc()
        return self.labels[name]

    def emit32(self, word: int) -> None:
        self.buf += struct.pack("<I", word & 0xFFFFFFFF)

    def bytes_data(self, b: bytes) -> None:
        self.buf += b

    def ret(self) -> None:
        self.emit32(0xD65F03C0)

    def b(self, target) -> None:
        if isinstance(target, str):
            self.fixups.append((len(self.buf), "b", target, {}))
            self.emit32(0)
        else:
            self.emit32(0x14000000 | (((target - self.pc()) >> 2) & 0x3FFFFFF))

    def bl(self, target) -> None:
        if isinstance(target, str):
            self.fixups.append((len(self.buf), "bl", target, {}))
            self.emit32(0)
        else:
            self.emit32(0x94000000 | (((target - self.pc()) >> 2) & 0x3FFFFFF))

    def b_cond(self, cond: str, target) -> None:
        c = COND[cond]
        if isinstance(target, str):
            self.fixups.append((len(self.buf), "b_cond", target, {"c": c}))
            self.emit32(0)
        else:
            self.emit32(0x54000000 | ((((target - self.pc()) >> 2) & 0x7FFFF) << 5) | c)

    def cbz(self, rt: str, target) -> None:
        r, sf = _reg(rt)
        self.fixups.append((len(self.buf), "cbz", target, {"r": r, "sf": sf}))
        self.emit32(0)

    def cbnz(self, rt: str, target) -> None:
        r, sf = _reg(rt)
        self.fixups.append((len(self.buf), "cbnz", target, {"r": r, "sf": sf}))
        self.emit32(0)

    def adr(self, rd: str, target) -> None:
        r, _ = _reg(rd)
        if isinstance(target, str):
            self.fixups.append((len(self.buf), "adr", target, {"r": r}))
            self.emit32(0)
        else:
            delta = target - self.pc()
            self.emit32(0x10000000 | ((delta & 3) << 29) | (((delta >> 2) & 0x7FFFF) << 5) | r)

    def adrp_add(self, rd: str, target: int) -> None:
        r, _ = _reg(rd)
        pc_page = self.pc() & ~0xFFF
        t_page = target & ~0xFFF
        delta = (t_page - pc_page) >> 12
        self.emit32(0x90000000 | ((delta & 3) << 29) | (((delta >> 2) & 0x7FFFF) << 5) | r)
        lo = target & 0xFFF
        if lo:
            self.add_imm(rd, rd, lo)

    def mov_reg(self, rd: str, rm: str) -> None:
        d, sf = _reg(rd)
        m, _ = _reg(rm)
        if rd == "sp" or rm == "sp":
            self.add_imm(rd, rm, 0)
        else:
            self.emit32((sf << 31) | 0x2A0003E0 | (m << 16) | d)

    def movz(self, rd: str, imm16: int, shift: int = 0) -> None:
        d, sf = _reg(rd)
        self.emit32((sf << 31) | 0x52800000 | ((shift // 16) << 21) | ((imm16 & 0xFFFF) << 5) | d)

    def movk(self, rd: str, imm16: int, shift: int = 0) -> None:
        d, sf = _reg(rd)
        self.emit32((sf << 31) | 0x72800000 | ((shift // 16) << 21) | ((imm16 & 0xFFFF) << 5) | d)

    def mov_imm(self, rd: str, val: int) -> None:
        _, sf = _reg(rd)
        bits = 64 if sf else 32
        val &= (1 << bits) - 1
        self.movz(rd, val & 0xFFFF, 0)
        for sh in range(16, bits, 16):
            part = (val >> sh) & 0xFFFF
            if part:
                self.movk(rd, part, sh)

    def add_imm(self, rd: str, rn: str, imm12: int, lsl12: int = 0) -> None:
        d, sf = _reg(rd)
        n, _ = _reg(rn)
        self.emit32((sf << 31) | 0x11000000 | (lsl12 << 22) | ((imm12 & 0xFFF) << 10) | (n << 5) | d)

    def sub_imm(self, rd: str, rn: str, imm12: int, lsl12: int = 0) -> None:
        d, sf = _reg(rd)
        n, _ = _reg(rn)
        self.emit32((sf << 31) | 0x51000000 | (lsl12 << 22) | ((imm12 & 0xFFF) << 10) | (n << 5) | d)

    def add_reg(self, rd: str, rn: str, rm: str, lsl: int = 0) -> None:
        d, sf = _reg(rd)
        n, _ = _reg(rn)
        m, _ = _reg(rm)
        self.emit32((sf << 31) | 0x0B000000 | (m << 16) | ((lsl & 0x3F) << 10) | (n << 5) | d)

    def add_uxtw(self, rd: str, rn: str, rm: str, lsl: int = 0) -> None:
        d, sf = _reg(rd)
        n, _ = _reg(rn)
        m, _ = _reg(rm)
        self.emit32((sf << 31) | 0x0B204000 | (m << 16) | ((lsl & 7) << 10) | (n << 5) | d)

    def sub_reg(self, rd: str, rn: str, rm: str) -> None:
        d, sf = _reg(rd)
        n, _ = _reg(rn)
        m, _ = _reg(rm)
        self.emit32((sf << 31) | 0x4B000000 | (m << 16) | (n << 5) | d)

    def cmp_imm(self, rn: str, imm12: int) -> None:
        n, sf = _reg(rn)
        self.emit32((sf << 31) | 0x7100001F | ((imm12 & 0xFFF) << 10) | (n << 5))

    def cmp_reg(self, rn: str, rm: str) -> None:
        n, sf = _reg(rn)
        m, _ = _reg(rm)
        self.emit32((sf << 31) | 0x6B00001F | (m << 16) | (n << 5))

    def tst_low8(self, rn: str) -> None:
        n, sf = _reg(rn)
        assert sf == 0
        # tst wn, #0xff -> immr=0, imms=7
        self.emit32(0x72001C1F | (n << 5))

    def eor_imm1(self, rd: str, rn: str) -> None:
        d, sf = _reg(rd)
        n, _ = _reg(rn)
        assert sf == 0
        self.emit32(0x52000000 | (n << 5) | d)

    def mul(self, rd: str, rn: str, rm: str) -> None:
        d, sf = _reg(rd)
        n, _ = _reg(rn)
        m, _ = _reg(rm)
        self.emit32((sf << 31) | 0x1B007C00 | (m << 16) | (n << 5) | d)

    def umull(self, xd: str, wn: str, wm: str) -> None:
        d, _ = _reg(xd)
        n, _ = _reg(wn)
        m, _ = _reg(wm)
        self.emit32(0x9BA07C00 | (m << 16) | (n << 5) | d)

    def udiv(self, rd: str, rn: str, rm: str) -> None:
        d, sf = _reg(rd)
        n, _ = _reg(rn)
        m, _ = _reg(rm)
        self.emit32((sf << 31) | 0x1AC00800 | (m << 16) | (n << 5) | d)

    def lsr_imm(self, rd: str, rn: str, sh: int) -> None:
        d, sf = _reg(rd)
        n, _ = _reg(rn)
        imms = 63 if sf else 31
        self.emit32((sf << 31) | 0x53000000 | (sf << 22) | ((sh & 0x3F) << 16) | (imms << 10) | (n << 5) | d)

    def lsl_imm(self, rd: str, rn: str, sh: int) -> None:
        d, sf = _reg(rd)
        n, _ = _reg(rn)
        bits = 64 if sf else 32
        immr = (-sh) & (bits - 1)
        imms = (bits - 1) - sh
        self.emit32((sf << 31) | 0x53000000 | (sf << 22) | (immr << 16) | (imms << 10) | (n << 5) | d)

    def csel(self, rd: str, rn: str, rm: str, cond: str) -> None:
        d, sf = _reg(rd)
        n, _ = _reg(rn)
        m, _ = _reg(rm)
        self.emit32((sf << 31) | 0x1A800000 | (m << 16) | (COND[cond] << 12) | (n << 5) | d)

    def ldr_uoff(self, rt: str, rn: str, imm: int = 0) -> None:
        t, sf = _reg(rt)
        n, _ = _reg(rn)
        sc = 3 if sf else 2
        assert imm % (1 << sc) == 0
        self.emit32((0xF9400000 if sf else 0xB9400000) | ((imm >> sc) << 10) | (n << 5) | t)

    def str_uoff(self, rt: str, rn: str, imm: int = 0) -> None:
        t, sf = _reg(rt)
        n, _ = _reg(rn)
        sc = 3 if sf else 2
        assert imm % (1 << sc) == 0
        self.emit32((0xF9000000 if sf else 0xB9000000) | ((imm >> sc) << 10) | (n << 5) | t)

    def ldrh_idx(self, wt: str, xn: str, wm: str) -> None:
        t, _ = _reg(wt)
        n, _ = _reg(xn)
        m, _ = _reg(wm)
        self.emit32(0x78605800 | (m << 16) | (n << 5) | t)

    def ldrb_uoff(self, wt: str, rn: str, imm: int = 0) -> None:
        t, _ = _reg(wt)
        n, _ = _reg(rn)
        self.emit32(0x39400000 | ((imm & 0xFFF) << 10) | (n << 5) | t)

    def ldrb_idx(self, wt: str, xn: str, wm: str) -> None:
        t, _ = _reg(wt)
        n, _ = _reg(xn)
        m, _ = _reg(wm)
        self.emit32(0x38604800 | (m << 16) | (n << 5) | t)

    def strb_uoff(self, wt: str, rn: str, imm: int = 0) -> None:
        t, _ = _reg(wt)
        n, _ = _reg(rn)
        self.emit32(0x39000000 | ((imm & 0xFFF) << 10) | (n << 5) | t)

    def ldr_w_idx(self, wt: str, xn: str, wm: str) -> None:
        t, _ = _reg(wt)
        n, _ = _reg(xn)
        m, _ = _reg(wm)
        self.emit32(0xB8605800 | (m << 16) | (n << 5) | t)

    def ldr_x_idx(self, xt: str, xn: str, xm: str) -> None:
        t, _ = _reg(xt)
        n, _ = _reg(xn)
        m, _ = _reg(xm)
        self.emit32(0xF8607800 | (m << 16) | (n << 5) | t)

    def stp_pre(self, rt1: str, rt2: str, rn: str, imm: int) -> None:
        t1, sf = _reg(rt1)
        t2, _ = _reg(rt2)
        n, _ = _reg(rn)
        sc = 3 if sf else 2
        self.emit32((0xA9800000 if sf else 0x29800000) | (((imm >> sc) & 0x7F) << 15) | (t2 << 10) | (n << 5) | t1)

    def ldp_post(self, rt1: str, rt2: str, rn: str, imm: int) -> None:
        t1, sf = _reg(rt1)
        t2, _ = _reg(rt2)
        n, _ = _reg(rn)
        sc = 3 if sf else 2
        self.emit32((0xA8C00000 if sf else 0x28C00000) | (((imm >> sc) & 0x7F) << 15) | (t2 << 10) | (n << 5) | t1)

    def stp_uoff(self, rt1: str, rt2: str, rn: str, imm: int) -> None:
        t1, sf = _reg(rt1)
        t2, _ = _reg(rt2)
        n, _ = _reg(rn)
        sc = 3 if sf else 2
        self.emit32((0xA9000000 if sf else 0x29000000) | (((imm >> sc) & 0x7F) << 15) | (t2 << 10) | (n << 5) | t1)

    def ldp_uoff(self, rt1: str, rt2: str, rn: str, imm: int) -> None:
        t1, sf = _reg(rt1)
        t2, _ = _reg(rt2)
        n, _ = _reg(rn)
        sc = 3 if sf else 2
        self.emit32((0xA9400000 if sf else 0x29400000) | (((imm >> sc) & 0x7F) << 15) | (t2 << 10) | (n << 5) | t1)

    def finalize(self) -> bytes:
        for off, kind, target, info in self.fixups:
            pc = self.base + off
            t = self.labels[target]
            delta = t - pc
            if kind == "b":
                w = 0x14000000 | ((delta >> 2) & 0x3FFFFFF)
            elif kind == "bl":
                w = 0x94000000 | ((delta >> 2) & 0x3FFFFFF)
            elif kind == "b_cond":
                w = 0x54000000 | (((delta >> 2) & 0x7FFFF) << 5) | info["c"]
            elif kind in ("cbz", "cbnz"):
                op = 0x34000000 if kind == "cbz" else 0x35000000
                w = (info["sf"] << 31) | op | (((delta >> 2) & 0x7FFFF) << 5) | info["r"]
            elif kind == "adr":
                w = 0x10000000 | ((delta & 3) << 29) | (((delta >> 2) & 0x7FFFF) << 5) | info["r"]
            else:
                raise ValueError(kind)
            struct.pack_into("<I", self.buf, off, w)
        return bytes(self.buf)


def encode_b(from_va: int, to_va: int) -> bytes:
    return struct.pack("<I", 0x14000000 | (((to_va - from_va) >> 2) & 0x3FFFFFF))


def encode_bl(from_va: int, to_va: int) -> bytes:
    return struct.pack("<I", 0x94000000 | (((to_va - from_va) >> 2) & 0x3FFFFFF))


def build_cave() -> Tuple[bytes, Dict[str, int]]:
    a = Asm(RX_CAVE_BASE)

    # Static tables
    a.label("tbl_angles_mdeg")
    for mdeg in ANGLES_MDEG:
        a.bytes_data(struct.pack("<I", mdeg))

    a.label("tbl_movie_fps_x100")
    for fps in MOVIE_FPS_X100:
        a.bytes_data(struct.pack("<H", fps))

    a.label("tbl_sq_fps")
    a.bytes_data(bytes(SQ_FPS_LIST))

    a.align(4)
    a.label("tbl_angles_osd")
    for s in ANGLES_OSD:
        raw = s.encode("utf-8")
        assert len(raw) < 12
        a.bytes_data(raw.ljust(12, b"\x00"))
    a.align(4)

    # --- fn_get_state() -> x0 = RW_STATE_BASE (lazy init via STATE_MAGIC) ---
    a.label("fn_get_state")
    a.adrp_add("x0", RW_STATE_BASE)
    a.ldr_uoff("w1", "x0", OFF_MAGIC)
    a.mov_imm("w2", STATE_MAGIC)
    a.cmp_reg("w1", "w2")
    a.b_cond("eq", "get_state_ok")
    a.str_uoff("w2", "x0", OFF_MAGIC)
    a.movz("w1", 1)
    a.str_uoff("w1", "x0", OFF_ENABLED)
    a.movz("w1", DEFAULT_ANGLE_IDX)
    a.str_uoff("w1", "x0", OFF_ANGLE_IDX)
    a.str_uoff("wzr", "x0", OFF_GUARD)
    a.str_uoff("wzr", "x0", OFF_OSD_CNT)
    a.label("get_state_ok")
    a.ret()

    # --- fn_is_movie_manual_tv_lockfree() -> w0 = 0/1 ---
    # ZERO locks! ADDR_GET_SYSMODE (0x028bf4a8) and ADDR_GET_FLEX_TV_MANUAL (0x028b05b8)
    # are pure 5-instruction leaf functions returning static global addresses. Single aligned
    # 32-bit loads are atomic on ARM64, eliminating lock-ordering deadlocks in UI/key hooks.
    # Active ONLY for Movie S(15), Movie M(16), S&Q S(20), S&Q M(21), and Flex-Exp(27/28) when Flex-Tv-Manual == 1.
    a.label("fn_is_movie_manual_tv_lockfree")
    a.stp_pre("x29", "x30", "sp", -0x20)
    a.mov_reg("x29", "sp")
    a.stp_uoff("x19", "x20", "sp", 0x10)
    a.bl(ADDR_GET_SYSMODE)
    a.ldr_uoff("w19", "x0", 0)
    a.bl(ADDR_GET_FLEX_TV_MANUAL)
    a.ldr_uoff("w20", "x0", 0)

    a.cmp_imm("w19", 15)
    a.b_cond("eq", "mtv_true")
    a.cmp_imm("w19", 16)
    a.b_cond("eq", "mtv_true")
    a.cmp_imm("w19", 20)
    a.b_cond("eq", "mtv_true")
    a.cmp_imm("w19", 21)
    a.b_cond("eq", "mtv_true")
    a.cmp_imm("w19", 27)
    a.b_cond("eq", "mtv_flex")
    a.cmp_imm("w19", 28)
    a.b_cond("ne", "mtv_false")
    a.label("mtv_flex")
    a.cmp_imm("w20", 1)
    a.b_cond("eq", "mtv_true")

    a.label("mtv_false")
    a.movz("w0", 0)
    a.b("mtv_done")
    a.label("mtv_true")
    a.movz("w0", 1)
    a.label("mtv_done")
    a.adrp_add("x1", RW_STATE_BASE)
    a.str_uoff("w0", "x1", OFF_MODE_OK)
    a.ldp_uoff("x19", "x20", "sp", 0x10)
    a.ldp_post("x29", "x30", "sp", 0x20)
    a.ret()

    # --- fn_get_fps_x100() -> w0 = fps_x100 ---
    a.label("fn_get_fps_x100")
    a.stp_pre("x29", "x30", "sp", -0x40)
    a.mov_reg("x29", "sp")
    a.stp_uoff("x19", "x20", "sp", 0x10)
    a.stp_uoff("x21", "x22", "sp", 0x20)
    a.add_imm("x19", "x29", 0x30)
    a.mov_reg("x0", "x19")
    a.bl(ADDR_LOCK_ACQUIRE)
    a.bl(ADDR_GET_SYSMODE)
    a.ldr_uoff("w20", "x0", 0)
    a.bl(ADDR_GET_FILE_FORMAT)
    a.ldr_uoff("w21", "x0", 0)
    a.cmp_imm("w21", 0xB)
    a.b_cond("ne", "fps_ff_ok")
    a.bl(ADDR_GET_FILE_FORMAT_ATTR)
    a.ldr_uoff("w21", "x0", 0)
    a.label("fps_ff_ok")
    a.mov_reg("x0", "x19")
    a.bl(ADDR_LOCK_RELEASE)

    a.mov_reg("w0", "w20")
    a.bl(ADDR_SYSMODE_IS_SQ)
    a.tst_low8("w0")
    a.b_cond("eq", "fps_is_movie")

    # S&Q path
    a.mov_reg("x0", "x19")
    a.bl(ADDR_LOCK_ACQUIRE)
    a.bl(ADDR_GET_SQ_FPS)
    a.cmp_imm("w21", 12)
    a.b_cond("ne", "sq_fps_std")
    a.add_imm("x0", "x0", 0x28)
    a.label("sq_fps_std")
    a.ldr_uoff("w20", "x0", 0)
    a.cmp_imm("w20", 16)
    a.b_cond("ne", "sq_fps_val_ok")
    a.ldr_uoff("w20", "x0", 8)
    a.label("sq_fps_val_ok")
    a.mov_reg("x0", "x19")
    a.bl(ADDR_LOCK_RELEASE)
    a.cmp_imm("w20", 15)
    a.b_cond("hi", "fps_fallback_2398")
    a.adr("x1", "tbl_sq_fps")
    a.ldrb_idx("w0", "x1", "w20")
    a.movz("w1", 100)
    a.mul("w0", "w0", "w1")
    a.b("fps_done")

    # Movie path (file_format 5..10 -> 0..5, 12 -> 6)
    a.label("fps_is_movie")
    a.sub_imm("w21", "w21", 5)
    a.cmp_imm("w21", 7)
    a.b_cond("hi", "fps_fallback_2398")
    a.cmp_imm("w21", 6)
    a.b_cond("eq", "fps_fallback_2398")
    a.cmp_imm("w21", 7)
    a.b_cond("ne", "fps_tbl_idx_ok")
    a.movz("w21", 6)
    a.label("fps_tbl_idx_ok")
    a.mov_reg("x0", "x19")
    a.bl(ADDR_LOCK_ACQUIRE)
    a.bl(ADDR_GET_MOVIE_FPS_BASE)
    a.movz("w1", 0x28)
    a.mul("w1", "w21", "w1")
    a.add_uxtw("x0", "x0", "w1")
    a.ldr_uoff("w20", "x0", 0)
    a.cmp_imm("w20", 7)
    a.b_cond("ne", "movie_fps_val_ok")
    a.ldr_uoff("w20", "x0", 8)
    a.label("movie_fps_val_ok")
    a.mov_reg("x0", "x19")
    a.bl(ADDR_LOCK_RELEASE)
    a.cmp_imm("w20", 8)
    a.b_cond("hi", "fps_fallback_2398")
    a.adr("x1", "tbl_movie_fps_x100")
    a.ldrh_idx("w0", "x1", "w20")
    a.b("fps_done")

    a.label("fps_fallback_2398")
    a.movz("w0", 2398)
    a.label("fps_done")
    a.ldp_uoff("x21", "x22", "sp", 0x20)
    a.ldp_uoff("x19", "x20", "sp", 0x10)
    a.ldp_post("x29", "x30", "sp", 0x40)
    a.ret()

    # --- fn_apply_shutter() ---
    a.label("fn_apply_shutter")
    a.stp_pre("x29", "x30", "sp", -0x70)
    a.mov_reg("x29", "sp")
    a.stp_uoff("x19", "x20", "sp", 0x10)
    a.stp_uoff("x21", "x22", "sp", 0x20)
    a.stp_uoff("x23", "x24", "sp", 0x30)
    a.stp_uoff("x25", "x26", "sp", 0x40)
    a.stp_uoff("x27", "x28", "sp", 0x50)
    a.sub_imm("sp", "sp", 0x490)

    a.bl("fn_get_state")
    a.mov_reg("x19", "x0")
    a.ldr_uoff("w0", "x19", OFF_GUARD)
    a.cbnz("w0", "apply_ret")
    a.ldr_uoff("w0", "x19", OFF_ENABLED)
    a.cbz("w0", "apply_ret")

    a.bl("fn_is_movie_manual_tv_lockfree")
    a.cbz("w0", "apply_ret")

    a.movz("w0", 1)
    a.str_uoff("w0", "x19", OFF_GUARD)

    a.bl("fn_get_fps_x100")
    a.mov_reg("w20", "w0")
    a.str_uoff("w20", "x19", OFF_LAST_FPS)
    a.ldr_uoff("w21", "x19", OFF_ANGLE_IDX)
    a.cmp_imm("w21", 18)
    a.b_cond("ls", "apply_idx_ok")
    a.movz("w21", DEFAULT_ANGLE_IDX)
    a.str_uoff("w21", "x19", OFF_ANGLE_IDX)
    a.label("apply_idx_ok")
    a.adr("x0", "tbl_angles_mdeg")
    a.ldr_w_idx("w21", "x0", "w21")
    a.movz("w0", 3600)
    a.umull("x22", "w20", "w0")

    a.lsr_imm("x0", "x21", 1)
    a.add_reg("x0", "x22", "x0")
    a.udiv("x0", "x0", "x21")
    a.movz("w1", 1)
    a.str_uoff("w1", "x19", OFF_TGT_NUMER)
    a.str_uoff("w0", "x19", OFF_TGT_DENOM)

    a.add_imm("x20", "sp", 0x470)
    a.mov_reg("x0", "x20")
    a.bl(ADDR_LOCK_ACQUIRE)
    a.bl(ADDR_GET_CUR_SHUTTER)
    a.ldp_uoff("x2", "x3", "x0", 0)
    a.str_uoff("x2", "sp", 0x440)
    a.str_uoff("x3", "sp", 0x448)
    a.ldp_uoff("x4", "x5", "x0", 0x10)
    a.str_uoff("x4", "sp", 0x450)
    a.str_uoff("x5", "sp", 0x458)
    a.ldr_uoff("w23", "x0", 0)
    a.ldr_uoff("w24", "x0", 4)
    a.bl(ADDR_GET_EXP_MODE)
    a.ldr_uoff("w25", "x0", 0)
    a.bl(ADDR_GET_LIMIT_MODE)
    a.ldr_uoff("w26", "x0", 0)
    a.mov_reg("x0", "x20")
    a.bl(ADDR_LOCK_RELEASE)

    a.movz("x27", 0)
    a.mov_imm("w0", 0xFFFF)
    a.cmp_reg("w23", "w0")
    a.b_cond("eq", "cur_norm_done")
    a.add_reg("w0", "w23", "w23", lsl=1)
    a.cmp_reg("w0", "w24")
    a.b_cond("hi", "cur_gt_third")
    a.lsl_imm("x0", "x23", 32)
    a.add_reg("x27", "x24", "x0")
    a.b("cur_norm_done")
    a.label("cur_gt_third")
    a.movz("w0", 10)
    a.umull("x0", "w23", "w0")
    a.udiv("x0", "x0", "x24")
    a.lsl_imm("x0", "x0", 32)
    a.add_imm("x27", "x0", 10)
    a.label("cur_norm_done")

    # Pass w3=0, w4=0 to ADDR_BUILD_VALID_LIST (0x02d13e28): 0x01cac648 (is_2398p) and 0x01cac670
    # (is_24p) are cinema-shutter flags that insert 1/24, 1/48, 1/96 (f1a==1 in table 0x045b0f98),
    # which ZV-E1's 23.98p shutter stepper does not step through.
    a.movz("w3", 0)
    a.movz("w4", 0)
    a.mov_reg("w1", "w25")
    a.mov_reg("w2", "w26")
    a.mov_reg("x8", "sp")
    a.add_imm("x0", "sp", 0x440)
    a.bl(ADDR_BUILD_VALID_LIST)

    a.ldr_uoff("x20", "sp", 8)
    a.cbz("x20", "apply_notify_and_clear")
    a.add_imm("x23", "sp", 0x158)
    a.movz("x24", 0)
    a.mov_imm("w25", 0xFFFFFFFF)
    a.movz("w26", 0)
    a.mov_imm("x10", 0x7FFFFFFFFFFFFFFF)
    a.movz("x11", 10000)
    a.mov_imm("x12", 0x7FFFFFFFFFFFFFFF)
    a.mov_imm("w13", 0xFFFFFFFF)
    a.lsr_imm("x14", "x27", 32)
    a.mov_reg("w15", "w27")

    a.label("scan_loop")
    a.ldr_x_idx("x0", "x23", "x24")
    a.cmp_reg("x0", "x27")
    a.b_cond("ne", "scan_not_cur")
    a.mov_reg("w25", "w24")
    a.label("scan_not_cur")
    a.lsr_imm("x1", "x0", 32)
    a.mov_reg("w2", "w0")
    a.mul("x3", "x1", "x22")
    a.mul("x4", "x2", "x21")
    a.cbz("x3", "scan_next")
    a.cbz("x4", "scan_next")
    a.cmp_reg("x3", "x4")
    a.csel("x5", "x3", "x4", "hs")
    a.csel("x6", "x4", "x3", "hs")
    a.mul("x5", "x5", "x11")
    a.udiv("x5", "x5", "x6")
    a.cmp_reg("x5", "x10")
    a.b_cond("hs", "scan_check_cur_near")
    a.mov_reg("x10", "x5")
    a.mov_reg("w26", "w24")
    a.str_uoff("w1", "x19", OFF_ACT_NUMER)
    a.str_uoff("w2", "x19", OFF_ACT_DENOM)

    a.label("scan_check_cur_near")
    a.mul("x3", "x1", "x15")
    a.mul("x4", "x2", "x14")
    a.cbz("x3", "scan_next")
    a.cbz("x4", "scan_next")
    a.cmp_reg("x3", "x4")
    a.csel("x5", "x3", "x4", "hs")
    a.csel("x6", "x4", "x3", "hs")
    a.mul("x5", "x5", "x11")
    a.udiv("x5", "x5", "x6")
    a.cmp_reg("x5", "x12")
    a.b_cond("hs", "scan_next")
    a.mov_reg("x12", "x5")
    a.mov_reg("w13", "w24")

    a.label("scan_next")
    a.add_imm("x24", "x24", 1)
    a.cmp_reg("x24", "x20")
    a.b_cond("lo", "scan_loop")

    a.cmp_imm("w25", 0)
    a.b_cond("ge", "apply_have_cur")
    a.mov_reg("w25", "w13")
    a.cmp_imm("w25", 0)
    a.b_cond("lt", "apply_notify_and_clear")
    a.label("apply_have_cur")
    a.sub_reg("w1", "w26", "w25")
    a.cbz("w1", "apply_notify_and_clear")
    a.mov_reg("x20", "x1")
    a.add_imm("x28", "sp", 0x460)
    a.str_uoff("xzr", "sp", 0x460)
    a.mov_reg("x0", "x28")
    a.bl(ADDR_CTRL_LOCK)
    a.mov_reg("x0", "x28")
    a.mov_reg("w1", "w20")
    a.movz("w2", 0)
    a.bl("tramp_set_shut_seq")
    a.mov_reg("x0", "x28")
    a.bl(ADDR_CTRL_UNLOCK)

    a.ldr_uoff("w0", "x19", OFF_APPLY_CNT)
    a.add_imm("w0", "w0", 1)
    a.str_uoff("w0", "x19", OFF_APPLY_CNT)

    a.label("apply_notify_and_clear")
    a.movz("w0", KEY_CUR_SHUTTER)
    a.bl(ADDR_MODEL_NOTIFY)
    a.str_uoff("wzr", "x19", OFF_GUARD)
    a.label("apply_ret")
    a.add_imm("sp", "sp", 0x490)
    a.ldp_uoff("x19", "x20", "sp", 0x10)
    a.ldp_uoff("x21", "x22", "sp", 0x20)
    a.ldp_uoff("x23", "x24", "sp", 0x30)
    a.ldp_uoff("x25", "x26", "sp", 0x40)
    a.ldp_uoff("x27", "x28", "sp", 0x50)
    a.ldp_post("x29", "x30", "sp", 0x70)
    a.ret()

    # =========================================================================
    # HOOK 1: ADDR_SET_SHUT_SEQ (0x0268e8d0)
    # =========================================================================
    a.label("tramp_set_shut_seq")
    a.stp_pre("x29", "x30", "sp", -0x70)
    a.b(ADDR_SET_SHUT_SEQ + 4)

    a.label("hook_set_shut_seq")
    a.cbnz("w2", "tramp_set_shut_seq")
    a.adrp_add("x9", RET_BYPASS_MODE_SYNC)
    a.cmp_reg("x30", "x9")
    a.b_cond("eq", "tramp_set_shut_seq")
    a.adrp_add("x9", RET_BYPASS_ABS_A)
    a.cmp_reg("x30", "x9")
    a.b_cond("eq", "tramp_set_shut_seq")
    a.adrp_add("x9", RET_BYPASS_ABS_B)
    a.cmp_reg("x30", "x9")
    a.b_cond("eq", "tramp_set_shut_seq")

    a.adrp_add("x9", RW_STATE_BASE)
    a.ldr_uoff("w10", "x9", OFF_MAGIC)
    a.mov_imm("w11", STATE_MAGIC)
    a.cmp_reg("w10", "w11")
    a.b_cond("ne", "shut_seq_slow")
    a.ldr_uoff("w10", "x9", OFF_GUARD)
    a.cbnz("w10", "tramp_set_shut_seq")
    a.ldr_uoff("w10", "x9", OFF_ENABLED)
    a.cbz("w10", "tramp_set_shut_seq")

    a.label("shut_seq_slow")
    a.stp_pre("x29", "x30", "sp", -0x30)
    a.mov_reg("x29", "sp")
    a.stp_uoff("x19", "x20", "sp", 0x10)
    a.str_uoff("w2", "sp", 0x20)
    a.mov_reg("x19", "x0")
    a.mov_reg("w20", "w1")

    a.bl("fn_get_state")
    a.ldr_uoff("w1", "x0", OFF_GUARD)
    a.cbnz("w1", "shut_seq_restore_tramp")
    a.ldr_uoff("w1", "x0", OFF_ENABLED)
    a.cbz("w1", "shut_seq_restore_tramp")
    a.bl("fn_is_movie_manual_tv_lockfree")
    a.cbz("w0", "shut_seq_restore_tramp")

    a.bl("fn_get_state")
    a.ldr_uoff("w2", "x0", OFF_ANGLE_IDX)
    a.cmp_imm("w2", 18)
    a.b_cond("ls", "shut_seq_idx_ok")
    a.movz("w2", DEFAULT_ANGLE_IDX)
    a.label("shut_seq_idx_ok")
    a.cmp_imm("w20", 0)
    a.b_cond("lt", "shut_seq_slower")
    a.cmp_imm("w20", 18)
    a.b_cond("ls", "shut_seq_add_ok")
    a.movz("w20", 18)
    a.label("shut_seq_add_ok")
    a.add_reg("w2", "w2", "w20")
    a.cmp_imm("w2", 18)
    a.b_cond("ls", "shut_seq_store")
    a.movz("w2", 18)
    a.b("shut_seq_store")

    a.label("shut_seq_slower")
    a.sub_reg("w20", "wzr", "w20")
    a.cmp_imm("w20", 18)
    a.b_cond("ls", "shut_seq_sub_ok")
    a.movz("w20", 18)
    a.label("shut_seq_sub_ok")
    a.cmp_reg("w2", "w20")
    a.b_cond("lo", "shut_seq_zero")
    a.sub_reg("w2", "w2", "w20")
    a.b("shut_seq_store")
    a.label("shut_seq_zero")
    a.movz("w2", 0)

    a.label("shut_seq_store")
    a.str_uoff("w2", "x0", OFF_ANGLE_IDX)
    a.bl("fn_apply_shutter")
    a.movz("w0", 1)
    a.ldp_uoff("x19", "x20", "sp", 0x10)
    a.ldp_post("x29", "x30", "sp", 0x30)
    a.ret()

    a.label("shut_seq_restore_tramp")
    a.mov_reg("x0", "x19")
    a.mov_reg("w1", "w20")
    a.ldr_uoff("w2", "sp", 0x20)
    a.ldp_uoff("x19", "x20", "sp", 0x10)
    a.ldp_post("x29", "x30", "sp", 0x30)
    a.b("tramp_set_shut_seq")

    # =========================================================================
    # HOOKS 2-4: FPS / File-format / S&Q FPS sync
    # =========================================================================
    a.label("tramp_movie_fps_sync")
    a.stp_pre("x29", "x30", "sp", -0x60)
    a.b(ADDR_MOVIE_FPS_SYNC + 4)

    a.label("hook_movie_fps_sync")
    a.stp_pre("x29", "x30", "sp", -0x20)
    a.mov_reg("x29", "sp")
    a.bl("tramp_movie_fps_sync")
    a.bl("fn_get_state")
    a.ldr_uoff("w0", "x0", OFF_ENABLED)
    a.cbz("w0", "movie_fps_sync_ret")
    a.bl("fn_apply_shutter")
    a.label("movie_fps_sync_ret")
    a.ldp_post("x29", "x30", "sp", 0x20)
    a.ret()

    a.label("tramp_file_format_sync")
    a.stp_pre("x29", "x30", "sp", -0x60)
    a.b(ADDR_FILE_FORMAT_SYNC + 4)

    a.label("hook_file_format_sync")
    a.stp_pre("x29", "x30", "sp", -0x20)
    a.mov_reg("x29", "sp")
    a.bl("tramp_file_format_sync")
    a.bl("fn_get_state")
    a.ldr_uoff("w0", "x0", OFF_ENABLED)
    a.cbz("w0", "file_format_sync_ret")
    a.bl("fn_apply_shutter")
    a.label("file_format_sync_ret")
    a.ldp_post("x29", "x30", "sp", 0x20)
    a.ret()

    a.label("tramp_sq_fps_sync")
    a.stp_pre("x29", "x30", "sp", -0x70)
    a.b(ADDR_SQ_FPS_SYNC + 4)

    a.label("hook_sq_fps_sync")
    a.stp_pre("x29", "x30", "sp", -0x20)
    a.mov_reg("x29", "sp")
    a.bl("tramp_sq_fps_sync")
    a.str_uoff("w0", "sp", 0x10)
    a.bl("fn_get_state")
    a.ldr_uoff("w0", "x0", OFF_ENABLED)
    a.cbz("w0", "sq_fps_ret")
    a.bl("fn_apply_shutter")
    a.label("sq_fps_ret")
    a.ldr_uoff("w0", "sp", 0x10)
    a.ldp_post("x29", "x30", "sp", 0x20)
    a.ret()

    # =========================================================================
    # HOOK 5: ADDR_KEY_REMAP_BL (0x01f7c718): C1 toggle (lock-free mode check)
    # =========================================================================
    a.label("hook_key_remap")
    a.ldr_uoff("w9", "x1", 0)
    a.mov_imm("w10", TOGGLE_KEY_C1)
    a.sub_reg("w11", "w9", "w10")
    a.cmp_imm("w11", 2)
    a.b_cond("hi", "key_pass_fast")

    a.stp_pre("x29", "x30", "sp", -0x40)
    a.mov_reg("x29", "sp")
    a.stp_uoff("x19", "x20", "sp", 0x10)
    a.stp_uoff("x21", "x22", "sp", 0x20)
    a.str_uoff("w4", "sp", 0x30)
    a.str_uoff("w11", "sp", 0x34)
    a.mov_reg("x19", "x0")
    a.mov_reg("x20", "x1")
    a.mov_reg("x21", "x2")
    a.mov_reg("x22", "x3")

    a.bl("fn_is_movie_manual_tv_lockfree")
    a.cbz("w0", "key_pass_restore")

    a.ldr_uoff("w11", "sp", 0x34)
    a.cbnz("w11", "key_consumed")

    a.bl("fn_get_state")
    a.mov_imm("w3", TOGGLE_KEY_C1)
    a.str_uoff("w3", "x0", OFF_LAST_KEY)
    a.ldr_uoff("w1", "x0", OFF_ENABLED)
    a.eor_imm1("w1", "w1")
    a.str_uoff("w1", "x0", OFF_ENABLED)
    a.ldr_uoff("w2", "x0", OFF_TOGGLE_CNT)
    a.add_imm("w2", "w2", 1)
    a.str_uoff("w2", "x0", OFF_TOGGLE_CNT)
    a.cbz("w1", "key_toggled_off")
    a.bl("fn_apply_shutter")
    a.b("key_consumed")

    a.label("key_toggled_off")
    a.movz("w0", KEY_CUR_SHUTTER)
    a.bl(ADDR_MODEL_NOTIFY)

    a.label("key_consumed")
    a.mov_imm("w1", KEY_NONE)
    a.str_uoff("w1", "x20", 0)
    a.ldp_uoff("x21", "x22", "sp", 0x20)
    a.ldp_uoff("x19", "x20", "sp", 0x10)
    a.ldp_post("x29", "x30", "sp", 0x40)
    a.ret()

    a.label("key_pass_restore")
    a.mov_reg("x0", "x19")
    a.mov_reg("x1", "x20")
    a.mov_reg("x2", "x21")
    a.mov_reg("x3", "x22")
    a.ldr_uoff("w4", "sp", 0x30)
    a.ldp_uoff("x21", "x22", "sp", 0x20)
    a.ldp_uoff("x19", "x20", "sp", 0x10)
    a.ldp_post("x29", "x30", "sp", 0x40)
    a.label("key_pass_fast")
    a.b(ADDR_KEY_REMAP_FN)

    # =========================================================================
    # HOOK 6: ADDR_OSD_FORMAT (0x0248cc54): LOCK-FREE + STATIC STRING POINTER
    # =========================================================================
    a.label("hook_osd_format")
    a.stp_pre("x29", "x30", "sp", -0x20)
    a.mov_reg("x29", "sp")
    a.str_uoff("x20", "sp", 0x10)

    a.strb_uoff("wzr", "x19", 0x3F)
    a.bl("fn_get_state")
    a.mov_reg("x20", "x0")
    a.ldr_uoff("w0", "x20", OFF_ENABLED)
    a.cbz("w0", "osd_fmt_stock")
    a.bl("fn_is_movie_manual_tv_lockfree")
    a.cbz("w0", "osd_fmt_stock")

    # Compute static pointer into tbl_angles_osd (read-only RX memory; thread-safe, zero shared buffer race)
    a.ldr_uoff("w1", "x20", OFF_ANGLE_IDX)
    a.cmp_imm("w1", 18)
    a.b_cond("ls", "osd_idx_ok")
    a.movz("w1", DEFAULT_ANGLE_IDX)
    a.label("osd_idx_ok")
    a.adr("x2", "tbl_angles_osd")
    a.movz("w3", 12)
    a.mul("w1", "w1", "w3")
    a.add_uxtw("x20", "x2", "w1")  # x20 = static "180°\0" pointer (callee-saved across token_slot call!)

    a.mov_reg("x0", "x21")
    a.movz("w1", 0)
    a.bl(ADDR_OSD_TOKEN_SLOT)
    a.mov_reg("x1", "x20")
    a.bl(ADDR_OSD_TOKEN_SET_STR)

    # Increment diagnostic OSD draw counter
    a.adrp_add("x20", RW_STATE_BASE)
    a.ldr_uoff("w0", "x20", OFF_OSD_CNT)
    a.add_imm("w0", "w0", 1)
    a.str_uoff("w0", "x20", OFF_OSD_CNT)

    a.strb_uoff("wzr", "x19", 0x3C)  # Enable Linux UX text draw of shutter angle on ZV-E1
    a.movz("w0", OSD_SENTINEL)
    a.strb_uoff("w0", "x19", 0x3F)

    a.ldr_uoff("x20", "sp", 0x10)
    a.ldp_post("x29", "x30", "sp", 0x20)
    a.b(ADDR_OSD_FORMAT_EPILOGUE)

    a.label("osd_fmt_stock")
    a.ldr_uoff("x20", "sp", 0x10)
    a.ldp_post("x29", "x30", "sp", 0x20)
    a.ldrb_uoff("w0", "x19", 0x49)
    a.b(ADDR_OSD_FORMAT + 4)

    # =========================================================================
    # HOOK 7: ADDR_OSD_VIEW_MP (0x01990fb0) — raw "${v1}" + CENTER align + runtime box width
    # =========================================================================
    a.label("hook_osd_view_mp")
    a.ldrb_uoff("w0", "x20", 0x2B7)
    a.cmp_imm("w0", OSD_SENTINEL)
    a.b_cond("ne", "view_mp_stock")
    # x19 == x20 + 0x778 (TextSprite param block); w1 is dead at ADDR_OSD_VIEW_MP_JOIN (0x01991008)
    a.mov_imm("w1", OSD_HALIGN_CENTER)
    a.str_uoff("w1", "x19", 0x4C)   # HorizontalAlign = CENTER (0x02066026, overriding stock LEFT 0x02066025)
    # In Landscape (rect.y < 480), the Movie shutter box No1282 is 94 px wide (vs hardcoded 124 px Portrait width)
    a.ldr_uoff("w1", "x20", 0x294)  # rect.y
    a.cmp_imm("w1", 480)
    a.b_cond("hs", "view_mp_keep_w")
    a.movz("w1", 94)
    a.str_uoff("w1", "x19", 0x20)   # center inside the 94 px Landscape Movie shutter box
    a.label("view_mp_keep_w")
    a.movz("w0", OSD_RAW_STR_PAT & 0xFFFF)
    a.b(ADDR_OSD_VIEW_MP_JOIN)
    a.label("view_mp_stock")
    a.ldrb_uoff("w0", "x20", 0x2C1)
    a.b(ADDR_OSD_VIEW_MP + 4)

    # =========================================================================
    # HOOKS 8-10: LiveView widgets 1/2/3
    # =========================================================================
    for lbl, va, join_va in (
        ("lv1", ADDR_OSD_LV1, ADDR_OSD_LV1_JOIN),
        ("lv2", ADDR_OSD_LV2, ADDR_OSD_LV2_JOIN),
        ("lv3", ADDR_OSD_LV3, ADDR_OSD_LV3_JOIN),
    ):
        a.label(f"hook_osd_{lbl}")
        a.ldrb_uoff("w0", "x29", 0x77)
        a.cmp_imm("w0", OSD_SENTINEL)
        a.b_cond("ne", f"{lbl}_stock")
        a.movz("w0", OSD_RAW_STR_PAT & 0xFFFF)
        a.b(join_va)
        a.label(f"{lbl}_stock")
        a.ldrb_uoff("w0", "x29", 0x81)
        a.b(va + 4)

    # =========================================================================
    # HOOK 11: ADDR_VIEW_MP_UPDATE (0x01991080)
    # =========================================================================
    a.label("hook_view_mp_update")
    a.ldrb_uoff("w0", "x19", 0x2A4)
    a.cbz("w0", "view_mp_update_hide")
    a.ldrb_uoff("w0", "x19", 0x2B4)
    a.cbz("w0", "view_mp_update_draw")
    a.label("view_mp_update_hide")
    a.add_imm("x0", "x19", 0x5A0)
    a.movz("w1", 3)
    a.bl(ADDR_WIDGET_SET_MODE)
    a.b(ADDR_VIEW_MP_UPDATE_RET)
    a.label("view_mp_update_draw")
    a.b(ADDR_VIEW_MP_UPDATE_DRAW)

    # =========================================================================
    # HOOKS 12-13: ADDR_MP_DESC_MODE_BL (0x01991d80) & ADDR_MP_SYNC_MODE_BL (0x01991f6c)
    # =========================================================================
    a.label("hook_mp_get_mode")
    a.ldr_uoff("w9", "x0", 0x208)
    a.cmp_imm("w9", 5)
    a.b_cond("ne", "mp_get_mode_stock")
    a.ldrb_uoff("w9", "x0", 0x2B7)
    a.cmp_imm("w9", OSD_SENTINEL)
    a.b_cond("ne", "mp_get_mode_stock")
    a.movz("w0", 3)
    a.ret()
    a.label("mp_get_mode_stock")
    a.b(ADDR_WIDGET_GET_MODE)

    # =========================================================================
    # HOOK 14: ADDR_FOOTER_TOUCH_SHUTTER (0x02493ec0) — FooterTouch virtual wheel "< 180° >"
    # =========================================================================
    # Prologue (0x02493e1c..0x02493e34) already saved x19..x22, x29, x30; x20 == x3 == model_t*, x1 == param_t*.
    a.label("hook_footer_touch_shutter")
    a.ldr_uoff("w4", "x3", 0)
    a.cbz("w4", "footer_touch_ret")
    a.mov_reg("x19", "x1")
    a.bl("fn_get_state")
    a.ldr_uoff("w0", "x0", OFF_ENABLED)
    a.cbz("w0", "footer_touch_stock")
    a.bl("fn_is_movie_manual_tv_lockfree")
    a.cbz("w0", "footer_touch_stock")
    a.bl("fn_get_state")
    a.ldr_uoff("w1", "x0", OFF_ANGLE_IDX)
    a.cmp_imm("w1", 18)
    a.b_cond("ls", "footer_idx_ok")
    a.movz("w1", DEFAULT_ANGLE_IDX)
    a.label("footer_idx_ok")
    a.adr("x2", "tbl_angles_osd")
    a.movz("w3", 12)
    a.mul("w1", "w1", "w3")
    a.add_uxtw("x21", "x2", "w1")
    a.mov_imm("w2", OSD_FOOTER_PAT)
    a.str_uoff("w2", "x19", 0x30)
    a.add_imm("x0", "x19", 0x58)
    a.bl(ADDR_TOKEN_LIST_CLEAR)
    a.add_imm("x0", "x19", 0x58)
    a.movz("w1", 0)
    a.bl(ADDR_OSD_TOKEN_SLOT)
    a.mov_reg("x1", "x21")
    a.bl(ADDR_OSD_TOKEN_SET_STR)
    a.label("footer_touch_ret")
    a.b(ADDR_FOOTER_TOUCH_RET)
    a.label("footer_touch_stock")
    a.mov_reg("x1", "x19")
    a.mov_reg("x3", "x20")
    a.ldr_uoff("w4", "x3", 0)
    a.b(ADDR_FOOTER_TOUCH_SHUTTER + 4)

    cave_bytes = a.finalize()
    assert len(cave_bytes) <= (RX_CAVE_LIMIT - RX_CAVE_BASE), (
        f"RX cave overflow: {len(cave_bytes)} > {RX_CAVE_LIMIT - RX_CAVE_BASE}"
    )
    return cave_bytes, a.labels


def build_artifacts(z: bytes):
    cave_bytes, labels = build_cave()
    # Pad cave to multiple of 16 bytes for clean pb_s0 chunks (within whole 24-byte ABS64 .rela.dyn records)
    cave_sz = (len(cave_bytes) + 15) & ~15
    assert RX_CAVE_BASE + cave_sz <= RX_CAVE_LIMIT
    assert (RX_CAVE_BASE - 0xF3E0) % 24 == 0
    for k in range((cave_sz + 23) // 24):
        assert struct.unpack_from("<I", z, RX_CAVE_BASE + 8 + 24 * k)[0] == 0x101

    cave_new = cave_bytes.ljust(cave_sz, b"\x00")
    cave_old = z[RX_CAVE_BASE:RX_CAVE_BASE + cave_sz]

    hook_specs = [
        ("hook_set_shut_seq",     ADDR_SET_SHUT_SEQ,     encode_b(ADDR_SET_SHUT_SEQ,     labels["hook_set_shut_seq"])),
        ("hook_movie_fps_sync",   ADDR_MOVIE_FPS_SYNC,   encode_b(ADDR_MOVIE_FPS_SYNC,   labels["hook_movie_fps_sync"])),
        ("hook_file_format_sync", ADDR_FILE_FORMAT_SYNC, encode_b(ADDR_FILE_FORMAT_SYNC, labels["hook_file_format_sync"])),
        ("hook_sq_fps_sync",      ADDR_SQ_FPS_SYNC,      encode_b(ADDR_SQ_FPS_SYNC,      labels["hook_sq_fps_sync"])),
        ("hook_key_remap_bl",     ADDR_KEY_REMAP_BL,     encode_bl(ADDR_KEY_REMAP_BL,    labels["hook_key_remap"])),
        ("hook_osd_format",       ADDR_OSD_FORMAT,       encode_b(ADDR_OSD_FORMAT,       labels["hook_osd_format"])),
        ("hook_osd_view_mp",      ADDR_OSD_VIEW_MP,      encode_b(ADDR_OSD_VIEW_MP,      labels["hook_osd_view_mp"])),
        ("hook_osd_lv1",          ADDR_OSD_LV1,          encode_b(ADDR_OSD_LV1,          labels["hook_osd_lv1"])),
        ("hook_osd_lv2",          ADDR_OSD_LV2,          encode_b(ADDR_OSD_LV2,          labels["hook_osd_lv2"])),
        ("hook_osd_lv3",          ADDR_OSD_LV3,          encode_b(ADDR_OSD_LV3,          labels["hook_osd_lv3"])),
        ("hook_view_mp_update",   ADDR_VIEW_MP_UPDATE,   encode_b(ADDR_VIEW_MP_UPDATE,   labels["hook_view_mp_update"])),
        ("hook_mp_desc_mode_bl",       ADDR_MP_DESC_MODE_BL,      encode_bl(ADDR_MP_DESC_MODE_BL,     labels["hook_mp_get_mode"])),
        ("hook_mp_sync_mode_bl",       ADDR_MP_SYNC_MODE_BL,      encode_bl(ADDR_MP_SYNC_MODE_BL,     labels["hook_mp_get_mode"])),
        ("hook_footer_touch_shutter",  ADDR_FOOTER_TOUCH_SHUTTER, encode_b(ADDR_FOOTER_TOUCH_SHUTTER, labels["hook_footer_touch_shutter"])),
    ]

    # Verify stock instructions at all 14 hooks via Capstone
    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    expected_mnem = {
        "hook_set_shut_seq": ("stp", "x29, x30, [sp, #-0x70]!"),
        "hook_movie_fps_sync": ("stp", "x29, x30, [sp, #-0x60]!"),
        "hook_file_format_sync": ("stp", "x29, x30, [sp, #-0x60]!"),
        "hook_sq_fps_sync": ("stp", "x29, x30, [sp, #-0x70]!"),
        "hook_key_remap_bl": ("bl", "#0x1910cd8"),
        "hook_osd_format": ("ldrb", "w0, [x19, #0x49]"),
        "hook_osd_view_mp": ("ldrb", "w0, [x20, #0x2c1]"),
        "hook_osd_lv1": ("ldrb", "w0, [x29, #0x81]"),
        "hook_osd_lv2": ("ldrb", "w0, [x29, #0x81]"),
        "hook_osd_lv3": ("ldrb", "w0, [x29, #0x81]"),
        "hook_view_mp_update": ("ldrb", "w0, [x19, #0x2b4]"),
        "hook_mp_desc_mode_bl": ("bl", "#0x17dd820"),
        "hook_mp_sync_mode_bl": ("bl", "#0x17dd820"),
        "hook_footer_touch_shutter": ("ldr", "w4, [x3]"),
    }
    sites = []
    patches = []
    # ELF header guard
    sites.append((0, 16, 0, z[0:16], b""))
    # Cave chunks FIRST (apply order)
    for o in range(0, cave_sz, 16):
        n = min(16, cave_sz - o)
        s, c = cave_old[o:o + n], cave_new[o:o + n]
        sites.append((RX_CAVE_BASE + o, n, 1 if s != c else 0, s, c if s != c else b""))
        if s != c:
            patches.append({
                "binary": "appFw.so", "kind": "S-cave",
                "file_off": hex(RX_CAVE_BASE + o), "va": hex(RX_CAVE_BASE + o),
                "old": s.hex(), "new": c.hex(), "code": True,
                "note": "code area chunk (dead .rela.dyn ABS64 records)",
            })
    # 13 hooks LAST (apply order; put back FIRST in reverse)
    for name, va, new_b in hook_specs:
        old_b = z[va:va + 4]
        ins = list(md.disasm(old_b, va))
        assert len(ins) == 1 and (ins[0].mnemonic, ins[0].op_str) == expected_mnem[name], (name, ins)
        assert old_b != new_b and len(new_b) == 4
        sites.append((va, 4, 1, old_b, new_b))
        patches.append({
            "binary": "appFw.so", "kind": "S-hook",
            "file_off": hex(va), "va": hex(va),
            "old": old_b.hex(), "new": new_b.hex(), "code": True,
            "note": name,
        })

    assert len(sites) <= 256, f"pb_s0 too large: {len(sites)} > 256"

    hx16 = lambda b: ", ".join("0x%02x" % x for x in b.ljust(16, b"\0"))
    h = [
        f"/* Generated by contrib/zv-e1/shutter3/build_shutter3.py ({NAME}, GPL-3.0 derived from OpenGate Studio shutter_angle_zv_202). Do not edit. */",
        f"/* appFw.so {ZV_SHA256[:16]}... (ZV-E1 2.02). kind 1: site, kind 0: guard. Cave chunks first, 13 hooks last. */",
        f'#define PB_DESIGN "{NAME}"',
        '#define PB_LIB "appFw.so"',
        f"#define PB_N_S0 {len(sites)}",
        "#define PB_N_DS 0",
        "#define PB_N_PTR 0",
        "#define PB_N_TREE 0",
        "#define PB_MAX 256",
        f"static const struct pb_site pb_s0[{len(sites)}] = {{",
    ]
    for v, n, k, s, c in sites:
        h.append(f"    {{ 0x{v:x}, {n}, {k}, {{ {hx16(s)} }}, {{ {hx16(c)} }} }},")
    h += [
        "};",
        "static const struct pb_site pb_ds[1] = { { 0, 0, 0, { 0 }, { 0 } } };",
        "static const volatile u32 pb_ds_foff[1] = { 0 };",
        "static const struct pb_ptr pb_ptr[1] = { { 0, 0, 0, 0 } };",
        "static const volatile struct pb_treev pb_trees[1] = { { 0, 0, 0, 0 } };",
        "#define PB_BLOCK_BYTES 8UL",
        "static const u8 pb_block[8] = { 0 };",
    ]
    hdr_text = "\n".join(h) + "\n"

    design = {
        "design": NAME,
        "build": "zve1_202",
        "camera": "ZV-E1, firmware 2.02",
        "title": "Shutter angle 3 (research): lock-free dual-plane 180-deg OSD + unified set_shut_seq hook + PAL/NTSC/S&Q/Flex-Exp support",
        "license": "GPL-3.0 (derived from OpenGate Studio shutter_angle_zv_202)",
        "generated_by": "contrib/zv-e1/shutter3/build_shutter3.py",
        "artifact_sha256": {"appFw.so": ZV_SHA256},
        "rx_cave": {"base": hex(RX_CAVE_BASE), "used_bytes": len(cave_bytes), "padded_bytes": cave_sz},
        "rw_state": {"base": hex(RW_STATE_BASE), "size": RW_STATE_SIZE},
        "hooks": len(hook_specs),
        "pb_entries": len(sites),
        "labels": {k: hex(v) for k, v in labels.items()},
        "patches": patches,
        "status": "built from ZV-E1 2.02 appFw.so and emulated in Unicorn ARM64; NEVER RUN ON A CAMERA",
    }
    return cave_new, labels, hook_specs, sites, design, hdr_text


def compile_libs(hdr_path: Path):
    cc = [
        sys.executable, "-m", "ziglang", "cc",
        "-target", "aarch64-linux-gnu", "-std=gnu11", "-O1",
        "-Wall", "-Wextra", "-Werror", "-fPIC", "-shared",
        "-nostdlib", "-ffreestanding", "-fno-stack-protector", "-fno-builtin",
        "-fno-asynchronous-unwind-tables", "-Wl,-soname,libJit.so",
        "-Wl,--no-undefined", "-Wl,-z,now", "-g0", "-s", "-Wl,-z,max-page-size=4096",
    ]
    built = {}
    for lv in (36, 37, 38):
        out = HELPER_ZV / f"libJit_zv_u{lv}.so"
        subprocess.run(
            cc + [f"-DLEVEL={lv}", f'-DPB_H="{hdr_path}"', "-I", str(HELPER), str(HELPER / "readcheck.c"), "-o", str(out)],
            check=True,
        )
        raw = out.read_bytes()
        assert len(raw) <= 65520, f"{out.name} too large: {len(raw)}"
        built[f"u{lv}"] = (out, hashlib.sha256(raw).hexdigest(), len(raw))
    return built


# =============================================================================
# PART A: Unicorn ARM64 firmware logic + dual-plane OSD emulation
# =============================================================================
def emu_logic(z: bytes, cave_new: bytes, labels: Dict[str, int], hook_specs, log: List[str]):
    # Build patched appFw.so slice in Unicorn (map code + RW globals + stack + stubs)
    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    mu.reg_write(A.UC_ARM64_REG_CPACR_EL1, mu.reg_read(A.UC_ARM64_REG_CPACR_EL1) | (3 << 20))

    # Map needed 4KB-aligned regions from appFw.so + RW state + model globals + stack + widget scratch
    code_regions = [
        (0x017D0000, 0x00018000),  # cave + Widget::getMode/setMode
        (0x01910000, 0x00004000),  # ADDR_KEY_REMAP_FN
        (0x0192A000, 0x00002000),  # ADDR_TOKEN_LIST_CLEAR (0x0192a608)
        (0x01953000, 0x00002000),  # ADDR_OSD_TOKEN_SET_STR
        (0x01990000, 0x00004000),  # view_mp_shutter_speed + fill_mp_descriptor + send_rect_if_changed
        (0x019AC000, 0x00002000),  # ADDR_OSD_TOKEN_SLOT
        (0x01F7C000, 0x00002000),  # ADDR_KEY_REMAP_BL
        (0x02244000, 0x00002000),  # LV1
        (0x02249000, 0x00003000),  # LV2
        (0x02250000, 0x00002000),  # LV3
        (0x0248C000, 0x00002000),  # 0x0248cb6c formatter
        (0x02493000, 0x00002000),  # ADDR_FOOTER_TOUCH_SHUTTER (0x02493ec0)
        (0x0259E000, 0x00002000),  # ADDR_MODEL_NOTIFY
        (0x025B4000, 0x00002000),  # ADDR_CTRL_LOCK/UNLOCK
        (0x0266C000, 0x00002000),  # ADDR_MOVIE_FPS_SYNC
        (0x0268E000, 0x00002000),  # ADDR_SET_SHUT_SEQ
        (0x026B1000, 0x00002000),  # ADDR_SQ_FPS_SYNC
        (0x026F4000, 0x00002000),  # ADDR_FILE_FORMAT_SYNC
        (0x028A9000, 0x00018000),  # pure leaf getters (0x028a9b60..0x028bf4b8)
        (0x028D4000, 0x00002000),  # ADDR_GET_LIMIT_MODE (0x028d4ddc)
        (0x02D0E000, 0x00008000),  # sysmode_is_sq + real ADDR_BUILD_VALID_LIST
        (0x02DBA000, 0x00002000),  # lock acquire/release
        (0x045B0000, 0x00002000),  # real ZV-E1 2.02 shutter table (0x045b0f98)
    ]
    for base, sz in code_regions:
        mu.mem_map(base, sz)
        mu.mem_write(base, z[base:base + sz])
    # Apply cave + all 13 hooks
    mu.mem_write(RX_CAVE_BASE, cave_new)
    for _, va, new_b in hook_specs:
        mu.mem_write(va, new_b)

    # Map RW state + model globals (0x07e2a000..0x07eea000) + scratch/stack (0x10000000..0x10040000) + STOP
    mu.mem_map(0x09691000, 0x2000)
    mu.mem_map(0x07E2A000, 0xC0000)
    mu.mem_map(0x10000000, 0x40000)
    STOP = 0x1003F000
    STACK = 0x10030000

    # Exact global addresses returned by pure leaf getters:
    G_SYSMODE = 0x07E5B370       # 0x7e2b000 + 0x9e8 + 0x2f000 + 0x988
    G_FLEX_TV = 0x07E4B238       # 0x7e2b000 + 0x9e8 + 0x1f000 + 0x850
    G_EXP_MODE = 0x07E4B328      # 0x7e2b000 + 0x9e8 + 0x1f000 + 0x940 (1 = 1/3 EV, 0 = 1/2 EV)
    G_LIMIT_MODE = 0x07EC80E8    # 0x7e2b000 + 0x9e8 + 0x9c000 + 0x700 (1 = no BULB)
    G_CUR_SHUT = 0x07E43A80      # 0x7e2b000 + 0x9e8 + 0x18000 + 0x98
    G_FF = 0x07E47EA0            # 0x7e2b000 + 0x9e8 + 0x1c000 + 0x4b8
    G_FF_ATTR = 0x07E47EA8       # +0x4c0
    G_MOVIE_FPS_BASE = 0x07E47EF0 # +0x508
    G_SQ_FPS = 0x07E42BF0        # 0x7e2b000 + 0x9e8 + 0x17000 + 0x208

    # Extract ZV-E1's real hardware stepper lists directly from appFw.so table 0x045b0f98
    # (1/4 .. 1/8000, excluding cinema-only f1a==1 entries 1/24, 1/48, 1/96).
    def extract_hw_shutters(exp_mode: int) -> List[Tuple[int, int]]:
        out = []
        in_range = False
        for i in range(0x5B):
            off = 0x045B0F98 + i * 0x20
            w0, w4, _, _, q10 = struct.unpack_from("<IIIIQ", z, off)
            f18, f19, f1a = z[off + 0x18], z[off + 0x19], z[off + 0x1A]
            if (w0, w4) == (1, 4):
                in_range = True
            if not in_range:
                continue
            step_ok = (f18 != 0) if exp_mode != 0 else (f19 != 0)
            if (w0, w4) in ((1, 4), (1, 8000)) or (step_ok and f1a == 0):
                out.append((q10 >> 32, q10 & 0xFFFFFFFF))
            if (w0, w4) == (1, 8000):
                break
        return out

    HW_SHUTTERS = {1: extract_hw_shutters(1), 0: extract_hw_shutters(0)}
    for em in (0, 1):
        for phantom in ((1, 24), (1, 48), (1, 96)):
            assert phantom not in HW_SHUTTERS[em]

    events = {
        "locks": 0, "unlocks": 0, "notifies": [], "stock_shut_calls": [],
        "key_remap_calls": 0, "token_str": None, "set_mode": [], "get_mode_calls": 0,
        "stock_fps_calls": 0, "stock_ff_calls": 0, "stock_sq_calls": 0,
        "valid_list_calls": [], "last_valid_list": [],
    }

    def ret_stub(uc, val=None):
        if val is not None:
            uc.reg_write(X(0), val)
        uc.reg_write(A.UC_ARM64_REG_PC, uc.reg_read(A.UC_ARM64_REG_LR))

    def cstr_at(uc, va):
        out = bytearray()
        while (b := uc.mem_read(va + len(out), 1)[0]):
            out.append(b)
        return out.decode("utf-8")

    # Stub external Sony runtime functions (ADDR_BUILD_VALID_LIST runs REAL appFw.so code!)
    def on_code(uc, addr, sz, _):
        if addr == ADDR_LOCK_ACQUIRE:
            events["locks"] += 1
            ret_stub(uc, 0)
        elif addr == ADDR_LOCK_RELEASE:
            events["unlocks"] += 1
            ret_stub(uc, 0)
        elif addr == ADDR_MODEL_NOTIFY:
            events["notifies"].append(uc.reg_read(W(0)))
            ret_stub(uc, 0)
        elif addr == ADDR_MEMSET_PLT:
            dst, val, n = uc.reg_read(X(0)), uc.reg_read(W(1)) & 0xFF, uc.reg_read(X(2))
            uc.mem_write(dst, bytes([val]) * n)
            ret_stub(uc, dst)
        elif addr == ADDR_SYSMODE_IS_SQ:
            m = uc.reg_read(W(0))
            ret_stub(uc, 1 if m in (17, 18, 19, 20, 21, 28) else 0)
        elif addr == ADDR_BUILD_VALID_LIST:
            # Observe real call arguments (do NOT stub — let real appFw.so code run!)
            events["valid_list_calls"].append((
                uc.reg_read(W(1)), uc.reg_read(W(2)),
                uc.reg_read(W(3)), uc.reg_read(W(4)),
                uc.reg_read(X(8)),
            ))
        elif addr == ADDR_BUILD_VALID_LIST_RET:
            buf = uc.reg_read(X(0))
            cnt = struct.unpack("<Q", uc.mem_read(buf + 8, 8))[0]
            items = []
            for i in range(cnt):
                q = struct.unpack("<Q", uc.mem_read(buf + 0x158 + 8 * i, 8))[0]
                items.append((q >> 32, q & 0xFFFFFFFF))
            events["last_valid_list"] = items
        elif addr == ADDR_SET_SHUT_SEQ + 4:
            # Reached stock set_shut_seq body! Undo the stp x29, x30, [sp, #-0x70]! from tramp
            delta = struct.unpack("<i", struct.pack("<I", uc.reg_read(W(1))))[0]
            w2 = uc.reg_read(W(2))
            events["stock_shut_calls"].append((delta, w2))
            sp = uc.reg_read(A.UC_ARM64_REG_SP)
            x29, lr = struct.unpack("<QQ", uc.mem_read(sp, 16))
            uc.reg_write(A.UC_ARM64_REG_X29, x29)
            uc.reg_write(A.UC_ARM64_REG_LR, lr)
            uc.reg_write(A.UC_ARM64_REG_SP, sp + 0x70)
            # Advance cur_shutter in G_CUR_SHUT along ZV-E1's real hardware stepper list
            em = 1 if struct.unpack("<I", uc.mem_read(G_EXP_MODE, 4))[0] != 0 else 0
            hw_list = HW_SHUTTERS[em]
            cn, cd = struct.unpack("<II", uc.mem_read(G_CUR_SHUT, 8))
            if (cn, cd) in hw_list:
                idx = max(0, min(len(hw_list) - 1, hw_list.index((cn, cd)) + delta))
                uc.mem_write(G_CUR_SHUT, struct.pack("<II", *hw_list[idx]))
            ret_stub(uc, 1)
        elif addr == ADDR_KEY_REMAP_FN:
            events["key_remap_calls"] += 1
            ret_stub(uc, 0)
        elif addr == ADDR_OSD_TOKEN_SLOT:
            # Return slot pointer x0 + 0x10
            ret_stub(uc, uc.reg_read(X(0)) + 0x10)
        elif addr == ADDR_OSD_TOKEN_SET_STR:
            events["token_str"] = cstr_at(uc, uc.reg_read(X(1)))
            ret_stub(uc, 0)
        elif addr == ADDR_WIDGET_SET_MODE:
            events["set_mode"].append((uc.reg_read(X(0)), uc.reg_read(W(1))))
            ret_stub(uc, 0)
        elif addr == ADDR_WIDGET_GET_MODE:
            events["get_mode_calls"] += 1
            ret_stub(uc, 0)  # VISIBLE
        elif addr == ADDR_MOVIE_FPS_SYNC + 4:
            events["stock_fps_calls"] += 1
            sp = uc.reg_read(A.UC_ARM64_REG_SP)
            x29, lr = struct.unpack("<QQ", uc.mem_read(sp, 16))
            uc.reg_write(A.UC_ARM64_REG_X29, x29)
            uc.reg_write(A.UC_ARM64_REG_LR, lr)
            uc.reg_write(A.UC_ARM64_REG_SP, sp + 0x60)
            ret_stub(uc, 0)
        elif addr == ADDR_FILE_FORMAT_SYNC + 4:
            events["stock_ff_calls"] += 1
            sp = uc.reg_read(A.UC_ARM64_REG_SP)
            x29, lr = struct.unpack("<QQ", uc.mem_read(sp, 16))
            uc.reg_write(A.UC_ARM64_REG_X29, x29)
            uc.reg_write(A.UC_ARM64_REG_LR, lr)
            uc.reg_write(A.UC_ARM64_REG_SP, sp + 0x60)
            ret_stub(uc, 0)
        elif addr == ADDR_SQ_FPS_SYNC + 4:
            events["stock_sq_calls"] += 1
            sp = uc.reg_read(A.UC_ARM64_REG_SP)
            x29, lr = struct.unpack("<QQ", uc.mem_read(sp, 16))
            uc.reg_write(A.UC_ARM64_REG_X29, x29)
            uc.reg_write(A.UC_ARM64_REG_LR, lr)
            uc.reg_write(A.UC_ARM64_REG_SP, sp + 0x70)
            ret_stub(uc, 42)

    stub_addrs = [
        ADDR_LOCK_ACQUIRE, ADDR_LOCK_RELEASE, ADDR_MODEL_NOTIFY,
        ADDR_MEMSET_PLT, ADDR_SYSMODE_IS_SQ,
        ADDR_BUILD_VALID_LIST, ADDR_BUILD_VALID_LIST_RET,
        ADDR_SET_SHUT_SEQ + 4, ADDR_KEY_REMAP_FN,
        ADDR_OSD_TOKEN_SLOT, ADDR_OSD_TOKEN_SET_STR, ADDR_WIDGET_SET_MODE,
        ADDR_WIDGET_GET_MODE, ADDR_MOVIE_FPS_SYNC + 4, ADDR_FILE_FORMAT_SYNC + 4,
        ADDR_SQ_FPS_SYNC + 4,
    ]
    for sa in stub_addrs:
        mu.hook_add(UC_HOOK_CODE, on_code, begin=sa, end=sa)

    def reset_events():
        events["locks"] = events["unlocks"] = events["key_remap_calls"] = events["get_mode_calls"] = 0
        events["notifies"].clear()
        events["stock_shut_calls"].clear()
        events["set_mode"].clear()
        events["token_str"] = None
        events["stock_fps_calls"] = events["stock_ff_calls"] = events["stock_sq_calls"] = 0
        events["valid_list_calls"].clear()
        events["last_valid_list"] = []

    def set_cam(sysmode=16, flex_tv=0, ff=7, movie_fps_idx=3, sq_fps_idx=7, cur=(1, 50), exp_mode=1, limit_mode=1):
        # ff=7 -> table index 2 (XAVC S 4K); movie_fps_idx=3 -> 25.00p (PAL), 4 -> 23.98p (NTSC)
        mu.mem_write(G_SYSMODE, struct.pack("<I", sysmode))
        mu.mem_write(G_FLEX_TV, struct.pack("<I", flex_tv))
        mu.mem_write(G_EXP_MODE, struct.pack("<I", exp_mode))
        mu.mem_write(G_LIMIT_MODE, struct.pack("<I", limit_mode))
        mu.mem_write(G_FF, struct.pack("<I", ff))
        mu.mem_write(G_MOVIE_FPS_BASE + 2 * 0x28, struct.pack("<I", movie_fps_idx))
        mu.mem_write(G_SQ_FPS, struct.pack("<I", sq_fps_idx))
        mu.mem_write(G_SQ_FPS + 0x28, struct.pack("<I", sq_fps_idx))
        # G_CUR_SHUT layout: +0x00 cur, +0x10 fastest (1/8000), +0x18 slowest (1/4)
        mu.mem_write(G_CUR_SHUT, struct.pack("<IIIIIIII", cur[0], cur[1], 0, 0, 1, 8000, 1, 4))

    # --- A1: Lock-free mode gate across all modes (0 locks!) ---
    for sm, fl, want in [
        (0, 0, 0), (1, 0, 0), (12, 0, 0), (14, 0, 0),
        (15, 0, 1), (16, 0, 1), (20, 0, 1), (21, 0, 1),
        (27, 0, 0), (27, 1, 1), (28, 0, 0), (28, 1, 1),
    ]:
        reset_events()
        set_cam(sysmode=sm, flex_tv=fl)
        mu.reg_write(A.UC_ARM64_REG_SP, STACK)
        mu.reg_write(A.UC_ARM64_REG_LR, STOP)
        mu.emu_start(labels["fn_is_movie_manual_tv_lockfree"], STOP, count=200)
        assert mu.reg_read(W(0)) == want and events["locks"] == 0, (sm, fl, want, events)
    log.append("PASS A1 lock-free mode gate: 12 modes (Still/Auto/Movie S&M/S&Q S&M/Flex-Exp Auto&Manual), 0 lock acquisitions")

    # --- A2: Unified set_shut_seq (wheel stepping, PAL 25p & NTSC 23.98p, clamping, 3 bypasses) ---
    set_cam(sysmode=16, ff=7, movie_fps_idx=3, cur=(1, 100))  # PAL 25p, cur 1/100
    reset_events()
    mu.reg_write(A.UC_ARM64_REG_SP, STACK)
    mu.reg_write(A.UC_ARM64_REG_LR, STOP)
    mu.reg_write(X(0), 0x10001000)
    mu.reg_write(X(1), 0)  # delta 0 -> snap to 180 deg at 25p = 1/50!
    mu.reg_write(X(2), 0)
    mu.emu_start(ADDR_SET_SHUT_SEQ, STOP, count=50000)
    assert struct.unpack("<II", mu.mem_read(G_CUR_SHUT, 8)) == (1, 50)
    assert events["locks"] == events["unlocks"]
    assert KEY_CUR_SHUTTER in events["notifies"]

    # Step faster 4 clicks: angle idx 6 (180°) -> 10 (120°) -> at 25p target 1/75 -> nearest 1/80
    reset_events()
    mu.reg_write(A.UC_ARM64_REG_SP, STACK)
    mu.reg_write(A.UC_ARM64_REG_LR, STOP)
    mu.reg_write(X(0), 0x10001000)
    mu.reg_write(X(1), 4)
    mu.reg_write(X(2), 0)
    mu.emu_start(ADDR_SET_SHUT_SEQ, STOP, count=50000)
    assert struct.unpack("<I", mu.mem_read(RW_STATE_BASE + OFF_ANGLE_IDX, 4))[0] == 10
    assert struct.unpack("<II", mu.mem_read(G_CUR_SHUT, 8)) == (1, 80)

    # Step slower -4 clicks back to 180° (idx 6) -> 1/50
    reset_events()
    mu.reg_write(A.UC_ARM64_REG_SP, STACK)
    mu.reg_write(A.UC_ARM64_REG_LR, STOP)
    mu.reg_write(X(0), 0x10001000)
    mu.reg_write(X(1), (-4) & 0xFFFFFFFF)
    mu.reg_write(X(2), 0)
    mu.emu_start(ADDR_SET_SHUT_SEQ, STOP, count=50000)
    assert struct.unpack("<I", mu.mem_read(RW_STATE_BASE + OFF_ANGLE_IDX, 4))[0] == 6
    assert struct.unpack("<II", mu.mem_read(G_CUR_SHUT, 8)) == (1, 50)

    # Bypass callers must go straight to stock without touching angle_idx
    for bypass_lr in (RET_BYPASS_MODE_SYNC, RET_BYPASS_ABS_A, RET_BYPASS_ABS_B):
        reset_events()
        mu.reg_write(A.UC_ARM64_REG_SP, STACK)
        mu.reg_write(A.UC_ARM64_REG_LR, bypass_lr)
        mu.reg_write(X(0), 0x10001000)
        mu.reg_write(X(1), 1)
        mu.reg_write(X(2), 0)
        mu.emu_start(ADDR_SET_SHUT_SEQ, bypass_lr, count=5000)
        assert events["stock_shut_calls"] == [(1, 0)]
        assert struct.unpack("<I", mu.mem_read(RW_STATE_BASE + OFF_ANGLE_IDX, 4))[0] == 6
    log.append("PASS A2 set_shut_seq: 180°@25p->1/50, +4->120°(1/80), -4->180°(1/50), 3 internal bypasses pass through")

    # --- A3: FPS / Format / S&Q sync hooks against REAL appFw.so ADDR_BUILD_VALID_LIST (0x02d13e28) ---
    for label, sm, fps_i, sq_i, hook_va, exp_shut in [
        ("movie 25p",     16, 3, 7, ADDR_MOVIE_FPS_SYNC,   (1, 50)),
        ("movie 29.97p",  16, 2, 7, ADDR_MOVIE_FPS_SYNC,   (1, 60)),
        ("movie 50p",     16, 1, 7, ADDR_MOVIE_FPS_SYNC,   (1, 100)),
        ("movie 59.94p",  16, 0, 7, ADDR_MOVIE_FPS_SYNC,   (1, 125)),
        ("movie 119.88p", 16, 5, 7, ADDR_MOVIE_FPS_SYNC,   (1, 250)),
        ("movie 23.98p",  16, 4, 7, ADDR_FILE_FORMAT_SYNC, (1, 50)),
        ("S&Q 100fps",    21, 3, 3, ADDR_SQ_FPS_SYNC,      (1, 200)),
    ]:
        set_cam(sysmode=sm, ff=7, movie_fps_idx=fps_i, sq_fps_idx=sq_i, cur=(1, 80))
        reset_events()
        mu.reg_write(A.UC_ARM64_REG_SP, STACK)
        mu.reg_write(A.UC_ARM64_REG_LR, STOP)
        mu.emu_start(hook_va, STOP, count=200000)
        assert struct.unpack("<II", mu.mem_read(G_CUR_SHUT, 8)) == exp_shut, (
            label, struct.unpack("<II", mu.mem_read(G_CUR_SHUT, 8)), events["stock_shut_calls"]
        )
        assert len(events["valid_list_calls"]) == 1
        assert events["valid_list_calls"][0][2:4] == (0, 0), events["valid_list_calls"]
        for phantom in ((1, 24), (1, 48), (1, 96)):
            assert phantom not in events["last_valid_list"], (label, phantom)

    # NTSC 23.98p regression matrix: 180° from 1/40, 1/50, 1/60, 1/80, 1/100 must always land on 1/50
    for start_cur, exp_deltas in [
        ((1, 40),  [(+1, 0)]),
        ((1, 50),  []),
        ((1, 60),  [(-1, 0)]),
        ((1, 80),  [(-2, 0)]),
        ((1, 100), [(-3, 0)]),
    ]:
        mu.mem_write(RW_STATE_BASE + OFF_ANGLE_IDX, struct.pack("<I", DEFAULT_ANGLE_IDX))  # 180°
        set_cam(sysmode=16, ff=7, movie_fps_idx=4, cur=start_cur)
        reset_events()
        mu.reg_write(A.UC_ARM64_REG_SP, STACK)
        mu.reg_write(A.UC_ARM64_REG_LR, STOP)
        mu.emu_start(labels["fn_apply_shutter"], STOP, count=200000)
        assert events["stock_shut_calls"] == exp_deltas, (start_cur, events["stock_shut_calls"], exp_deltas)
        assert struct.unpack("<II", mu.mem_read(G_CUR_SHUT, 8)) == (1, 50), (start_cur, struct.unpack("<II", mu.mem_read(G_CUR_SHUT, 8)))
        for phantom in ((1, 24), (1, 48), (1, 96)):
            assert phantom not in events["last_valid_list"]

    # NTSC 23.98p other angles (360°->1/25, 172.8°->1/50, 90°->1/100) + 1/2 EV mode (180°->1/45)
    for ang_idx, exp_mode, start_cur, exp_shut in [
        (0,  1, (1, 50), (1, 25)),   # 360° @ 23.98p (1/3 EV)
        (7,  1, (1, 60), (1, 50)),   # 172.8° @ 23.98p (1/3 EV)
        (11, 1, (1, 50), (1, 100)),  # 90° @ 23.98p (1/3 EV)
        (6,  0, (1, 60), (1, 45)),   # 180° @ 23.98p (1/2 EV)
    ]:
        mu.mem_write(RW_STATE_BASE + OFF_ANGLE_IDX, struct.pack("<I", ang_idx))
        set_cam(sysmode=16, ff=7, movie_fps_idx=4, cur=start_cur, exp_mode=exp_mode)
        reset_events()
        mu.reg_write(A.UC_ARM64_REG_SP, STACK)
        mu.reg_write(A.UC_ARM64_REG_LR, STOP)
        mu.emu_start(labels["fn_apply_shutter"], STOP, count=200000)
        assert struct.unpack("<II", mu.mem_read(G_CUR_SHUT, 8)) == exp_shut, (ang_idx, exp_mode, struct.unpack("<II", mu.mem_read(G_CUR_SHUT, 8)))
        for phantom in ((1, 24), (1, 48), (1, 96)):
            assert phantom not in events["last_valid_list"]
    mu.mem_write(RW_STATE_BASE + OFF_ANGLE_IDX, struct.pack("<I", DEFAULT_ANGLE_IDX))
    log.append("PASS A3 real ADDR_BUILD_VALID_LIST FPS/NTSC 23.98p sync: 23.98p@180°->1/50 (deltas +1/0/-1/-2/-3 from 1/40..1/100, no 1/24/48/96), 90°->1/100, 360°->1/25, 172.8°->1/50, 25p->1/50, 29.97p->1/60, 50p->1/100, 59.94p->1/125, 119.88p->1/250, S&Q 100fps->1/200")

    # --- A4: Key remap (C1 toggles & suppresses, C2 / Still pass through) ---
    set_cam(sysmode=16, ff=7, movie_fps_idx=3, cur=(1, 50))
    key_buf = 0x10002000
    # C2 (0x02150003) -> untouched pass-through
    reset_events()
    mu.mem_write(key_buf, struct.pack("<I", 0x02150003))
    mu.reg_write(A.UC_ARM64_REG_SP, STACK)
    mu.reg_write(A.UC_ARM64_REG_LR, STOP)
    mu.reg_write(X(1), key_buf)
    mu.emu_start(ADDR_KEY_REMAP_BL, ADDR_KEY_REMAP_BL + 4, count=2000)
    assert events["key_remap_calls"] == 1 and struct.unpack("<I", mu.mem_read(key_buf, 4))[0] == 0x02150003
    # C1 ON in Movie M -> toggles OFF (1 -> 0), suppresses as KEY_NONE, notifies OSD, 0 locks!
    reset_events()
    mu.mem_write(key_buf, struct.pack("<I", TOGGLE_KEY_C1))
    mu.reg_write(A.UC_ARM64_REG_SP, STACK)
    mu.reg_write(A.UC_ARM64_REG_LR, STOP)
    mu.reg_write(X(1), key_buf)
    mu.emu_start(ADDR_KEY_REMAP_BL, ADDR_KEY_REMAP_BL + 4, count=5000)
    assert events["key_remap_calls"] == 0 and events["locks"] == 0
    assert struct.unpack("<I", mu.mem_read(key_buf, 4))[0] == KEY_NONE
    assert struct.unpack("<I", mu.mem_read(RW_STATE_BASE + OFF_ENABLED, 4))[0] == 0
    assert KEY_CUR_SHUTTER in events["notifies"]
    # C1 OFF -> suppressed without toggling
    reset_events()
    mu.mem_write(key_buf, struct.pack("<I", TOGGLE_KEY_C1_OFF))
    mu.reg_write(A.UC_ARM64_REG_SP, STACK)
    mu.reg_write(A.UC_ARM64_REG_LR, STOP)
    mu.reg_write(X(1), key_buf)
    mu.emu_start(ADDR_KEY_REMAP_BL, ADDR_KEY_REMAP_BL + 4, count=2000)
    assert struct.unpack("<I", mu.mem_read(key_buf, 4))[0] == KEY_NONE
    assert struct.unpack("<I", mu.mem_read(RW_STATE_BASE + OFF_ENABLED, 4))[0] == 0
    # C1 ON again -> toggles back ON (0 -> 1)
    reset_events()
    mu.mem_write(key_buf, struct.pack("<I", TOGGLE_KEY_C1))
    mu.reg_write(A.UC_ARM64_REG_SP, STACK)
    mu.reg_write(A.UC_ARM64_REG_LR, STOP)
    mu.reg_write(X(1), key_buf)
    mu.emu_start(ADDR_KEY_REMAP_BL, ADDR_KEY_REMAP_BL + 4, count=50000)
    assert struct.unpack("<I", mu.mem_read(RW_STATE_BASE + OFF_ENABLED, 4))[0] == 1
    # C1 in Still mode -> passes straight through to stock
    set_cam(sysmode=0)
    reset_events()
    mu.mem_write(key_buf, struct.pack("<I", TOGGLE_KEY_C1))
    mu.reg_write(A.UC_ARM64_REG_SP, STACK)
    mu.reg_write(A.UC_ARM64_REG_LR, STOP)
    mu.reg_write(X(1), key_buf)
    mu.emu_start(ADDR_KEY_REMAP_BL, ADDR_KEY_REMAP_BL + 4, count=2000)
    assert events["key_remap_calls"] == 1 and struct.unpack("<I", mu.mem_read(key_buf, 4))[0] == TOGGLE_KEY_C1
    log.append("PASS A4 key_remap: C1 toggles ON/OFF & suppresses in Movie M (0 locks on toggle-off), C2 & Still C1 pass through")

    # --- A5: Dual-plane OSD formatter + view_mp + LV1..3 + update + RTOS plane hide ---
    set_cam(sysmode=16)
    fmt_obj = 0x10004000
    # Active Movie M: 0x0248cc54 must take ZERO locks, write "180°", clear +0x3c=0, set +0x3f=0x41
    reset_events()
    mu.mem_write(fmt_obj, bytes(0x100))
    mu.mem_write(fmt_obj + 0x3C, b"\x01")  # stock hide byte = 1
    mu.mem_write(fmt_obj + 0x40, struct.pack("<II", 1, 50))
    mu.reg_write(A.UC_ARM64_REG_SP, STACK)
    mu.reg_write(X(19), fmt_obj)
    mu.reg_write(X(21), fmt_obj + 0x4C)
    mu.emu_start(ADDR_OSD_FORMAT, ADDR_OSD_FORMAT_EPILOGUE, count=2000)
    assert events["locks"] == 0, f"OSD formatter must take 0 locks, took {events['locks']}"
    assert events["token_str"] == "180°", events["token_str"]
    assert mu.mem_read(fmt_obj + 0x3C, 1)[0] == 0
    assert mu.mem_read(fmt_obj + 0x3F, 1)[0] == OSD_SENTINEL
    assert struct.unpack("<II", mu.mem_read(fmt_obj + 0x40, 8)) == (1, 50)  # numer/denom preserved

    # Inactive (Still mode): clears +0x3f=0, keeps +0x3c=1, falls through to ADDR_OSD_FORMAT+4, 0 locks
    set_cam(sysmode=0)
    reset_events()
    mu.mem_write(fmt_obj + 0x3C, b"\x01")
    mu.mem_write(fmt_obj + 0x3F, bytes([OSD_SENTINEL]))
    mu.mem_write(fmt_obj + 0x49, b"\x01")
    mu.reg_write(A.UC_ARM64_REG_SP, STACK)
    mu.reg_write(X(19), fmt_obj)
    mu.reg_write(X(21), fmt_obj + 0x4C)
    mu.emu_start(ADDR_OSD_FORMAT, ADDR_OSD_FORMAT + 4, count=2000)
    assert events["locks"] == 0 and events["token_str"] is None
    assert mu.mem_read(fmt_obj + 0x3C, 1)[0] == 1 and mu.mem_read(fmt_obj + 0x3F, 1)[0] == 0
    assert mu.reg_read(W(0)) == 1

    # hook_osd_view_mp & LV1..3: sentinel 0x41 -> w0 = 0xa0c2 -> JOIN (0x0200a0c2), CENTER align & 94 px width in Landscape; else stock
    wobj = 0x10006000
    mu.mem_write(wobj, bytes(0x900))
    mu.mem_write(wobj + 0x2B7, bytes([OSD_SENTINEL]))
    mu.mem_write(wobj + 0x294, struct.pack("<I", 444))  # Landscape Movie rect.y = 444 < 480 -> width 94 px
    mu.mem_write(wobj + 0x778 + 0x20, struct.pack("<I", 124))
    mu.mem_write(wobj + 0x778 + 0x4C, struct.pack("<I", 0x02066025))
    mu.reg_write(X(20), wobj)
    mu.reg_write(X(19), wobj + 0x778)
    mu.emu_start(ADDR_OSD_VIEW_MP, ADDR_OSD_VIEW_MP_JOIN, count=50)
    assert mu.reg_read(W(0)) == 0xA0C2
    assert struct.unpack("<I", mu.mem_read(wobj + 0x778 + 0x4C, 4))[0] == OSD_HALIGN_CENTER
    assert struct.unpack("<I", mu.mem_read(wobj + 0x778 + 0x20, 4))[0] == 94
    # In Portrait (rect.y = 597 >= 480), keeps stock 124 px width while still setting CENTER align
    mu.mem_write(wobj + 0x294, struct.pack("<I", 597))
    mu.mem_write(wobj + 0x778 + 0x20, struct.pack("<I", 124))
    mu.mem_write(wobj + 0x778 + 0x4C, struct.pack("<I", 0x02066025))
    mu.reg_write(X(20), wobj)
    mu.reg_write(X(19), wobj + 0x778)
    mu.emu_start(ADDR_OSD_VIEW_MP, ADDR_OSD_VIEW_MP_JOIN, count=50)
    assert struct.unpack("<I", mu.mem_read(wobj + 0x778 + 0x4C, 4))[0] == OSD_HALIGN_CENTER
    assert struct.unpack("<I", mu.mem_read(wobj + 0x778 + 0x20, 4))[0] == 124
    for lv_va, lv_join in ((ADDR_OSD_LV1, ADDR_OSD_LV1_JOIN), (ADDR_OSD_LV2, ADDR_OSD_LV2_JOIN), (ADDR_OSD_LV3, ADDR_OSD_LV3_JOIN)):
        mu.mem_write(STACK + 0x77, bytes([OSD_SENTINEL]))
        mu.reg_write(A.UC_ARM64_REG_X29, STACK)
        mu.emu_start(lv_va, lv_join, count=50)
        assert mu.reg_read(W(0)) == 0xA0C2

    # hook_footer_touch_shutter (Hook 14): active -> "${v1}" + static "300°", 0 locks; inactive -> stock; numer==0 -> ret
    fparam = 0x10007000
    fmodel = 0x10007800
    mu.mem_write(fparam, bytes(0x400))
    mu.mem_write(fmodel, struct.pack("<II", 1, 60))
    set_cam(sysmode=16, flex_tv=0, ff=7, movie_fps_idx=3)
    mu.mem_write(RW_STATE_BASE + OFF_ENABLED, struct.pack("<I", 1))
    mu.mem_write(RW_STATE_BASE + OFF_ANGLE_IDX, struct.pack("<I", 1))  # "300°"
    reset_events()
    mu.reg_write(A.UC_ARM64_REG_SP, STACK)
    mu.reg_write(X(1), fparam)
    mu.reg_write(X(3), fmodel)
    mu.reg_write(X(20), fmodel)
    mu.emu_start(ADDR_FOOTER_TOUCH_SHUTTER, ADDR_FOOTER_TOUCH_RET, count=2000)
    assert events["locks"] == 0 and events["token_str"] == "300\u00b0", events
    assert struct.unpack("<I", mu.mem_read(fparam + 0x30, 4))[0] == OSD_FOOTER_PAT
    # Inactive (Still mode) -> passes through to stock 0x02493ec4 with x1, x3, w4 intact
    set_cam(sysmode=0, flex_tv=0)
    reset_events()
    mu.reg_write(A.UC_ARM64_REG_SP, STACK)
    mu.reg_write(X(1), fparam)
    mu.reg_write(X(3), fmodel)
    mu.reg_write(X(20), fmodel)
    mu.emu_start(ADDR_FOOTER_TOUCH_SHUTTER, ADDR_FOOTER_TOUCH_SHUTTER + 4, count=2000)
    assert events["locks"] == 0 and events["token_str"] is None
    assert mu.reg_read(X(1)) == fparam and mu.reg_read(X(3)) == fmodel and mu.reg_read(W(4)) == 1
    # Zero guard (numer == 0) -> straight to epilogue with 0 token writes
    set_cam(sysmode=16, flex_tv=0)
    mu.mem_write(fmodel, struct.pack("<II", 0, 60))
    reset_events()
    mu.reg_write(A.UC_ARM64_REG_SP, STACK)
    mu.reg_write(X(1), fparam)
    mu.reg_write(X(3), fmodel)
    mu.reg_write(X(20), fmodel)
    mu.emu_start(ADDR_FOOTER_TOUCH_SHUTTER, ADDR_FOOTER_TOUCH_RET, count=200)
    assert events["locks"] == 0 and events["token_str"] is None

    # hook_view_mp_update: visible & active -> jumps to Linux UX draw 0x01991088; hidden or toggled OFF -> setMode(x19+0x5a0, 3)
    mu.mem_write(wobj + 0x2A4, b"\x01")
    mu.mem_write(wobj + 0x2B4, b"\x00")
    mu.reg_write(X(19), wobj)
    mu.reg_write(A.UC_ARM64_REG_SP, STACK)
    mu.emu_start(ADDR_VIEW_MP_UPDATE, ADDR_VIEW_MP_UPDATE_DRAW, count=50)
    assert mu.reg_read(A.UC_ARM64_REG_PC) == ADDR_VIEW_MP_UPDATE_DRAW

    for vis, hide in ((0, 0), (1, 1)):
        reset_events()
        mu.mem_write(wobj + 0x2A4, bytes([vis]))
        mu.mem_write(wobj + 0x2B4, bytes([hide]))
        mu.reg_write(X(19), wobj)
        mu.reg_write(A.UC_ARM64_REG_SP, STACK)
        mu.emu_start(ADDR_VIEW_MP_UPDATE, ADDR_VIEW_MP_UPDATE_RET, count=100)
        assert events["set_mode"] == [(wobj + 0x5A0, 3)], (vis, hide, events["set_mode"])

    # hook_mp_get_mode (Hooks 12 & 13): returns HIDDEN (3) ONLY for [x0+0x208]==5 && [x0+0x2b7]==0x41
    for bl_va in (ADDR_MP_DESC_MODE_BL, ADDR_MP_SYNC_MODE_BL):
        # Shutter widget active -> returns 3 (HIDDEN), 0 stock calls
        reset_events()
        mu.mem_write(wobj + 0x208, struct.pack("<I", 5))
        mu.mem_write(wobj + 0x2B7, bytes([OSD_SENTINEL]))
        mu.reg_write(X(0), wobj)
        mu.reg_write(A.UC_ARM64_REG_SP, STACK)
        mu.emu_start(bl_va, bl_va + 4, count=100)
        assert mu.reg_read(W(0)) == 3 and events["get_mode_calls"] == 0
        # Shutter widget inactive -> calls stock Widget::getMode() -> returns 0 (VISIBLE)
        reset_events()
        mu.mem_write(wobj + 0x2B7, b"\x00")
        mu.reg_write(X(0), wobj)
        mu.emu_start(bl_va, bl_va + 4, count=100)
        assert mu.reg_read(W(0)) == 0 and events["get_mode_calls"] == 1
        # Other widget (+0x208 == 0xc aperture) even with +0x2b7==0x41 -> calls stock Widget::getMode()
        reset_events()
        mu.mem_write(wobj + 0x208, struct.pack("<I", 0xC))
        mu.mem_write(wobj + 0x2B7, bytes([OSD_SENTINEL]))
        mu.reg_write(X(0), wobj)
        mu.emu_start(bl_va, bl_va + 4, count=100)
        assert mu.reg_read(W(0)) == 0 and events["get_mode_calls"] == 1

    log.append("PASS A5 dual-plane OSD: lock-free 0x0248cc54 ('180°', 0 locks), view_mp/LV1-3 -> 0x0200a0c2, update draw/hide, RTOS plane HIDDEN only for shutter+active")


# =============================================================================
# PART B: Compiled .so ELF execution (u36 check, u37 apply, u38 putback)
# =============================================================================
def run_pb_so(so_path: Path, app_mem: bytearray, fail_write=None):
    elf = so_path.read_bytes()
    assert elf[:4] == b"\x7fELF" and struct.unpack_from("<H", elf, 0x12)[0] == 183 and len(elf) <= 65520
    off, es, num = struct.unpack_from("<Q", elf, 0x20)[0], *struct.unpack_from("<HH", elf, 0x36)
    ph = [struct.unpack_from("<IIQQQQQQ", elf, off + k * es) for k in range(num)]
    SO, APP, STACK, STOP = 0x10000000, 0x7F00000000, 0x40000000, 0x50000000
    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    mu.reg_write(A.UC_ARM64_REG_CPACR_EL1, mu.reg_read(A.UC_ARM64_REG_CPACR_EL1) | (3 << 20))
    for base, size in ((SO, 0x100000), (STACK, 0x100000), (STOP, 0x1000)):
        mu.mem_map(base, size)
    # Sparse-map only touched pages of appFw.so in Unicorn + back with app_mem for /proc/self/mem!
    # Actually readcheck.c level 36-38 reads appFw.so via direct loads from mapped memory AND writes via pwrite64 to /proc/self/mem!
    # Map the whole 75 MB RX segment (fast in Unicorn: 1 mmap)
    mu.mem_map(APP, APPFW_MAPPED)
    mu.mem_write(APP, bytes(app_mem[:APPFW_MAPPED]))
    for p in ph:
        if p[0] == 1:
            mu.mem_write(SO + p[3], elf[p[2]:p[2] + p[5]])
    dyn = next(p for p in ph if p[0] == 2)
    tags = {}
    for o in range(dyn[2], dyn[2] + dyn[5], 16):
        t, v = struct.unpack_from("<qQ", elf, o)
        if t == 0:
            break
        assert t != 1, "unexpected DT_NEEDED"
        tags[t] = v
    va2off = lambda va: next(p[2] + va - p[3] for p in ph if p[0] == 1 and p[3] <= va < p[3] + p[5])
    for t, s in ((7, 8), (23, 2)):
        for o in range(va2off(tags[t]), va2off(tags[t]) + tags[s], 24) if t in tags else ():
            where, info, add = struct.unpack_from("<QQq", elf, o)
            assert info & 0xFFFFFFFF == 1027
            mu.mem_write(SO + where, struct.pack("<Q", SO + add))
    ctor = struct.unpack("<Q", mu.mem_read(SO + tags[25], 8))[0]

    st = {"out": bytearray(), "writes": [], "files": {}, "next": 10}
    maps = f"{APP:x}-{APP + APPFW_MAPPED:x} r-xp 00000000 fd:00 42 /usr/lib/appFw.so\n".encode()

    def cstr(va):
        out = bytearray()
        while (c := mu.mem_read(va + len(out), 1)[0]):
            out.append(c)
        return out.decode()

    def svc(uc, *_):
        nr, a = uc.reg_read(X(8)), [uc.reg_read(X(i)) for i in range(6)]
        ret = 0
        if nr == 56:
            ret = st["next"]
            st["next"] += 1
            st["files"][ret] = [cstr(a[1]), 0]
        elif nr == 57:
            st["files"].pop(a[0])
        elif nr == 63:
            name, pos = st["files"][a[0]]
            chunk = maps[pos:pos + a[2]] if name == "/proc/self/maps" else b""
            if chunk:
                uc.mem_write(a[1], chunk)
            st["files"][a[0]][1] += len(chunk)
            ret = len(chunk)
        elif nr == 64:
            assert st["files"][a[0]][0].endswith("readcheck_result.txt")
            st["out"] += uc.mem_read(a[1], a[2])
            ret = a[2]
        elif nr == 67:  # pread64 (/proc/self/mem)
            assert st["files"][a[0]][0] == "/proc/self/mem" and APP <= a[3] and a[3] + a[2] <= APP + APPFW_MAPPED
            o = a[3] - APP
            uc.mem_write(a[1], bytes(app_mem[o:o + a[2]]))
            ret = a[2]
        elif nr == 68:  # pwrite64 (/proc/self/mem)
            assert st["files"][a[0]][0] == "/proc/self/mem" and APP <= a[3] and a[3] + a[2] <= APP + APPFW_MAPPED
            st["writes"].append(a[3] - APP)
            if fail_write is not None and len(st["writes"]) == fail_write:
                ret = -5
            else:
                data = bytes(uc.mem_read(a[1], a[2]))
                uc.mem_write(a[3], data)
                app_mem[a[3] - APP:a[3] - APP + a[2]] = data
                ret = a[2]
        elif nr in (61, 175):
            ret = 0
        else:
            raise AssertionError(f"unhandled syscall {nr}")
        uc.reg_write(X(0), ret & 0xFFFFFFFFFFFFFFFF)

    mu.hook_add(UC_HOOK_INTR, svc)
    mu.reg_write(A.UC_ARM64_REG_SP, STACK + 0xF0000)
    mu.reg_write(A.UC_ARM64_REG_LR, STOP)
    mu.emu_start(ctor, STOP, count=200_000_000)
    assert mu.reg_read(A.UC_ARM64_REG_PC) == STOP and not st["files"]
    return st["out"].decode(), st["writes"]


def emu_libs(z: bytes, sites, log: List[str]):
    u36, u37, u38 = (HELPER_ZV / f"libJit_zv_u{lv}.so" for lv in (36, 37, 38))
    write_offs = [v for v, _, k, _, _ in sites if k == 1]

    # B1: check (0 writes) -> apply (cave first, 13 hooks last) -> re-apply no-op -> putback (hooks first, cave last) -> bit-exact
    mem = bytearray(z[:APPFW_MAPPED])
    rep, w = run_pb_so(u36, mem)
    assert "READY" in rep and not w and mem == z[:APPFW_MAPPED], rep
    rep, w = run_pb_so(u37, mem)
    assert "DONE" in rep and w == write_offs, (rep, len(w))
    # Verify all 14 hooks are the LAST 14 writes!
    assert all(off >= 0x01990000 for off in w[-14:]) and all(RX_CAVE_BASE <= off < RX_CAVE_LIMIT for off in w[:-14])
    applied_snap = bytes(mem)
    rep, w = run_pb_so(u37, mem)
    assert "NOTHING TO DO" in rep and not w and mem == applied_snap, rep
    rep, w = run_pb_so(u38, mem)
    assert "DONE" in rep and w == write_offs[::-1] and mem == z[:APPFW_MAPPED], rep
    rep, w = run_pb_so(u38, mem)
    assert "NOTHING TO DO" in rep and not w, rep
    log.append(f"PASS B1 u36/u37/u38 lifecycle: check 0 writes, apply {len(write_offs)} sites (cave first, 14 hooks last), re-apply no-op, putback reverse bit-exact")

    # B2: Refusals (ELF guard, cave byte, hook byte, shutterangle2 conflict) -> 0 writes
    for what, at in (
        ("ELF guard", 0x04),
        ("cave byte", RX_CAVE_BASE + 0x40),
        ("hook byte", ADDR_OSD_FORMAT),
        ("hook byte (mp_desc)", ADDR_MP_DESC_MODE_BL),
    ):
        bad = bytearray(z[:APPFW_MAPPED])
        bad[at] ^= 1
        snap = bytes(bad)
        rep, w = run_pb_so(u37, bad)
        assert "nothing is written" in rep and not w and bad == snap, (what, rep)
    log.append("PASS B2 refusals: 4 corrupted guard/cave/hook cases refused with 0 writes")

    # B3: Rollback on pwrite failure at key positions (first cave, mid cave, first hook, last hook) on apply & putback
    n_tot = len(write_offs)
    for tag, so, start_img in (("apply", u37, z[:APPFW_MAPPED]), ("putback", u38, applied_snap)):
        for pos in (1, 10, n_tot - 14, n_tot - 13, n_tot):
            m = bytearray(start_img)
            rep, _ = run_pb_so(so, m, fail_write=pos)
            assert "NOT DONE" in rep and m == start_img, (tag, pos, rep)
    log.append("PASS B3 rollback: pwrite failures across cave & hooks roll back bit-exact (apply & putback)")


def main():
    verify_only = "--verify-only" in sys.argv
    app_path = Path(os.environ.get("ZV_APPFW") or FWDEV / "nflasha15_unpacked/lib/appFw.so")
    z = app_path.read_bytes()
    assert hashlib.sha256(z).hexdigest() == ZV_SHA256
    cave_new, labels, hook_specs, sites, design, hdr_text = build_artifacts(z)

    hdr_path = HELPER / f"expected_pb_{NAME}.h"
    if not verify_only:
        hdr_path.write_bytes(hdr_text.encode("ascii"))
        (HERE / f"expected_pb_{NAME}.h").write_bytes(hdr_text.encode("ascii"))
        jtxt = (json.dumps(design, indent=2) + "\n").encode("utf8")
        (HERE / f"{NAME}.json").write_bytes(jtxt)
        (DESIGNS / f"{NAME}.json").write_bytes(jtxt)
        built = compile_libs(hdr_path)
        for step, (p, sha, sz) in built.items():
            print(f"BUILT {p.name}: {sz} bytes, sha256={sha}")
    else:
        assert hdr_path.exists()

    log = [f"=== Emulation of {NAME} (libJit_zv_u36/u37/u38.so) ==="]
    emu_logic(z, cave_new, labels, hook_specs, log)
    emu_libs(z, sites, log)
    log.append("ALL PASS")
    out = "\n".join(log) + "\n"
    print(out, end="")
    if not verify_only:
        (HERE / "emulation_result_shutter3.txt").write_bytes(out.encode("utf8"))


if __name__ == "__main__":
    main()
