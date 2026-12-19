# lensaf_zv_v1 — Third-Party E-Mount Lens Filter Bypass (ZV-E1 2.02)

> **Status: OFFLINE-EMULATED ONLY — not yet tested on physical hardware.**

Optional, strictly RAM-only coprocessor patch (`readcheck.c` LEVEL 16 apply / LEVEL 17 put back) that makes `cp_Mount_IsModelIdFiltered` always return `0` in volatile DMA RAM. Zero flash writes; cleared on battery pull / cold boot.

Reference: `xcsilent/a7iv-video-extensions` commit `ad4f4d63` (`feature=lens-af`).
Background: `Erlla/sony-a7m4-custom-firmware` (`methods/05-third-party-lens-af/`).

## Verified site (`cpapp-b.bin`, load base `0x108000`)

| Field | Value |
|---|---|
| Firmware | `ZV-E1` `2.02` |
| `cpapp-b.bin` SHA-256 | `8e1ee4c48ee1c94c9edd6fe71f6633b7ba689d71ca4998feb1a421bf7b49de2a` |
| Classifier VA (`UpdateModelIdFilter`) | `0xa7adfc` (2 callers) |
| Getter VA (`IsModelIdFiltered`) | `0xa7ae3e` (12 callers) |
| Filter flag VA | `0x1a59d0a` |
| Config byte VA | `0x11d7317` |
| Aligned 4-byte DMA site | `0xa7ae44` (file offset `0x972e44`, mode `ldrb_at_plus6`) |
| Stock / Patched hex | `a5100078` -> `a5100020` |

## Built helpers

| Level | File | Size | SHA-256 |
|---|---|---:|---|
| 16 (apply) | `windows/tools/camera_tests/CT6_memory_read_check/helper_zv/libJit_zv_level16_lensaf_zv_v1.so` | 16576 | `9fe23cb382afa9e6d1f8e6bf6bb34b655c84c400f437d4780569f8906e8c3e27` |
| 17 (put back) | `windows/tools/camera_tests/CT6_memory_read_check/helper_zv/libJit_zv_level17_lensaf_zv_v1.so` | 16576 | `1fb1b45d33671aca72d74cd3212ca4b695af233bce9ec2df25d6b98f8ad2f707` |

## Scope and safety

- Single atomic 4-byte aligned DMA write, strictly within one 64-byte cache line.
- Non-overlapping bracketing guards verify exact firmware bytes before any write.
- Classifier (`UpdateModelIdFilter`) is untouched and continues recording the raw `model_id >= 0xC000 && (model_id & 0xFFF) != 0xFFF` classification in RAM.
- This bypasses Mechanism 1 (the numeric lens-ID compatibility filter) only. It does not remove separate category/capability/profile-based AF range gates.
- No physical AF speed, tracking, or burst claims are made until tested on real hardware.
