/*
 * probe_ro_zv.c: Read-only CT6 probe helpers for ZV-E1 firmware 2.02.
 *   PROBE_KIND == 1 (am36): 16-Ratio Aspect Markers (pid=0x400, COUNTERS 0x7df7c10, 0x7e44f74, BKID 0x02cf0325)
 *   PROBE_KIND == 2 (vs36): Variable Shutter (pid=0x60b/0x8bb, cpapp 0x401c, BKID 0x02cf02e6)
 *
 * STRICTLY READ-ONLY ON CAMERA MEMORY:
 *   - ZERO pwrite64 syscalls
 *   - ZERO O_RDWR opens
 *   - ZERO O_WRONLY opens on /dev/mem or /proc/self/mem (only F_NEW on RESULT_PATH)
 *   - ZERO PROT_WRITE mmaps
 *   - Only sen_dma_transfer(dir=0, ...) coprocessor -> DRAM (PROBE_KIND == 2)
 */

#ifndef PROBE_KIND
#define PROBE_KIND 1
#endif
#if PROBE_KIND != 1 && PROBE_KIND != 2
#error "PROBE_KIND must be 1 (am36) or 2 (vs36)"
#endif

#include "probe_ro_expected.h"

#define RESULT_PATH "/tmp_wbshd/readcheck_result.txt"
#define TOTAL_CAP   (256 * 1024)
#define MAPS_CAP    (512 * 1024)
#define CP_PAGE     4096U
#define CP_LO       0x000C0000U
#define CP_HI       0x02700000U
#define RAM_LO      0x400000000UL
#define RAM_HI      0x500000000UL
#define AVCAM_PHYS  0x401000000UL
#define AVCAM_RSV   "@0x401000000"

typedef unsigned char u8;
typedef unsigned int u32;
typedef unsigned long u64;
typedef long i64;

/* AArch64 Linux syscall numbers (read-only + result file creation only; NO pwrite64) */
#define NR_openat   56
#define NR_close    57
#define NR_read     63
#define NR_write    64
#define NR_pread64  67
#define NR_geteuid  175
#define NR_munmap   215
#define NR_mmap     222

#define AT_FDCWD      (-100)
#define F_RDONLY      0
#define F_RDONLY_SYNC (0 | 0x101000)       /* O_RDONLY | O_SYNC */
#define F_NEW         (1 | 0x40 | 0x80)    /* O_WRONLY | O_CREAT | O_EXCL for RESULT_PATH only */

__attribute__((noinline)) static i64 sc(i64 n, i64 a, i64 b, i64 c, i64 d, i64 e, i64 f)
{
    register i64 x8 __asm__("x8") = n;
    register i64 x0 __asm__("x0") = a;
    register i64 x1 __asm__("x1") = b;
    register i64 x2 __asm__("x2") = c;
    register i64 x3 __asm__("x3") = d;
    register i64 x4 __asm__("x4") = e;
    register i64 x5 __asm__("x5") = f;
    __asm__ volatile("svc #0" : "+r"(x0) : "r"(x8), "r"(x1), "r"(x2), "r"(x3), "r"(x4), "r"(x5) : "memory", "cc");
    return x0;
}

static i64 sys_open(const char *p, int flags, int mode) { return sc(NR_openat, AT_FDCWD, (i64)p, flags, mode, 0, 0); }
static i64 sys_read(int fd, void *b, u64 n) { return sc(NR_read, fd, (i64)b, (i64)n, 0, 0, 0); }
static i64 sys_write(int fd, const void *b, u64 n) { return sc(NR_write, fd, (i64)b, (i64)n, 0, 0, 0); }
static i64 sys_close(int fd) { return sc(NR_close, fd, 0, 0, 0, 0, 0); }
static i64 sys_pread(int fd, void *b, u64 n, u64 off) { return sc(NR_pread64, fd, (i64)b, (i64)n, (i64)off, 0, 0); }
static i64 sys_geteuid(void) { return sc(NR_geteuid, 0, 0, 0, 0, 0, 0); }
static i64 sys_mmap_ro(int fd, u64 len, u64 off)
{
    i64 r = sc(NR_mmap, 0, (i64)len, 1 /* PROT_READ */, 1 /* MAP_SHARED */, fd, (i64)off);
    return (r < 0 && r > -4096) ? -1 : r;
}
static i64 sys_munmap(void *p, u64 len) { return sc(NR_munmap, (i64)p, (i64)len, 0, 0, 0, 0); }

/* ------------------------------------------------------------------ output */
static int out_fd = -1;
static u64 out_total;

static u64 slen(const char *s) { u64 n = 0; while (s[n]) n++; return n; }

static void put(const void *b, u64 n)
{
    if (out_fd < 0 || out_total >= TOTAL_CAP) return;
    if (n > TOTAL_CAP - out_total) n = TOTAL_CAP - out_total;
    const u8 *p = b;
    while (n) {
        i64 w = sys_write(out_fd, p, n);
        if (w <= 0) { out_fd = -1; return; }
        p += w; n -= (u64)w; out_total += (u64)w;
    }
}

static void puts_(const char *s) { put(s, slen(s)); }

static void putnum(i64 v)
{
    char t[24]; int i = 23; int neg = v < 0; u64 u = neg ? (u64)(-v) : (u64)v;
    t[i] = 0;
    do { t[--i] = (char)('0' + u % 10); u /= 10; } while (u);
    if (neg) t[--i] = '-';
    puts_(t + i);
}

static void puthex(const u8 *b, u64 n)
{
    static const char d[] = "0123456789abcdef";
    char line[128]; u64 k = 0;
    for (u64 i = 0; i < n; i++) {
        line[k++] = d[b[i] >> 4]; line[k++] = d[b[i] & 15];
        if (k == sizeof line) { put(line, k); k = 0; }
    }
    if (k) put(line, k);
}

static void putx(u64 v)
{
    u8 be[8]; int k = 0;
    for (int i = 0; i < 8; i++) be[i] = (u8)(v >> (8 * (7 - i)));
    while (k < 7 && !be[k]) k++;
    puts_("0x"); puthex(be + k, (u64)(8 - k));
}

static int eq_bytes(const u8 *a, const u8 *b, u64 n)
{
    for (u64 i = 0; i < n; i++) if (a[i] != b[i]) return 0;
    return 1;
}

static u32 get_le32(const u8 *p)
{
    return (u32)p[0] | ((u32)p[1] << 8) | ((u32)p[2] << 16) | ((u32)p[3] << 24);
}

static u64 get_le64(const u8 *p)
{
    return (u64)get_le32(p) | ((u64)get_le32(p + 4) << 32);
}

/* ------------------------------------------------------------------ /proc/self/maps + /proc/cmdline */
static char maps_buf[MAPS_CAP];
static u64 maps_len;
#if PROBE_KIND == 1
static char cmdline_buf[2048];
#endif

static u64 read_all_ro(const char *path, char *dst, u64 cap)
{
    i64 fd = sys_open(path, F_RDONLY, 0);
    u64 got = 0;
    if (fd < 0) return 0;
    for (;;) {
        i64 r = sys_read((int)fd, dst + got, cap - 1 - got);
        if (r <= 0) break;
        got += (u64)r;
        if (got >= cap - 1) break;
    }
    sys_close((int)fd);
    dst[got] = 0;
    return got;
}

static u64 hexval(const char **p)
{
    u64 v = 0;
    for (;; (*p)++) {
        char c = **p; int d;
        if (c >= '0' && c <= '9') d = c - '0';
        else if (c >= 'a' && c <= 'f') d = c - 'a' + 10;
        else break;
        v = v << 4 | (u64)d;
    }
    return v;
}

static int ends_with(const char *s, u64 n, const char *suffix)
{
    u64 m = slen(suffix);
    return n >= m && eq_bytes((const u8 *)s + n - m, (const u8 *)suffix, m);
}

#if PROBE_KIND == 1
static int cmdline_has(const char *needle)
{
    u64 m = slen(needle);
    for (u64 i = 0; cmdline_buf[i]; i++)
        if (eq_bytes((const u8 *)cmdline_buf + i, (const u8 *)needle, m)) return 1;
    return 0;
}
#endif

/* Find appFw.so load base (mapping with file offset 0) and full [lo, hi) span. */
static int find_appfw(u64 *lo_out, u64 *hi_out)
{
    static const volatile char want[] = "/appFw.so";
    const char *p = maps_buf, *end = maps_buf + maps_len;
    u64 lo = 0, hi = 0; int got_base = 0;
    while (p < end) {
        const char *line = p, *q = p;
        while (p < end && *p != '\n') p++;
        u64 n = (u64)(p - line);
        if (p < end) p++;
        if (!ends_with(line, n, (const char *)want)) continue;
        u64 a = hexval(&q); if (*q != '-') continue; q++;
        u64 b = hexval(&q); if (*q != ' ') continue; q++;
        char r = q[0];
        q += 5;
        u64 fo = hexval(&q);
        if (r != 'r') continue;
        if (fo == 0 && !got_base) { lo = a; hi = b; got_base = 1; }
        else if (got_base && a >= hi) { hi = b; }
    }
    *lo_out = lo; *hi_out = hi;
    return got_base;
}

/* ------------------------------------------------------------------ /proc/self/mem O_RDONLY helpers */
static int pm_fd = -1;
static u64 app_lo, app_hi;

static int rd_app(u64 va, u8 *dst, u64 n)
{
    if (pm_fd < 0 || n > 80 || va >= app_hi - app_lo || n > (app_hi - app_lo) - va) return 0;
    return sys_pread(pm_fd, dst, n, app_lo + va) == (i64)n;
}

static int check_guards_and_relocs(const struct ro_guard *guards, u64 n_g, const struct ro_reloc *relocs, u64 n_r)
{
    static u8 buf[80];
    int ok = 1;
    for (u64 i = 0; i < n_g; i++) {
        const struct ro_guard *g = &guards[i];
        puts_("  guard "); puts_(g->name); puts_(" "); putx(g->va); puts_(" len "); putnum(g->len);
        if (g->len > sizeof buf || !rd_app(g->va, buf, g->len)) {
            puts_(" !! NOT READABLE\n"); ok = 0; continue;
        }
        int match = eq_bytes(buf, g->expected, g->len);
        puts_(match ? " SAME " : " DIFFERS "); puthex(buf, g->len); puts_("\n");
        if (!match) ok = 0;
    }
    for (u64 i = 0; i < n_r; i++) {
        const struct ro_reloc *r = &relocs[i];
        puts_("  reloc "); puts_(r->name); puts_(" "); putx(r->va);
        if (!rd_app(r->va, buf, 8)) {
            puts_(" !! NOT READABLE\n"); ok = 0; continue;
        }
        u64 val = get_le64(buf);
        int match = (val == app_lo + r->target_va);
        puts_(" val "); putx(val); puts_(match ? " SAME\n" : " DIFFERS\n");
        if (!match) ok = 0;
    }
    return ok;
}

static int read_app_spans(const struct ro_span *spans, u64 n_s)
{
    static u8 buf[80];
    int ok = 1;
    for (u64 i = 0; i < n_s; i++) {
        const struct ro_span *s = &spans[i];
        puts_("  app "); puts_(s->name); puts_(" "); putx(s->va); puts_(" len "); putnum(s->len);
        if (s->len > sizeof buf || !rd_app(s->va, buf, s->len)) {
            puts_(" !! NOT READABLE\n"); ok = 0; continue;
        }
        puts_(" bytes "); puthex(buf, s->len);
        if (s->len == 4) {
            puts_(" u32 "); putx((u64)get_le32(buf));
        }
        puts_("\n");
    }
    return ok;
}

#if PROBE_KIND == 1
/* Read-only /dev/mem O_RDONLY check on av-cam.bin header when kernel reserves @0x401000000. */
static void probe_devmem_ro(void)
{
    puts_("== /dev/mem O_RDONLY check\n");
    if (!cmdline_has(AVCAM_RSV)) {
        puts_("  /proc/cmdline lacks " AVCAM_RSV "; skipping /dev/mem mmap\n");
        return;
    }
    i64 fd = sys_open("/dev/mem", F_RDONLY_SYNC, 0);
    if (fd < 0) { puts_("!! /dev/mem open failed "); putnum(fd); puts_("\n"); return; }
    i64 m = sys_mmap_ro((int)fd, CP_PAGE, AVCAM_PHYS);
    if (m == -1) { puts_("!! /dev/mem mmap failed\n"); sys_close((int)fd); return; }
    const volatile u8 *p = (const volatile u8 *)m;
    u8 hdr[16];
    for (int i = 0; i < 16; i++) hdr[i] = p[i];
    puts_("  av-cam.bin phys "); putx(AVCAM_PHYS); puts_(" head "); puthex(hdr, 16); puts_("\n");
    sys_munmap((void *)m, CP_PAGE);
    sys_close((int)fd);
}
#endif

#if PROBE_KIND == 2
/* Coprocessor read-only transfer (libsencore.so dir=0 ONLY + /dev/mem O_RDONLY|O_SYNC). */
extern u64 cam_dmm_alloc(u32 size, u32 *handle) __asm__("_Z9dmm_allocjPj");
extern u64 cam_dmm_free(u32 handle) __asm__("_Z8dmm_freej");
extern u32 sen_dma_transfer(u32 dir, u64 src, u64 dst, u32 size);

static int probe_cpapp_ro(void)
{
    u32 handle = 0;
    u64 cp_phys = cam_dmm_alloc(CP_PAGE, &handle);
    puts_("== coprocessor cpapp 0x401c read-only (sen_dma_transfer dir=0 + /dev/mem O_RDONLY)\n");
    if (!cp_phys) { puts_("!! dmm_alloc failed\n"); return 0; }
    if ((cp_phys & 0x3f) || cp_phys < RAM_LO || cp_phys + CP_PAGE > RAM_HI) {
        puts_("!! dmm buffer out of DRAM range\n");
        cam_dmm_free(handle);
        return 0;
    }
    i64 fd = sys_open("/dev/mem", F_RDONLY_SYNC, 0);
    if (fd < 0) {
        puts_("!! /dev/mem O_RDONLY open failed "); putnum(fd); puts_("\n");
        cam_dmm_free(handle);
        return 0;
    }
    u64 lead = cp_phys & 0xfffUL, maplen = (lead + CP_PAGE + 0xfffUL) & ~0xfffUL;
    i64 m = sys_mmap_ro((int)fd, maplen, cp_phys - lead);
    if (m == -1) {
        puts_("!! /dev/mem PROT_READ mmap failed\n");
        sys_close((int)fd);
        cam_dmm_free(handle);
        return 0;
    }
    const u8 *cp_buf = (const u8 *)m + lead;
    int ok = 1;
    static u8 tmp[64];

    for (u64 i = 0; i < sizeof vs_cp_guards / sizeof vs_cp_guards[0]; i++) {
        const struct ro_guard *g = &vs_cp_guards[i];
        u32 page = (u32)(g->va & ~0xfffU), off = (u32)(g->va & 0xfffU);
        puts_("  cp guard "); puts_(g->name); puts_(" "); putx(g->va); puts_(" len "); putnum(g->len);
        if (page < CP_LO || page >= CP_HI || off + g->len > CP_PAGE || g->len > sizeof tmp) {
            puts_(" !! OUT OF RANGE\n"); ok = 0; continue;
        }
        u32 r = sen_dma_transfer(0, page, cp_phys, CP_PAGE);
        if (r) { puts_(" !! DMA failed "); putnum((i64)r); puts_("\n"); ok = 0; continue; }
        for (u32 k = 0; k < g->len; k++) tmp[k] = cp_buf[off + k];
        int match = eq_bytes(tmp, g->expected, g->len);
        puts_(match ? " SAME " : " DIFFERS "); puthex(tmp, g->len); puts_("\n");
        if (!match) ok = 0;
    }

    for (u64 i = 0; i < sizeof vs_cp_spans / sizeof vs_cp_spans[0]; i++) {
        const struct ro_span *s = &vs_cp_spans[i];
        u32 page = (u32)(s->va & ~0xfffU), off = (u32)(s->va & 0xfffU);
        puts_("  cp "); puts_(s->name); puts_(" "); putx(s->va); puts_(" len "); putnum(s->len);
        if (page < CP_LO || page >= CP_HI || off + s->len > CP_PAGE || s->len > sizeof tmp) {
            puts_(" !! OUT OF RANGE\n"); ok = 0; continue;
        }
        u32 r = sen_dma_transfer(0, page, cp_phys, CP_PAGE);
        if (r) { puts_(" !! DMA failed "); putnum((i64)r); puts_("\n"); ok = 0; continue; }
        for (u32 k = 0; k < s->len; k++) tmp[k] = cp_buf[off + k];
        puts_(" bytes "); puthex(tmp, s->len); puts_("\n");
    }

    sys_munmap((void *)m, maplen);
    sys_close((int)fd);
    cam_dmm_free(handle);
    return ok;
}
#endif

static void run_probe(void)
{
    i64 fd = sys_open(RESULT_PATH, F_NEW, 0600);
    if (fd < 0) return;
    out_fd = (int)fd;

    puts_("readcheck 1 level 36\neuid "); putnum(sys_geteuid()); puts_("\n");
    maps_len = read_all_ro("/proc/self/maps", maps_buf, sizeof maps_buf);
#if PROBE_KIND == 1
    read_all_ro("/proc/cmdline", cmdline_buf, sizeof cmdline_buf);
#endif

#if PROBE_KIND == 1
    puts_("== level 36: read-only 16-ratio aspect markers probe (am36)\n");
#else
    puts_("== level 36: read-only variable shutter probe (vs36)\n");
#endif

    int ok = 1;
    if (!find_appfw(&app_lo, &app_hi)) {
        puts_("!! /appFw.so not mapped in /proc/self/maps\n");
        ok = 0;
    } else {
        puts_("appFw.so mapped at "); putx(app_lo); puts_("-"); putx(app_hi); puts_("\n");
        pm_fd = (int)sys_open("/proc/self/mem", F_RDONLY, 0);
        if (pm_fd < 0) {
            puts_("!! /proc/self/mem O_RDONLY open failed "); putnum(pm_fd); puts_("\n");
            ok = 0;
        } else {
#if PROBE_KIND == 1
            ok &= check_guards_and_relocs(am_guards, sizeof am_guards / sizeof am_guards[0],
                                          am_relocs, sizeof am_relocs / sizeof am_relocs[0]);
            ok &= read_app_spans(am_spans, sizeof am_spans / sizeof am_spans[0]);
#else
            ok &= check_guards_and_relocs(vs_guards, sizeof vs_guards / sizeof vs_guards[0],
                                          vs_relocs, sizeof vs_relocs / sizeof vs_relocs[0]);
            ok &= read_app_spans(vs_spans, sizeof vs_spans / sizeof vs_spans[0]);
#endif
            sys_close(pm_fd);
            pm_fd = -1;
        }
    }

#if PROBE_KIND == 1
    probe_devmem_ro();
    puts_(ok ? "== level 36 verdict: READY: read-only 16-ratio aspect markers probe complete\n"
             : "== level 36 verdict: NOT READY: see the lines above\n");
#else
    ok &= probe_cpapp_ro();
    puts_(ok ? "== level 36 verdict: READY: read-only variable shutter probe complete\n"
             : "== level 36 verdict: NOT READY: see the lines above\n");
#endif

    puts_("== done, bytes written before this line: "); putnum((i64)out_total); puts_("\n");
    sys_close((int)fd);
    out_fd = -1;
}

__attribute__((constructor)) static void probe_ro_ctor(void) { run_probe(); }
