/*
 * SPDX-License-Identifier: GPL-3.0-only
 * Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
 * Copyright (C) 2026 Maximapple (contributor; see NOTICE)
 *
 * ZV-E1 2.02 4.2K Full-Matrix Encoder (ogfile4224_all_zv_v1, steps g18/g19/g20).
 * Covers all 92 UHD profiles (84 Long-GOP promoted (0,1,0)->(2,6,2); 8 XAVC S-I preserved (2,7/8,2)),
 * av-cam.bin DMM/scaler/size tables + 4 code words (with CTR_EL0 + dc cvau/ic ivau cache maintenance),
 * and libmpr.so 5 g_videoParamComb rows + 13 code sites (split-VMA safe).
 *
 * Freestanding aarch64, zero DT_NEEDED, dual-view verification + rollback.
 * OFFLINE-EMULATED ONLY — not yet tested on physical hardware.
 */
typedef unsigned char u8;
typedef unsigned short u16;
typedef unsigned int u32;
typedef unsigned long long u64;
typedef long long i64;

#include "expected_og4224_all_zv_v1.h"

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
#define MAPS_PATH TEST_ROOT "/proc/self/maps"
#define MEM_PATH TEST_ROOT "/proc/self/mem"

#define NR_openat 56
#define NR_close 57
#define NR_read 63
#define NR_write 64
#define NR_pread64 67
#define NR_pwrite64 68
#define NR_munmap 215
#define NR_mmap 222
#define AT_FDCWD (-100)
#define O_RDONLY_ 0
#define O_RDWR_ 2
#define O_NEW_ (1 | 0x40 | 0x80)

#define SZ_STOCK 0x08700F00U
#define SZ_4224  0x0B001080U
#define N_AVG (sizeof og_av_guards / sizeof og_av_guards[0])
#define N_AVF (sizeof og_av_fixed / sizeof og_av_fixed[0])
#define N_AVC (sizeof og_av_code / sizeof og_av_code[0])
#define N_LMC (sizeof og_lm_comb / sizeof og_lm_comb[0])
#define N_LMK (sizeof og_lm_code / sizeof og_lm_code[0])
#define N_PROFS (sizeof og_profs / sizeof og_profs[0])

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
static u32 rd_u32(const u8 *p) { return (u32)p[0] | ((u32)p[1] << 8) | ((u32)p[2] << 16) | ((u32)p[3] << 24); }
#if LEVEL != 18
static u16 rd_u16(const u8 *p) { return (u16)((u16)p[0] | ((u16)p[1] << 8)); }
static void wr_u32(volatile u8 *p, u32 v) { p[0] = (u8)v; p[1] = (u8)(v >> 8); p[2] = (u8)(v >> 16); p[3] = (u8)(v >> 24); }
static void wr_u16(volatile u8 *p, u16 v) { p[0] = (u8)v; p[1] = (u8)(v >> 8); }
static void cache_flush_word(void *addr)
{
    u64 p = (u64)addr;
    __asm__ volatile("dc cvau, %0\n\tdsb ish\n\tic ivau, %0\n\tdsb ish\n\tisb" :: "r"(p) : "memory");
}
static int ctr_ok(void)
{
    u64 ctr = 0;
    __asm__ volatile("mrs %0, ctr_el0" : "=r"(ctr));
    u32 l1ip = (u32)((ctr >> 14) & 3u);
    return (l1ip == 2u || l1ip == 3u); /* VIPT or PIPT */
}
#endif

static int kread(i64 fd, u64 off, void *dst, u32 n)
{
    u8 *p = (u8 *)dst; u32 d = 0;
    while (d < n) {
        i64 r = sc(NR_pread64, fd, (i64)(p + d), (i64)(n - d), (i64)((u64)AVCAM_PHYS + off + d), 0, 0);
        if (r == -4) continue;
        if (r <= 0) return 0;
        d += (u32)r;
    }
    return 1;
}
static int mread(i64 mfd, u64 at, void *dst, u32 n)
{
    u8 *p = (u8 *)dst; u32 d = 0;
    while (d < n) {
        i64 r = sc(NR_pread64, mfd, (i64)(p + d), (i64)(n - d), (i64)(at + d), 0, 0);
        if (r == -4) continue;
        if (r <= 0) return 0;
        d += (u32)r;
    }
    return 1;
}
#if LEVEL != 18
static int mwrite(i64 mfd, u64 at, const void *src, u32 n)
{
    const u8 *p = (const u8 *)src; u32 d = 0;
    while (d < n) {
        i64 w = sc(NR_pwrite64, mfd, (i64)(p + d), (i64)(n - d), (i64)(at + d), 0, 0);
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

static int av_word_st(i64 dfd, u8 *av, u32 off, u32 old_w, u32 new_w)
{
    u8 kv[4];
    u32 mv = rd_u32(av + (off - OGALL_AV_FIRST));
    if (!kread(dfd, off, kv, 4) || rd_u32(kv) != mv) return 3;
    return (mv == old_w) ? 0 : (mv == new_w) ? 1 : 2;
}

static int lm_word_st(i64 mfd, u64 lo, u32 off, u32 old_w, u32 new_w)
{
    u32 v = 0;
    if (!mread(mfd, lo + off, &v, 4)) return 3;
    return (v == old_w) ? 0 : (v == new_w) ? 1 : 2;
}

static int prof_st(i64 dfd, u8 *av, const struct og_prof *p)
{
    u8 kd[4], kp[4];
    u32 dsz = rd_u32(av + (p->desc_off + 0x76 - OGALL_AV_FIRST));
    u32 psz = rd_u32(av + (p->prof_off + 0x04 - OGALL_AV_FIRST));
    if (!kread(dfd, p->desc_off + 0x76, kd, 4) || rd_u32(kd) != dsz) return 3;
    if (!kread(dfd, p->prof_off + 0x04, kp, 4) || rd_u32(kp) != psz) return 3;
    if (dsz == SZ_STOCK && psz == SZ_STOCK) return 0;
    if (dsz == SZ_4224 && psz == SZ_4224) return 1;
    return 2;
}

#if LEVEL != 18
static int write_av_word(i64 dfd, u8 *av, u32 off, u32 val, int is_code)
{
    volatile u8 *dst = av + (off - OGALL_AV_FIRST);
    wr_u32(dst, val);
    if (is_code) cache_flush_word((void *)dst);
    else __asm__ volatile("dsb sy" ::: "memory");
    u8 kv[4];
    if (!kread(dfd, off, kv, 4)) return 0;
    return rd_u32((const u8 *)dst) == val && rd_u32(kv) == val;
}

static int write_prof(i64 dfd, u8 *av, const struct og_prof *p, int to_4224)
{
    u8 *d = av + (p->desc_off - OGALL_AV_FIRST);
    u8 *q = av + (p->prof_off - OGALL_AV_FIRST);
    if (to_4224) {
        if (p->promote) {
            wr_u32(d + 0x38, 2U); wr_u32(d + 0x3c, 6U); d[0x70] = 2U;
        }
        wr_u32(d + 0x76, SZ_4224);
        wr_u32(q + 0x04, SZ_4224);
        wr_u32(q + 0x34, 4224U); wr_u32(q + 0x38, 2816U);
        wr_u16(q + 0x4c, 0x18c0U); wr_u16(q + 0x56, 0x580U);
        if (p->codec == 0x0e) { wr_u32(q + 0x8a, SZ_4224); q[0x9e] = 0xb4U; }
        else if (p->codec == 0x04) { wr_u32(q + 0x8e, SZ_4224); q[0xa7] = 0x3cU; }
        else { wr_u32(q + 0x8e, SZ_4224); }
    } else {
        if (p->promote) {
            wr_u32(d + 0x38, 0U); wr_u32(d + 0x3c, 1U); d[0x70] = 0U;
        }
        wr_u32(d + 0x76, SZ_STOCK);
        wr_u32(q + 0x04, SZ_STOCK);
        wr_u32(q + 0x34, 3840U); wr_u32(q + 0x38, 2160U);
        wr_u16(q + 0x4c, p->orig_4c); wr_u16(q + 0x56, p->orig_56);
        if (p->codec == 0x0e) { wr_u32(q + 0x8a, SZ_STOCK); q[0x9e] = p->orig_lvl; }
        else if (p->codec == 0x04) { wr_u32(q + 0x8e, SZ_STOCK); q[0xa7] = p->orig_lvl; }
        else { wr_u32(q + 0x8e, SZ_STOCK); }
    }
    __asm__ volatile("dsb sy" ::: "memory");
    u8 kd[4], kp[4];
    u32 want = to_4224 ? SZ_4224 : SZ_STOCK;
    return kread(dfd, p->desc_off + 0x76, kd, 4) && rd_u32(kd) == want &&
           kread(dfd, p->prof_off + 0x04, kp, 4) && rd_u32(kp) == want &&
           rd_u32(d + 0x76) == want && rd_u32(q + 0x04) == want &&
           rd_u16(q + 0x4c) == (to_4224 ? 0x18c0U : p->orig_4c);
}
#endif

__attribute__((constructor)) static void ogall_main(void)
{
    ofd = sc(NR_openat, AT_FDCWD, (i64)RESULT_PATH, O_NEW_, 0600, 0, 0);
    if (ofd < 0) return;
#if LEVEL == 18
    ps("readcheck 1 level 18\n== level 18: check " OGALL_DESIGN " (read-only)\n");
#elif LEVEL == 19
    ps("readcheck 1 level 19\n== level 19: apply " OGALL_DESIGN "\n");
#else
    ps("readcheck 1 level 20\n== level 20: put back " OGALL_DESIGN "\n");
#endif
#if LEVEL != 18
    if (!ctr_ok()) {
        ps("!! CTR_EL0 I-cache type is not PIPT/VIPT; nothing is written\n== done\n");
        ofl(); sc(NR_close, ofd, 0, 0, 0, 0, 0); return;
    }
#endif
    u64 lo = 0;
    if (!find_libmpr(&lo)) {
        ps("!! libmpr.so mapping not found; nothing is written\n");
#if LEVEL == 18
        ps("== level 18 verdict: NOT READY: libmpr.so missing\n");
#endif
        ps("== done\n"); ofl(); sc(NR_close, ofd, 0, 0, 0, 0, 0); return;
    }
    i64 mfd = sc(NR_openat, AT_FDCWD, (i64)MEM_PATH, (LEVEL == 18) ? O_RDONLY_ : O_RDWR_, 0, 0, 0);
    i64 dfd = sc(NR_openat, AT_FDCWD, (i64)DEVMEM_PATH, (LEVEL == 18) ? O_RDONLY_ : O_RDWR_, 0, 0, 0);
    if (mfd < 0 || dfd < 0) {
        ps("!! open mem/devmem failed; nothing is written\n");
#if LEVEL == 18
        ps("== level 18 verdict: NOT READY: open failed\n");
#endif
        if (mfd >= 0) sc(NR_close, mfd, 0, 0, 0, 0, 0);
        if (dfd >= 0) sc(NR_close, dfd, 0, 0, 0, 0, 0);
        ps("== done\n"); ofl(); sc(NR_close, ofd, 0, 0, 0, 0, 0); return;
    }
    i64 mm = sc(NR_mmap, 0, (i64)OGALL_AV_BYTES, (LEVEL == 18) ? 1 : 3, 1, dfd, (i64)((u64)AVCAM_PHYS + OGALL_AV_FIRST));
    if (mm < 0 && mm > -4096) {
        ps("!! mmap av-cam.bin failed; nothing is written\n");
#if LEVEL == 18
        ps("== level 18 verdict: NOT READY: mmap failed\n");
#endif
        sc(NR_close, mfd, 0, 0, 0, 0, 0); sc(NR_close, dfd, 0, 0, 0, 0, 0);
        ps("== done\n"); ofl(); sc(NR_close, ofd, 0, 0, 0, 0, 0); return;
    }
    u8 *av = (u8 *)mm;

    for (u32 i = 0; i < N_AVG; i++) {
        const struct og_guard *g = &og_av_guards[i];
        u8 kv[16];
        if (!kread(dfd, g->off, kv, g->len) || !eq_b(av + (g->off - OGALL_AV_FIRST), g->bytes, g->len) || !eq_b(kv, g->bytes, g->len)) {
            ps("!! av-cam guard mismatch at "); px(g->off); ps("; nothing is written\n");
#if LEVEL == 18
            ps("== level 18 verdict: NOT READY: guard mismatch\n");
#endif
            goto out;
        }
    }

    u32 n0 = 0, n1 = 0, nb = 0;
    for (u32 i = 0; i < N_AVF; i++) { int s = av_word_st(dfd, av, og_av_fixed[i].off, og_av_fixed[i].old_w, og_av_fixed[i].new_w); if (s == 0) n0++; else if (s == 1) n1++; else nb++; }
    for (u32 i = 0; i < N_AVC; i++) { int s = av_word_st(dfd, av, og_av_code[i].off, og_av_code[i].old_w, og_av_code[i].new_w); if (s == 0) n0++; else if (s == 1) n1++; else nb++; }
    for (u32 i = 0; i < N_PROFS; i++) { int s = prof_st(dfd, av, &og_profs[i]); if (s == 0) n0++; else if (s == 1) n1++; else nb++; }
    for (u32 i = 0; i < N_LMC; i++) { int s = lm_word_st(mfd, lo, og_lm_comb[i], SZ_STOCK, SZ_4224); if (s == 0) n0++; else if (s == 1) n1++; else nb++; }
    for (u32 i = 0; i < N_LMK; i++) { int s = lm_word_st(mfd, lo, og_lm_code[i].off, og_lm_code[i].old_w, og_lm_code[i].new_w); if (s == 0) n0++; else if (s == 1) n1++; else nb++; }
    u32 total = (u32)(N_AVF + N_AVC + N_PROFS + N_LMC + N_LMK);
    (void)n0; (void)n1; (void)total;
#if LEVEL == 18
    if (nb == 0 && n0 == total) ps("== level 18 verdict: READY: all guards, 92 profiles, av-cam and libmpr sites are stock (no write)\n");
    else if (nb == 0 && n1 == total) ps("== level 18 verdict: APPLIED: all 92 profiles, av-cam and libmpr sites are 4224x2816 (no write)\n");
    else ps("== level 18 verdict: NOT READY: mixed or unexpected bytes\n");
#elif LEVEL == 19
    if (nb != 0) { ps("!! unexpected site bytes; nothing is written\n"); goto out; }
    if (n1 == total) { ps("NOTHING TO DO: already applied\n"); goto out; }
    {
        static u8 d_af[N_AVF], d_ac[N_AVC], d_pr[N_PROFS], d_lc[N_LMC], d_lk[N_LMK];
        int fail = 0;
        for (u32 i = 0; i < N_AVF && !fail; i++) { d_af[i] = 1; if (!write_av_word(dfd, av, og_av_fixed[i].off, og_av_fixed[i].new_w, 0)) fail = 1; }
        for (u32 i = 0; i < N_AVC && !fail; i++) { d_ac[i] = 1; if (!write_av_word(dfd, av, og_av_code[i].off, og_av_code[i].new_w, 1)) fail = 1; }
        for (u32 i = 0; i < N_PROFS && !fail; i++) { d_pr[i] = 1; if (!write_prof(dfd, av, &og_profs[i], 1)) fail = 1; }
        for (u32 i = 0; i < N_LMC && !fail; i++) { u32 v = SZ_4224, rv = 0; d_lc[i] = 1; if (!mwrite(mfd, lo + og_lm_comb[i], &v, 4) || !mread(mfd, lo + og_lm_comb[i], &rv, 4) || rv != v) fail = 1; }
        for (u32 i = 0; i < N_LMK && !fail; i++) { u32 v = og_lm_code[i].new_w, rv = 0; d_lk[i] = 1; if (!mwrite(mfd, lo + og_lm_code[i].off, &v, 4) || !mread(mfd, lo + og_lm_code[i].off, &rv, 4) || rv != v) fail = 1; }
        if (fail) {
            ps("!! write/readback failed; rolling back\n");
            for (u32 i = 0; i < N_LMK; i++) if (d_lk[i]) { u32 v = og_lm_code[i].old_w; (void)mwrite(mfd, lo + og_lm_code[i].off, &v, 4); }
            for (u32 i = 0; i < N_LMC; i++) if (d_lc[i]) { u32 v = SZ_STOCK; (void)mwrite(mfd, lo + og_lm_comb[i], &v, 4); }
            for (u32 i = 0; i < N_PROFS; i++) if (d_pr[i]) (void)write_prof(dfd, av, &og_profs[i], 0);
            for (u32 i = 0; i < N_AVC; i++) if (d_ac[i]) (void)write_av_word(dfd, av, og_av_code[i].off, og_av_code[i].old_w, 1);
            for (u32 i = 0; i < N_AVF; i++) if (d_af[i]) (void)write_av_word(dfd, av, og_av_fixed[i].off, og_av_fixed[i].old_w, 0);
            ps("NOT DONE: rolled back cleanly\n");
            goto out;
        }
        ps("DONE: applied ogfile4224_all_zv_v1 (92 UHD profiles, 84 Long-GOP promoted, 8 XAVC S-I native +3c preserved)\n");
    }
#else
    if (nb != 0) { ps("!! unexpected site bytes; nothing is written\n"); goto out; }
    if (n0 == total) { ps("NOTHING TO DO: already stock\n"); goto out; }
    {
        static u8 d_af[N_AVF], d_ac[N_AVC], d_pr[N_PROFS], d_lc[N_LMC], d_lk[N_LMK];
        int fail = 0;
        for (u32 i = 0; i < N_LMK && !fail; i++) { u32 v = og_lm_code[i].old_w, rv = 0; d_lk[i] = 1; if (!mwrite(mfd, lo + og_lm_code[i].off, &v, 4) || !mread(mfd, lo + og_lm_code[i].off, &rv, 4) || rv != v) fail = 1; }
        for (u32 i = 0; i < N_LMC && !fail; i++) { u32 v = SZ_STOCK, rv = 0; d_lc[i] = 1; if (!mwrite(mfd, lo + og_lm_comb[i], &v, 4) || !mread(mfd, lo + og_lm_comb[i], &rv, 4) || rv != v) fail = 1; }
        for (u32 i = 0; i < N_PROFS && !fail; i++) { d_pr[i] = 1; if (!write_prof(dfd, av, &og_profs[i], 0)) fail = 1; }
        for (u32 i = 0; i < N_AVC && !fail; i++) { d_ac[i] = 1; if (!write_av_word(dfd, av, og_av_code[i].off, og_av_code[i].old_w, 1)) fail = 1; }
        for (u32 i = 0; i < N_AVF && !fail; i++) { d_af[i] = 1; if (!write_av_word(dfd, av, og_av_fixed[i].off, og_av_fixed[i].old_w, 0)) fail = 1; }
        if (fail) {
            ps("!! putback failed; rolling back\n");
            for (u32 i = 0; i < N_AVF; i++) if (d_af[i]) (void)write_av_word(dfd, av, og_av_fixed[i].off, og_av_fixed[i].new_w, 0);
            for (u32 i = 0; i < N_AVC; i++) if (d_ac[i]) (void)write_av_word(dfd, av, og_av_code[i].off, og_av_code[i].new_w, 1);
            for (u32 i = 0; i < N_PROFS; i++) if (d_pr[i]) (void)write_prof(dfd, av, &og_profs[i], 1);
            for (u32 i = 0; i < N_LMC; i++) if (d_lc[i]) { u32 v = SZ_4224; (void)mwrite(mfd, lo + og_lm_comb[i], &v, 4); }
            for (u32 i = 0; i < N_LMK; i++) if (d_lk[i]) { u32 v = og_lm_code[i].new_w; (void)mwrite(mfd, lo + og_lm_code[i].off, &v, 4); }
            ps("NOT DONE: putback rolled back cleanly\n");
            goto out;
        }
        ps("DONE: put back ogfile4224_all_zv_v1 (stock bytes restored)\n");
    }
#endif
out:
    sc(NR_munmap, mm, (i64)OGALL_AV_BYTES, 0, 0, 0, 0);
    sc(NR_close, mfd, 0, 0, 0, 0, 0);
    sc(NR_close, dfd, 0, 0, 0, 0, 0);
    ps("== done\n");
    ofl();
    sc(NR_close, ofd, 0, 0, 0, 0, 0);
}
