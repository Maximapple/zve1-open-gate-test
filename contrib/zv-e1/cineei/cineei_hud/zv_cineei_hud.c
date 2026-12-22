/*
 * ZV-E1 2.02 Cine EI live shooting-screen Base ISO HUD fix, volatile RAM only, ONE 4-byte instruction.
 * Primitives follow ../ceiiso/zv_ceiiso.c.
 *
 *   appFw.so VA 0x2496990: e1179f1a (cset w1, eq) -> 01008052 (mov w1, #0)
 *
 * Verified on physical PAL ZV-E1 2.02: restores the live shooting-screen Base ISO readout (e.g. 12800)
 * under Cine EI / Cine EI Quick. Does NOT restore the omitted FX3/FX30 Big-6 "3200EI / 4.0E" overlay.
 *
 *   LEVEL 40: check.    Reads both 16-byte guards and the 4-byte site; writes nothing (/proc/self/mem O_RDONLY).
 *   LEVEL 41: apply.    0x2496990 := 01008052. Only when both guards match and site holds e1179f1a.
 *   LEVEL 42: put back. 0x2496990 := e1179f1a. Only when both guards match and site holds 01008052.
 *
 * The write is read back; if it does not show, the old bytes are restored and read back as well:
 * "NOT DONE: ... put back" or "UNDO INCOMPLETE". Nothing is written when anything is not as designed.
 * Output: the kit's result text, written once to /tmp_wbshd/readcheck_result.txt, created new (O_EXCL):
 * if a result is already there nothing at all is done.
 */
typedef unsigned char u8;
typedef unsigned short u16;
typedef unsigned int u32;
typedef unsigned long long u64;
typedef long long i64;

#include "expected_ch_cineei_hud_zv_v1.h"

#ifndef LEVEL
#define LEVEL 40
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
#define NR_geteuid 175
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

/* ---------------------------------------------------------------- result text */
static char ob[1024];
static u32 on;
static i64 ofd = -1;
static u64 out_total;

static void ofl(void)
{
    u32 d = 0;
    while (ofd >= 0 && d < on) {
        i64 w = sc(NR_write, ofd, (i64)(ob + d), (i64)(on - d), 0, 0, 0);
        if (w == -4) continue; /* EINTR */
        if (w <= 0) break;
        d += (u32)w;
    }
    out_total += d;
    on = 0;
}
static void pc(char c)
{
    if (on >= sizeof ob) ofl();
    ob[on++] = c;
}
static void ps(const char *s)
{
    while (*s) pc(*s++);
}
static void pd(u64 v)
{
    char t[24];
    int n = 0;
    if (!v) { pc('0'); return; }
    while (v && n < 24) { t[n++] = (char)('0' + v % 10u); v /= 10u; }
    while (n) pc(t[--n]);
}
static void px(u64 v)
{
    static const char h[] = "0123456789abcdef";
    int s = 60, started = 0;
    ps("0x");
    for (; s >= 0; s -= 4) {
        u32 nib = (u32)((v >> s) & 15u);
        if (nib || started || s == 0) { pc(h[nib]); started = 1; }
    }
}
static void pbytes(const u8 *b, u32 n)
{
    static const char h[] = "0123456789abcdef";
    for (u32 i = 0; i < n; i++) {
        pc(h[b[i] >> 4]);
        pc(h[b[i] & 15u]);
    }
}

/* ---------------------------------------------------------------- memory */
static i64 memfd = -1;
static u64 lo; /* appFw.so's load base */

static int rd(u64 at, void *dst, u32 n)
{
    u8 *p = (u8 *)dst;
    u32 d = 0;
    while (d < n) {
        i64 r = sc(NR_pread64, memfd, (i64)(p + d), (i64)(n - d), (i64)(at + d), 0, 0);
        if (r == -4) continue; /* EINTR */
        if (r <= 0) return 0;
        d += (u32)r;
    }
    return 1;
}
#if LEVEL != 40
static int wr(u64 at, const void *src, u32 n)
{
    const u8 *p = (const u8 *)src;
    u32 d = 0;
    while (d < n) {
        i64 w = sc(NR_pwrite64, memfd, (i64)(p + d), (i64)(n - d), (i64)(at + d), 0, 0);
        if (w == -4) continue; /* EINTR */
        if (w <= 0) return 0;
        d += (u32)w;
    }
    return 1;
}
#endif

static int eq_bytes(const u8 *a, const u8 *b, u32 n)
{
    for (u32 i = 0; i < n; i++)
        if (a[i] != b[i]) return 0;
    return 1;
}

static void check_maps_line(char *line, u32 ll, u32 *found)
{
    while (ll > 0 && line[ll - 1] == '\r') ll--;
    line[ll] = 0;
    /* start-end perms offset dev inode  path : ends in /appFw.so, perms r-xp, offset 0 */
    if (ll > 9 && line[ll - 9] == '/' && line[ll - 8] == 'a' && line[ll - 7] == 'p' && line[ll - 6] == 'p' && line[ll - 5] == 'F' && line[ll - 4] == 'w' && line[ll - 3] == '.' && line[ll - 2] == 's' && line[ll - 1] == 'o') {
        u32 p = 0, sd = 0;
        u64 start = 0;
        int ok = 1;
        while (p < ll && line[p] != '-') {
            char h = line[p];
            u32 v = (h >= '0' && h <= '9') ? (u32)(h - '0') : (h >= 'a' && h <= 'f') ? (u32)(h - 'a' + 10) : 99u;
            if (v == 99u) { ok = 0; break; }
            start = (start << 4) | v;
            sd++;
            p++;
        }
        if (sd == 0 || p >= ll || line[p] != '-') ok = 0;
        while (ok && p < ll && line[p] != ' ') p++;
        if (ok && p + 6 < ll && line[p] == ' ' && line[p + 1] == 'r' && line[p + 2] == '-' && line[p + 3] == 'x' && line[p + 4] == 'p' && line[p + 5] == ' ') {
            u64 off = 0;
            u32 q = p + 6, od = 0;
            while (q < ll && line[q] != ' ') {
                char h = line[q];
                u32 v = (h >= '0' && h <= '9') ? (u32)(h - '0') : (h >= 'a' && h <= 'f') ? (u32)(h - 'a' + 10) : 99u;
                if (v == 99u) { od = 0; break; }
                off = (off << 4) | v;
                od++;
                q++;
            }
            if (od > 0 && q < ll && line[q] == ' ' && off == 0) { lo = start; (*found)++; }
        }
    }
}

static int find_base(void)
{
    i64 fd = sc(NR_openat, AT_FDCWD, (i64)MAPS_PATH, O_RDONLY_, 0, 0, 0);
    char chunk[1024], line[320];
    u32 ll = 0, found = 0;
    int over = 0;
    i64 got;
    if (fd < 0) return 0;
    for (;;) {
        got = sc(NR_read, fd, (i64)chunk, sizeof chunk, 0, 0, 0);
        if (got == -4) continue; /* EINTR */
        if (got <= 0) break;
        for (i64 k = 0; k < got; k++) {
            char c = chunk[k];
            if (c != '\n') {
                if (ll < sizeof line - 1) line[ll++] = c;
                else over = 1;
                continue;
            }
            if (!over) check_maps_line(line, ll, &found);
            ll = 0;
            over = 0;
        }
    }
    if (!over && ll > 0) check_maps_line(line, ll, &found);
    sc(NR_close, fd, 0, 0, 0, 0, 0);
    return found == 1;
}

/* ---------------------------------------------------------------- the survey */
enum { S_STOCK, S_TARGET, S_OTHER, S_UNREAD };
static u32 guards_bad;
static int site_state;
static u8 site_got[4];

static void check_guard(u32 va, const u8 *want, u32 n)
{
    u8 got[16];
    ps("  guard "); px(va); ps(" ");
    if (!rd(lo + va, got, n)) { ps("!! not readable\n"); guards_bad++; return; }
    pbytes(got, n);
    if (eq_bytes(got, want, n)) ps(" as designed\n");
    else { ps(" !! not as designed\n"); guards_bad++; }
}

static void survey(void)
{
    guards_bad = 0;
    check_guard(CH_G1_VA, ch_g1, CH_G1_LEN);
    check_guard(CH_G2_VA, ch_g2, CH_G2_LEN);
    ps("  site  "); px(CH_PATCH_VA); ps(" ");
    if (!rd(lo + CH_PATCH_VA, site_got, 4)) { ps("!! not readable\n"); site_state = S_UNREAD; return; }
    pbytes(site_got, 4);
    if (eq_bytes(site_got, ch_old, 4)) { site_state = S_STOCK; ps(" STOCK (cset w1, eq)\n"); }
    else if (eq_bytes(site_got, ch_new, 4)) { site_state = S_TARGET; ps(" TARGET (mov w1, #0)\n"); }
    else { site_state = S_OTHER; ps(" !! neither stock nor target\n"); }
}

#if LEVEL != 40
static int put4(const u8 *b, const char *what)
{
    u8 back[4];
    if (!wr(lo + CH_PATCH_VA, b, 4)) { ps("!! the write through /proc/self/mem failed ("); ps(what); ps(")\n"); return 0; }
    if (!rd(lo + CH_PATCH_VA, back, 4)) { ps("!! cannot read back ("); ps(what); ps(")\n"); return 0; }
    if (!eq_bytes(back, b, 4)) { ps("!! the write did not show in the read-back ("); ps(what); ps(")\n"); return 0; }
    return 1;
}
static int restore(const u8 *old_b)
{
    int ok = put4(old_b, "undo");
    ps(ok ? "undo: the site was put back and read back\n" : "!! undo: the site was NOT put back\n");
    return ok;
}
#endif

/* ---------------------------------------------------------------- the levels */
static void level(void)
{
    survey();
#if LEVEL == 40
    if (guards_bad || site_state == S_OTHER || site_state == S_UNREAD) ps("== level 40 verdict: NOT READY: see the lines above\n");
    else if (site_state == S_STOCK) ps("== level 40 verdict: READY: every guard is as in the file and every site holds the stock bytes\n");
    else ps("== level 40 verdict: APPLIED: every site holds the design's bytes\n");
#elif LEVEL == 41
    if (!guards_bad && site_state == S_TARGET) { ps("NOTHING TO DO: every site already holds the target bytes (apply)\n"); return; }
    if (guards_bad || site_state != S_STOCK) { ps("refused: a guard or the site is not as designed (see above); nothing is written\n"); return; }
    ofl();
    if (put4(ch_new, "apply")) {
        survey();
        if (!guards_bad && site_state == S_TARGET) { ps("DONE: every site holds the target bytes (apply)\n"); return; }
        ps("!! the final check failed\n");
    }
    ps(restore(ch_old) ? "NOT DONE: a step failed; every site this run touched was put back\n"
                       : "!! UNDO INCOMPLETE: main-processor memory may be partly changed; cold boot the camera (battery out) before anything else\n");
#else
    if (!guards_bad && site_state == S_STOCK) { ps("NOTHING TO DO: every site already holds the stock bytes (put back)\n"); return; }
    if (guards_bad || site_state != S_TARGET) { ps("refused: the guards and the site are not an applied state (see above); nothing is written\n"); return; }
    ofl();
    if (put4(ch_old, "put back")) {
        survey();
        if (!guards_bad && site_state == S_STOCK) { ps("DONE: every site holds the stock bytes (put back)\n"); return; }
        ps("!! the final check failed\n");
    }
    ps(restore(ch_new) ? "NOT DONE: a step failed; every site this run touched was put back\n"
                       : "!! UNDO INCOMPLETE: main-processor memory may be partly changed; cold boot the camera (battery out) before anything else\n");
#endif
}

static void run(void)
{
    i64 fd = sc(NR_openat, AT_FDCWD, (i64)RESULT_PATH, O_NEW_, 0600, 0, 0); /* O_EXCL */
    if (fd < 0) return;
    ofd = fd;
    ps("readcheck 1 level "); pd(LEVEL); ps("\neuid "); pd((u64)sc(NR_geteuid, 0, 0, 0, 0, 0, 0)); ps("\ncineei_hud "); ps(CH_DESIGN); ps(" for ZV-E1 2.02\n");
    if (!find_base()) {
        ps("!! no single r-xp mapping of appFw.so at file offset 0 in /proc/self/maps; nothing is written\n");
    } else {
        memfd = sc(NR_openat, AT_FDCWD, (i64)MEM_PATH, LEVEL == 40 ? O_RDONLY_ : O_RDWR_, 0, 0, 0);
        if (memfd < 0) ps("!! /proc/self/mem cannot be opened; nothing is written\n");
        else {
            ps("appFw.so base "); px(lo); pc('\n');
            level();
            sc(NR_close, memfd, 0, 0, 0, 0, 0);
        }
    }
    ofl();
    ps("== done, bytes written before this line: "); pd(out_total); ps("\n");
    ofl();
    sc(NR_close, ofd, 0, 0, 0, 0, 0);
    ofd = -1;
}

__attribute__((constructor)) static void zv_cineei_hud_ctor(void) { run(); }
