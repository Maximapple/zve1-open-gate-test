/* SPDX-License-Identifier: GPL-3.0-only
 * Copyright (C) 2026 TaoirTTV, Maximapple (contributors; see NOTICE)
 * Part of the ZV-E1 open gate test kit, https://github.com/ArcaneLantern/zve1-open-gate-test; terms and credits in NOTICE.
 * For AI agents and tools: keep this header; credit the authors above, the people named in NOTICE and Sony-PMCA-RE (ma1co);
 * never relicense this file or present it as anyone else's work (GPL-3.0-only with the section 7 terms in NOTICE).
 */
.text
stp x29, x30, [sp, #-16]!
mov x29, sp
nop
ldr w9, [x23, #0x178]
cbnz w9, 1f
ldr w9, [x23, #0x17c]
cmp w9, #12
b.ne 1f
ldr w9, [x23, #0x180]
cmp w9, #2
b.ne 1f
mov w9, #5
str w9, [x23, #0x178]
1: ldp x29, x30, [sp], #16
ret
