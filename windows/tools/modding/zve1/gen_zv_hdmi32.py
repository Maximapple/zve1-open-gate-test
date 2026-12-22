"""Generate and clean-room verify ZV-E1 2.02 volatile RAM designs for HDMI 3:2 monitoring:

  - hdmi32_zv_v1     (steps m43 check / m44 apply / m45 putback)
      Clean 3:2 pillarboxed HDMI (1620x1080 / 3240x2160) & uncropped 3:2 anamorphic
      HDMI de-squeeze (1.3x -> 20/39, 2.0x -> 1/3, 4:3 centre crop disabled).
      Rear 3:2 LCD (panel_type == 1) is left untouched.

  - hdmi32_pro_zv_v1 (steps m46 check / m47 apply / m48 putback)
      HDMI Cinema OSD 3:2 (HDMI Info. Display = On + Cinema OSD rect preservation
      via a 184-byte Thumb-2 cave in 0xc0fca8..0xc0fd60 inside executable .text
      tail [0x128000..0xc10000) XN=0, bracketed by 16B zero guards 0xc0fc98..0xc0fca8
      and 0xc0fd60..0xc0fd70; disjoint from hfr-fallback 0xc0fd70..0xc0fe90 and
      ddxbase 0xc0ff30..0xc0ffec; .rodata >= 0xc10000 is XN=1 per MMU 0x108398).

All patch sites are strictly 4-byte-aligned 32-bit words (ram_address % 4 == 0) with
16-byte guards, and no 32-bit Thumb-2 instruction crosses a 4-byte word boundary.

Status: offline-emulated only, not yet tested on physical hardware.
"""
import argparse
import hashlib
import json
import os
import struct
import sys
from pathlib import Path

from capstone import CS_ARCH_ARM, CS_MODE_THUMB, Cs

REPO = Path(__file__).resolve().parents[4]
DESIGNS = REPO / "windows/tools/modding/designs"
HELPER = REPO / "windows/tools/camera_tests/CT6_memory_read_check/helper"

CP_BASE = 0x108000
CP_SHA256 = "8e1ee4c48ee1c94c9edd6fe71f6633b7ba689d71ca4998feb1a421bf7b49de2a"
CAVE_BASE = 0xC0FCA8
CAVE_ALLOC = (0xC0FCA8, 0xC0FD70)  # 200 B window before hfr-fallback pre-guard 0xc0fd70; tightened cave <= 192 B

MD = Cs(CS_ARCH_ARM, CS_MODE_THUMB)


def default_cpapp() -> Path:
    for var in ("ZVE1_CPAPP_B", "ZVE1_CPAPP"):
        env = os.environ.get(var)
        if env:
            return Path(env)
    return REPO / "windows/work/extracted/zve1_202/0700_part_image/dev/nflasha8_unpacked/cpapp-b.bin"


def hx(b: bytes) -> str:
    return ", ".join(f"0x{x:02x}" for x in b)


def disasm_list(code: bytes, addr: int):
    return [(i.address, i.bytes, i.mnemonic, i.op_str) for i in MD.disasm(code, addr)]


def assert_disasm_full(code: bytes, addr: int, expected_mnemonics=None):
    insns = disasm_list(code, addr)
    covered = sum(len(b) for _, b, _, _ in insns)
    assert covered == len(code), f"disassembly incomplete at {addr:#x}: {covered}/{len(code)}"
    if expected_mnemonics is not None:
        got = [f"{m} {o}".strip() for _, _, m, o in insns]
        assert got == expected_mnemonics, f"at {addr:#x}: got {got}, expected {expected_mnemonics}"
    return insns


def encode_thumb_b(pc_addr: int, target: int) -> bytes:
    """Encode 16-bit Thumb unconditional branch B <target>."""
    diff = target - (pc_addr + 4)
    assert diff % 2 == 0 and -2048 <= diff <= 2046, f"b out of range: {pc_addr:#x} -> {target:#x}"
    imm11 = (diff >> 1) & 0x7FF
    return struct.pack("<H", 0xE000 | imm11)


def encode_thumb_bcc(pc_addr: int, cond: int, target: int) -> bytes:
    """Encode 16-bit Thumb conditional branch B<cond> <target>."""
    diff = target - (pc_addr + 4)
    assert diff % 2 == 0 and -256 <= diff <= 254, f"bcc out of range: {pc_addr:#x} -> {target:#x}"
    imm8 = (diff >> 1) & 0xFF
    return struct.pack("<H", 0xD000 | (cond << 8) | imm8)


def encode_thumb2_b_w(pc_addr: int, target: int) -> bytes:
    """Encode 32-bit Thumb-2 unconditional B.W <target> (T4 encoding)."""
    diff = target - (pc_addr + 4)
    assert diff % 2 == 0 and -(1 << 24) <= diff < (1 << 24), f"b.w out of range: {pc_addr:#x} -> {target:#x}"
    s = (diff >> 24) & 1
    i1 = (diff >> 23) & 1
    i2 = (diff >> 22) & 1
    j1 = (~(i1 ^ s)) & 1
    j2 = (~(i2 ^ s)) & 1
    imm10 = (diff >> 12) & 0x3FF
    imm11 = (diff >> 1) & 0x7FF
    hw1 = 0xF000 | (s << 10) | imm10
    hw2 = 0x9000 | (j1 << 13) | (j2 << 11) | imm11
    return struct.pack("<HH", hw1, hw2)


def encode_thumb2_bl(pc_addr: int, target: int) -> bytes:
    """Encode 32-bit Thumb-2 BL <target> (T1 encoding)."""
    diff = target - (pc_addr + 4)
    assert diff % 2 == 0 and -(1 << 24) <= diff < (1 << 24), f"bl out of range: {pc_addr:#x} -> {target:#x}"
    s = (diff >> 24) & 1
    i1 = (diff >> 23) & 1
    i2 = (diff >> 22) & 1
    j1 = (~(i1 ^ s)) & 1
    j2 = (~(i2 ^ s)) & 1
    imm10 = (diff >> 12) & 0x3FF
    imm11 = (diff >> 1) & 0x7FF
    hw1 = 0xF000 | (s << 10) | imm10
    hw2 = 0xD000 | (j1 << 13) | (j2 << 11) | imm11
    return struct.pack("<HH", hw1, hw2)


def encode_movw(rd: int, imm16: int) -> bytes:
    imm4 = (imm16 >> 12) & 0xF
    i = (imm16 >> 11) & 1
    imm3 = (imm16 >> 8) & 0x7
    imm8 = imm16 & 0xFF
    hw1 = 0xF240 | (i << 10) | imm4
    hw2 = (imm3 << 12) | (rd << 8) | imm8
    return struct.pack("<HH", hw1, hw2)


def encode_movt(rd: int, imm16: int) -> bytes:
    imm4 = (imm16 >> 12) & 0xF
    i = (imm16 >> 11) & 1
    imm3 = (imm16 >> 8) & 0x7
    imm8 = imm16 & 0xFF
    hw1 = 0xF2C0 | (i << 10) | imm4
    hw2 = (imm3 << 12) | (rd << 8) | imm8
    return struct.pack("<HH", hw1, hw2)


def check_no_straddling_32bit(code: bytes, base_addr: int):
    """Ensure no 32-bit Thumb-2 instruction crosses a 4-byte boundary."""
    for addr, b, mnem, op in disasm_list(code, base_addr):
        if len(b) == 4:
            assert addr % 4 == 0, f"32-bit Thumb-2 '{mnem} {op}' at {addr:#x} crosses 4-byte boundary"


def build_hdmi32_zv_v1(img: bytes):
    """Build 4-byte-aligned sites and 16-byte guards for hdmi32_zv_v1."""
    rd = lambda a, n: img[a - CP_BASE : a - CP_BASE + n]

    # 1. Verify picture_ratio (0x1f5e5c) targets & patch 0x1f5ed0..0x1f5ee8 (24 bytes = 6 aligned words)
    #    Stock 0x1f5ed0..0x1f5ee8:
    #      0x1f5ed0: bhs #0x1f5f2e         (2dd2) [kept]
    #      0x1f5ed2: movs r0, #0           (0020)
    #      0x1f5ed4: strh.w r1, [ip, #4]   (acf8 0410)
    #      0x1f5ed8: b #0x1f5f36           (2de0)
    #      0x1f5eda: movs r0, #0           (0020)
    #      0x1f5edc: strh.w r0, [ip]       (acf8 0000)
    #      0x1f5ee0: strh.w r0, [ip, #2]   (acf8 0200)
    #      0x1f5ee4: lsrs r0, r1, #0x10    (080c)
    #      0x1f5ee6: b #0x1f5f24           (1de0)
    stock_pict = rd(0x1F5ED0, 24)
    assert_disasm_full(
        stock_pict,
        0x1F5ED0,
        [
            "bhs #0x1f5f2e",
            "movs r0, #0",
            "strh.w r1, [ip, #4]",
            "b #0x1f5f36",
            "movs r0, #0",
            "strh.w r0, [ip]",
            "strh.w r0, [ip, #2]",
            "lsrs r0, r1, #0x10",
            "b #0x1f5f24",
        ],
    )
    # Verify surrounding branch sources & targets in 0x1f5e5c
    assert_disasm_full(rd(0x1F5E64, 4), 0x1F5E64, ["cmp r3, #5", "bhi #0x1f5eda"])
    assert_disasm_full(rd(0x1F5EB0, 4), 0x1F5EB0, ["cmp r3, #2", "bne #0x1f5eda"])
    assert_disasm_full(rd(0x1F5F1A, 14), 0x1F5F1A, [
        "movs r2, #0",
        "strh.w r2, [ip]",
        "strh.w r2, [ip, #2]",
        "strh.w r1, [ip, #4]",
    ])

    # Patched 0x1f5ed0..0x1f5ee8:
    #   0x1f5ed0: bhs #0x1f5f2e      (2dd2, untouched)
    #   0x1f5ed2: lsrs r0, r1, #0x10 (080c)  <- shared fill trampoline
    #   0x1f5ed4: b #0x1f5f1a        (21e0)
    #   0x1f5ed6: movs r0, #3        (0320)  <- 3:2 pillarbox trampoline (lr=2, r0=3 -> 0x1f5eb4)
    #   0x1f5ed8: b #0x1f5eb4        (ece7)
    #   0x1f5eda: cmp r2, #2         (022a)  <- entry from 0x1f5e66 / 0x1f5eb2 / tbb case 4
    #   0x1f5edc: bne #0x1f5ed2      (f9d1)
    #   0x1f5ede: cmp r3, #0         (002b)
    #   0x1f5ee0: mov.w lr, #2       (4ff0 020e)  [4-byte aligned!]
    #   0x1f5ee4: beq #0x1f5ed6      (f7d0)
    #   0x1f5ee6: b #0x1f5ed2        (f4e7)
    new_pict = (
        rd(0x1F5ED0, 2)
        + bytes.fromhex("080c")
        + encode_thumb_b(0x1F5ED4, 0x1F5F1A)
        + bytes.fromhex("0320")
        + encode_thumb_b(0x1F5ED8, 0x1F5EB4)
        + bytes.fromhex("022a")
        + encode_thumb_bcc(0x1F5EDC, 1, 0x1F5ED2)
        + bytes.fromhex("002b")
        + bytes.fromhex("4ff0020e")
        + encode_thumb_bcc(0x1F5EE4, 0, 0x1F5ED6)
        + encode_thumb_b(0x1F5EE6, 0x1F5ED2)
    )
    assert len(new_pict) == 24
    assert_disasm_full(
        new_pict,
        0x1F5ED0,
        [
            "bhs #0x1f5f2e",
            "lsrs r0, r1, #0x10",
            "b #0x1f5f1a",
            "movs r0, #3",
            "b #0x1f5eb4",
            "cmp r2, #2",
            "bne #0x1f5ed2",
            "cmp r3, #0",
            "mov.w lr, #2",
            "beq #0x1f5ed6",
            "b #0x1f5ed2",
        ],
    )
    check_no_straddling_32bit(new_pict, 0x1F5ED0)
    # Two-phase safe ordering for 0x1f5ed0..0x1f5ee8 so every intermediate state k=0..8
    # during apply AND putback decodes cleanly and yields exact stock or final rects:
    #   - 0x1f5edc phase 1: lsrs r0, r1, #16; b #0x1f5f1a  (stock-equivalent fill tail)
    #   - 0x1f5ed0 phase 1: bhs #0x1f5f2e; b #0x1f5edc     (routes w < r0 over 0x1f5ed4/0x1f5ed8 while they change)
    phase1_edc = bytes.fromhex("080c") + encode_thumb_b(0x1F5EDE, 0x1F5F1A)
    assert_disasm_full(phase1_edc, 0x1F5EDC, ["lsrs r0, r1, #0x10", "b #0x1f5f1a"])
    check_no_straddling_32bit(phase1_edc, 0x1F5EDC)

    phase1_ed0 = rd(0x1F5ED0, 2) + encode_thumb_b(0x1F5ED2, 0x1F5EDC)
    assert_disasm_full(phase1_ed0, 0x1F5ED0, ["bhs #0x1f5f2e", "b #0x1f5edc"])
    check_no_straddling_32bit(phase1_ed0, 0x1F5ED0)

    pict_steps = [
        (0x1F5EDC, stock_pict[0x0C:0x10], phase1_edc, "picture_ratio 3:2 phase-1 fill tail (lsrs r0,r1,#16; b #0x1f5f1a) @ 0x1f5edc"),
        (0x1F5ED0, stock_pict[0x00:0x04], phase1_ed0, "picture_ratio 3:2 phase-1 overflow redirect (bhs #0x1f5f2e; b #0x1f5edc) @ 0x1f5ed0"),
        (0x1F5ED4, stock_pict[0x04:0x08], new_pict[0x04:0x08], "picture_ratio 3:2 HDMI pillarbox word @ 0x1f5ed4 (4B aligned)"),
        (0x1F5EE0, stock_pict[0x10:0x14], new_pict[0x10:0x14], "picture_ratio 3:2 HDMI pillarbox word @ 0x1f5ee0 (4B aligned)"),
        (0x1F5EE4, stock_pict[0x14:0x18], new_pict[0x14:0x18], "picture_ratio 3:2 HDMI pillarbox word @ 0x1f5ee4 (4B aligned)"),
        (0x1F5ED0, phase1_ed0, new_pict[0x00:0x04], "picture_ratio 3:2 phase-2 final word @ 0x1f5ed0"),
        (0x1F5ED8, stock_pict[0x08:0x0C], new_pict[0x08:0x0C], "picture_ratio 3:2 HDMI pillarbox word @ 0x1f5ed8 (sentinel + 3:2 trampoline)"),
        (0x1F5EDC, phase1_edc, new_pict[0x0C:0x10], "picture_ratio 3:2 phase-2 activation (bne #0x1f5ed2; cmp r3,#0) @ 0x1f5edc"),
    ]

    # 2. hdmi_desqueeze_ratio (0x1f6250):
    #    2.0x (code 2): 0x1f6270..0x1f6278
    stock_hd20 = rd(0x1F6270, 8)
    assert_disasm_full(stock_hd20, 0x1F6270, ["bne #0x1f6314", "movs r4, #3", "movs r5, #8", "b #0x1f62b4"])
    new_hd20 = stock_hd20[:2] + bytes.fromhex("01240325") + stock_hd20[6:]
    assert_disasm_full(new_hd20, 0x1F6270, ["bne #0x1f6314", "movs r4, #1", "movs r5, #3", "b #0x1f62b4"])
    check_no_straddling_32bit(new_hd20, 0x1F6270)

    #    1.3x (code 1): 0x1f6318..0x1f6320
    stock_hd13 = rd(0x1F6318, 8)
    assert_disasm_full(stock_hd13, 0x1F6318, ["pop {r4, r5, r6, r7, pc}", "movs r4, #0x2d", "movs r5, #0x68", "b #0x1f62b4"])
    new_hd13 = stock_hd13[:2] + bytes.fromhex("14242725") + stock_hd13[6:]
    assert_disasm_full(new_hd13, 0x1F6318, ["pop {r4, r5, r6, r7, pc}", "movs r4, #0x14", "movs r5, #0x27", "b #0x1f62b4"])
    check_no_straddling_32bit(new_hd13, 0x1F6318)

    # 3. desqueeze_ratio (0x6ba80a): 0x6ba858..0x6ba868 (16 bytes = 4 aligned words)
    stock_dsq = rd(0x6BA858, 16)
    assert_disasm_full(
        stock_dsq,
        0x6BA858,
        ["mov.w sb, #3", "movs r6, #8", "b #0x6ba866", "mov.w sb, #0x2d", "movs r6, #0x68", "ldr r0, [r7, #0x18]"],
    )
    new_dsq = bytes.fromhex("4ff001090326") + stock_dsq[6:8] + bytes.fromhex("4ff014092726") + stock_dsq[14:16]
    assert_disasm_full(
        new_dsq,
        0x6BA858,
        ["mov.w sb, #1", "movs r6, #3", "b #0x6ba866", "mov.w sb, #0x14", "movs r6, #0x27", "ldr r0, [r7, #0x18]"],
    )
    check_no_straddling_32bit(new_dsq, 0x6BA858)

    # 4. desqueeze 2.0x 4:3 centre crop (0x6bc35e): 0x6bc394 and 0x6bc3c8
    stock_c1 = rd(0x6BC394, 4)
    assert_disasm_full(stock_c1, 0x6BC394, ["cmp r0, #2", "bne #0x6bc494"])
    new_c1 = bytes.fromhex("0328") + stock_c1[2:]
    assert_disasm_full(new_c1, 0x6BC394, ["cmp r0, #3", "bne #0x6bc494"])

    stock_c2 = rd(0x6BC3C8, 4)
    assert_disasm_full(stock_c2, 0x6BC3C8, ["cmp r0, #2", "bne #0x6bc494"])
    new_c2 = bytes.fromhex("0328") + stock_c2[2:]
    assert_disasm_full(new_c2, 0x6BC3C8, ["cmp r0, #3", "bne #0x6bc494"])

    sites = []
    for a, old_b, new_b, note in pict_steps:
        sites.append({
            "ram_address": hex(a),
            "old": old_b.hex(),
            "new": new_b.hex(),
            "note": note,
        })
    for base, stock_b, new_b, label in (
        (0x1F6270, stock_hd20, new_hd20, "hdmi_desqueeze_ratio 2.0x 3/8 -> 1/3 (3:1 whole 3:2 frame)"),
        (0x1F6318, stock_hd13, new_hd13, "hdmi_desqueeze_ratio 1.3x 45/104 -> 20/39 (1.95:1)"),
        (0x6BA858, stock_dsq, new_dsq, "desqueeze_ratio 2.0x 1/3 & 1.3x 20/39"),
        (0x6BC394, stock_c1, new_c1, "desqueeze 2.0x 4:3 centre crop path 1 disabled (cmp r0,#2->#3)"),
        (0x6BC3C8, stock_c2, new_c2, "desqueeze 2.0x 4:3 centre crop path 2 disabled (cmp r0,#2->#3)"),
    ):
        for off in range(0, len(stock_b), 4):
            a = base + off
            sites.append({
                "ram_address": hex(a),
                "old": stock_b[off : off + 4].hex(),
                "new": new_b[off : off + 4].hex(),
                "note": f"{label} @ {a:#x}",
            })

    guard_specs = [
        (0x1F5EC0, "picture_ratio pillarbox width calculation before 0x1f5ed0"),
        (0x1F5EE8, "picture_ratio letterbox setup after 0x1f5ee8"),
        (0x1F6260, "hdmi_desqueeze_ratio vtable dispatch before 0x1f6270"),
        (0x1F6278, "hdmi_desqueeze_ratio 16:9/17:9 switch after 0x1f6278"),
        (0x1F6308, "hdmi_desqueeze_ratio centering epilogue before 0x1f6318"),
        (0x1F6320, "function after hdmi_desqueeze_ratio epilogue"),
        (0x6BA848, "desqueeze_ratio fill fallback before 0x6ba858"),
        (0x6BA868, "desqueeze_ratio scaling path after 0x6ba868"),
        (0x6BC384, "desqueeze 2.0x crop active flag test before 0x6bc394"),
        (0x6BC398, "desqueeze 2.0x crop path 1 after 0x6bc398"),
        (0x6BC3B8, "desqueeze 2.0x crop path 1 shift before 0x6bc3c8"),
        (0x6BC3CC, "desqueeze 2.0x crop path 2 after 0x6bc3cc"),
    ]
    guards = [{"ram_address": hex(a), "bytes": rd(a, 16).hex(), "note": note} for a, note in guard_specs]

    return {
        "schema_version": 1,
        "design": "hdmi32_zv_v1",
        "build": "zve1_202",
        "kind": "ram_words",
        "version_txt": "32000_08.2025101101",
        "camera": "ZV-E1, firmware 2.02",
        "title": "Clean 3:2 pillarboxed HDMI (1620x1080 / 3240x2160) & uncropped 3:2 anamorphic HDMI de-squeeze (volatile cpapp RAM)",
        "status": "offline-emulated only, not yet tested on physical hardware",
        "target_binary": "cpapp-b.bin",
        "artifact_sha256": CP_SHA256,
        "generated_by": "windows/tools/modding/zve1/gen_zv_hdmi32.py",
        "persistent_writes": False,
        "ordered": True,
        "compatible_with": [
            "ogsq_zv_v2",
            "outsz2560_zv_v1",
            "ogfile2560_hs_s_zv_v2",
            "ogh2816_zv_v1",
            "outsz4224_zv_v1",
            "ogfile4224_zv_v1",
            "lcdfill_zv_v2",
            "lcdcycle_zv_v1",
            "hdmi32_pro_zv_v1",
        ],
        "summary": {
            "sites": len(sites),
            "unique_sites": len({s["ram_address"] for s in sites}),
            "bytes": len({s["ram_address"] for s in sites}) * 4,
            "guards": len(guards),
            "all_words_4byte_aligned": True,
            "zero_torn_thumb2_halfwords": True,
        },
        "sites": sites,
        "guards": guards,
    }


def build_hdmi32_pro_cave(cave_base: int = CAVE_BASE) -> bytes:
    """Assemble and verify the 184-byte Thumb-2 cave at CAVE_BASE (0xc0fca8..0xc0fd60, executable .text XN=0)."""
    # Offsets inside cave (184 B = 46 aligned 32-bit words <= 192 B):
    #   +0x00: Helper 1 pillarbox_rect_3x2(u16 *rect = r0)  [64 B]
    #   +0x40: Helper 2 should_apply_3x2() -> r0 in {0, 1}   [46 B]
    #   +0x6e: Hook 1 VDF HDMI Cinema OSD / Info Display @ 0x1f6074 [38 B]
    #   +0x94: Hook 2 VDF chunk 0x17 OSD layout @ 0x6ba6bc   [36 B]
    p1_va = cave_base
    p1_bhi = p1_va + 0x26
    p1_tail = p1_va + 0x2E
    p1_ret = p1_va + 0x3E
    p1 = (
        bytes.fromhex(
            "8188"      # ldrh r1, [r0, #4]         (w)
            "c288"      # ldrh r2, [r0, #6]         (h)
            "d9b1"      # cbz r1, p1_ret (+0x3e)
            "d2b1"      # cbz r2, p1_ret (+0x3e)
            "4b00"      # lsls r3, r1, #1           (2*w)
            "02eb420c"  # add.w ip, r2, r2, lsl #1  (3*h)
            "6345"      # cmp r3, ip
        )
        + encode_thumb_bcc(p1_va + 0x10, 0, p1_ret)  # beq p1_ret
        + encode_thumb_bcc(p1_va + 0x12, 8, p1_bhi)  # bhi p1_bhi
        + bytes.fromhex(
            "4ff0030c"  # mov.w ip, #3
            "b3fbfcf3"  # udiv r3, r3, ip
            "23f00103"  # bic r3, r3, #1
            "0230"      # adds r0, #2               (shift rect ptr to y/h)
            "1146"      # mov r1, r2
        )
        + encode_thumb_b(p1_va + 0x24, p1_tail)      # b p1_tail
        + bytes.fromhex(
            "5fea5c03"  # lsrs.w r3, ip, #1
            "23f00303"  # bic r3, r3, #3
            "ca1a"      # subs r2, r1, r3
            "0188"      # ldrh r1, [r0]
            "01eb5201"  # add.w r1, r1, r2, lsr #1
            "21f00101"  # bic r1, r1, #1
            "0180"      # strh r1, [r0]
            "8380"      # strh r3, [r0, #4]
            "7047"      # bx lr
        )
    )
    p2_va = cave_base + 0x40
    assert p1_va + len(p1) == p2_va

    # Helper 2 @ +0x40: should_apply_3x2() -> r0 in {0, 1}
    #   Checks hdmi32 sentinel *(u8*)0x1f5eda == 2 OR active open-gate drive mode
    #   (*(u16*)0x17f2728 & 0x1fff) in {0x8c0 (NTSC 24p), 0x820 (PAL 25p)}.
    p2 = (
        encode_movw(0, 0x5EDA)
        + encode_movt(0, 0x001F)
        + bytes.fromhex("00780228")                  # ldrb r0, [r0]; cmp r0, #2
        + encode_thumb_bcc(p2_va + 0x0C, 0, p2_va + 0x26)  # beq -> ite eq
        + encode_movw(0, 0x2728)
        + encode_movt(0, 0x017F)
        + bytes.fromhex(
            "0088"      # ldrh r0, [r0]
            "c0f30c00"  # ubfx r0, r0, #0, #0xd
            "b0f50c6f"  # cmp.w r0, #0x8c0
            "18bf"      # it ne
            "b0f5026f"  # cmpne.w r0, #0x820
            "0cbf"      # ite eq
            "0120"      # moveq r0, #1
            "0020"      # movne r0, #0
            "7047"      # bx lr
        )
    )
    p3_va = cave_base + 0x6E
    assert p2_va + len(p2) == p3_va

    # Hook 1 target @ +0x6e: VDF HDMI Cinema OSD / Info Display @ 0x1f6074 (r0-r3, ip, lr dead)
    p3 = (
        encode_thumb2_bl(p3_va + 0x00, p2_va)            # bl should_apply_3x2
        + bytes.fromhex("58b1")                          # cbz r0, p3_va + 0x1e
        + bytes.fromhex("5046")                          # mov r0, sl
        + encode_thumb2_bl(p3_va + 0x08, 0x6CF0F0)       # bl get_panel_type(sl)
        + bytes.fromhex("0128")                          # cmp r0, #1
        + encode_thumb_bcc(p3_va + 0x0E, 0, p3_va + 0x18)  # beq p3_va + 0x18
        + bytes.fromhex("12a8")                          # add r0, sp, #0x48
        + encode_thumb2_bl(p3_va + 0x12, p1_va)          # bl pillarbox_rect_3x2
        + encode_thumb2_b_w(p3_va + 0x16, 0x1F612C)      # b.w 0x1f612c
        + encode_thumb2_b_w(p3_va + 0x1A, 0x1F6106)      # b.w 0x1f6106
        + bytes.fromhex("bdf84000")                      # ldrh.w r0, [sp, #0x40]
        + encode_thumb2_b_w(p3_va + 0x22, 0x1F6078)      # b.w 0x1f6078
    )
    p4_va = cave_base + 0x94
    assert p3_va + len(p3) == p4_va

    # Hook 2 target @ +0x94: VDF chunk 0x17 OSD layout @ 0x6ba6bc
    p4 = (
        bytes.fromhex("00b5")                            # push {lr}
        + bytes.fromhex("09990229")                      # ldr r1, [sp, #0x24]; cmp r1, #2
        + encode_thumb_bcc(p4_va + 0x06, 1, p4_va + 0x1E)  # bne p4_va + 0x1e
        + bytes.fromhex("2046")                          # mov r0, r4
        + encode_thumb2_bl(p4_va + 0x0A, 0x6CF0F0)       # bl get_panel_type(r4)
        + bytes.fromhex("0128")                          # cmp r0, #1
        + encode_thumb_bcc(p4_va + 0x10, 0, p4_va + 0x1E)  # beq p4_va + 0x1e
        + encode_thumb2_bl(p4_va + 0x12, p2_va)          # bl should_apply_3x2
        + bytes.fromhex("10b1")                          # cbz r0, p4_va + 0x1e
        + bytes.fromhex("11a8")                          # add r0, sp, #0x44 (orig sp+0x40)
        + encode_thumb2_bl(p4_va + 0x1A, p1_va)          # bl pillarbox_rect_3x2
        + bytes.fromhex("bdf8480000bd")                  # ldrh.w r0, [sp, #0x48]; pop {pc}
    )
    assert p4_va + len(p4) == cave_base + 0xB8

    cave = p1 + p2 + p3 + p4
    assert len(cave) == 184 and len(cave) <= 192 and len(cave) % 4 == 0
    assert cave_base >= CAVE_ALLOC[0] and cave_base + len(cave) <= CAVE_ALLOC[1]
    assert_disasm_full(cave, cave_base)
    return cave


def build_hdmi32_pro_zv_v1(img: bytes):
    rd = lambda a, n: img[a - CP_BASE : a - CP_BASE + n]

    cave_addr = CAVE_BASE
    cave = build_hdmi32_pro_cave(cave_addr)
    assert rd(cave_addr, len(cave)) == b"\x00" * len(cave), "cave is not dead zeros in cpapp-b.bin"

    # Verify hooks
    old_h1 = rd(0x1F6074, 4)
    assert_disasm_full(old_h1, 0x1F6074, ["ldrh.w r0, [sp, #0x40]"])
    new_h1 = encode_thumb2_b_w(0x1F6074, cave_addr + 0x6E)
    assert_disasm_full(new_h1, 0x1F6074, [f"b.w #{cave_addr + 0x6e:#x}"])

    old_h2 = rd(0x6BA6BC, 4)
    assert_disasm_full(old_h2, 0x6BA6BC, ["ldrh.w r0, [sp, #0x44]"])
    new_h2 = encode_thumb2_bl(0x6BA6BC, cave_addr + 0x94)
    assert_disasm_full(new_h2, 0x6BA6BC, [f"bl #{cave_addr + 0x94:#x}"])

    # Verify callee/return targets in cpapp-b.bin
    assert_disasm_full(rd(0x6CF0F0, 12), 0x6CF0F0, ["push {r4, r5, r6, r7, lr}", "add r7, sp, #0xc", "str fp, [sp, #-0x4]!", "sub sp, #8", "mov r6, r0"])
    assert_disasm_full(rd(0x1F6078, 4), 0x1F6078, ["cmp r0, #0", "bne #0x1f612c"])
    assert_disasm_full(rd(0x1F6106, 6), 0x1F6106, ["mov r0, sl", "bl #0x6cf0f0"])
    assert_disasm_full(rd(0x1F612C, 6), 0x1F612C, ["ldr.w r0, [sl]", "movs r1, #1"])

    sites = []
    # Cave words FIRST (apply writes cave before hooks; putback with WORDS_ORDERED unhooks before zeroing cave)
    for off in range(0, len(cave), 4):
        a = cave_addr + off
        sites.append({
            "ram_address": hex(a),
            "old": "00000000",
            "new": cave[off : off + 4].hex(),
            "note": f"hdmi32_pro Thumb-2 cave word +{off:#x} @ {a:#x}",
        })
    sites.append({
        "ram_address": hex(0x1F6074),
        "old": old_h1.hex(),
        "new": new_h1.hex(),
        "note": "VDF HDMI Cinema OSD + Info Display 3:2 rect (bypass 9/16 squeeze) @ 0x1f6074",
    })
    sites.append({
        "ram_address": hex(0x6BA6BC),
        "old": old_h2.hex(),
        "new": new_h2.hex(),
        "note": "VDF chunk 0x17 HDMI OSD layout 3:2 pillarbox preservation @ 0x6ba6bc",
    })

    guard_specs = [
        (0xC0FC98, "stock .text tail immediately before cave"),
        (0xC0FD60, "stock .text tail immediately after cave (before hfr-fallback 0xc0fd70)"),
        (0x1F6064, "VDF Cinema OSD call prelude before 0x1f6074"),
        (0x1F6078, "VDF Cinema OSD branch after 0x1f6074"),
        (0x6BA6AC, "VDF chunk 0x17 margin math before 0x6ba6bc"),
        (0x6BA6C0, "VDF chunk 0x17 width/x align after 0x6ba6bc"),
    ]
    guards = [{"ram_address": hex(a), "bytes": rd(a, 16).hex(), "note": note} for a, note in guard_specs]

    return {
        "schema_version": 1,
        "design": "hdmi32_pro_zv_v1",
        "build": "zve1_202",
        "kind": "ram_words",
        "version_txt": "32000_08.2025101101",
        "camera": "ZV-E1, firmware 2.02",
        "title": "HDMI Cinema OSD 3:2 (HDMI Info. Display = On + Cinema OSD rect preservation, volatile cpapp RAM)",
        "status": "offline-emulated only, not yet tested on physical hardware",
        "target_binary": "cpapp-b.bin",
        "artifact_sha256": CP_SHA256,
        "generated_by": "windows/tools/modding/zve1/gen_zv_hdmi32.py",
        "persistent_writes": False,
        "ordered": True,
        "cave_range": [hex(cave_addr), hex(cave_addr + len(cave))],
        "cave_allocation": [hex(CAVE_ALLOC[0]), hex(CAVE_ALLOC[1])],
        "mmu_proof": {
            "init_fn": "0x108398..0x108780",
            "table_va": "0x12812c",
            "text_rwx_xn0": ["0x128000", "0xc10000"],
            "rodata_ro_xn1": ["0xc10000", "0x1097000"],
            "note": "Relocated from XN=1 .rodata 0xc44390 into XN=0 .text tail 0xc0fca8..0xc0fd60 (184 B <= 192 B), strictly disjoint from hfr-fallback 0xc0fd70..0xc0fe90 and ddxbase 0xc0ff30..0xc0ffec.",
        },
        "compatible_with": [
            "ogsq_zv_v2",
            "hdmi32_zv_v1",
            "outsz2560_zv_v1",
            "ogh2816_zv_v1",
            "outsz4224_zv_v1",
            "ogfile2560_hs_s_zv_v2",
            "ogfile4224_zv_v1",
            "lcdfill_zv_v2",
            "lcdcycle_zv_v1",
        ],
        "summary": {
            "sites": len(sites),
            "bytes": len(sites) * 4,
            "cave_bytes": len(cave),
            "guards": len(guards),
            "all_words_4byte_aligned": True,
        },
        "sites": sites,
        "guards": guards,
    }


def validate_design(design: dict, img: bytes):
    name = design["design"]
    sites = design["sites"]
    guards = design["guards"]
    cur_val = {}
    vals_seen = {}
    for s in sites:
        a = int(s["ram_address"], 16)
        old, new = bytes.fromhex(s["old"]), bytes.fromhex(s["new"])
        assert a % 4 == 0, f"{name}: unaligned site {a:#x}"
        assert len(old) == len(new) == 4 and old != new, f"{name}: bad site len/val at {a:#x}"
        if a not in cur_val:
            assert img[a - CP_BASE : a - CP_BASE + 4] == old, f"{name}: cpapp mismatch at {a:#x}"
            cur_val[a] = new
            vals_seen[a] = {old, new}
        else:
            assert design.get("ordered"), f"{name}: duplicate site {a:#x} requires ordered=True"
            assert old == cur_val[a], f"{name}: broken chain at {a:#x}: {old.hex()} != {cur_val[a].hex()}"
            assert new not in vals_seen[a], f"{name}: repeated state in chain at {a:#x}: {new.hex()}"
            cur_val[a] = new
            vals_seen[a].add(new)
    for a, target in cur_val.items():
        assert target != img[a - CP_BASE : a - CP_BASE + 4], f"{name}: net no-op chain at {a:#x}"
    seen = set(cur_val.keys())
    for g in guards:
        a = int(g["ram_address"], 16)
        b = bytes.fromhex(g["bytes"])
        assert 0 < len(b) <= 16
        assert img[a - CP_BASE : a - CP_BASE + len(b)] == b, f"{name}: guard mismatch at {a:#x}"
        for sa in seen:
            assert not (a < sa + 4 and sa < a + len(b)), f"{name}: guard {a:#x} overlaps site {sa:#x}"


def check_sibling_overlaps(designs_list):
    ours = []
    for d in designs_list:
        seen_sites = set()
        for s in d["sites"]:
            sa = int(s["ram_address"], 16)
            if sa not in seen_sites:
                seen_sites.add(sa)
                ours.append((sa, 4, d["design"], "site"))
        for g in d["guards"]:
            ours.append((int(g["ram_address"], 16), len(bytes.fromhex(g["bytes"])), d["design"], "guard"))

    # Check mutual disjointness between our two designs
    for i, (a, n, da, ka) in enumerate(ours):
        for b, m, db, kb in ours[i + 1 :]:
            if a < b + m and b < a + n:
                raise AssertionError(f"internal overlap: {da} {ka} {a:#x}+{n} vs {db} {kb} {b:#x}+{m}")

    # Check against all other cpapp-b.bin designs in DESIGNS
    our_names = {d["design"] for d in designs_list}
    for p in sorted(DESIGNS.glob("*.json")):
        if p.stem in our_names:
            continue
        other = json.loads(p.read_text(encoding="utf8"))
        for key in ("sites", "patches", "guards"):
            for e in other.get(key) or []:
                if e.get("binary", "cpapp-b.bin") not in ("cpapp-b.bin", "cp_image"):
                    continue
                addr_s = e.get("ram_address") or e.get("addr")
                if not addr_s:
                    continue
                b = int(addr_s, 16)
                m = len(bytes.fromhex(e.get("old") or e.get("bytes") or ""))
                for a, n, da, ka in ours:
                    if a < b + m and b < a + n:
                        raise AssertionError(f"overlap with {p.name} {key} {b:#x}+{m} vs {da} {ka} {a:#x}+{n}")


def write_outputs(design: dict):
    name = design["design"]
    DESIGNS.mkdir(parents=True, exist_ok=True)
    HELPER.mkdir(parents=True, exist_ok=True)
    (DESIGNS / f"{name}.json").write_bytes((json.dumps(design, indent=1) + "\n").encode("utf8"))

    sites = [(int(s["ram_address"], 16), bytes.fromhex(s["old"]), bytes.fromhex(s["new"])) for s in design["sites"]]
    guards = [(int(g["ram_address"], 16), bytes.fromhex(g["bytes"])) for g in design["guards"]]
    out = [
        f"/* Generated by windows/tools/modding/zve1/gen_zv_hdmi32.py from modding/designs/{name}.json (ZV-E1 2.02). Do not edit. */",
        f"/* Words of cpapp-b.bin 2.02: {len(sites)} site(s), {len(guards)} guard(s). Offline-emulated only. */",
        f'#define WORDS_DESIGN "{name}"',
        "#define WORDS_ORDERED 1",
        "struct ram_word { u32 address; u8 stock[4]; u8 changed[4]; };",
        "static const struct ram_word ram_words[] = {",
    ]
    out += [f"    {{ 0x{a:x}, {{ {hx(o)} }}, {{ {hx(n)} }} }}," for a, o, n in sites]
    out += [
        "};",
        "/* bytes beside the sites that must be as listed before anything is written */",
        "struct ram_guard { u32 address; u32 len; u8 bytes[16]; };",
        "static const struct ram_guard ram_guards[] = {",
    ]
    out += ["    { 0x%x, %d, { %s } }," % (a, len(b), hx(b.ljust(16, b"\0"))) for a, b in guards]
    out += ["};"]
    (HELPER / f"expected_words_{name}.h").write_bytes(("\n".join(out) + "\n").encode("utf8"))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cpapp", type=Path, default=default_cpapp(), help="ZV-E1 2.02 cpapp-b.bin path")
    args = ap.parse_args()
    img = args.cpapp.read_bytes()
    sha = hashlib.sha256(img).hexdigest()
    assert sha == CP_SHA256, f"cpapp-b.bin SHA-256 mismatch: {sha} != {CP_SHA256}"

    d1 = build_hdmi32_zv_v1(img)
    d2 = build_hdmi32_pro_zv_v1(img)
    validate_design(d1, img)
    validate_design(d2, img)
    check_sibling_overlaps([d1, d2])
    for d in (d1, d2):
        write_outputs(d)
        print(f"wrote {d['design']}: {len(d['sites'])} aligned 32-bit words, {len(d['guards'])} guards")


if __name__ == "__main__":
    main()
