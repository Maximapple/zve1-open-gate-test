"""ZV-E1 2.02 (zve1_202) clean-room generator for in-place `desqueeze_af_zv_v1` (d43..d49):

  - d43 (check, RO):  read-only verification of all 4 guards, 2 commit words, and 84 body words (0 writes)
  - d44 / d45 (gate): atomic 2-word bypass gates (0x128628 -> b.w 0x128700, 0x1295b4 -> b.w 0x129686)
  - d46 / d47 (body): 84 in-place Thumb-2/VFP words (0x12862c..0x1286e8 in cpActAfWindow + 0x1295b8..0x12964c
                      in cpActTrackingFrame), gated on 0x128628 & 0x1295b4 holding the bypass gate words
  - d48 / d49 (commit): atomic 2-word commit (0x128628 -> b.w 0x12862c, 0x1295b4 -> b.w 0x1295b8)

Why in-place (zero .text-tail bytes):
  - ZV-E1 2.02 cpapp-b.bin startup MMU (0x108398..0x108780, table 0x12812c) maps .text [0x128000..0xc10000)
    as RWX (XN=0) and .rodata [0xc10000..0x1097000) as RO (XN=1, Execute-Never).
  - The .text-tail zero region [0xc0fc98..0xc10000) (872 B) is shared across hdmi32_pro (0xc0fca8..0xc0fd70),
    hfr-fallback (0xc0fd70..0xc0fe90), and ddxbase (0xc0ff30..0xc0ffec).
  - Relocating desqueeze_af_zv_v1 strictly in-place inside cpActAfWindow & cpActTrackingFrame uses 0 tail bytes.
  - anamorphic_17_18x_zv_v1 (>= 216 B even after tightening) does not fit in the remaining 136 B tail window
    (0xc0fea0..0xc0ff28, <= 128 B with guard) and is omitted rather than colliding or executing from XN=1 .rodata.

Status: OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE.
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

# In-place sites inside executable .text (XN=0, 0 .text-tail bytes)
AF_GATE_VA = 0x00128628    # stock: b0ee423b (vmov.f64 d3, d2)
AF_BODY_VA = 0x0012862C    # 212 B available up to 0x128700
AF_BODY_LIMIT = 0x00128700 # stock: 0120 (movs r0, #1)
AF_EXIT_VA = 0x00128702    # stock: 06b0 (add sp, #0x18)

TRK_GATE_VA = 0x001295B4   # stock: 0138 0728 (subs r0, #1; cmp r0, #7)
TRK_BODY_VA = 0x001295B8   # 204 B aligned available up to 0x129684
TRK_BODY_LIMIT = 0x00129684
TRK_RET_TRUE = 0x00129686  # stock: 0125 (movs r5, #1)
TRK_EXIT_VA = 0x00129688   # stock: 2846 (mov r0, r5)

G_INPLACE = [
    0x00128618,  # 16 B before 0x128628
    0x00128700,  # 16 B after AF body (0x12862c..0x128700)
    0x001295A4,  # 16 B before 0x1295b4
    0x00129686,  # 16 B after TRK body (0x1295b8..0x129686)
]

TBL_DSQ_MAP = 0x00CAB860   # [2, 1, 0, 3, 0, 3, 0, 4]
TBL_AF_RECTS = 0x00E9B3E0
TBL_TRK_RECTS = 0x00E9B458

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


def encode_thumb2_b_w(src: int, dst: int) -> bytes:
    """Encode 32-bit Thumb-2 unconditional B.W from src to dst (even Thumb destination address)."""
    assert src % 2 == 0 and dst % 2 == 0
    off = dst - (src + 4)
    assert -(1 << 24) <= off < (1 << 24), f"B.W offset out of range: {off:#x}"
    imm = off & 0x1FFFFFF
    s = (imm >> 24) & 1
    i1 = (imm >> 23) & 1
    i2 = (imm >> 22) & 1
    j1 = (i1 ^ 1) ^ s
    j2 = (i2 ^ 1) ^ s
    imm10 = (imm >> 12) & 0x3FF
    imm11 = (imm >> 1) & 0x7FF
    hw1 = 0xF000 | (s << 10) | imm10
    hw2 = 0x9000 | (j1 << 13) | (j2 << 11) | imm11
    return struct.pack("<HH", hw1, hw2)


def assemble_thumb2_dual(zig_cc, asm_src: str, af_base: int, trk_base: int, syms: dict) -> tuple:
    """Assemble code split across .sec_af (af_base) and .sec_trk (trk_base) with VFPv3-D16."""
    with tempfile.TemporaryDirectory() as td:
        td_p = Path(td)
        s_path = td_p / "patch.S"
        ld_path = td_p / "patch.ld"
        elf_path = td_p / "patch.elf"
        s_path.write_text(asm_src, encoding="ascii")
        ld_lines = [f"{k} = {v:#x};" for k, v in syms.items()]
        ld_lines.extend([
            "SECTIONS {",
            f"  . = {af_base:#x};",
            "  .sec_af : { *(.sec_af*) }",
            f"  . = {trk_base:#x};",
            "  .sec_trk : { *(.sec_trk*) }",
            "}",
        ])
        ld_path.write_text("\n".join(ld_lines) + "\n", encoding="ascii")
        subprocess.run(
            zig_cc
            + [
                "-target", "arm-linux-gnueabihf",
                "-mthumb",
                "-mcpu=cortex_r7",
                "-mfpu=vfpv3-d16",
                "-nostdlib",
                f"-Wl,-T,{ld_path}",
                "-Wl,-e,0",
                str(s_path),
                "-o", str(elf_path),
            ],
            check=True,
            capture_output=True,
        )
        elf = elf_path.read_bytes()

    e_shoff = struct.unpack_from("<I", elf, 32)[0]
    e_shentsize, e_shnum, e_shstrndx = struct.unpack_from("<HHH", elf, 46)
    shdrs = [struct.unpack_from("<10I", elf, e_shoff + i * e_shentsize) for i in range(e_shnum)]
    shstr_off = shdrs[e_shstrndx][4]

    def get_name(table_off: int, idx: int) -> str:
        start = table_off + idx
        assert 0 <= start < len(elf)
        end = elf.find(b"\x00", start, min(len(elf), start + 256))
        assert end >= 0, f"unterminated string at {start:#x}"
        return elf[start:end].decode("ascii", "ignore")

    sec_af, sec_trk, symtab, strtab_off = None, None, None, None
    for sh in shdrs:
        name = get_name(shstr_off, sh[0])
        if name == ".sec_af":
            assert sh[3] == af_base, f".sec_af addr {sh[3]:#x} != {af_base:#x}"
            sec_af = elf[sh[4] : sh[4] + sh[5]]
        elif name == ".sec_trk":
            assert sh[3] == trk_base, f".sec_trk addr {sh[3]:#x} != {trk_base:#x}"
            sec_trk = elf[sh[4] : sh[4] + sh[5]]
        elif sh[1] == 2:
            symtab = sh
        elif name == ".strtab":
            strtab_off = sh[4]
    assert sec_af is not None and sec_trk is not None and symtab is not None and strtab_off is not None
    sym_map = {}
    for off in range(0, symtab[5], symtab[9]):
        st_name, st_value = struct.unpack_from("<II", elf, symtab[4] + off)
        if st_name:
            sym_map[get_name(strtab_off, st_name)] = st_value
    return sec_af, sec_trk, sym_map


def check_appfw_bkid_readonly(appfw: bytes) -> dict:
    """Clean-room read-only verification of BKID 0x02cf1744 in ZV-E1 2.02 appFw.so."""
    assert sha256_bytes(appfw) == APPFW_SHA256, "appFw.so SHA-256 mismatch"
    assert struct.unpack_from("<4I", appfw, 0x45D5D80) == (BKID_DSQ, 0, DSQ_SETTING_ID, 1)
    assert struct.unpack_from("<4I", appfw, 0x45FC318) == (BKID_DSQ, 0, DSQ_SETTING_ID, 1)
    assert struct.unpack_from("<4I", appfw, 0x4610978) == (BKID_DSQ, 0, DSQ_SETTING_ID, 1)
    assert struct.unpack_from("<4I", appfw, 0x50D1988) == (DSQ_SETTING_ID, 0, 3, BKID_DSQ)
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


def build_desqueeze_af_steps(cp: bytes, zig_cc) -> dict:
    """Assemble and build the 3 atomic in-place steps (gate -> body -> commit) + read-only check table."""
    assert [struct.unpack_from("<I", read_cp(cp, TBL_DSQ_MAP + 4 * i, 4))[0] for i in range(8)] == [2, 1, 0, 3, 0, 3, 0, 4]
    assert struct.unpack("<d", read_cp(cp, 0x128710, 8))[0] == 480.0
    assert struct.unpack("<d", read_cp(cp, 0x128718, 8))[0] == 640.0
    assert struct.unpack("<d", read_cp(cp, 0x129698, 8))[0] == 480.0
    assert struct.unpack("<d", read_cp(cp, 0x1296A0, 8))[0] == 640.0

    af_stock_gate = read_cp(cp, AF_GATE_VA, 4)
    trk_stock_gate = read_cp(cp, TRK_GATE_VA, 4)
    assert af_stock_gate == bytes.fromhex("b0ee423b"), af_stock_gate.hex()
    assert trk_stock_gate == bytes.fromhex("01380728"), trk_stock_gate.hex()
    assert read_cp(cp, AF_BODY_LIMIT, 2) == bytes.fromhex("0120")    # movs r0, #1
    assert read_cp(cp, AF_EXIT_VA, 2) == bytes.fromhex("06b0")       # add sp, #0x18
    assert read_cp(cp, TRK_RET_TRUE, 2) == bytes.fromhex("0125")     # movs r5, #1
    assert read_cp(cp, TRK_EXIT_VA, 2) == bytes.fromhex("2846")      # mov r0, r5

    asm = f"""
.syntax unified
.thumb
.fpu vfpv3-d16

.section .sec_af, "ax", %progbits
/* 0x12862c: r0 = panel_idx, r1 = dsq - 1, d0 = 640.0, d1 = w/scr_w, d2 = (640/scr_w)*x, d8 = scr_h, d9 = h, d10 = y */
.global d_hook_af
.thumb_func
d_hook_af:
    mov r6, r0
    movw r2, #{TBL_AF_RECTS & 0xffff:#x}
    movt r2, #{TBL_AF_RECTS >> 16:#x}
    vmul.f64 d1, d1, d0
    vmov.f64 d0, d2
    vmov.f64 d2, d10
    vmov.f64 d3, d9
    bl d_check_common_m1
    b af_exit

/* d_check_common_m1(r6=panel_idx, r1=dsq-1, r2=table, d0=scaled_x, d1=scaled_w, d2=y, d3=h, d8=scr_h) -> r0 in {{0,1}} */
.global d_check_common_m1
.thumb_func
d_check_common_m1:
    movw r3, #480
    vmov s14, r3
    vcvt.f64.s32 d7, s14
    vdiv.f64 d7, d7, d8
    vmul.f64 d2, d7, d2
    vmul.f64 d3, d7, d3
    cmp r1, #7
    bhi 1f
    movw r3, #{TBL_DSQ_MAP & 0xffff:#x}
    movt r3, #{TBL_DSQ_MAP >> 16:#x}
    ldr r1, [r3, r1, lsl #2]
    b 2f
1:
    movs r1, #0
2:
    add.w r0, r6, r6, lsl #2
    add.w r0, r2, r0, lsl #3
    add.w r0, r0, r1, lsl #3

    vcvtr.s32.f64 s0, d0
    vcvtr.s32.f64 s2, d2
    vcvtr.s32.f64 s4, d1
    vcvtr.s32.f64 s6, d3
    vmov r1, s0                 /* x */
    vmov r2, s2                 /* y */
    vmov r3, s4                 /* w */
    vmov ip, s6                 /* h */

    cmp r6, #2
    beq.w check_hdmi

    /* EVF (0) / LCD (1): match expected x & w within +-5 (handles stock & horizontal de-squeeze 3:2..2.55:1) */
    ldrsh r4, [r0, #0]
    subs r4, r1, r4
    adds r4, r4, #5
    cmp r4, #10
    bhi.w check_2b

    ldrsh r4, [r0, #4]
    subs r4, r3, r4
    adds r4, r4, #5
    cmp r4, #10
    bhi.w check_2b

    cmn r2, #5
    blt 3f
    cmp ip, #160
    blt 3f
    add r4, r2, ip
    movw r5, #485
    cmp r4, r5
    bgt 3f
    movs r0, #1
    bx lr
3:
    movs r0, #0
    bx lr
.balign 4

.section .sec_trk, "ax", %progbits
/* 0x1295b8: r0 = dsq, r5 = panel_idx, d8 = scr_h, d9 = y, d10 = h, d11 = scaled_x, d13 = w/scr_w, d14 = 640.0 */
.global d_hook_trk
.thumb_func
d_hook_trk:
    mov r6, r5
    subs r1, r0, #1
    mov r0, r6
    movw r2, #{TBL_TRK_RECTS & 0xffff:#x}
    movt r2, #{TBL_TRK_RECTS >> 16:#x}
    vmov.f64 d0, d11
    vmul.f64 d1, d13, d14
    vmov.f64 d2, d9
    vmov.f64 d3, d10
    bl d_check_common_m1
    mov r5, r0
    b trk_exit

check_hdmi:
    cmn r1, #5
    blt ret_fail
    cmn r2, #5
    blt ret_fail
    cmp r3, #160
    blt ret_fail
    cmp ip, #160
    blt ret_fail
    add r4, r1, r3
    movw r5, #645
    cmp r4, r5
    bgt ret_fail
    add r4, r2, ip
    movw r5, #485
    cmp r4, r5
    ble ret_ok
    b ret_fail

check_2b:
    subs r4, r1, #60
    cmp r4, #60
    bhi ret_fail
    movw r5, #430
    subs r4, r3, r5
    cmp r4, #70
    bhi ret_fail
    add r4, r3, r1, lsl #1
    subw r4, r4, #632
    cmp r4, #16
    bhi ret_fail
    cmp r2, #100
    blt ret_fail
    cmp ip, #200
    blt ret_fail
    add r4, r2, ip
    movw r5, #380
    cmp r4, r5
    bgt ret_fail

ret_ok:
    movs r0, #1
    bx lr
ret_fail:
    movs r0, #0
    bx lr
.balign 4
"""
    sec_af, sec_trk, syms = assemble_thumb2_dual(
        zig_cc, asm, AF_BODY_VA, TRK_BODY_VA, {"af_exit": AF_EXIT_VA + 1, "trk_exit": TRK_EXIT_VA + 1}
    )
    assert len(sec_af) % 4 == 0 and AF_BODY_VA + len(sec_af) <= AF_BODY_LIMIT, (len(sec_af), hex(AF_BODY_VA + len(sec_af)))
    assert len(sec_trk) % 4 == 0 and TRK_BODY_VA + len(sec_trk) <= TRK_BODY_LIMIT, (len(sec_trk), hex(TRK_BODY_VA + len(sec_trk)))
    assert (syms["d_hook_af"] & ~1) == AF_BODY_VA
    assert (syms["d_hook_trk"] & ~1) == TRK_BODY_VA

    af_gate_word = encode_thumb2_b_w(AF_GATE_VA, AF_BODY_LIMIT)
    trk_gate_word = encode_thumb2_b_w(TRK_GATE_VA, TRK_RET_TRUE)
    af_commit_word = encode_thumb2_b_w(AF_GATE_VA, AF_BODY_VA)
    trk_commit_word = encode_thumb2_b_w(TRK_GATE_VA, TRK_BODY_VA)

    rows_gate = [
        (AF_GATE_VA, af_stock_gate, af_gate_word, "GATE cpActAfWindow: 0x128628 -> b.w 0x128700 (movs r0,#1)"),
        (TRK_GATE_VA, trk_stock_gate, trk_gate_word, "GATE cpActTrackingFrame: 0x1295b4 -> b.w 0x129686 (movs r5,#1)"),
    ]
    rows_body = []
    for off in range(0, len(sec_af), 4):
        a = AF_BODY_VA + off
        rows_body.append((a, read_cp(cp, a, 4), sec_af[off : off + 4], f"AF in-place body +{off:#x} @ {a:#x}"))
    for off in range(0, len(sec_trk), 4):
        a = TRK_BODY_VA + off
        rows_body.append((a, read_cp(cp, a, 4), sec_trk[off : off + 4], f"TRK in-place body +{off:#x} @ {a:#x}"))
    rows_commit = [
        (AF_GATE_VA, af_gate_word, af_commit_word, "COMMIT cpActAfWindow: 0x128628 -> b.w 0x12862c (d_hook_af)"),
        (TRK_GATE_VA, trk_gate_word, trk_commit_word, "COMMIT cpActTrackingFrame: 0x1295b4 -> b.w 0x1295b8 (d_hook_trk)"),
    ]
    rows_check = [
        (AF_GATE_VA, af_stock_gate, af_commit_word, "cpActAfWindow gate word (stock vs committed)"),
        (TRK_GATE_VA, trk_stock_gate, trk_commit_word, "cpActTrackingFrame gate word (stock vs committed)"),
        *rows_body,
    ]

    guards_stock = [(ga, read_cp(cp, ga, 16), f"16-byte invariant stock code guard @ {ga:#x}") for ga in G_INPLACE]
    # Body step additionally guards that both bypass gates are actively armed before rewriting body words
    guards_body = guards_stock + [
        (AF_GATE_VA, af_gate_word, "4-byte bypass gate guard @ 0x128628 (must be gated before body write/putback)"),
        (TRK_GATE_VA, trk_gate_word, "4-byte bypass gate guard @ 0x1295b4 (must be gated before body write/putback)"),
    ]

    mmu_proof = {
        "init_fn": "0x108398..0x108780",
        "table_va": "0x12812c",
        "text_rwx_xn0": ["0x128000", "0xc10000"],
        "rodata_ro_xn1": ["0xc10000", "0x1097000"],
        "tail_bytes_used": 0,
        "note": "Relocated from XN=1 .rodata 0xc43ed0 strictly in-place inside cpActAfWindow & cpActTrackingFrame (XN=0, 0 tail bytes).",
    }

    def mk_doc(design, title, rows, guards, extra_summary):
        return {
            "schema_version": 1,
            "design": design,
            "kind": "ram_words",
            "ordered": False,
            "build": "zve1_202",
            "version_txt": "32000_08.2025101101",
            "camera": "ZV-E1, firmware 2.02",
            "title": title,
            "status": "OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE",
            "persistent_writes": False,
            "artifact_sha256": {"cp_image": CPAPP_SHA256},
            "nvram_af_lock_note": f"BKID {BKID_DSQ:#010x} (setting {DSQ_SETTING_ID:#x}) is never written; zero NVRAM/flash writes.",
            "mmu_proof": mmu_proof,
            "sites": [
                {
                    "binary": "cp_image",
                    "file_off": f"{a - LOAD_BASE:#x}",
                    "ram_address": f"{a:#x}",
                    "old": o.hex(),
                    "new": n.hex(),
                    "note": note,
                }
                for a, o, n, note in rows
            ],
            "guards": [
                {
                    "binary": "cp_image",
                    "file_off": f"{ga - LOAD_BASE:#x}",
                    "ram_address": f"{ga:#x}",
                    "length": len(gb),
                    "bytes": gb.hex(),
                    "note": gnote,
                }
                for ga, gb, gnote in guards
            ],
            "summary": {
                "sites": len(rows),
                "bytes": len(rows) * 4,
                "guards": len(guards),
                "tail_bytes_used": 0,
                **extra_summary,
            },
        }

    docs = {
        "desqueeze_af_zv_gate_v1": mk_doc(
            "desqueeze_af_zv_gate_v1",
            "De-Squeeze AF/Tracking step 1 (d44/d45: atomic bypass gates at 0x128628 & 0x1295b4)",
            rows_gate,
            guards_stock,
            {"step_apply": "d44", "step_putback": "d45", "order": "Apply d44 -> d46 -> d48; put back d49 -> d47 -> d45."},
        ),
        "desqueeze_af_zv_body_v1": mk_doc(
            "desqueeze_af_zv_body_v1",
            "De-Squeeze AF/Tracking step 2 (d46/d47: in-place Thumb-2/VFP bodies, 0 .text-tail bytes)",
            rows_body,
            guards_body,
            {
                "step_apply": "d46",
                "step_putback": "d47",
                "af_body_range": [f"{AF_BODY_VA:#x}", f"{AF_BODY_VA + len(sec_af):#x}"],
                "trk_body_range": [f"{TRK_BODY_VA:#x}", f"{TRK_BODY_VA + len(sec_trk):#x}"],
                "order": "Apply AFTER d44 gate and BEFORE d48 commit; put back AFTER d49 commit and BEFORE d45 gate.",
            },
        ),
        "desqueeze_af_zv_commit_v1": mk_doc(
            "desqueeze_af_zv_commit_v1",
            "De-Squeeze AF/Tracking step 3 (d48/d49: atomic commit 0x128628 -> d_hook_af, 0x1295b4 -> d_hook_trk)",
            rows_commit,
            guards_stock,
            {"step_apply": "d48", "step_putback": "d49", "order": "Apply AFTER d44 + d46; put back FIRST before d47 + d45."},
        ),
    }
    return {
        "sec_af": sec_af,
        "sec_trk": sec_trk,
        "rows_gate": rows_gate,
        "rows_body": rows_body,
        "rows_commit": rows_commit,
        "rows_check": rows_check,
        "guards_stock": guards_stock,
        "guards_body": guards_body,
        "docs": docs,
    }


def emit_words_header(path: Path, design_name: str, rows: list, guards: list) -> None:
    hx = lambda b: ", ".join(f"0x{x:02x}" for x in b)
    for a, o, n, _ in rows:
        assert a % 4 == 0 and len(o) == 4 and len(n) == 4 and o != n
    for ga, gb, _ in guards:
        assert 0 < len(gb) <= 16
        assert not any(ga < a + 4 and a < ga + len(gb) for a, _, _, _ in rows), f"guard {ga:#x} overlaps site"
    assert len({a for a, _, _, _ in rows}) == len(rows), "duplicate word site"
    out = [
        f"/* Generated by windows/tools/modding/zve1/gen_zv_desqueeze_osd.py for {design_name} (ZV-E1 2.02). Do not edit. */",
        f"/* {len(rows)} 32-bit word site(s), {len(guards)} guard(s). Offline-emulated only; 0 .text-tail bytes. */",
        f'#define WORDS_DESIGN "{design_name}"',
        "struct ram_word { u32 address; u8 stock[4]; u8 changed[4]; };",
        "static const struct ram_word ram_words[] = {",
    ]
    out += [f"    {{ 0x{a:x}, {{ {hx(o)} }}, {{ {hx(n)} }} }},   /* {why} */" for a, o, n, why in rows]
    out += [
        "};",
        "struct ram_guard { u32 address; u32 len; u8 bytes[16]; };",
        "static const struct ram_guard ram_guards[] = {",
    ]
    pad16 = lambda gb: hx(gb.ljust(16, b"\x00"))
    out += [f"    {{ 0x{ga:x}, {len(gb)}, {{ {pad16(gb)} }} }}," for ga, gb, _ in guards]
    out += ["};"]
    path.write_bytes(("\n".join(out) + "\n").encode("utf8"))


def check_disjoint_repo(rows_all: list, guards_all: list) -> None:
    """Verify in-place sites & guards never touch .rodata >= 0xc10000, .text tail >= 0xc0fc98, or any sibling design."""
    ours = [(a, a + 4) for a, _, _, _ in rows_all] + [(ga, ga + len(gb)) for ga, gb, _ in guards_all]
    for sa, ea in ours:
        assert ea <= 0x00C0FC98, f"desqueeze_af_zv_v1 must stay out of .text tail & .rodata: [{sa:#x}..{ea:#x})"
    our_jsons = {"desqueeze_af_zv_gate_v1.json", "desqueeze_af_zv_body_v1.json", "desqueeze_af_zv_commit_v1.json"}
    for p in sorted(DESIGNS_DIR.glob("*.json")):
        if p.name in our_jsons:
            continue
        d = json.loads(p.read_text(encoding="utf8"))
        for key in ("patches", "sites", "guards"):
            for item in d.get(key) or []:
                if item.get("binary") not in (None, "cp_image", "cpapp-b.bin", "coprocessor"):
                    continue
                addr_s = item.get("ram_address") or item.get("address")
                if not addr_s:
                    continue
                sb = int(addr_s, 16)
                ln = item.get("length") or (len(item.get("bytes", item.get("old", ""))) // 2)
                eb = sb + ln
                for sa, ea in ours:
                    assert not (sa < eb and sb < ea), f"overlap with {p.name} ({key}) [{sb:#x}..{eb:#x}) vs [{sa:#x}..{ea:#x})"


def compile_steps(zig_cc, sencore: Path) -> dict:
    assert sencore.is_file(), f"libsencore.so not found at {sencore}"
    cflags = [
        "-target", "aarch64-linux-gnu", "-std=gnu11", "-O1", "-Wall", "-Wextra", "-Werror",
        "-fPIC", "-shared", "-nostdlib", "-ffreestanding", "-fno-stack-protector", "-fno-builtin",
        "-fno-asynchronous-unwind-tables", "-Wl,-soname,libJit.so", "-Wl,--no-undefined",
        "-Wl,-z,now", "-g0", "-s", "-Wl,-z,max-page-size=4096",
    ]
    builds = [
        ("d43", 43, "expected_words_desqueeze_af_zv_check_v1.h"),
        ("d44", 16, "expected_words_desqueeze_af_zv_gate_v1.h"),
        ("d45", 17, "expected_words_desqueeze_af_zv_gate_v1.h"),
        ("d46", 16, "expected_words_desqueeze_af_zv_body_v1.h"),
        ("d47", 17, "expected_words_desqueeze_af_zv_body_v1.h"),
        ("d48", 16, "expected_words_desqueeze_af_zv_commit_v1.h"),
        ("d49", 17, "expected_words_desqueeze_af_zv_commit_v1.h"),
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
    ap.add_argument("--compile", action="store_true", help="compile libJit_zv_d43..d49.so")
    args = ap.parse_args()

    if not args.cp:
        raise SystemExit("Pass --cp <path/to/cpapp-b.bin> or set ZVE1_CPAPP")
    cp = Path(args.cp).read_bytes()
    assert sha256_bytes(cp) == CPAPP_SHA256, "cpapp-b.bin SHA-256 mismatch"
    zig_cc = find_zig_cc()

    built_af = build_desqueeze_af_steps(cp, zig_cc)
    if args.appfw:
        appfw_info = check_appfw_bkid_readonly(Path(args.appfw).read_bytes())
        for d in built_af["docs"].values():
            d["nvram_af_lock_check"] = appfw_info

    all_rows = built_af["rows_gate"] + built_af["rows_body"] + built_af["rows_commit"]
    all_guards = built_af["guards_stock"]
    check_disjoint_repo(all_rows, all_guards)

    DESIGNS_DIR.mkdir(parents=True, exist_ok=True)
    for name, doc in built_af["docs"].items():
        (DESIGNS_DIR / f"{name}.json").write_bytes((json.dumps(doc, indent=1) + "\n").encode("utf8"))

    emit_words_header(HELPER_DIR / "expected_words_desqueeze_af_zv_check_v1.h", "desqueeze_af_zv_v1", built_af["rows_check"], built_af["guards_stock"])
    emit_words_header(HELPER_DIR / "expected_words_desqueeze_af_zv_gate_v1.h", "desqueeze_af_zv_gate_v1", built_af["rows_gate"], built_af["guards_stock"])
    emit_words_header(HELPER_DIR / "expected_words_desqueeze_af_zv_body_v1.h", "desqueeze_af_zv_body_v1", built_af["rows_body"], built_af["guards_body"])
    emit_words_header(HELPER_DIR / "expected_words_desqueeze_af_zv_commit_v1.h", "desqueeze_af_zv_commit_v1", built_af["rows_commit"], built_af["guards_stock"])

    print(
        f"desqueeze_af_zv_v1 (in-place, 0 tail B): "
        f"af={AF_BODY_VA:#x}..{AF_BODY_VA + len(built_af['sec_af']):#x} ({len(built_af['sec_af'])} B), "
        f"trk={TRK_BODY_VA:#x}..{TRK_BODY_VA + len(built_af['sec_trk']):#x} ({len(built_af['sec_trk'])} B), "
        f"gate=2, body={len(built_af['rows_body'])}, commit=2"
    )

    if args.compile:
        if not args.sencore:
            raise SystemExit("--compile requires --sencore <path/to/libsencore.so> or ZVE1_SENCORE")
        built = compile_steps(zig_cc, Path(args.sencore))
        for step, (name, sha, size) in built.items():
            print(f"{sha} {size} {name} ({step})")


if __name__ == "__main__":
    main()
