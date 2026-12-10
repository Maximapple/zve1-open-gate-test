# ZV-E1 `2.02` Read-Only CT6 Probes (`am36`, `vs36`)

> **Status: OFFLINE-EMULATED ONLY — not yet tested on physical hardware.**
> **ZERO camera writes:** `/dev/mem` and `/proc/self/mem` are opened `O_RDONLY` (or `O_RDONLY | O_SYNC`) only; `0` `pwrite64` syscalls, `0` `O_RDWR` opens, `0` `PROT_WRITE` `mmap` calls, and `sen_dma_transfer` direction `0` (coprocessor -> DRAM) only. The only writable open is `O_WRONLY | O_CREAT | O_EXCL` on the RAM-disk result file `/tmp_wbshd/readcheck_result.txt`.

## Steps & `LEVELS`

| Step | `LEVELS` | `.so` | Size | Scope |
|---|---|---|---|---|
| `am36` | `8436` (`am`: `8400`) | `libJit_zv_am36.so` | `13552` B | **16-Ratio Aspect Markers** (`pid=0x400`, `COUNTERS 0x7df7c10`, `0x7e44f74`, `BKID 0x02cf0325`) |
| `vs36` | `8536` (`vs`: `8500`) | `libJit_zv_vs36.so` | `17320` B | **Variable Shutter** (`pid=0x60b`/`0x8bb`, `cpapp 0x401c`, `BKID 0x02cf02e6`) |

## Verified ZV-E1 `2.02` Addresses

### 1. `am36` — 16-Ratio Aspect Markers (`appFw.so` + `/dev/mem O_RDONLY`)
- `COUNTERS` base `0x7df7c10` (`0x25156d8` getter), reading `COUNTERS[0x400]` (`0x7df8c10`), `COUNTERS[0x606]` (`0x7df9428`), `COUNTERS[0x541]`/`0x542` (`0x7df9114`).
- `pid=0x400` property table `0x4eb2e10 -> 0x4fe6240 -> 0x7e44f74` (32 B live `.bss`), `table1[0x400]` (`0x4b1cef8 -> 0x547e728`), `table1[0x606]` (`0x54860a0`), `table1[0x541]` (`0x54bdb88`, Aspect Marker `"15:9"`).
- `BKID 0x02cf0325` (`0x50fb3a8`, `pid=0x606`, `.bss` `0x8630a24`), `BKID 0x02cf0324` (`0x868f364`), `BKID 0x02cf0c13` (`0x50dc5e8`, `pid=0x400`, `.bss` `0x868eed8`).
- `/dev/mem` `O_RDONLY | O_SYNC` read-only check at `av-cam.bin` (`0x401000000`) when `@0x401000000` is in `/proc/cmdline`.

### 2. `vs36` — Variable Shutter (`appFw.so` + `cpapp-b.bin` / `cpapp 0x401c`)
- `pid=0x60b` (`0x4b1efa8 -> 0x5486438`, `.bss` `0x7e4ad84`, `COUNTERS[0x60b]` `0x7df943c`, BKID `0x02cf1167`/`0x02cf1168` at `0x868f378`/`0x8630a38`).
- `pid=0x8bb` (`0x4b21aa8 -> 0x547d530`, `.bss` `0x7e51144`, `COUNTERS[0x8bb]` `0x7df9efc`) + `Var. Shutter` menu leaf (`0x55341b8`).
- `BKID 0x02cf02e6` (`0x50fae68`, `pid=0x5d0`, `.bss` `0x863097c`), `BKID 0x02cf02e5` (`0x868f2a8`), `COUNTERS[0x5d0]` (`0x7df9350`).
- `cpapp 0x401c` via `libsencore.so` `sen_dma_transfer(dir=0, ...)` + `/dev/mem` `O_RDONLY | O_SYNC`:
  - `0x00349718` (`SET_SHUT_DRIVE` handler), `0x00d76500` (prop table `{0x401c, 1}`), `0x010ca438` (cmd table `{0x401c, 0x349719, ..., 0x3524d9}`), `0x015b6048` (`0x15b5d70 + 0x2e8` state), `0x019c401c`, `0x01ac401c`.

## Offline Build & Verification
```bash
ZV_FW_DEV=<unpacked_0700_part_image_dev> python -I -B contrib/zv-e1/ro_probes/build_ro_probes.py
```
