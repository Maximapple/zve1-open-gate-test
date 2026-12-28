/*
 * SPDX-License-Identifier: GPL-3.0-only
 * Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
 * Copyright (C) 2026 Maximapple (contributor; see NOTICE)
 *
 * ZV-E1 2.02 Read-Only My Menu RAM Table Inspector (step m36, mymenu_ram_zv_v1).
 * Zero pwrite64 syscalls compiled in — strictly read-only.
 * Verifies guard bytes at appFw+0x259fa14 (notify) and appFw+0x2dba38c (lock),
 * then dumps the live 6 pages x 7 slots (stride 0x90, 4-byte item IDs) at appFw+0x7e842b0.
 *
 * Freestanding aarch64, zero DT_NEEDED, split-VMA safe.
 * OFFLINE-EMULATED ONLY — not yet tested on physical hardware.
 */
typedef unsigned char u8;
typedef unsigned int u32;
typedef unsigned long long u64;
typedef long long i64;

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
#define AT_FDCWD (-100)
#define O_RDONLY_ 0
#define O_NEW_ (1 | 0x40 | 0x80)

#define MM_TABLE_VA 0x7E842B0UL
#define MM_NOTIFY_VA 0x259FA14UL
#define MM_LOCK_VA 0x2DBA38CUL

static const u8 G_NOTIFY[16] = {
    0xfd, 0x7b, 0xbc, 0xa9, 0xfd, 0x03, 0x00, 0x91,
    0xf5, 0x13, 0x00, 0xf9, 0xb5, 0x03, 0x01, 0x91
};
static const u8 G_LOCK[16] = {
    0xfd, 0x7b, 0xb9, 0xa9, 0xa1, 0xc3, 0x02, 0x90,
    0x21, 0xe0, 0x36, 0x91, 0xfd, 0x03, 0x00, 0x91
};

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
static void pd(u32 v)
{
    char t[12]; int n = 0;
    if (!v) { pc('0'); return; }
    while (v && n < 12) { t[n++] = (char)('0' + v % 10u); v /= 10u; }
    while (n) pc(t[--n]);
}
static void px32(u32 v)
{
    static const char h[] = "0123456789abcdef";
    ps("0x");
    for (int s = 28; s >= 0; s -= 4) pc(h[(v >> s) & 15u]);
}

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

static int find_appfw(u64 *lo_out)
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
            if (!over && ll >= 9) {
                static const char suf[] = "/appFw.so";
                int m = 1;
                for (u32 k = 0; k < 9; k++) if (line[ll - 9 + k] != suf[k]) m = 0;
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

__attribute__((constructor)) static void mm_inspect_main(void)
{
    ofd = sc(NR_openat, AT_FDCWD, (i64)RESULT_PATH, O_NEW_, 0600, 0, 0);
    if (ofd < 0) return;
    ps("readcheck 1 level 36\n== level 36: inspect mymenu_ram_zv_v1 (read-only)\n");
    u64 lo = 0;
    if (!find_appfw(&lo)) {
        ps("!! appFw.so mapping not found\n== level 36 verdict: NOT READY: appFw.so missing\n== done\n");
        ofl(); sc(NR_close, ofd, 0, 0, 0, 0, 0); return;
    }
    i64 mfd = sc(NR_openat, AT_FDCWD, (i64)MEM_PATH, O_RDONLY_, 0, 0, 0);
    if (mfd < 0) {
        ps("!! /proc/self/mem open failed\n== level 36 verdict: NOT READY: mem open failed\n== done\n");
        ofl(); sc(NR_close, ofd, 0, 0, 0, 0, 0); return;
    }
    u8 g1[16], g2[16];
    if (!rd(mfd, lo + MM_NOTIFY_VA, g1, 16) || !eq_b(g1, G_NOTIFY, 16)) {
        ps("!! notify guard mismatch at 0x259fa14\n== level 36 verdict: NOT READY: guard mismatch\n");
        goto out;
    }
    if (!rd(mfd, lo + MM_LOCK_VA, g2, 16) || !eq_b(g2, G_LOCK, 16)) {
        ps("!! lock guard mismatch at 0x2dba38c\n== level 36 verdict: NOT READY: guard mismatch\n");
        goto out;
    }
    for (u32 pg = 0; pg < 6; pg++) {
        u32 row[7];
        if (!rd(mfd, lo + MM_TABLE_VA + (u64)pg * 0x90UL, row, sizeof row)) {
            ps("!! read failed on My Menu page "); pd(pg); ps("\n== level 36 verdict: NOT READY: read failed\n");
            goto out;
        }
        ps("page "); pd(pg); ps(":");
        for (u32 sl = 0; sl < 7; sl++) { pc(' '); px32(row[sl]); }
        pc('\n');
    }
    ps("== level 36 verdict: READY: dumped 6x7 My Menu RAM table (read-only, 0 writes)\n");
out:
    sc(NR_close, mfd, 0, 0, 0, 0, 0);
    ps("== done\n");
    ofl();
    sc(NR_close, ofd, 0, 0, 0, 0, 0);
}
