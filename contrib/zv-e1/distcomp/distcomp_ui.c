/*
 * SPDX-License-Identifier: GPL-3.0-only
 * Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
 * Copyright (C) 2026 Maximapple (contributor; see NOTICE)
 *
 * ZV-E1 2.02 Lens Distortion Comp. UI unlock (appFw.so, volatile RAM only).
 * Freestanding aarch64, zero DT_NEEDED, split-VMA safe, full guards + rollback.
 * Keeps 0x555e398 -> 0x1d31434 untouched.
 *
 *   LEVEL 36: check.    Read-only verification of 11+2 guards, kept ptr, 5 RELRO ptrs, 1 code site.
 *   LEVEL 37: apply.    5 RELRO ptrs + 0x329ab94 + runtime BSS inhibit clears (with rollback on failure).
 *   LEVEL 38: put back. Restores 0x329ab94 + 5 RELRO ptrs (BSS flags reset on cold boot).
 *
 * OFFLINE-EMULATED ONLY — not yet tested on physical hardware.
 */
typedef unsigned char u8;
typedef unsigned int u32;
typedef unsigned long long u64;
typedef long long i64;

#include "expected_dc_distcomp_ui_zv_v1.h"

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

static i64 memfd = -1;
static u64 lo;

static int rd(u64 at, void *dst, u32 n)
{
    u8 *p = (u8 *)dst;
    u32 d = 0;
    while (d < n) {
        i64 r = sc(NR_pread64, memfd, (i64)(p + d), (i64)(n - d), (i64)(at + d), 0, 0);
        if (r == -4) continue;
        if (r <= 0) return 0;
        d += (u32)r;
    }
    return 1;
}
#if LEVEL != 36
static int wr(u64 at, const void *src, u32 n)
{
    const u8 *p = (const u8 *)src;
    u32 d = 0;
    while (d < n) {
        i64 w = sc(NR_pwrite64, memfd, (i64)(p + d), (i64)(n - d), (i64)(at + d), 0, 0);
        if (w == -4) continue;
        if (w <= 0) return 0;
        d += (u32)w;
    }
    return 1;
}
#endif

static int eq_b(const u8 *a, const u8 *b, u32 n)
{
    for (u32 i = 0; i < n; i++) if (a[i] != b[i]) return 0;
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

/* Split-VMA safe appFw.so load base finder: matches file offset 0 mapping ending with "/appFw.so". */
static int find_appfw(void)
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
                        if (*p++ == ' ' && parse_hex(&p, &off) && off == 0 && b > a) {
                            lo = a; found = 1;
                        }
                    }
                }
            }
            ll = 0; over = 0;
        }
    }
    sc(NR_close, fd, 0, 0, 0, 0, 0);
    return found;
}

static int check_guards(void)
{
    u8 buf[16];
    for (u32 i = 0; i < sizeof dc_guards / sizeof dc_guards[0]; i++) {
        const struct dc_guard *g = &dc_guards[i];
        if (!rd(lo + g->va, buf, g->len) || !eq_b(buf, g->bytes, g->len)) {
            ps("!! guard mismatch at "); px(g->va); ps("\n");
            return 0;
        }
    }
    for (u32 i = 0; i < sizeof dc_code_guards / sizeof dc_code_guards[0]; i++) {
        const struct dc_guard *g = &dc_code_guards[i];
        if (!rd(lo + g->va, buf, g->len) || !eq_b(buf, g->bytes, g->len)) {
            ps("!! code guard mismatch at "); px(g->va); ps("\n");
            return 0;
        }
    }
    u64 kp = 0;
    if (!rd(lo + DC_KEPT_VA, &kp, 8) || kp != lo + DC_KEPT_OFF) {
        ps("!! kept ptr 0x555e398 mismatch\n");
        return 0;
    }
    return 1;
}

static int inspect_sites(u32 *n_stock, u32 *n_applied, u32 *n_other)
{
    *n_stock = *n_applied = *n_other = 0;
    for (u32 i = 0; i < sizeof dc_relro / sizeof dc_relro[0]; i++) {
        const struct dc_relro *r = &dc_relro[i];
        u64 v = 0, nxt = 0;
        if (!rd(lo + r->va, &v, 8)) { (*n_other)++; return 0; }
        if (r->chk_next && (!rd(lo + r->va + 8, &nxt, 8) || nxt != 0)) {
            ps("!! relro+8 nonzero at "); px(r->va); ps("\n");
            (*n_other)++; return 0;
        }
        if (v == lo + r->old_off) (*n_stock)++;
        else if (v == lo + r->new_off) (*n_applied)++;
        else { ps("!! unexpected relro at "); px(r->va); ps("\n"); (*n_other)++; }
    }
    u32 cw = 0;
    if (!rd(lo + DC_CODE_VA, &cw, 4)) { (*n_other)++; return 0; }
    if (cw == DC_CODE_OLD) (*n_stock)++;
    else if (cw == DC_CODE_NEW) (*n_applied)++;
    else { ps("!! unexpected code word at 0x329ab94\n"); (*n_other)++; }
    return 1;
}

__attribute__((constructor)) static void dc_ui_main(void)
{
    ofd = sc(NR_openat, AT_FDCWD, (i64)RESULT_PATH, O_NEW_, 0600, 0, 0);
    if (ofd < 0) return;
#if LEVEL == 36
    ps("readcheck 1 level 36\n== level 36: check " DC_UI_DESIGN " (read-only)\n");
#elif LEVEL == 37
    ps("readcheck 1 level 37\n== level 37: apply " DC_UI_DESIGN "\n");
#else
    ps("readcheck 1 level 38\n== level 38: put back " DC_UI_DESIGN "\n");
#endif
    if (!find_appfw()) {
        ps("!! appFw.so mapping not found; nothing is written\n");
#if LEVEL == 36
        ps("== level 36 verdict: NOT READY: appFw.so missing\n");
#endif
        ps("== done\n"); ofl(); sc(NR_close, ofd, 0, 0, 0, 0, 0); return;
    }
    memfd = sc(NR_openat, AT_FDCWD, (i64)MEM_PATH, (LEVEL == 36) ? O_RDONLY_ : O_RDWR_, 0, 0, 0);
    if (memfd < 0) {
        ps("!! /proc/self/mem open failed; nothing is written\n");
#if LEVEL == 36
        ps("== level 36 verdict: NOT READY: mem open failed\n");
#endif
        ps("== done\n"); ofl(); sc(NR_close, ofd, 0, 0, 0, 0, 0); return;
    }
    u32 total = (u32)(sizeof dc_relro / sizeof dc_relro[0]) + 1u;
    u32 ns = 0, na = 0, no = 0;
    if (!check_guards()) {
#if LEVEL == 36
        ps("== level 36 verdict: NOT READY: guard mismatch\n");
#else
        ps("!! guard check failed; nothing is written\n");
#endif
        goto out;
    }
    inspect_sites(&ns, &na, &no);
#if LEVEL == 36
    if (no == 0 && ns == total)
        ps("== level 36 verdict: READY: all guards, kept ptr, 5 RELRO ptrs and code word are stock (no write)\n");
    else if (no == 0 && na == total)
        ps("== level 36 verdict: APPLIED: all guards, kept ptr, 5 RELRO ptrs and code word are applied (no write)\n");
    else
        ps("== level 36 verdict: NOT READY: unexpected state\n");
#elif LEVEL == 37
    if (no != 0) { ps("!! unexpected site bytes; nothing is written\n"); goto out; }
    if (na == total) { ps("NOTHING TO DO: already applied\n"); goto out; }
    {
        u8 did_r[5] = {0}; int did_c = 0, fail = 0;
        for (u32 i = 0; i < 5 && !fail; i++) {
            u64 v = 0, nv = lo + dc_relro[i].new_off;
            if (!rd(lo + dc_relro[i].va, &v, 8)) { fail = 1; break; }
            if (v == nv) continue;
            if (v != lo + dc_relro[i].old_off) { fail = 1; break; }
            did_r[i] = 1;
            if (!wr(lo + dc_relro[i].va, &nv, 8) || !rd(lo + dc_relro[i].va, &v, 8) || v != nv) fail = 1;
        }
        if (!fail) {
            u32 cw = 0, nw = DC_CODE_NEW;
            if (!rd(lo + DC_CODE_VA, &cw, 4)) fail = 1;
            else if (cw != nw) {
                if (cw != DC_CODE_OLD) fail = 1;
                else {
                    did_c = 1;
                    if (!wr(lo + DC_CODE_VA, &nw, 4) || !rd(lo + DC_CODE_VA, &cw, 4) || cw != nw) fail = 1;
                }
            }
        }
        if (fail) {
            ps("!! write/readback failed; rolling back\n");
            int left = 0;
            if (did_c) { u32 ow = DC_CODE_OLD, cw = 0; if (!wr(lo + DC_CODE_VA, &ow, 4) || !rd(lo + DC_CODE_VA, &cw, 4) || cw != ow) left++; }
            for (int i = 4; i >= 0; i--) if (did_r[i]) {
                u64 ov = lo + dc_relro[i].old_off, v = 0;
                if (!wr(lo + dc_relro[i].va, &ov, 8) || !rd(lo + dc_relro[i].va, &v, 8) || v != ov) left++;
            }
            ps(left ? "!! UNDO INCOMPLETE\n" : "NOT DONE: rolled back cleanly\n");
            goto out;
        }
        /* Runtime BSS inhibit clears (best-effort through /proc/self/mem; safe if unmapped) */
        u32 one = 1; u8 z3[3] = {0, 0, 0}; u8 z1 = 0; u64 obj = 0, chk = 0;
        if (!wr(lo + DC_BSS_FLAG1, &one, 4) || !wr(lo + DC_BSS_FLAG2, &one, 4) || !wr(lo + DC_BSS_BYTES, z3, 3))
            ps("note: BSS flag clear skipped (not writable)\n");
        if (rd(lo + DC_OBJ_PTR, &obj, 8) && (obj >> 16) != 0) {
            if (rd(obj + DC_OBJ_OFF1, &chk, 1) && rd(obj + DC_OBJ_OFF2, &chk, 1)) {
                (void)wr(obj + DC_OBJ_OFF1, &z1, 1);
                (void)wr(obj + DC_OBJ_OFF2, &z1, 1);
            }
        }
        ps("DONE: applied distcomp_ui_zv_v1 (5 RELRO ptrs, 0x329ab94, BSS inhibit flags; 0x555e398 untouched)\n");
    }
#else
    if (no != 0) { ps("!! unexpected site bytes; nothing is written\n"); goto out; }
    if (ns == total) { ps("NOTHING TO DO: already stock\n"); goto out; }
    {
        u8 did_r[5] = {0}; int did_c = 0, fail = 0;
        u32 cw = 0, ow = DC_CODE_OLD;
        if (!rd(lo + DC_CODE_VA, &cw, 4)) fail = 1;
        else if (cw != ow) {
            if (cw != DC_CODE_NEW) fail = 1;
            else {
                did_c = 1;
                if (!wr(lo + DC_CODE_VA, &ow, 4) || !rd(lo + DC_CODE_VA, &cw, 4) || cw != ow) fail = 1;
            }
        }
        for (int i = 4; i >= 0 && !fail; i--) {
            u64 v = 0, ov = lo + dc_relro[i].old_off;
            if (!rd(lo + dc_relro[i].va, &v, 8)) { fail = 1; break; }
            if (v == ov) continue;
            if (v != lo + dc_relro[i].new_off) { fail = 1; break; }
            did_r[i] = 1;
            if (!wr(lo + dc_relro[i].va, &ov, 8) || !rd(lo + dc_relro[i].va, &v, 8) || v != ov) fail = 1;
        }
        if (fail) {
            ps("!! putback failed; rolling back\n");
            int left = 0;
            for (u32 i = 0; i < 5; i++) if (did_r[i]) {
                u64 nv = lo + dc_relro[i].new_off, v = 0;
                if (!wr(lo + dc_relro[i].va, &nv, 8) || !rd(lo + dc_relro[i].va, &v, 8) || v != nv) left++;
            }
            if (did_c) { u32 nw = DC_CODE_NEW, c2 = 0; if (!wr(lo + DC_CODE_VA, &nw, 4) || !rd(lo + DC_CODE_VA, &c2, 4) || c2 != nw) left++; }
            ps(left ? "!! UNDO INCOMPLETE\n" : "NOT DONE: putback rolled back cleanly\n");
            goto out;
        }
        ps("DONE: put back distcomp_ui_zv_v1 (5 RELRO ptrs and 0x329ab94 restored; BSS flags clear on cold boot)\n");
    }
#endif
out:
    ps("== done\n");
    sc(NR_close, memfd, 0, 0, 0, 0, 0);
    ofl();
    sc(NR_close, ofd, 0, 0, 0, 0, 0);
}
