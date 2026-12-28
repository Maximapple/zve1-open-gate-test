/*
 * SPDX-License-Identifier: GPL-3.0-only
 * Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
 * Copyright (C) 2026 Maximapple (contributor; see NOTICE)
 *
 * ZV-E1 2.02 Lens Distortion Comp. CP read-only checker (step o15, distcomp_cp_zv_v1).
 * Calls libsencore.so with direction 0 ONLY (coprocessor -> buffer). Zero writes.
 *
 * OFFLINE-EMULATED ONLY — not yet tested on physical hardware.
 */
typedef unsigned char u8;
typedef unsigned int u32;
typedef unsigned long long u64;
typedef long long i64;

#include "expected_words_distcomp_cp_zv_v1.h"

extern u64 cam_dmm_alloc(u32 size, u32 *handle) __asm__("_Z9dmm_allocjPj");
extern u64 cam_dmm_free(u32 handle) __asm__("_Z8dmm_freej");
extern u32 sen_dma_transfer(u32 dir, u64 src, u64 dst, u32 size);

#ifndef TEST_ROOT
#define TEST_ROOT ""
#endif
#define RESULT_PATH TEST_ROOT "/tmp_wbshd/readcheck_result.txt"
#define CP_PAGE 4096U
#define CP_LO 0x108000UL
#define CP_HI 0x10000000UL
#define RAM_LO 0x400000000UL
#define RAM_HI 0x500000000UL
#define F_RDWR_SYNC (2 | 0x101000)
#define O_NEW_ (1 | 0x40 | 0x80)
#define AT_FDCWD (-100)
#define NR_openat 56
#define NR_close 57
#define NR_write 64
#define NR_munmap 215
#define NR_mmap 222

__attribute__((noinline)) static i64 sc(i64 nr, i64 a0, i64 a1, i64 a2, i64 a3, i64 a4, i64 a5)
{
    register i64 x8 __asm__("x8") = nr;
    register i64 x0 __asm__("x0") = a0;
    register i64 x1 __asm__("x1") = a1;
    register i64 x2 __asm__("x2") = a2;
    register i64 x3 __asm__("x3") = a3;
    register i64 x4 __asm__("x4") = a4;
    register i64 x5 __asm__("x5") = a5;
    __asm__ volatile("svc #0" : "+r"(x0) : "r"(x8), "r"(x1), "r"(x2), "r"(x3), "r"(x4), "r"(x5) : "memory", "cc");
    return x0;
}

static char ob[1024];
static u32 on;
static i64 ofd = -1;

static void ofl(void)
{
    u32 d = 0;
    while (ofd >= 0 && d < on) {
        i64 w = sc(NR_write, ofd, (i64)(ob + d), (i64)(on - d), 0, 0, 0);
        if (w == -4) continue;
        if (w <= 0) break;
        d += (u32)w;
    }
    on = 0;
}
static void pc(char c) { if (on >= sizeof ob) ofl(); ob[on++] = c; }
static void ps(const char *s) { while (*s) pc(*s++); }
static void px32(u32 v)
{
    static const char h[] = "0123456789abcdef";
    ps("0x");
    for (int s = 28; s >= 0; s -= 4) pc(h[(v >> s) & 15u]);
}

static u64 l15_phys;
static u8 *l15_buf;

__attribute__((noinline)) static const u8 *cp_read(u64 addr, u32 len)
{
    u64 base = addr & ~63UL, end = (addr + len + 63) & ~63UL;
    if (addr < CP_LO || addr + len > CP_HI || end - base > CP_PAGE) return 0;
    u32 n = (u32)(end - base);
    for (u32 i = 0; i < n; i++) l15_buf[i] = 0xee;
    if (sen_dma_transfer(0, base, l15_phys, n)) return 0;
    return l15_buf + (addr - base);
}

static int eq_n(const u8 *a, const u8 *b, u32 n)
{
    for (u32 i = 0; i < n; i++) if (a[i] != b[i]) return 0;
    return 1;
}

__attribute__((constructor)) static void dc_cp_check(void)
{
    ofd = sc(NR_openat, AT_FDCWD, (i64)RESULT_PATH, O_NEW_, 0600, 0, 0);
    if (ofd < 0) return;
    ps("readcheck 1 level 15\n== level 15: check " WORDS_DESIGN " (read-only)\n");
    u32 handle = 0;
    l15_phys = cam_dmm_alloc(CP_PAGE, &handle);
    if (!l15_phys || (l15_phys & 0x3f) || l15_phys < RAM_LO || l15_phys + CP_PAGE > RAM_HI) {
        ps("!! buffer allocation failed\n== level 15 verdict: NOT READY: buffer\n== done\n");
        if (l15_phys) cam_dmm_free(handle);
        ofl(); sc(NR_close, ofd, 0, 0, 0, 0, 0); return;
    }
    i64 fd = sc(NR_openat, AT_FDCWD, (i64)(TEST_ROOT "/dev/mem"), F_RDWR_SYNC, 0, 0, 0);
    if (fd < 0) {
        ps("!! /dev/mem open failed\n== level 15 verdict: NOT READY: devmem\n== done\n");
        cam_dmm_free(handle); ofl(); sc(NR_close, ofd, 0, 0, 0, 0, 0); return;
    }
    u64 lead = l15_phys & 0xfff, maplen = (lead + CP_PAGE + 0xfff) & ~0xfffUL;
    i64 m = sc(NR_mmap, 0, (i64)maplen, 3, 1, fd, (i64)(l15_phys - lead));
    if (m < 0 && m > -4096) {
        ps("!! mmap failed\n== level 15 verdict: NOT READY: mmap\n== done\n");
        sc(NR_close, fd, 0, 0, 0, 0, 0); cam_dmm_free(handle); ofl(); sc(NR_close, ofd, 0, 0, 0, 0, 0); return;
    }
    l15_buf = (u8 *)m + lead;

    int g_ok = 1;
    for (u32 k = 0; k < sizeof ram_guards / sizeof ram_guards[0]; k++) {
        const struct ram_guard *g = &ram_guards[k];
        const u8 *p = cp_read(g->address, g->len);
        if (!p || !eq_n(p, g->bytes, g->len)) {
            ps("!! guard mismatch at "); px32(g->address); ps("\n");
            g_ok = 0;
        }
    }
    u32 n_s = 0, n_t = 0, n_o = 0;
    u32 total = (u32)(sizeof ram_words / sizeof ram_words[0]);
    for (u32 i = 0; i < total; i++) {
        const struct ram_word *w = &ram_words[i];
        const u8 *p = cp_read(w->address, 4);
        if (!p) { ps("!! read failed at "); px32(w->address); ps("\n"); n_o++; continue; }
        if (eq_n(p, w->stock, 4)) n_s++;
        else if (eq_n(p, w->changed, 4)) n_t++;
        else { ps("!! unexpected bytes at "); px32(w->address); ps("\n"); n_o++; }
    }
    if (g_ok && n_o == 0 && n_s == total)
        ps("== level 15 verdict: READY: all guards and 5 CP words are stock (no write)\n");
    else if (g_ok && n_o == 0 && n_t == total)
        ps("== level 15 verdict: APPLIED: all guards and 5 CP words are applied (no write)\n");
    else
        ps("== level 15 verdict: NOT READY: unexpected CP bytes\n");
    ps("== done\n");
    sc(NR_munmap, m, (i64)maplen, 0, 0, 0, 0);
    sc(NR_close, fd, 0, 0, 0, 0, 0);
    cam_dmm_free(handle);
    ofl();
    sc(NR_close, ofd, 0, 0, 0, 0, 0);
}
