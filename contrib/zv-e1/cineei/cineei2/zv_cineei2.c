/*
 * ZV-E1 2.02 Cine EI / Cine EI Quick / Base ISO / Exposure Index, volatile RAM only. Research, NEVER RUN on a camera.
 * Own code (the OpenGate Studio helper it replaces, ../cineei/zv_cineei.c, has no rollback). The sites come from expected_ci_cineei2_zv_v1.h (gen_cineei2.py checks them against the firmware file).
 *
 *   LEVEL 40: check. Reads everything, writes nothing, not even the result of /proc/self/mem opened for writing (it is opened read-only).
 *   LEVEL 41: apply. Order: code area (16 bytes at a time), predicate pointers, menu bytes, inhibit counters, cell bytes, undo record, then the 12 instruction words LAST.
 *   LEVEL 42: put back. Order: clamp Log Shooting to <= 1, the 12 instruction words FIRST, cell bytes, counters, menu bytes, predicates, code area, undo record.
 *
 * Every write is journaled (address, the bytes that were there) before it is made, and read back. If any write fails, does not show in the read-back, or the final check fails, the
 * journal is played backwards, each restore read back as well; the result says "NOT DONE: ... put back" or, if a restore failed too, "UNDO INCOMPLETE". Nothing is written when any guard,
 * site or counter is not as designed ("refused ... nothing is written"). Output: the kit's result text ("readcheck 1 level N", "DONE: ...", "NOTHING TO DO", "NOT DONE", "== done"),
 * written once to /tmp_wbshd/readcheck_result.txt, created new (O_EXCL): if a result is already there nothing at all is done.
 * The only things written: those sites, the 256-byte undo area at 0x9691e00 (free .bss), and, at put back, the live Log Shooting word and the persistent unit's value clamped to <= 1.
 */
typedef unsigned char u8;
typedef unsigned short u16;
typedef unsigned int u32;
typedef unsigned long long u64;
typedef long long i64;

#include "expected_ci_cineei2_zv_v1.h"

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

#define UNDO_MAGIC 0x32454943u /* "CIE2" */
#define UNDO_VERSION 1u
#define MASK_CTR_BYTES ((CI_NCTR + 7u) / 8u)
#define MASK_FLAG_BYTES ((CI_NFLAG + 7u) / 8u)
#define UNDO_MASK_AT 32u /* byte offset of the counter mask; the flag mask follows it, 16-byte aligned */
#define UNDO_FLAG_AT (UNDO_MASK_AT + ((MASK_CTR_BYTES + 15u) / 16u) * 16u)
#define UNDO_BYTES (UNDO_FLAG_AT + ((MASK_FLAG_BYTES + 15u) / 16u) * 16u)

_Static_assert(UNDO_BYTES <= CI_UNDO_SIZE, "undo record does not fit its area");
_Static_assert(CI_CAVE_SIZE % 16u == 0u, "code area is written in 16-byte units");
_Static_assert(CI_JMAX >= CI_CAVE_SIZE / 16u + CI_NPRED + CI_NUI + CI_NCTR + CI_NFLAG + UNDO_BYTES / 16u + CI_NHOOK + 2u, "journal too small");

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
static char ob[2048];
static u32 on;
static i64 ofd = -1;
static u64 out_total;
static u32 nproblems;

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
static void prob(const char *what, u64 shown, const char *why)
{
    ps("!! "); ps(what); px(shown); ps(": "); ps(why); pc('\n');
    nproblems++;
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
static int eq(const u8 *a, const u8 *b, u32 n)
{
    for (u32 i = 0; i < n; i++)
        if (a[i] != b[i]) return 0;
    return 1;
}
static int is_zero(const u8 *a, u32 n)
{
    for (u32 i = 0; i < n; i++)
        if (a[i]) return 0;
    return 1;
}
__attribute__((unused)) static void cp(u8 *d, const u8 *s, u32 n)
{
    for (u32 i = 0; i < n; i++) d[i] = s[i];
}
static u32 ld32(const u8 *p) { return (u32)p[0] | ((u32)p[1] << 8) | ((u32)p[2] << 16) | ((u32)p[3] << 24); }
__attribute__((unused)) static void st32(u8 *p, u32 v) { p[0] = (u8)v; p[1] = (u8)(v >> 8); p[2] = (u8)(v >> 16); p[3] = (u8)(v >> 24); }

#if LEVEL != 40
static void sync_code(u64 at, u32 n)
{
    u64 a = at & ~63ULL, e = at + n;
    for (u64 x = a; x < e; x += 64) __asm__ volatile("dc cvau, %0" ::"r"(x) : "memory");
    __asm__ volatile("dsb ish" ::: "memory");
    for (u64 x = a; x < e; x += 64) __asm__ volatile("ic ivau, %0" ::"r"(x) : "memory");
    __asm__ volatile("dsb ish\n\tisb" ::: "memory");
}

struct jent {
    u64 at;
    u8 n;
    u8 old[16];
};
static struct jent jr[CI_JMAX];
static u32 nj;

/* One journaled, read-back write of n <= 16 bytes at lo + va. An address whose bytes already are the wanted ones is not written (and not journaled). */
static int put(const char *what, u32 va, const void *bytes, u32 n)
{
    u8 old[16], back[16];
    u64 at = lo + va;
    if (n == 0 || n > 16u) { prob(what, va, "internal: bad length"); return 0; }
    if (!rd(at, old, n)) { prob(what, va, "cannot read the bytes that are there"); return 0; }
    if (eq(old, (const u8 *)bytes, n)) return 1;
    if (nj >= CI_JMAX) { prob(what, va, "internal: journal full"); return 0; }
    jr[nj].at = at;
    jr[nj].n = (u8)n;
    cp(jr[nj].old, old, n);
    nj++; /* journaled BEFORE the write: whatever the write does, the restore covers it */
    if (!wr(at, bytes, n)) { prob(what, va, "the write through /proc/self/mem failed"); return 0; }
    if (va < CI_RX_END) sync_code(at, n);
    if (!rd(at, back, n) || !eq(back, (const u8 *)bytes, n)) { prob(what, va, "the write did not show in the read-back"); return 0; }
    return 1;
}

/* Play the journal backwards. Returns 1 if every restore was read back. */
static int rollback(void)
{
    int bad = 0;
    u32 total = nj;
    while (nj > 0) {
        struct jent *e = &jr[--nj];
        u8 back[16];
        int ok = wr(e->at, e->old, e->n) && rd(e->at, back, e->n) && eq(back, e->old, e->n);
        if (e->at - lo < CI_RX_END) sync_code(e->at, e->n);
        if (!ok) {
            ps("!! undo "); px(e->at - lo); ps(": NOT put back\n");
            bad++;
        }
    }
    ps("undo: "); pd(total); ps(" journaled writes played backwards, "); pd((u64)bad); ps(" not read back\n");
    return !bad;
}

/* A counter changed by one, decided on what is there at the moment of the write (the engine may have moved it since the survey): from 1..CI_CTR_MAX_OLD down by one (dir -1) or from
 * 0..CI_CTR_MAX_OLD-1 up by one (dir +1); a counter that is 0 when it should go down is left alone (*did = 0); one outside the range stops the run. *prev gets the value that was there. */
static int step_counter(u32 va, u32 id, int dir, u32 *prev, int *did)
{
    u8 b[4];
    u32 cur;
    *did = 0;
    if (!rd(lo + va, b, 4)) { prob("counter ", id, "cannot read"); return 0; }
    cur = (u32)b[0] | ((u32)b[1] << 8) | ((u32)b[2] << 16) | ((u32)b[3] << 24);
    *prev = cur;
    if (dir < 0 && cur == 0) return 1;
    if (cur > CI_CTR_MAX_OLD) { prob("counter ", id, "is not in the range this design lowers or raises"); return 0; }
    cur = dir < 0 ? cur - 1u : cur + 1u;
    b[0] = (u8)cur; b[1] = (u8)(cur >> 8); b[2] = (u8)(cur >> 16); b[3] = (u8)(cur >> 24);
    if (!put("counter ", va, b, 4)) return 0;
    *did = 1;
    return 1;
}

/* A cell byte (an item / choice 'unavailable' byte of the menu's state objects: non-zero = greyed) moved to `to`, 1 -> 0 on apply and 0 -> 1 on put back, decided on what is there at the moment of the write; a byte that is already the target is left alone (*did = 0). */
static int step_flag(u32 va, u8 to, u8 *prev, int *did)
{
    u8 cur;
    *did = 0;
    if (!rd(lo + va, &cur, 1)) { prob("cell byte ", va, "cannot read"); return 0; }
    *prev = cur;
    if (cur == to) return 1;
    if (cur != (u8)(1 - to)) { prob("cell byte ", va, "is neither 0 nor 1"); return 0; }
    if (!put("cell byte ", va, &to, 1)) return 0;
    *did = 1;
    return 1;
}
#endif

/* ---------------------------------------------------------------- the camera process */
static void check_maps_line(char *line, u32 ll, u32 *found)
{
    while (ll > 0 && line[ll - 1] == '\r') ll--;
    line[ll] = 0;
    /* start-end perms offset dev inode  path : the path ends in /appFw.so, perms r-xp, offset 0 */
    if (ll > 9 && line[ll - 9] == '/' && line[ll - 8] == 'a' && line[ll - 7] == 'p' && line[ll - 6] == 'p' && line[ll - 5] == 'F' && line[ll - 4] == 'w' && line[ll - 3] == '.' && line[ll - 2] == 's' && line[ll - 1] == 'o') {
        u32 p = 0, sd = 0;
        u64 start = 0;
        int ok = 1;
        while (p < ll && line[p] != '-') {
            char h = line[p];
            u32 v = (h >= '0' && h <= '9') ? (u32)(h - '0') : (h >= 'a' && h <= 'f') ? (u32)(h - 'a' + 10) : 99u;
            if (v == 99u || start > (0xFFFFFFFFFFFFFFFFULL >> 4)) { ok = 0; break; }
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
                if (v == 99u || off > (0xFFFFFFFFFFFFFFFFULL >> 4)) { od = 0; break; }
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
    int over = 0, rerr = 0;
    i64 got;
    if (fd < 0) return 0;
    for (;;) {
        got = sc(NR_read, fd, (i64)chunk, sizeof chunk, 0, 0, 0);
        if (got == -4) continue; /* EINTR */
        if (got < 0) { rerr = 1; break; }
        if (got == 0) break;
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
    if (!rerr && !over && ll > 0) check_maps_line(line, ll, &found);
    sc(NR_close, fd, 0, 0, 0, 0, 0);
    return !rerr && found == 1;
}

/* ---------------------------------------------------------------- the survey of every site */
enum { G_STOCK, G_TARGET, G_MIXED, G_OTHER };
static const char *const gname[] = { "STOCK", "TARGET", "MIXED (some stock, some target)", "OTHER" };

static int g_cave, g_hooks, g_ui, g_preds;
static u32 n_cave_t, n_hooks_t, n_ui_t, n_preds_t;
static u32 ctr_old[CI_NCTR];
static u8 ctr_kind[CI_NCTR]; /* 0: counter is 0 (nothing to lower), 1: 1..CI_CTR_MAX_OLD, 2: other (refuse) */
static u8 flag_val[CI_NFLAG];
static u32 flags_other, ctr_other, guards_bad, ctr_lowerable, flag_zero;
static int undo_kind; /* 0 all zero, 1 valid record, 2 anything else */
static u8 undo_buf[CI_UNDO_SIZE];
static u32 ram_log, ram_base_iso, pu_val;
static u64 pu_ptr;
static int pu_ok;

static int grp(u32 stock, u32 target, u32 other)
{
    if (other) return G_OTHER;
    if (stock && target) return G_MIXED;
    return target ? G_TARGET : G_STOCK;
}

static u32 undo_sum(const u8 *b)
{
    u32 s = 0x5A5AA5A5u;
    for (u32 i = 0; i < UNDO_BYTES; i++)
        if (i < 28u || i >= UNDO_MASK_AT) s = (s << 5 | s >> 27) ^ b[i] ^ (i * 2654435761u);
    return s;
}

static void survey(void)
{
    u8 b[16];
    u32 s, t, o;
    guards_bad = 0;
    for (u32 i = 0; i < CI_NGUARD; i++) {
        u8 g[16];
        if (!rd(lo + ci_guards[i].va, g, ci_guards[i].len) || !eq(g, ci_guards[i].bytes, ci_guards[i].len)) {
            prob("guard ", ci_guards[i].va, "differs from the 2.02 file (or cannot be read)");
            guards_bad++;
        }
    }
    s = t = o = 0;
    for (u32 u = 0; u < CI_CAVE_SIZE / 16u; u++) {
        if (!rd(lo + CI_CAVE_VA + 16u * u, b, 16)) { o++; continue; }
        if (eq(b, ci_cave_stock + 16u * u, 16)) s++;
        else if (eq(b, ci_cave_patch + 16u * u, 16)) t++;
        else o++;
    }
    n_cave_t = t;
    g_cave = grp(s, t, o);
    s = t = o = 0;
    for (u32 i = 0; i < CI_NHOOK; i++) {
        if (!rd(lo + ci_hooks[i].va, b, 4)) { o++; continue; }
        u32 w = ld32(b);
        if (w == ci_hooks[i].old) s++;
        else if (w == ci_hooks[i].nw) t++;
        else o++;
    }
    n_hooks_t = t;
    g_hooks = grp(s, t, o);
    s = t = o = 0;
    for (u32 i = 0; i < CI_NUI; i++) {
        if (!rd(lo + ci_ui[i].va, b, 1)) { o++; continue; }
        if (b[0] == ci_ui[i].old) s++;
        else if (b[0] == ci_ui[i].nw) t++;
        else o++;
    }
    n_ui_t = t;
    g_ui = grp(s, t, o);
    s = t = o = 0;
    for (u32 i = 0; i < CI_NPRED; i++) {
        u8 q[8];
        u64 v = 0;
        if (!rd(lo + ci_preds[i].va, q, 8)) { o++; continue; }
        v = (u64)ld32(q) | ((u64)ld32(q + 4) << 32);
        if (v == lo + ci_preds[i].old_off) s++;
        else if (v == lo + ci_preds[i].nw_off) t++;
        else o++;
    }
    n_preds_t = t;
    g_preds = grp(s, t, o);
    ctr_other = ctr_lowerable = 0;
    for (u32 i = 0; i < CI_NCTR; i++) {
        if (!rd(lo + ci_ctrs[i].va, b, 4)) { ctr_old[i] = 0xFFFFFFFFu; ctr_kind[i] = 2; ctr_other++; continue; }
        ctr_old[i] = ld32(b);
        ctr_kind[i] = ctr_old[i] == 0 ? 0 : (ctr_old[i] <= CI_CTR_MAX_OLD ? 1 : 2);
        if (ctr_kind[i] == 2) ctr_other++;
        if (ctr_kind[i] == 1) ctr_lowerable++;
    }
    flags_other = flag_zero = 0;
    for (u32 k = 0; k < CI_NSPAN; k++) {
        u8 sp[32];
        if (ci_spans[k].len > sizeof sp || !rd(lo + ci_spans[k].va, sp, ci_spans[k].len)) {
            for (u32 j = 0; j < ci_spans[k].len; j++) flag_val[ci_spans[k].bit_base + j] = 0xFF;
            flags_other += ci_spans[k].len;
            continue;
        }
        for (u32 j = 0; j < ci_spans[k].len; j++) {
            flag_val[ci_spans[k].bit_base + j] = sp[j];
            if (sp[j] > 1) flags_other++;
            if (sp[j] == CI_FLAG_STOCK) flag_zero++;
        }
    }
    if (!rd(lo + CI_UNDO_VA, undo_buf, CI_UNDO_SIZE)) undo_kind = 2;
    else if (is_zero(undo_buf, CI_UNDO_SIZE)) undo_kind = 0;
    else if (ld32(undo_buf) == UNDO_MAGIC && ld32(undo_buf + 4) == UNDO_VERSION && ld32(undo_buf + 8) == 1u && ld32(undo_buf + 16) == CI_NCTR && ld32(undo_buf + 20) == CI_NFLAG &&
             ld32(undo_buf + 28) == undo_sum(undo_buf) && is_zero(undo_buf + UNDO_BYTES, CI_UNDO_SIZE - UNDO_BYTES))
        undo_kind = 1;
    else undo_kind = 2;
    ram_log = ram_base_iso = 0;
    rd(lo + CI_RAM_LOG_VA, b, 4); ram_log = ld32(b);
    rd(lo + CI_RAM_BASE_ISO_VA, b, 4); ram_base_iso = ld32(b);
    pu_ptr = 0; pu_val = 0; pu_ok = 0;
    {
        u8 q[8];
        if (rd(lo + CI_PU_PTR_VA, q, 8)) {
            pu_ptr = (u64)ld32(q) | ((u64)ld32(q + 4) << 32);
            if (pu_ptr && rd(pu_ptr, b, 4)) { pu_val = ld32(b); pu_ok = 1; }
        }
    }
}

static void report(void)
{
    ps("cave "); ps(gname[g_cave]); ps(" ("); pd(n_cave_t); ps("/"); pd(CI_CAVE_SIZE / 16u); ps(" units at target)\n");
    ps("hooks "); ps(gname[g_hooks]); ps(" ("); pd(n_hooks_t); ps("/"); pd(CI_NHOOK); ps(" at target)\n");
    ps("menu bytes "); ps(gname[g_ui]); ps(" ("); pd(n_ui_t); ps("/"); pd(CI_NUI); ps(" at target)\n");
    ps("predicates "); ps(gname[g_preds]); ps(" ("); pd(n_preds_t); ps("/"); pd(CI_NPRED); ps(" at target)\n");
    ps("counters: "); pd(ctr_lowerable); ps(" can be lowered (1.."); pd(CI_CTR_MAX_OLD); ps("), "); pd(CI_NCTR - ctr_lowerable - ctr_other); ps(" are 0, "); pd(ctr_other); ps(" are none of these\n");
    ps("cell bytes: "); pd(flag_zero); ps(" of "); pd(CI_NFLAG); ps(" are 1 (greyed, to be cleared), "); pd(flags_other); ps(" are neither 0 nor 1\n");
    ps("undo area: "); ps(undo_kind == 0 ? "empty" : undo_kind == 1 ? "a valid record" : "NOT EMPTY AND NOT A VALID RECORD"); pc('\n');
    ps("guards: "); pd(guards_bad); ps(" of "); pd(CI_NGUARD); ps(" differ\n");
    ps("live: Log Shooting word "); pd(ram_log); ps(", Base ISO word "); pd(ram_base_iso); ps(", persistent unit "); if (pu_ok) pd(pu_val); else ps("not readable"); pc('\n');
    for (u32 i = 0; i < CI_NCTR; i++) {
        ps("ctr "); pd(ci_ctrs[i].id); ps(" = "); pd(ctr_old[i] == 0xFFFFFFFFu ? 0u : ctr_old[i]); ps(ctr_kind[i] == 1 ? "  lowerable" : ctr_kind[i] == 0 ? "  zero" : "  OTHER"); pc('\n');
    }
}

static int all_stock(void) { return g_cave == G_STOCK && g_hooks == G_STOCK && g_ui == G_STOCK && g_preds == G_STOCK; }
__attribute__((unused)) static int all_target(void) { return g_cave == G_TARGET && g_hooks == G_TARGET && g_ui == G_TARGET && g_preds == G_TARGET; }
static int any_other(void) { return g_cave == G_OTHER || g_hooks == G_OTHER || g_ui == G_OTHER || g_preds == G_OTHER || undo_kind == 2 || guards_bad || ctr_other || flags_other; }

#if LEVEL != 40
/* ---------------------------------------------------------------- writing */
static u32 ctr_prev[CI_NCTR];
static u8 flag_prev[CI_NFLAG];
static void remember(void)
{
    for (u32 i = 0; i < CI_NCTR; i++) ctr_prev[i] = ctr_old[i];
    for (u32 i = 0; i < CI_NFLAG; i++) flag_prev[i] = flag_val[i];
}
#endif
#if LEVEL == 41
static u8 ctr_mask[MASK_CTR_BYTES], flag_mask[MASK_FLAG_BYTES];

static void make_undo(u8 *rec)
{
    for (u32 i = 0; i < CI_UNDO_SIZE; i++) rec[i] = 0;
    st32(rec, UNDO_MAGIC);
    st32(rec + 4, UNDO_VERSION);
    st32(rec + 8, 1u);
    st32(rec + 12, ram_log);
    st32(rec + 16, CI_NCTR);
    st32(rec + 20, CI_NFLAG);
    for (u32 i = 0; i < MASK_CTR_BYTES; i++) rec[UNDO_MASK_AT + i] = ctr_mask[i];
    for (u32 i = 0; i < MASK_FLAG_BYTES; i++) rec[UNDO_FLAG_AT + i] = flag_mask[i];
    st32(rec + 28, undo_sum(rec));
}

static int write_undo(const u8 *rec)
{
    /* the unit with the magic last: a record that is cut short is not valid */
    for (u32 u = 1; u < UNDO_BYTES / 16u; u++)
        if (!put("undo unit ", CI_UNDO_VA + 16u * u, rec + 16u * u, 16)) return 0;
    return put("undo unit ", CI_UNDO_VA, rec, 16);
}
#endif

#if LEVEL == 41
static int apply_all(void)
{
    u8 rec[CI_UNDO_SIZE];
    for (u32 u = 0; u < CI_CAVE_SIZE / 16u; u++)
        if (!put("cave unit ", CI_CAVE_VA + 16u * u, ci_cave_patch + 16u * u, 16)) return 0;
    ps("code area written and read back\n");
    for (u32 i = 0; i < CI_NPRED; i++) {
        u8 q[8];
        u64 v = lo + ci_preds[i].nw_off;
        st32(q, (u32)v); st32(q + 4, (u32)(v >> 32));
        if (!put("predicate ", ci_preds[i].va, q, 8)) return 0;
    }
    ps("predicates written and read back\n");
    for (u32 i = 0; i < CI_NUI; i++)
        if (!put("menu byte ", ci_ui[i].va, &ci_ui[i].nw, 1)) return 0;
    ps("menu bytes written and read back\n");
    for (u32 i = 0; i < MASK_CTR_BYTES; i++) ctr_mask[i] = 0;
    for (u32 i = 0; i < MASK_FLAG_BYTES; i++) flag_mask[i] = 0;
    for (u32 i = 0; i < CI_NCTR; i++) {
        int did;
        if (ctr_kind[i] != 1) continue;
        if (!step_counter(ci_ctrs[i].va, ci_ctrs[i].id, -1, &ctr_prev[i], &did)) return 0;
        if (did) ctr_mask[i >> 3] = (u8)(ctr_mask[i >> 3] | (1u << (i & 7u)));
    }
    ps("counters lowered by one and read back\n");
    for (u32 k = 0; k < CI_NSPAN; k++)
        for (u32 j = 0; j < ci_spans[k].len; j++) {
            u32 bit = ci_spans[k].bit_base + j;
            int did;
            if (flag_val[bit] != CI_FLAG_STOCK) continue;
            if (!step_flag(ci_spans[k].va + j, CI_FLAG_TARGET, &flag_prev[bit], &did)) return 0;
            if (did) flag_mask[bit >> 3] = (u8)(flag_mask[bit >> 3] | (1u << (bit & 7u)));
        }
    ps("cell bytes set and read back\n");
    make_undo(rec);
    if (!write_undo(rec)) return 0;
    ps("undo record written and read back\n");
    for (u32 i = 0; i < CI_NHOOK; i++) {
        u8 q[4];
        st32(q, ci_hooks[i].nw);
        if (!put("hook ", ci_hooks[i].va, q, 4)) return 0;
    }
    ps("instruction words written last and read back\n");
    /* the whole thing once more from scratch */
    survey();
    if (!all_target() || undo_kind != 1 || any_other()) { prob("final check ", 0, "a site does not hold the design's bytes"); return 0; }
    for (u32 i = 0; i < CI_NCTR; i++) {
        u32 want = ((ctr_mask[i >> 3] >> (i & 7u)) & 1u) ? ctr_prev[i] - 1u : ctr_prev[i];
        if (ctr_old[i] != want) { prob("final check counter ", ci_ctrs[i].id, "not as lowered"); return 0; }
    }
    for (u32 b = 0; b < CI_NFLAG; b++) {
        u8 want = ((flag_mask[b >> 3] >> (b & 7u)) & 1u) ? CI_FLAG_TARGET : flag_prev[b];
        if (flag_val[b] != want) { prob("final check cell byte ", b, "not as set"); return 0; }
    }
    return 1;
}
#endif

#if LEVEL == 42
static u8 undo_prev[CI_UNDO_SIZE];
static int putback_all(void)
{
    for (u32 i = 0; i < CI_UNDO_SIZE; i++) undo_prev[i] = undo_buf[i];
    u32 one = 1;
    u8 q4[4], zero[16];
    for (u32 i = 0; i < 16; i++) zero[i] = 0;
    st32(q4, one);
    if (ram_log > 1u && !put("Log Shooting word ", CI_RAM_LOG_VA, q4, 4)) return 0;
    if (pu_ok && pu_val >= 2u && pu_val <= 3u) {
        /* the persistent unit is on the heap: journaled like the rest, address shown as its low 32 bits */
        u64 at = pu_ptr;
        u8 old[4], back[4];
        if (!rd(at, old, 4) || nj >= CI_JMAX) { prob("persistent unit ", (u32)at, "cannot read, or the journal is full"); return 0; }
        jr[nj].at = at; jr[nj].n = 4; cp(jr[nj].old, old, 4); nj++;
        if (!wr(at, q4, 4) || !rd(at, back, 4) || !eq(back, q4, 4)) { prob("persistent unit ", (u32)at, "the clamp did not hold"); return 0; }
    }
    ps("Log Shooting clamped to <= 1\n");
    for (u32 i = 0; i < CI_NHOOK; i++) {
        u8 q[4];
        st32(q, ci_hooks[i].old);
        if (!put("hook ", ci_hooks[i].va, q, 4)) return 0;
    }
    ps("instruction words restored first and read back\n");
    for (u32 k = 0; k < CI_NSPAN; k++)
        for (u32 j = 0; j < ci_spans[k].len; j++) {
            u32 bit = ci_spans[k].bit_base + j;
            int did;
            if (!((undo_buf[UNDO_FLAG_AT + (bit >> 3)] >> (bit & 7u)) & 1u)) continue;
            if (!step_flag(ci_spans[k].va + j, CI_FLAG_STOCK, &flag_prev[bit], &did)) return 0;
        }
    ps("cell bytes restored and read back\n");
    for (u32 i = 0; i < CI_NCTR; i++) {
        int did;
        if (!((undo_buf[UNDO_MASK_AT + (i >> 3)] >> (i & 7u)) & 1u)) continue;
        if (!step_counter(ci_ctrs[i].va, ci_ctrs[i].id, +1, &ctr_prev[i], &did)) return 0;
    }
    ps("counters raised by one and read back\n");
    for (u32 i = 0; i < CI_NUI; i++)
        if (!put("menu byte ", ci_ui[i].va, &ci_ui[i].old, 1)) return 0;
    for (u32 i = 0; i < CI_NPRED; i++) {
        u8 q[8];
        u64 v = lo + ci_preds[i].old_off;
        st32(q, (u32)v); st32(q + 4, (u32)(v >> 32));
        if (!put("predicate ", ci_preds[i].va, q, 8)) return 0;
    }
    for (u32 u = 0; u < CI_CAVE_SIZE / 16u; u++)
        if (!put("cave unit ", CI_CAVE_VA + 16u * u, ci_cave_stock + 16u * u, 16)) return 0;
    ps("menu bytes, predicates and code area restored and read back\n");
    for (u32 u = 0; u < CI_UNDO_SIZE / 16u; u++)
        if (!put("undo unit ", CI_UNDO_VA + 16u * u, zero, 16)) return 0;
    ps("undo record cleared and read back\n");
    survey();
    if (!all_stock() || undo_kind != 0 || guards_bad) { prob("final check ", 0, "a site does not hold the stock bytes"); return 0; }
    for (u32 i = 0; i < CI_NCTR; i++) {
        u32 want = ((undo_prev[UNDO_MASK_AT + (i >> 3)] >> (i & 7u)) & 1u) ? ctr_prev[i] + 1u : ctr_prev[i];
        if (ctr_old[i] != want) { prob("final check counter ", ci_ctrs[i].id, "not as raised"); return 0; }
    }
    for (u32 b = 0; b < CI_NFLAG; b++) {
        u8 want = ((undo_prev[UNDO_FLAG_AT + (b >> 3)] >> (b & 7u)) & 1u) ? CI_FLAG_STOCK : flag_prev[b];
        if (flag_val[b] != want) { prob("final check cell byte ", b, "not as restored"); return 0; }
    }
    return 1;
}
#endif

/* ---------------------------------------------------------------- the levels */
static void level(void)
{
#if LEVEL == 40
    survey();
    report();
    if (any_other() || g_cave == G_MIXED || g_hooks == G_MIXED || g_ui == G_MIXED || g_preds == G_MIXED) {
        ps("== level 40 verdict: NOT READY: see the lines above\n");
    } else if (all_stock() && undo_kind == 0) {
        ps("== level 40 verdict: READY: every guard is as in the file and every site holds the stock bytes\n");
    } else if (all_target() && undo_kind == 1) {
        ps("== level 40 verdict: APPLIED: every site holds the design's bytes\n");
    } else {
        ps("== level 40 verdict: PARTLY APPLIED: some sites hold the stock bytes, some the design's\n");
    }
#else
    survey();
    report();
#if LEVEL == 41
    if (all_target() && undo_kind == 1 && !guards_bad && !ctr_other && !flags_other) { ps("NOTHING TO DO: every site already holds the target bytes (apply)\n"); return; }
    if (!all_stock() || undo_kind != 0 || any_other()) { ps("refused: a guard, a site, a counter or the undo area is not as designed (see above); nothing is written\n"); return; }
    ofl(); /* what was found is on file before the first write */
    remember();
    if (apply_all()) { ps("DONE: every site holds the target bytes (apply)\n"); return; }
#else
    if (all_stock() && undo_kind == 0 && !guards_bad && !flags_other && !ctr_other) { ps("NOTHING TO DO: every site already holds the target bytes (put back)\n"); return; }
    if (undo_kind != 1 || any_other() || g_cave == G_MIXED || g_hooks == G_MIXED || g_ui == G_MIXED || g_preds == G_MIXED) {
        ps("refused: the sites are not an applied state with a valid undo record (see above); nothing is written\n");
        return;
    }
    ofl();
    remember();
    if (putback_all()) { ps("DONE: every site holds the target bytes (put back)\n"); return; }
#endif
    ps(rollback() ? "NOT DONE: a step failed; every site this run touched was put back\n"
                  : "!! UNDO INCOMPLETE: main-processor memory may be partly changed; cold boot the camera (battery out) before anything else\n");
#endif
}

static void run(void)
{
    i64 fd = sc(NR_openat, AT_FDCWD, (i64)RESULT_PATH, O_NEW_, 0600, 0, 0); /* O_EXCL: a result already there means do nothing at all */
    if (fd < 0) return;
    ofd = fd;
    ps("readcheck 1 level "); pd(LEVEL); ps("\neuid "); pd((u64)sc(NR_geteuid, 0, 0, 0, 0, 0, 0)); ps("\ncineei2 "); ps(CI_DESIGN); ps(" for ZV-E1 2.02\n");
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

__attribute__((constructor)) static void zv_cineei2_ctor(void) { run(); }
