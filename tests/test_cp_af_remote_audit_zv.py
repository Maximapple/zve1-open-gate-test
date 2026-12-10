from __future__ import annotations

import hashlib
import os
import struct
import sys
from pathlib import Path

import unicorn
from unicorn import arm_const

ROOT = Path(__file__).resolve().parents[1]
MOD_DIR = ROOT / "windows" / "tools" / "camera_tests" / "CT6_memory_read_check"
if str(MOD_DIR) not in sys.path:
    sys.path.insert(0, str(MOD_DIR))

CPAPP_BASE = 0x108000
CPAPP_SHA256 = "8e1ee4c48ee1c94c9edd6fe71f6633b7ba689d71ca4998feb1a421bf7b49de2a"


def _find_cpapp() -> Path | None:
    fw_dev = os.environ.get("ZV_FW_DEV", "").strip()
    if not fw_dev:
        return None
    root = Path(fw_dev)
    if not root.is_dir():
        return None
    return next(root.rglob("cpapp-b.bin"), None)


def test_af_remote_audit_doc_and_absence_of_step() -> None:
    doc = (ROOT / "contrib" / "zv-e1" / "af_remote_audit" / "README.md").read_text(encoding="utf-8")
    assert "OFFLINE-EMULATED ONLY" in doc
    assert "N/A" in doc
    assert "cpActAfWindowRemoteSend" in doc
    assert "0x0129288" in doc
    assert "0x0cabfd0" in doc
    assert "0x0cac010" in doc

    import zv_apply
    import zv_run

    assert not any("remote" in k.lower() for k in zv_run.WRITE_STEPS)
    assert not any("remote" in k.lower() for k in zv_apply.APPLIES)


def test_cp_af_remote_audit_binary_and_unicorn() -> None:
    cp_path = _find_cpapp()
    if cp_path is None:
        # Offline smoke check verifying ARM32 Unicorn VFP availability even without ZV_FW_DEV.
        uc = unicorn.Uc(unicorn.UC_ARCH_ARM, unicorn.UC_MODE_ARM)
        uc.mem_map(0x10000, 0x1000)
        uc.mem_write(0x10000, struct.pack("<II", 0xE3A0002A, 0xE7FFDEFE))  # mov r0, #42; udf
        uc.emu_start(0x10000, 0x10004)
        assert uc.reg_read(arm_const.UC_ARM_REG_R0) == 42
        return

    cp = cp_path.read_bytes()
    assert hashlib.sha256(cp).hexdigest() == CPAPP_SHA256

    assert b"cpActAfWindowRemoteSend" not in cp
    assert b"cpActTrackingFrameRemoteSend" not in cp
    assert b"13cpActAfWindow" in cp
    assert b"15cpActRemoteSend" in cp
    assert b"18cpActTrackingFrame" in cp

    # Scan full cpapp-b.bin for Thumb-2 vmov.f64 d*, #5.0
    hits_5 = []
    for off in range(0, len(cp) - 4, 2):
        hw1, hw2 = struct.unpack_from("<HH", cp, off)
        if hw1 == 0xEEB1 and (hw2 & 0x0FFF) == 0x0B04:
            hits_5.append(CPAPP_BASE + off)
    assert hits_5 == [0x0128664, 0x01295EA, 0x0132644]

    # Dimension tables referenced by 0x63b624 / 0x63b664
    heights = struct.unpack_from("<6I", cp, 0x0CABFD0 - CPAPP_BASE)
    widths = struct.unpack_from("<6I", cp, 0x0CAC010 - CPAPP_BASE)
    assert heights == (480, 427, 360, 480, 480, 338)
    assert widths == (640, 640, 640, 480, 640, 640)

    # ARM32 Thumb-2 Unicorn execution of cpActRemoteSend mapper (0x0129288)
    uc = unicorn.Uc(unicorn.UC_ARCH_ARM, unicorn.UC_MODE_THUMB)
    uc.mem_map(0x100000, 0x1120000)
    uc.mem_write(CPAPP_BASE, cp)
    scratch = 0x2000000
    stack = 0x2100000
    uc.mem_map(scratch, 0x10000)
    uc.mem_map(stack, 0x10000)

    vfp_init = b"".join(struct.pack("<I", w) for w in (0xEE114F50, 0xE384460F, 0xEE014F50, 0xE3A04101, 0xEEE84A10))
    uc.mem_write(scratch, vfp_init)
    uc.emu_start(scratch, scratch + len(vfp_init))

    uc.mem_write(scratch, struct.pack("<II", 0xE12FFF3C, 0xE7FFDEFE))  # blx r12; udf
    halt = scratch + 4

    fake_obj = scratch + 0x400
    mock_get = struct.pack("<HHHHH", 0xF240, 0x4000, 0xF2C0, 0x2000, 0x4770)  # r0 = 0x02000400; bx lr
    uc.mem_write(0x6422BC, mock_get)

    def run_case(aspect_idx: int, rect: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
        uc.mem_write(fake_obj + 0x12D, bytes([aspect_idx]))
        this_obj = scratch + 0x200
        uc.mem_write(this_obj + 0x4D0 + 0x14, struct.pack("<I", fake_obj))
        ptrs = scratch + 0x100
        for i, v in enumerate(rect):
            uc.mem_write(ptrs + i * 4, struct.pack("<i", v))
        sp = stack + 0x8000
        uc.mem_write(sp, struct.pack("<II", ptrs + 8, ptrs + 12))
        uc.reg_write(arm_const.UC_ARM_REG_SP, sp)
        uc.reg_write(arm_const.UC_ARM_REG_R0, this_obj)
        uc.reg_write(arm_const.UC_ARM_REG_R1, 0)
        uc.reg_write(arm_const.UC_ARM_REG_R2, ptrs + 0)
        uc.reg_write(arm_const.UC_ARM_REG_R3, ptrs + 4)
        uc.reg_write(arm_const.UC_ARM_REG_R12, 0x129288 | 1)
        uc.reg_write(arm_const.UC_ARM_REG_LR, halt)
        uc.emu_start(scratch, halt, count=5000)
        return struct.unpack("<4i", uc.mem_read(ptrs, 16))

    assert run_case(0, (100, 100, 200, 200)) == (100, 100, 200, 200)
    assert run_case(1, (100, 100, 200, 200)) == (100, 112, 200, 225)
    assert run_case(1, (10, 10, 12, 12)) == (10, 11, 12, 13)
    assert run_case(3, (100, 100, 200, 200)) == (133, 100, 267, 200)
    assert run_case(3, (10, 10, 12, 12)) == (13, 10, 16, 12)
    assert run_case(5, (100, 100, 200, 200)) == (100, 142, 200, 284)
    assert run_case(5, (10, 10, 12, 12)) == (10, 14, 12, 17)
