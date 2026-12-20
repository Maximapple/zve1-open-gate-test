# ZV-E1 2.02 ARRI LogC4/AWG4 & RED Log3G10/RWG Curves (`arri_zv_v1` / `red_zv_v1`)

> **Status: OFFLINE-EMULATED ONLY — not yet tested on physical hardware. ZV-E1 `2.02` only.**

Replaces S-Log3 gamma curves (and optionally S-Gamut3.Cine Table A) with either:

- **ARRI**: LogC4 (+ optional AWG4 Table A)
- **RED**: Log3G10 v3 (+ optional RWG Table A)

## Flash-Persistence Safety Warning — Backup Block `0x02a4000d` (Table A)

> **Table A (`0x16f1094`, 39 words / 156 B) resides past `cpapp-b.bin` EOF (`0x120e5a0`) inside coprocessor backup block `0x02a4000d` RAM**, mirrored verbatim from `CX89400_ALLLANG.bin+0x1bfb24`. Because `0x02a4000d` is backup-block RAM, **do not assume Table A is discarded automatically on every shutdown**: if the camera flushes backup RAM before power-off, the modified gamut matrix could persist.

Because of this hazard, this kit splits each look into **two separate pinned pairs**:

| Command | Steps | Target | Space | Safety |
|---|---|---|---|---|
| `arri` / `arri-putback` (default) | `a46` / `a47` | 7 gamma curve records (903 words, `0xde926c..0xdea1f0`) | `cpapp-b.bin` | Strictly volatile RAM; zero backup-block writes |
| `arri --include-gamut` / `arri-putback --include-gamut` | `a46, a56` / `a57, a47` | Gamma + **Table A** (39 words, `0x16f1094`) | `cpapp-b.bin` + **`0x02a4000d` backup RAM** | **OPT-IN HAZARD: put back before powering off** |
| `red` / `red-putback` (default) | `r46` / `r47` | 7 gamma curve records (903 words, `0xde926c..0xdea1f0`) | `cpapp-b.bin` | Strictly volatile RAM; zero backup-block writes |
| `red --include-gamut` / `red-putback --include-gamut` | `r46, r56` / `r57, r47` | Gamma + **Table A** (39 words, `0x16f1094`) | `cpapp-b.bin` + **`0x02a4000d` backup RAM** | **OPT-IN HAZARD: put back before powering off** |

## Verify

```sh
ZVE1_FW_ROOT=/path/to/zve1_202 pytest tests/test_arrired_zv.py -q
```

Credit: based on `@zayday2255`'s camera-verified ARRI/RED curve steps (`fx2-open-gate-test#34`).
