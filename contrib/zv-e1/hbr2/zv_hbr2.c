/*
 * SPDX-License-Identifier: GPL-3.0-only
 * Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
 * Copyright (C) 2026 Maximapple (contributor; see NOTICE)
 *
 * ZV-E1 2.02 High Bitrate v2 (og_highbitrate2_zv_v1, steps e18/e19/e20).
 * Raises 33 high-tier 4K Long-GOP av-cam.bin profiles (incl. 50p/60p) to HEVC 240/380M
 * and AVC 300/450M Level 6.1 (0xb7 / 0x3d).
 *
 * Accepts BOTH stock (old_lvl) and Open Gate (og_lvl) level bytes on check/apply.
 * On put back, restores og_lvl if profile height ([p+0x38]) > 2160 else old_lvl.
 * Standalone freestanding aarch64, zero DT_NEEDED, dual-view (/dev/mem + pread64) + rollback.
 *
 * OFFLINE-EMULATED ONLY — not yet tested on physical hardware.
 */
typedef unsigned char u8;
typedef unsigned int u32;
typedef unsigned long long u64;
typedef long long i64;

#include "expected_hbr2_zv_v1.h"

#ifndef AVCAM_PHYS
#define AVCAM_PHYS 0x401000000UL
#endif
#ifndef LEVEL
#define LEVEL 18
#endif
#ifndef TEST_ROOT
#define TEST_ROOT ""
#endif
#define RESULT_PATH TEST_ROOT "/tmp_wbshd/readcheck_result.txt"
#define DEVMEM_PATH TEST_ROOT "/dev/mem"

#define NR_openat 56
#define NR_close 57
#define NR_write 64
#define NR_pread64 67
#define NR_pwrite64 68
#define NR_munmap 215
#define NR_mmap 222
#define AT_FDCWD (-100)
#define O_RDONLY_ 0
#define O_RDWR_ 2
#define O_NEW_ (1 | 0x40 | 0x80)
#define N_GUARDS (sizeof hbr2_guards / sizeof hbr2_guards[0])
#define N_PROFS (sizeof hbr2_profs / sizeof hbr2_profs[0])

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
static void px(u64 v)
{
    static const char h[] = "0123456789abcdef";
    int s = 60, st = 0;
    ps("0x");
    for (; s >= 0; s -= 4) {
        u32 nib = (u32)((v >> s) & 15u);
        if (nib || st || s == 0) { pc(h[nib]); st = 1; }
    }
}

static int eq_b(const u8 *a, const u8 *b, u32 n)
{
    for (u32 i = 0; i < n; i++) if (a[i] != b[i]) return 0;
    return 1;
}

static int kread(i64 fd, u64 off, void *dst, u32 n)
{
    u8 *p = (u8 *)dst;
    u32 d = 0;
    while (d < n) {
        i64 r = sc(NR_pread64, fd, (i64)(p + d), (i64)(n - d), (i64)((u64)AVCAM_PHYS + off + d), 0, 0);
        if (r == -4) continue;
        if (r <= 0) return 0;
        d += (u32)r;
    }
    return 1;
}

static int br_eq(const u8 *m, const u32 *want)
{
    for (u32 i = 0; i < 6; i++) {
        u32 v = (u32)m[i * 4] | ((u32)m[i * 4 + 1] << 8) | ((u32)m[i * 4 + 2] << 16) | ((u32)m[i * 4 + 3] << 24);
        if (v != want[i]) return 0;
    }
    return 1;
}

#if LEVEL == 20
static u32 rd_u32(const u8 *p)
{
    return (u32)p[0] | ((u32)p[1] << 8) | ((u32)p[2] << 16) | ((u32)p[3] << 24);
}
#endif

#if LEVEL != 18
static void wr_u32(volatile u8 *p, u32 v)
{
    p[0] = (u8)(v & 0xffu);
    p[1] = (u8)((v >> 8) & 0xffu);
    p[2] = (u8)((v >> 16) & 0xffu);
    p[3] = (u8)((v >> 24) & 0xffu);
}
#endif

/* 0=base(stock or OG), 1=applied(hbr2), 2=unexpected, 3=kernel mismatch/read fail */
static int prof_state(i64 fd, u8 *base, const struct hbr2_prof *p)
{
    u8 kv[24], kl = 0;
    const u8 *mb = base + (p->br_off - HBR2_AV_FIRST);
    const u8 *ml = base + (p->lvl_off - HBR2_AV_FIRST);
    if (!kread(fd, p->br_off, kv, 24) || !kread(fd, p->lvl_off, &kl, 1)) return 3;
    if (!eq_b(mb, kv, 24) || *ml != kl) return 3;
    int br_old = br_eq(mb, p->old_br), br_new = br_eq(mb, p->new_br);
    u8 lv = *ml;
    if (br_old && (lv == p->old_lvl || lv == p->og_lvl)) return 0;
    if (br_new && lv == p->new_lvl) return 1;
    return 2;
}

#if LEVEL != 18
static int write_prof(i64 fd, u8 *base, const struct hbr2_prof *p, const u32 *br, u8 lvl)
{
    volatile u8 *mb = base + (p->br_off - HBR2_AV_FIRST);
    volatile u8 *ml = base + (p->lvl_off - HBR2_AV_FIRST);
    for (u32 i = 0; i < 6; i++) wr_u32(mb + i * 4, br[i]);
    *ml = lvl;
    __asm__ volatile("dsb sy" ::: "memory");
    u8 kv[24], kl = 0;
    if (!kread(fd, p->br_off, kv, 24) || !kread(fd, p->lvl_off, &kl, 1)) return 0;
    return br_eq((const u8 *)mb, br) && br_eq(kv, br) && *ml == lvl && kl == lvl;
}
#endif

__attribute__((constructor)) static void hbr2_main(void)
{
    ofd = sc(NR_openat, AT_FDCWD, (i64)RESULT_PATH, O_NEW_, 0600, 0, 0);
    if (ofd < 0) return;
#if LEVEL == 18
    ps("readcheck 1 level 18\n== level 18: check " HBR2_DESIGN " (read-only)\n");
#elif LEVEL == 19
    ps("readcheck 1 level 19\n== level 19: apply " HBR2_DESIGN "\n");
#else
    ps("readcheck 1 level 20\n== level 20: put back " HBR2_DESIGN "\n");
#endif
    i64 fd = sc(NR_openat, AT_FDCWD, (i64)DEVMEM_PATH, (LEVEL == 18) ? O_RDONLY_ : O_RDWR_, 0, 0, 0);
    if (fd < 0) {
        ps("!! /dev/mem open failed; nothing is written\n");
#if LEVEL == 18
        ps("== level 18 verdict: NOT READY: devmem open failed\n");
#endif
        ps("== done\n"); ofl(); sc(NR_close, ofd, 0, 0, 0, 0, 0); return;
    }
    i64 m = sc(NR_mmap, 0, (i64)HBR2_AV_BYTES, (LEVEL == 18) ? 1 : 3, 1, fd, (i64)((u64)AVCAM_PHYS + HBR2_AV_FIRST));
    if (m < 0 && m > -4096) {
        ps("!! mmap failed; nothing is written\n");
#if LEVEL == 18
        ps("== level 18 verdict: NOT READY: mmap failed\n");
#endif
        sc(NR_close, fd, 0, 0, 0, 0, 0); ps("== done\n"); ofl(); sc(NR_close, ofd, 0, 0, 0, 0, 0); return;
    }
    u8 *base = (u8 *)m;

    for (u32 k = 0; k < N_GUARDS; k++) {
        const struct hbr2_guard *g = &hbr2_guards[k];
        u8 kv[16];
        const u8 *mg = base + (g->off - HBR2_AV_FIRST);
        if (!kread(fd, g->off, kv, g->len) || !eq_b(mg, g->bytes, g->len) || !eq_b(kv, g->bytes, g->len)) {
            ps("!! guard mismatch at "); px(g->off); ps("; nothing is written\n");
#if LEVEL == 18
            ps("== level 18 verdict: NOT READY: guard mismatch\n");
#endif
            goto out;
        }
    }

    u32 n0 = 0, n1 = 0, nbad = 0;
    for (u32 i = 0; i < N_PROFS; i++) {
        int st = prof_state(fd, base, &hbr2_profs[i]);
        if (st == 0) n0++;
        else if (st == 1) n1++;
        else { ps("!! unexpected profile state at "); px(hbr2_profs[i].br_off); ps("\n"); nbad++; }
    }
    (void)n0; (void)n1;
#if LEVEL == 18
    if (nbad == 0 && n0 == N_PROFS)
        ps("== level 18 verdict: READY: all guards and 33 profiles are stock or OG base (no write)\n");
    else if (nbad == 0 && n1 == N_PROFS)
        ps("== level 18 verdict: APPLIED: all guards and 33 profiles are HBR v2 (no write)\n");
    else
        ps("== level 18 verdict: NOT READY: mixed or unexpected profile bytes\n");
#elif LEVEL == 19
    if (nbad != 0) { ps("!! unexpected profile bytes; nothing is written\n"); goto out; }
    if (n1 == N_PROFS) { ps("NOTHING TO DO: all 33 profiles already HBR v2\n"); goto out; }
    {
        static u8 did[N_PROFS];
        static u8 saved_lvl[N_PROFS];
        int fail = 0;
        for (u32 i = 0; i < N_PROFS && !fail; i++) {
            const struct hbr2_prof *p = &hbr2_profs[i];
            int st = prof_state(fd, base, p);
            if (st == 1) continue;
            if (st != 0) { fail = 1; break; }
            saved_lvl[i] = base[p->lvl_off - HBR2_AV_FIRST];
            did[i] = 1;
            if (!write_prof(fd, base, p, p->new_br, p->new_lvl)) fail = 1;
        }
        if (fail) {
            ps("!! write/readback failed; rolling back\n");
            int left = 0;
            for (u32 i = 0; i < N_PROFS; i++) if (did[i]) {
                if (!write_prof(fd, base, &hbr2_profs[i], hbr2_profs[i].old_br, saved_lvl[i])) left++;
            }
            ps(left ? "!! UNDO INCOMPLETE\n" : "NOT DONE: rolled back cleanly\n");
            goto out;
        }
        ps("DONE: applied og_highbitrate2_zv_v1 (33 high-tier profiles, Level 6.1)\n");
    }
#else
    if (nbad != 0) { ps("!! unexpected profile bytes; nothing is written\n"); goto out; }
    if (n0 == N_PROFS) { ps("NOTHING TO DO: all 33 profiles already stock or OG base\n"); goto out; }
    {
        static u8 did[N_PROFS];
        static u8 restore_lvl[N_PROFS];
        int fail = 0;
        for (u32 i = 0; i < N_PROFS && !fail; i++) {
            const struct hbr2_prof *p = &hbr2_profs[i];
            int st = prof_state(fd, base, p);
            if (st == 0) continue;
            if (st != 1) { fail = 1; break; }
            u32 h = rd_u32(base + (p->h_off - HBR2_AV_FIRST));
            restore_lvl[i] = (h > 2160u) ? p->og_lvl : p->old_lvl;
            did[i] = 1;
            if (!write_prof(fd, base, p, p->old_br, restore_lvl[i])) fail = 1;
        }
        if (fail) {
            ps("!! putback failed; rolling back\n");
            int left = 0;
            for (u32 i = 0; i < N_PROFS; i++) if (did[i]) {
                if (!write_prof(fd, base, &hbr2_profs[i], hbr2_profs[i].new_br, hbr2_profs[i].new_lvl)) left++;
            }
            ps(left ? "!! UNDO INCOMPLETE\n" : "NOT DONE: putback rolled back cleanly\n");
            goto out;
        }
        ps("DONE: put back og_highbitrate2_zv_v1 (restored og_lvl where height > 2160 else old_lvl)\n");
    }
#endif
out:
    sc(NR_munmap, m, (i64)HBR2_AV_BYTES, 0, 0, 0, 0);
    sc(NR_close, fd, 0, 0, 0, 0, 0);
    ps("== done\n");
    ofl();
    sc(NR_close, ofd, 0, 0, 0, 0, 0);
}
