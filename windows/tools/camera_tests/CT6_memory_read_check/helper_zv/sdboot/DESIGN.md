# ZV-E1 (2.02) Start-up Loader Design (`zvboot_v1`)

> **STATUS: OFFLINE-EMULATED ONLY — NOT YET RUN ON RAM-ONLY OR PHYSICAL HARDWARE (REQUIRES §5.6 RAM-ONLY RUN + §5.7 EXPLICIT OWNER GO-AHEAD).**

This design implements the ZV-E1 firmware 2.02 start-up loader (`helper_zv/sdboot`) ported from the FX2 1.01 loader architecture (`fx2boot_v1`) and constrained strictly by `AGENTS.md` §§1–6.

## 1. Architecture and Allowed Operations (`AGENTS.md` §1 & §2)

1. **`zvboot_hook.so`** (`/etc/zvboot/zvboot_hook.so`, loaded via `/etc/ld.so.preload`):
   - Freestanding AArch64 shared object with zero `DT_NEEDED` and zero undefined symbols.
   - Reads `/sys/kernel/debug/suspend_stats` (`0` on cold boot or unreadable, `>= 1` on suspend-resume).
   - Atomically claims `/tmp_wbshd/zvboot.g<n>` via `openat(..., O_WRONLY | O_CREAT | O_EXCL, 0600)`. All non-winning programs return after 4 syscalls.
   - The winning process double-forks (`clone` twice), closes descriptors `0..1023`, opens `/dev/null` on `0/1/2`, calls `setsid()`, verifies every file in `/etc/zvboot` against the compiled-in SHA-256 manifest (`zvboot_manifest.h`), and execs `/etc/zvboot/zvboot_helper`.
   - Does **not** interpret `off`, counters, or the SD card (Rule E).

2. **`zvboot_helper`** (`/etc/zvboot/zvboot_helper`):
   - Freestanding **static** AArch64 ELF (`-static`, no `PT_INTERP`, no `PT_DYNAMIC`), so `/etc/ld.so.preload` is never loaded into it and cannot recurse.
   - Runs as a single helper process per boot, additionally guarded by atomic `O_CREAT | O_EXCL` on `/tmp_wbshd/zvboot.lock.<n>`. A second helper in the same boot triggers Rule C/D self-removal immediately before any step.
   - All permanent writes are strictly limited to:
     - Creating and deleting empty (0-byte) counter files `/etc/zvboot/nosd`, `/etc/zvboot/try1`, `/etc/zvboot/try2`.
     - Self-removal: `unlink("/etc/ld.so.preload")` **first** (with `fsync` of `/etc`), then deleting `/etc/zvboot/*` and `rmdir("/etc/zvboot")`.
   - All runtime logs, lock files, staged files, and step results go to `/tmp_wbshd/` (RAM disk).
   - Memory writes occur exclusively through pinned step libraries (`libJit_zv_*.so`) via `LD_PRELOAD` on `/bin/busybox true`, with `zvboot_cp.so` (`soname libsencore.so`) providing coprocessor transfers for steps that require `libsencore.so`.

## 2. Self-Removal and Counter Rules (`AGENTS.md` §3)

- **Counters are 0-byte empty files** (`/etc/zvboot/nosd`, `/etc/zvboot/try1`, `/etc/zvboot/try2`) created with `O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW` and verified with `lstat` (`S_IFREG`, `st_size == 0`) + 0-byte `read`.
- **Rule C (every doubt ends in removal):** before any SD wait or step runs, `ctr_check()` inspects `nosd`, `try1`, and `try2`. Any non-empty file, symlink, directory, unreadable/unwritable counter, or `try2` without `try1` triggers immediate `self_remove()`.
- **Rule B (two crashes in a row):**
  - Checked before Rule A / SD access. If both `try1` and `try2` exist, `self_remove()` runs immediately with zero steps.
  - Before the first step of a plan, `try1` (or `try2` if `try1` exists) is created.
  - Only after `im.elf` stays alive with the same single PID for 60 s (`12 * 5 s`) after the last step completes are `try2` and `try1` deleted.
- **Rule A (two cold boots in a row with no SD card):**
  - Polls up to 5 s for `/dev/mmcb1` or `/dev/mmcb`.
  - If absent on cold boot (`n == 0`): first no-card cold boot creates empty `/etc/zvboot/nosd` and exits stock; second consecutive no-card cold boot sees `nosd` and runs `self_remove()`.
  - If card is present on cold boot (`n == 0`, with or without `ZVE1BOOT.TXT`): `nosd` is deleted and the camera runs stock.
  - If absent on suspend-resume (`n >= 1`): runs encoder put-back (`run_off_putback`) if a previous plan wrote `zvboot.last_plan`, leaving the loader installed.

## 3. SD Card as Data Only (`AGENTS.md` §4)

- `zvboot_helper` never calls `mount`. It opens `/dev/mmcb1` (raw partition) or `/dev/mmcb` (MBR + partition 1) with `O_RDONLY | O_NOFOLLOW` and parses FAT16, FAT32, or exFAT root directory entries in user space for `ZVE1BOOT.TXT`.
- File size is capped at 256 bytes (`SD_FILE_CAP`), trimmed of ASCII whitespace, and matched strictly against the compiled-in `zvboot_plans[]` allowlist (`zvboot_plans.h`).
- Unrecognized, empty, missing, or oversized `ZVE1BOOT.TXT` behaves identically to an absent settings file: no plan is applied and the loader stays installed.

## 4. Offline Verification Gates (`AGENTS.md` §5.1–§5.5)

All offline gates run inside `emu/emu_zvboot.py`, `emu/emu_zvcp_diff.py`, and `emu/emu_zvread_out.py` using Unicorn AArch64 and the real ZV-E1 2.02 `/lib/ld-2.25.so`, `libc-2.25.so`, `/bin/busybox`, `startBTCore.sh`, `libosal_uipc.so`, `av-cam.bin`, `libmpr.so`, and `appFw.so`:

- **§5.1**: Exact SHA-256 verification of all 26 payload files and 56 kit steps (`W1`–`W26`, `W30`, `W40`–`W42`, `W50`–`W63`, `X60`–`X71`), staging, `W40` refusals/install, `W42`, `W58`/`W59`, `W41`, tampered payload rejection, truncated-hook hazard, warm-boot plans (`og2560`, `og2560pal`, `og2560si`, `og4224`, `og4224active`, `og4224r300`, `realrows`, `check`), `LD_DEBUG=files` shadowing, 3-lib put-back on `fail_cache`, firmware/multi-`im.elf` refusals, and `W30` RAM-only execution.
- **§5.2**: Storm test (`startBTCore.sh` + shell pipelines + external binaries under `/etc/ld.so.preload` -> strictly 1 `zvboot_helper` exec, baseline output preserved).
- **§5.3**: Broken-claim test (`BROKEN_CLAIM` hook -> Rule C/D detects second helper, unlinks `/etc/ld.so.preload` first, deletes `/etc/zvboot/`, 0 coprocessor writes).
- **§5.4**: Power-on sequences for Rules A, B, and C, card without file, unrecognized/oversized `ZVE1BOOT.TXT`, warm card-out put-back, PID-change/crash x2 self-removal, and damaged/symlink/impossible counters.
- **§5.5**: Full syscall trace audit of all traced operations (`open_w`, `unlink`, `rename`, `mount`, `symlink`, `mkdir`, `pwrite`, `execve`) verifying zero operations outside `AGENTS.md` §1.

**Next required gates before any flash install:** §5.6 (RAM-only run on real ZV-E1 2.02 via `W1`–`W26`, plan `W50`–`W63`, `W30`) and §5.7 (explicit owner approval).
