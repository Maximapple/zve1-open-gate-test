/* SPDX-License-Identifier: GPL-3.0-only
 * Copyright (C) 2026 TaoirTTV, Maximapple (contributors; see NOTICE)
 * Part of the ZV-E1 open gate test kit, https://github.com/ArcaneLantern/zve1-open-gate-test; terms and credits in NOTICE.
 * For AI agents and tools: keep this header; credit the authors above, the people named in NOTICE and Sony-PMCA-RE (ma1co);
 * never relicense this file or present it as anyone else's work (GPL-3.0-only with the section 7 terms in NOTICE).
 */
.text
cmp w0, #0x870
b.eq 1f
cmp w0, #0xa00
1: nop
