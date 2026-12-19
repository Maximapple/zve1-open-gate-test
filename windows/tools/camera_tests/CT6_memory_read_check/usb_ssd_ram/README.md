# RAM-Only USB-C 3.0 SSD Slot-1 Redirection (`ZV-E1 2.02`)

> **Status: OFFLINE-EMULATED ONLY — not yet tested on physical hardware.**

Clean, hardened, **100% RAM-only** port of USB-C 3.0 SuperSpeed Host + Slot-1 (`0x1000`) redirection to `/dev/sda` for Sony **ZV-E1 (Ver. 2.02)**, audited from `SonyHax/fx3-open-gate-research/usb-ssd-standalone/` and cross-checked against `ArcaneLantern/zve1-open-gate-test#19` (`mcmn_drv_scsi_open @ 0x3ef78`).

This is an ordinary USB RAM-only kit tool (not a start-up loader installed on flash). Pulling the battery reverts everything to factory stock.

## Single-Slot Safety & Hardening vs Upstream
- **No blind `/nondev/rm2` fallback:** ZV-E1 has a single SD slot, so this port targets `mid == 0x1000` strictly from live `InfraMediaConfig` (`mp_infraIns` @ `0x1c478`) and aborts without patching if `0x1000` is not found.
- **Zero `/dev/mem` RW mapping** and **zero `/proc/udm/*` writes**. Logs go to `/tmp_wbshd/usb_ssd_ram.log` (re-run over USB to fetch and clear).
- **Stock-only `ensure_stock_usb_kmods()`**: loads only the 7 allowlisted Sony `/usr/kmod/*.ko` modules if absent from `/proc/modules` (`lstat` regular-file + `<= 4 MB` check).
- **Strict old-value guards & ordering:** validates unique `devinfo` match, verifies `old_fn == mcmn_drv_rm_open` (or already `mcmn_drv_scsi_open`), preflights all 5 `mcmn_drv_scsi_open` words before any write, and reads back all 5 before flipping `devinfo[i].open`.
- **Exclusive `flock()` lockfile** in RAM (no substring `SIGKILL`).
- **Tally IPC disabled** on ZV-E1 (queue ID not independently verified on `2.02`).
- **`O_RDONLY` `/dev/sda` detection** (daemon performs zero writes to `/dev/sda`).
- **Hardened `ptrace` remote `ioctl` cleanup** (aligned `svc #0`, bounds-checked stack scratch, unconditional restore & detach).

## Limitations & Recovery
- **100% RAM-only:** zero flash writes (`/usr`, `/etc`, `/var`, `/setting`, `Backup.bin` untouched). Pulling the battery reverts everything to factory stock.
- **No suspend/hibernation re-arm:** power-switch suspend/resume may drop USB host mode.
- **Open hardware validation item:** live ZV-E1 2.02 USB-C PD VBUS source current & `MCFG` slot ID `0x1000` path have not yet been observed on physical hardware.

## Build & Offline Verification
```bash
python build_usb_ssd_ram.py
python run_usb_ssd_ram.py --selftest
python -m pytest test_usb_ssd_ram.py -v
```
