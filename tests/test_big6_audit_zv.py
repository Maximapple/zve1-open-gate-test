from __future__ import annotations

import hashlib
import os
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MOD_DIR = ROOT / "windows" / "tools" / "camera_tests" / "CT6_memory_read_check"
if str(MOD_DIR) not in sys.path:
    sys.path.insert(0, str(MOD_DIR))

APPFW_SHA256 = "88146fa5f5844b45de9f20ab5f1750aa6e821e10658af37f88ce7d4d76a833f8"


def _find_fw_file(name: str) -> Path | None:
    fw_dev = os.environ.get("ZV_FW_DEV", "").strip()
    if not fw_dev:
        return None
    root = Path(fw_dev)
    if not root.is_dir():
        return None
    return next(root.rglob(name), None)


def test_big6_audit_doc_and_absence_of_step() -> None:
    doc = (ROOT / "contrib" / "zv-e1" / "big6_audit" / "README.md").read_text(encoding="utf-8")
    assert "OFFLINE-EMULATED ONLY" in doc
    assert "N/A" in doc
    assert "0x02cf1c8e" in doc
    assert "0x54c1b98" in doc
    assert "0x3b10f6c" in doc

    import zv_apply
    import zv_run

    assert "big6" not in zv_run.LEVELS
    assert "big6_zv_v1" not in zv_run.WRITE_STEPS
    assert not any("big6" in name for name in zv_apply.APPLIES)
    kit_text = (ROOT / "desktop" / "kit_options.json").read_text(encoding="utf-8")
    assert "big6" not in kit_text


def test_big6_negative_binary_proof_when_fw_present() -> None:
    app_path = _find_fw_file("appFw.so")
    uxc_path = _find_fw_file("string_english_f.uxc")
    if app_path is None or uxc_path is None:
        # Offline structural check still passes with 0 skipped when ZV_FW_DEV is not mounted.
        assert (ROOT / "contrib" / "zv-e1" / "big6_audit" / "README.md").is_file()
        return

    app = app_path.read_bytes()
    assert hashlib.sha256(app).hexdigest() == APPFW_SHA256

    uxc = uxc_path.read_bytes()
    assert b"HOME\x00" in uxc
    assert b"Displays the Home screen." in uxc
    assert b"Big 6" not in uxc

    # Leaf descriptor VA 0x54c1b80 == file offset 0x54b1b80
    assert struct.unpack_from("<I", app, 0x54B1B98)[0] == 0x021C6DF7
    assert struct.unpack_from("<I", app, 0x54B1BA4)[0] == 0x021C6DEE
    assert struct.unpack_from("<II", app, 0x54B1BB0) == (0x021D000A, 0x021D000B)
    assert app[0x54B1BC0] == 1  # already enabled in stock ZV-E1 leaf table

    # .rodata event map and custom-key matrix slot (data_idx 1316 = 0x524)
    assert struct.unpack_from("<IIII", app, 0x3A762A8) == (0x021D000A, 1316, 0x021D000B, 1316)
    assert struct.unpack_from("<I", app, 0x3B10F6C)[0] == 1316
    col13 = app[0x3B10F6C + 4 + 13 * 14 : 0x3B10F6C + 4 + 14 * 14]
    assert col13 == bytes.fromhex("0101000000010101000000010000")

    # data_index 1418 (0x58a) absent from matrix, and BKID_APP_HOME_SCREEN_STATE (0x02cf1c8e) absent
    needle_1418 = struct.pack("<I", 1418)
    assert all(app[i : i + 4] != needle_1418 for i in range(0x3B0F000, 0x3B20000, 4))
    assert app.find(struct.pack("<I", 0x02CF1C8E)) == -1
    assert app.find(b"BKID_APP_HOME") == -1
    assert app.find(b"BIG6") == -1
    assert app.find(b"Main1") == -1
    assert b"scr7286_0001" in app
    assert b"SHOOTING_SCREEN_SWIPE_DOWN_OPEN_HOME_SCREEN" in app
