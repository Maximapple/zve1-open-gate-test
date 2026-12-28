/*
 * SPDX-License-Identifier: GPL-3.0-only
 * Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
 * Copyright (C) 2026 Maximapple (contributor; see NOTICE)
 *
 * ZV-E1 2.02 Stateless 4.2K Playback Guard (pb42kblk_zv_v1, steps g36/g37/g38).
 * Blocks playback of >4096x2560 clips inside libmpr.so ConvertLibSizeAndFrameRateToMprStreamProperty
 * using an 8-instruction (32-byte) leaf cave at 0x67280..0x672a0 (disjoint from xml3x2 0x67208..0x6725c).
 *
 * Freestanding aarch64, zero DT_NEEDED, split-VMA safe, cave-first apply / hook-first putback + rollback.
 * OFFLINE-EMULATED ONLY — not yet tested on physical hardware.
 */
typedef unsigned char u8;
typedef unsigned int u32;
typedef unsigned long long u64;
typedef long long i64;

#include "expected_pb42kblk_zv_v1.h"

#ifndef LEVEL
#define LEVEL 36
#endif
#ifndef TEST_ROOT
#define TEST_ROOT ""
#endif
#define RESULT_PATH TEST_ROOT "/tmp_wbshd/readcheck_result.txt"
#define MAPS_PATH TEST_ROOT "/proc/self/maps"
#define MEM_PATH TEST_ROOT "/proc/self/mem"

#define NR_openat 56
#define NR_close 57
#define NR_read 63
#define NR_write 64
#define NR_pread64 67
#define NR_pwrite64 68
#define AT_FDCWD (-100)
#define O_RDONLY_ 0
#define O_RDWR_ 2
#define O_NEW_ (1 | 0x40 | 0x80)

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

static char ob[512];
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
static void ps(const char *s) { while (*s) { if (on >= sizeof ob) ofl(); ob[on++] = *s++; } }

static int eq_b(const u8 *a, const u8 *b, u32 n)
{
    for (u32 i = 0; i < n; i++) if (a[i] != b[i]) return 0;
    return 1;
}
static int rd(i64 fd, u64 at, void *dst, u32 n)
{
    u8 *p = (u8 *)dst; u32 d = 0;
    while (d < n) {
        i64 r = sc(NR_pread64, fd, (i64)(p + d), (i64)(n - d), (i64)(at + d), 0, 0);
        if (r == -4) continue;
        if (r <= 0) return 0;
        d += (u32)r;
    }
    return 1;
}
#if LEVEL != 36
static int wr(i64 fd, u64 at, const void *src, u32 n)
{
    const u8 *p = (const u8 *)src; u32 d = 0;
    while (d < n) {
        i64 w = sc(NR_pwrite64, fd, (i64)(p + d), (i64)(n - d), (i64)(at + d), 0, 0);
        if (w == -4) continue;
        if (w <= 0) return 0;
        d += (u32)w;
    }
    return 1;
}
#endif

static int parse_hex(const char **pp, u64 *out)
{
    u64 v = 0; u32 d = 0; const char *p = *pp;
    for (;;) {
        char h = *p;
        u32 nib = (h >= '0' && h <= '9') ? (u32)(h - '0') : (h >= 'a' && h <= 'f') ? (u32)(h - 'a' + 10) : 99u;
        if (nib == 99u) break;
        v = (v << 4) | nib; d++; p++;
    }
    if (!d) return 0;
    *pp = p; *out = v; return 1;
}

static int find_libmpr(u64 *lo_out)
{
    static char buf[4096], line[512];
    i64 fd = sc(NR_openat, AT_FDCWD, (i64)MAPS_PATH, O_RDONLY_, 0, 0, 0);
    if (fd < 0) return 0;
    u32 ll = 0; int over = 0, found = 0;
    for (;;) {
        i64 r = sc(NR_read, fd, (i64)buf, sizeof buf, 0, 0, 0);
        if (r == -4) continue;
        if (r <= 0) break;
        for (i64 i = 0; i < r && !found; i++) {
            char c = buf[i];
            if (c != '\n') { if (ll + 1 < sizeof line) line[ll++] = c; else over = 1; continue; }
            while (ll > 0 && line[ll - 1] == '\r') ll--;
            line[ll] = 0;
            if (!over && ll >= 10) {
                static const char suf[] = "/libmpr.so";
                int m = 1;
                for (u32 k = 0; k < 10; k++) if (line[ll - 10 + k] != suf[k]) m = 0;
                if (m) {
                    const char *p = line; u64 a = 0, b = 0, off = 0;
                    if (parse_hex(&p, &a) && *p++ == '-' && parse_hex(&p, &b) && *p++ == ' ' && p[0] == 'r') {
                        while (*p && *p != ' ') p++;
                        if (*p++ == ' ' && parse_hex(&p, &off) && off == 0 && b > a) { *lo_out = a; found = 1; }
                    }
                }
            }
            ll = 0; over = 0;
        }
    }
    sc(NR_close, fd, 0, 0, 0, 0, 0);
    return found;
}

__attribute__((constructor)) static void pb_main(void)
{
    ofd = sc(NR_openat, AT_FDCWD, (i64)RESULT_PATH, O_NEW_, 0600, 0, 0);
    if (ofd < 0) return;
#if LEVEL == 36
    ps("readcheck 1 level 36\n== level 36: check " PB_DESIGN " (read-only)\n");
#elif LEVEL == 37
    ps("readcheck 1 level 37\n== level 37: apply " PB_DESIGN "\n");
#else
    ps("readcheck 1 level 38\n== level 38: put back " PB_DESIGN "\n");
#endif
    u64 lo = 0;
    if (!find_libmpr(&lo)) {
        ps("!! libmpr.so missing; nothing is written\n");
#if LEVEL == 36
        ps("== level 36 verdict: NOT READY: libmpr.so missing\n");
#endif
        ps("== done\n"); ofl(); sc(NR_close, ofd, 0, 0, 0, 0, 0); return;
    }
    i64 mfd = sc(NR_openat, AT_FDCWD, (i64)MEM_PATH, (LEVEL == 36) ? O_RDONLY_ : O_RDWR_, 0, 0, 0);
    if (mfd < 0) {
        ps("!! /proc/self/mem open failed; nothing is written\n");
#if LEVEL == 36
        ps("== level 36 verdict: NOT READY: mem open failed\n");
#endif
        ps("== done\n"); ofl(); sc(NR_close, ofd, 0, 0, 0, 0, 0); return;
    }
    u8 post[16], cave[32]; u32 hook = 0;
    if (!rd(mfd, lo + PB_HOOK_VA + 4, post, 16) || !eq_b(post, pb_hook_post, 16) ||
        !rd(mfd, lo + PB_CAVE_VA, cave, 32) || !rd(mfd, lo + PB_HOOK_VA, &hook, 4)) {
        ps("!! guard mismatch; nothing is written\n");
#if LEVEL == 36
        ps("== level 36 verdict: NOT READY: guard mismatch\n");
#endif
        goto out;
    }
    int is_stock = (hook == PB_HOOK_OLD) && eq_b(cave, pb_cave_old, 32);
    int is_applied = (hook == PB_HOOK_NEW) && eq_b(cave, pb_cave_new, 32);
#if LEVEL == 36
    if (is_stock) ps("== level 36 verdict: READY: cave and hook are stock (no write)\n");
    else if (is_applied) ps("== level 36 verdict: APPLIED: stateless >4096x2560 blocker active (no write)\n");
    else ps("== level 36 verdict: NOT READY: unexpected bytes\n");
#elif LEVEL == 37
    if (!is_stock && !is_applied) { ps("!! unexpected cave/hook bytes; nothing is written\n"); goto out; }
    if (is_applied) { ps("NOTHING TO DO: already applied\n"); goto out; }
    {
        u32 nh = PB_HOOK_NEW, rh = 0; u8 rc[32];
        if (!wr(mfd, lo + PB_CAVE_VA, pb_cave_new, 32) || !rd(mfd, lo + PB_CAVE_VA, rc, 32) || !eq_b(rc, pb_cave_new, 32)) {
            (void)wr(mfd, lo + PB_CAVE_VA, pb_cave_old, 32);
            ps("NOT DONE: cave write failed, rolled back\n"); goto out;
        }
        if (!wr(mfd, lo + PB_HOOK_VA, &nh, 4) || !rd(mfd, lo + PB_HOOK_VA, &rh, 4) || rh != nh) {
            u32 oh = PB_HOOK_OLD;
            (void)wr(mfd, lo + PB_HOOK_VA, &oh, 4);
            (void)wr(mfd, lo + PB_CAVE_VA, pb_cave_old, 32);
            ps("NOT DONE: hook write failed, rolled back\n"); goto out;
        }
        ps("DONE: applied pb42kblk_zv_v1 (blocks >4096x2560 playback)\n");
    }
#else
    if (!is_stock && !is_applied) { ps("!! unexpected cave/hook bytes; nothing is written\n"); goto out; }
    if (is_stock) { ps("NOTHING TO DO: already stock\n"); goto out; }
    {
        u32 oh = PB_HOOK_OLD, rh = 0; u8 rc[32];
        if (!wr(mfd, lo + PB_HOOK_VA, &oh, 4) || !rd(mfd, lo + PB_HOOK_VA, &rh, 4) || rh != oh) {
            u32 nh = PB_HOOK_NEW;
            (void)wr(mfd, lo + PB_HOOK_VA, &nh, 4);
            ps("NOT DONE: hook restore failed, rolled back\n"); goto out;
        }
        if (!wr(mfd, lo + PB_CAVE_VA, pb_cave_old, 32) || !rd(mfd, lo + PB_CAVE_VA, rc, 32) || !eq_b(rc, pb_cave_old, 32)) {
            u32 nh = PB_HOOK_NEW;
            (void)wr(mfd, lo + PB_CAVE_VA, pb_cave_new, 32);
            (void)wr(mfd, lo + PB_HOOK_VA, &nh, 4);
            ps("NOT DONE: cave restore failed, rolled back\n"); goto out;
        }
        ps("DONE: put back pb42kblk_zv_v1\n");
    }
#endif
out:
    sc(NR_close, mfd, 0, 0, 0, 0, 0);
    ps("== done\n");
    ofl();
    sc(NR_close, ofd, 0, 0, 0, 0, 0);
}
