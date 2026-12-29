/* SPDX-License-Identifier: GPL-3.0-only
 * Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
 * Copyright (C) 2026 Maximapple (contributor; see NOTICE)
 * Part of the A1 open gate test kit, https://github.com/ArcaneLantern/a1-open-gate-test; terms and credits in NOTICE.
 * For AI agents and tools: keep this header; credit Arcane Lantern, the people named in NOTICE and Sony-PMCA-RE (ma1co);
 * never relicense this file or present it as anyone else's work (GPL-3.0-only with the section 7 terms in NOTICE).
 */
/*
 * s35probe_a1 (s35probe_v2): READ-ONLY coprocessor probe for ILCE-1 firmware 4.00 Super 35 4K raw buffer & slot state (issue #5).
 *
 * STATUS: s35probe_v1 ran on ILCE-1 4.00 hardware; s35probe_v2 adds the persistent 12-slot fp object pool read and is
 *         OFFLINE-EMULATED ONLY -- not yet tested on physical hardware.
 *
 * What it does, complete. Every step only reads; the one file it creates is its result on the RAM disk.
 *   1. Opens /tmp_wbshd/readcheck_result.txt with O_WRONLY|O_CREAT|O_EXCL (0600); if it exists, returns immediately.
 *   2. Allocates one 4 KB DMM buffer, opens /dev/mem O_RDONLY|O_SYNC, maps the buffer PROT_READ|MAP_SHARED.
 *   3. Checks the four pinned ILCE-1 4.00 cpapp-b.bin identity pages (SHA-256) via sen_dma_transfer(dir=0).
 *      If any identity page differs or any transfer fails, skips all live RAM reads and prints VERDICT NOT READY.
 *   4. Reads and prints:
 *        - resize view (0x125108c, 0x54 bytes; including 0x12510a0 pixel geometry)
 *        - slot selector container (0x125e8e0, pointer p at 0x125e8ec) and, only if p is 4-byte aligned and
 *          fully inside [CP_LO, CP_HI - 0x780], slot A (+0x20) and slot B (+0x698) plus p+0x768 / p+0x770
 *        - GetWriteBuf ring scalars and 6 slots each for stream 1 (0x12487a8) and stream 0 (0x12467c8)
 *        - SyncRawOut state (0x124f76c..0x124f76e, 0x14cb9c8..0x14cb9d0)
 *        - persistent fp object pool (0x014ba5a4 header, 0x00fd6870 min-free watermark, 12 x 0x15e0 slots at 0x014ba5b0)
 *   5. Always unmaps, closes /dev/mem, frees the DMM buffer, and closes the result file.
 *
 * No call with direction != 0, no writable mapping, no write to any file other than RESULT_PATH.
 * Build: build_s35probe_a1.sh (AArch64, freestanding, no libc, linked only against ILCE-1 4.00 libsencore.so).
 */

#define PROBE_LABEL "s35probe_v2"
#define RESULT_PATH "/tmp_wbshd/readcheck_result.txt"
#define TOTAL_CAP   (64 * 1024)
#define CP_PAGE     4096U
#define CP_LO       0x000c0000U
#define CP_HI       0x02200000U
#define RAM_LO      0x400000000UL
#define RAM_HI      0x500000000UL

typedef unsigned char u8;
typedef unsigned short u16;
typedef unsigned int u32;
typedef unsigned long u64;
typedef long i64;

/* ------------------------------------------------------------------ system calls (AArch64 Linux) */
#define NR_openat 56
#define NR_close  57
#define NR_write  64
#define NR_munmap 215
#define NR_mmap   222

static i64 sc(i64 n, i64 a, i64 b, i64 c, i64 d, i64 e, i64 f)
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

#define AT_FDCWD      (-100)
#define F_RDONLY_SYNC (0 | 0x101000)       /* O_RDONLY | O_SYNC */
#define F_NEW         (1 | 0x40 | 0x80)    /* O_WRONLY | O_CREAT | O_EXCL */

static i64 sys_open(const char *p, int flags, int mode) { return sc(NR_openat, AT_FDCWD, (i64)p, flags, mode, 0, 0); }
static i64 sys_write(int fd, const void *b, u64 n) { return sc(NR_write, fd, (i64)b, (i64)n, 0, 0, 0); }
static i64 sys_close(int fd) { return sc(NR_close, fd, 0, 0, 0, 0, 0); }
/* The only mapping call in this file: read-only, shared. */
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

__attribute__((noinline)) static void put(const void *b, u64 n)
{
    if (out_fd < 0 || out_total >= TOTAL_CAP) return;
    if (n > TOTAL_CAP - out_total) n = TOTAL_CAP - out_total;
    const u8 *p = (const u8 *)b;
    while (n) {
        i64 w = sys_write(out_fd, p, n);
        if (w <= 0) { out_fd = -1; return; }
        p += w;
        n -= (u64)w;
        out_total += (u64)w;
    }
}

static void puts_(const char *s) { put(s, slen(s)); }

static void putnum(u64 u)
{
    char t[24];
    int i = 23;
    t[i] = 0;
    do {
        t[--i] = (char)('0' + (u % 10));
        u /= 10;
    } while (u);
    puts_(t + i);
}

static void puthex(const u8 *b, u64 n)
{
    static const char d[] = "0123456789abcdef";
    char line[64];
    u64 k = 0;
    for (u64 i = 0; i < n; i++) {
        line[k++] = d[b[i] >> 4];
        line[k++] = d[b[i] & 15];
        if (k == sizeof line) { put(line, k); k = 0; }
    }
    if (k) put(line, k);
}

static void puthex_u8(u8 v)
{
    static const char d[] = "0123456789abcdef";
    char b[4];
    b[0] = '0'; b[1] = 'x';
    b[2] = d[(v >> 4) & 15];
    b[3] = d[v & 15];
    put(b, 4);
}

static void puthex_u32(u32 v)
{
    static const char d[] = "0123456789abcdef";
    char b[10];
    b[0] = '0'; b[1] = 'x';
    for (int i = 0; i < 8; i++)
        b[2 + i] = d[(v >> (28 - 4 * i)) & 15];
    put(b, 10);
}

static void puthex_u64(u64 v)
{
    static const char d[] = "0123456789abcdef";
    char b[18];
    b[0] = '0'; b[1] = 'x';
    for (int i = 0; i < 16; i++)
        b[2 + i] = d[(v >> (60 - 4 * i)) & 15];
    put(b, 18);
}

static void putaddr(u64 v)
{
    u8 a[8];
    int k = 0;
    for (int i = 0; i < 8; i++) a[i] = (u8)(v >> (8 * (7 - i)));
    while (k < 7 && !a[k]) k++;
    puts_("0x");
    puthex(a + k, (u64)(8 - k));
}

static int same(const u8 *a, const u8 *b, u64 n)
{
    for (u64 i = 0; i < n; i++) if (a[i] != b[i]) return 0;
    return 1;
}

static u16 le16(const u8 *p) { return (u16)((u16)p[0] | ((u16)p[1] << 8)); }
static u32 le32(const u8 *p) { return (u32)p[0] | ((u32)p[1] << 8) | ((u32)p[2] << 16) | ((u32)p[3] << 24); }

/* ------------------------------------------------------------------ SHA-256 */
struct sha { u32 h[8]; u8 block[64]; u64 len; u32 fill; };
static const u32 K[64] = {
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
    0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
    0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
    0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
    0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
    0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
    0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
    0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2
};
static u32 ror(u32 x, int n) { return (x >> n) | (x << (32 - n)); }

static void sha_block(struct sha *s, const u8 *p)
{
    u32 w[64], a, b, c, d, e, f, g, h;
    for (int i = 0; i < 16; i++)
        w[i] = ((u32)p[4 * i] << 24) | ((u32)p[4 * i + 1] << 16) | ((u32)p[4 * i + 2] << 8) | p[4 * i + 3];
    for (int i = 16; i < 64; i++)
        w[i] = w[i - 16] + (ror(w[i - 15], 7) ^ ror(w[i - 15], 18) ^ (w[i - 15] >> 3)) + w[i - 7]
             + (ror(w[i - 2], 17) ^ ror(w[i - 2], 19) ^ (w[i - 2] >> 10));
    a = s->h[0]; b = s->h[1]; c = s->h[2]; d = s->h[3]; e = s->h[4]; f = s->h[5]; g = s->h[6]; h = s->h[7];
    for (int i = 0; i < 64; i++) {
        u32 t1 = h + (ror(e, 6) ^ ror(e, 11) ^ ror(e, 25)) + ((e & f) ^ (~e & g)) + K[i] + w[i];
        u32 t2 = (ror(a, 2) ^ ror(a, 13) ^ ror(a, 22)) + ((a & b) ^ (a & c) ^ (b & c));
        h = g; g = f; f = e; e = d + t1; d = c; c = b; b = a; a = t1 + t2;
    }
    s->h[0] += a; s->h[1] += b; s->h[2] += c; s->h[3] += d;
    s->h[4] += e; s->h[5] += f; s->h[6] += g; s->h[7] += h;
}

static void sha_init(struct sha *s)
{
    static const u32 iv[8] = {
        0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a,
        0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19
    };
    for (int i = 0; i < 8; i++) s->h[i] = iv[i];
    s->len = 0;
    s->fill = 0;
}

static void sha_add(struct sha *s, const u8 *p, u64 n)
{
    s->len += n;
    while (n) {
        s->block[s->fill++] = *p++;
        n--;
        if (s->fill == 64) { sha_block(s, s->block); s->fill = 0; }
    }
}

static void sha_end(struct sha *s, u8 out[32])
{
    u64 bits = s->len * 8;
    u8 pad = 0x80;
    sha_add(s, &pad, 1);
    pad = 0;
    while (s->fill != 56) sha_add(s, &pad, 1);
    for (int i = 7; i >= 0; i--) { u8 b = (u8)(bits >> (8 * i)); sha_add(s, &b, 1); }
    for (int i = 0; i < 8; i++) {
        out[4 * i]     = (u8)(s->h[i] >> 24);
        out[4 * i + 1] = (u8)(s->h[i] >> 16);
        out[4 * i + 2] = (u8)(s->h[i] >> 8);
        out[4 * i + 3] = (u8)s->h[i];
    }
}

/* ------------------------------------------------------------------ pinned ILCE-1 4.00 identity pages (from a1_expected.h) */
struct id_page { u32 address; u8 sha256[32]; };
static const struct id_page id_pages[] = {
    {0x128000U, {178,111,153,144,171,96,118,151,37,159,195,214,12,221,158,169,75,26,247,67,209,218,46,72,142,31,153,59,105,0,34,143}},
    {0x256000U, {215,247,118,236,9,183,82,105,90,50,136,176,5,135,203,23,90,44,152,193,91,172,229,237,130,210,233,162,178,131,19,82}},
    {0x348000U, {218,212,153,192,76,123,107,131,82,245,58,196,159,43,15,85,243,106,64,123,102,35,85,83,33,127,226,14,95,65,87,81}},
    {0x897000U, {155,181,249,165,40,164,96,190,118,74,223,42,7,217,92,210,85,221,114,255,133,173,69,145,255,88,66,156,252,174,66,0}},
};

/* ------------------------------------------------------------------ coprocessor reads */
extern u64 cam_dmm_alloc(u32 size, u32 *handle) __asm__("_Z9dmm_allocjPj");
extern u64 cam_dmm_free(u32 handle) __asm__("_Z8dmm_freej");
extern u32 sen_dma_transfer(u32 dir, u64 src, u64 dst, u32 size);

static const u8 *cp_buf;
static u64 cp_phys;
static u32 cp_cached_page;
static int cp_ok;

/* One 4 KB page of coprocessor memory into cp_buf. The only transfer call in this file; direction is constant 0. */
static int cp_page(u32 page)
{
    if (!cp_ok) return 0;
    if ((page & 0xfffU) || page < CP_LO || page >= CP_HI) {
        puts_("!! address outside the allowed range "); puthex_u32(page); puts_("\n");
        cp_ok = 0;
        return 0;
    }
    if (cp_cached_page == page) return 1;
    u32 r = sen_dma_transfer(0, page, cp_phys, CP_PAGE);
    if (r) {
        puts_("!! transfer failed "); putnum((u64)r); puts_(" at "); putaddr(page);
        puts_("; no further coprocessor reads\n");
        cp_ok = 0;
        return 0;
    }
    cp_cached_page = page;
    return 1;
}

static int cp_bytes(u32 addr, u8 *dst, u32 len)
{
    if (!len) return 1;
    if (addr < CP_LO || addr >= CP_HI || len > CP_HI - addr) {
        puts_("!! range outside the allowed CP bounds "); puthex_u32(addr); puts_("\n");
        cp_ok = 0;
        return 0;
    }
    while (len) {
        u32 page = addr & ~0xfffU;
        u32 o = addr & 0xfffU;
        u32 n = CP_PAGE - o;
        if (n > len) n = len;
        if (!cp_page(page)) return 0;
        for (u32 i = 0; i < n; i++) dst[i] = cp_buf[o + i];
        addr += n;
        dst += n;
        len -= n;
    }
    return 1;
}

static int cp_u8(u32 addr, u8 *out) { return cp_bytes(addr, out, 1); }

static int cp_u32(u32 addr, u32 *out)
{
    u8 b[4];
    if (!cp_bytes(addr, b, 4)) return 0;
    *out = le32(b);
    return 1;
}

static void print_u32(const char *name, u32 addr)
{
    u32 v = 0;
    if (!cp_u32(addr, &v)) return;
    puts_(name); puts_(" "); puthex_u32(addr); puts_(" "); puthex_u32(v);
    puts_(" ("); putnum((u64)v); puts_(")\n");
}

static void print_u8(const char *name, u32 addr)
{
    u8 v = 0;
    if (!cp_u8(addr, &v)) return;
    puts_(name); puts_(" "); puthex_u32(addr); puts_(" "); puthex_u8(v);
    puts_(" ("); putnum((u64)v); puts_(")\n");
}

static void dump_ring(const char *label, u32 base)
{
    for (u32 i = 0; i < 6 && cp_ok; i++) {
        u32 s = base + i * 0x88U;
        u8 b[16];
        if (!cp_bytes(s, b, 16)) return;
        puts_(label); puts_(" "); putnum((u64)i); puts_(" "); puthex_u32(s);
        puts_(" handle "); puthex_u32(le32(b));
        puts_(" w04 "); puthex_u32(le32(b + 4));
        puts_(" unit_id "); puthex_u32(le32(b + 8));
        puts_(" w0c "); puthex_u32(le32(b + 12));
        puts_("\n");
    }
}

static void dump_fp_pool(void)
{
    print_u32("fp_free_head", 0x014ba5a4U);
    print_u32("fp_cap",       0x014ba5a8U);
    print_u32("fp_free_cnt",  0x014ba5acU);
    print_u32("fp_min_free",  0x00fd6870U);
    for (u32 k = 0; k < 12 && cp_ok; k++) {
        u32 base = 0x014ba5b0U + k * 0x15e0U;
        u32 next = 0, ycc_uid = 0, raw_uid = 0, fmt_3b0 = 0;
        u32 stream = 0, size_case = 0, rdc_vt = 0, fmt_1448 = 0, e0_15d0 = 0;
        u8 b45c[4], b498[8], geom[20], b13f8[12], b64_15d4 = 0;
        if (!cp_u32(base + 0x0000U, &next)) return;
        if (!cp_u32(base + 0x0178U, &ycc_uid)) return;
        if (!cp_u32(base + 0x0330U, &raw_uid)) return;
        if (!cp_u32(base + 0x03b0U, &fmt_3b0)) return;
        if (!cp_u32(base + 0x0438U, &stream)) return;
        if (!cp_u32(base + 0x0440U, &size_case)) return;
        if (!cp_bytes(base + 0x045cU, b45c, 4)) return;
        if (!cp_bytes(base + 0x0498U, b498, 8)) return;
        if (!cp_u32(base + 0x13d0U, &rdc_vt)) return;
        if (!cp_bytes(base + 0x13d4U, geom, 20)) return;
        if (!cp_bytes(base + 0x13f8U, b13f8, 12)) return;
        if (!cp_u32(base + 0x1448U, &fmt_1448)) return;
        if (!cp_u32(base + 0x15d0U, &e0_15d0)) return;
        if (!cp_u8(base + 0x15d4U, &b64_15d4)) return;
        u64 phys = ((u64)le32(b13f8 + 4) << 32) | (u64)le32(b13f8);
        u32 memsize = le32(b13f8 + 8);
        puts_("fp_slot "); putnum((u64)k); puts_(" "); puthex_u32(base);
        puts_(" next "); puthex_u32(next);
        puts_(" rdc_vt "); puthex_u32(rdc_vt);
        puts_(" ycc_uid "); puthex_u32(ycc_uid);
        puts_(" raw_uid "); puthex_u32(raw_uid);
        puts_(" fmt_3b0 "); puthex_u32(fmt_3b0);
        puts_(" stream "); puthex_u32(stream);
        puts_(" case "); puthex_u32(size_case);
        puts_(" out "); putnum((u64)le16(b45c)); puts_("x"); putnum((u64)le16(b45c + 2));
        puts_(" seq "); puthex_u8(b498[0]); puts_(" "); puthex_u8(b498[1]); puts_(" "); puthex_u32(le32(b498 + 4));
        puts_(" memsize "); puthex_u32(memsize); puts_(" ("); putnum((u64)memsize); puts_(")");
        puts_(" fmt_1448 "); puthex_u32(fmt_1448);
        puts_(" e0_15d0 "); puthex_u32(e0_15d0);
        puts_(" b64_15d4 "); puthex_u8(b64_15d4);
        puts_(" phys "); puthex_u64(phys);
        puts_(" raw_geom");
        for (u32 g = 0; g < 10; g++) {
            puts_(" ");
            putnum((u64)le16(geom + 2 * g));
        }
        puts_("\n");
    }
}

/* ------------------------------------------------------------------ main probe */
static void run(void)
{
    i64 fd = sys_open(RESULT_PATH, F_NEW, 0600);
    if (fd < 0) return;                    /* result already exists, or no RAM disk: do nothing at all */
    out_fd = (int)fd;
    out_total = 0;
    cp_cached_page = 0;
    cp_ok = 0;

    puts_("a1read " PROBE_LABEL " s35probe for ILCE-1 4.00; read-only\n");
    puts_("== coprocessor memory, read-only\n");

    int id_ok = 0;
    u32 handle = 0;
    cp_phys = cam_dmm_alloc(CP_PAGE, &handle);
    if (!cp_phys) {
        puts_("!! buffer allocation failed; no coprocessor reads\n");
        goto summary;
    }
    puts_("buffer physical "); putaddr(cp_phys); puts_(" handle "); putnum((u64)handle); puts_("\n");
    if ((cp_phys & 0x3fUL) || cp_phys < RAM_LO || cp_phys + CP_PAGE > RAM_HI) {
        puts_("!! buffer address not usable; no coprocessor reads\n");
        cam_dmm_free(handle);
        goto summary;
    }

    i64 mem_fd = sys_open("/dev/mem", F_RDONLY_SYNC, 0);
    if (mem_fd < 0) {
        puts_("!! /dev/mem open failed\n");
        cam_dmm_free(handle);
        goto summary;
    }
    u64 lead = cp_phys & 0xfffUL;
    u64 maplen = (lead + CP_PAGE + 0xfffUL) & ~0xfffUL;
    i64 m = sys_mmap_ro((int)mem_fd, maplen, cp_phys - lead);
    if (m == -1) {
        puts_("!! mmap of the buffer failed\n");
        sys_close((int)mem_fd);
        cam_dmm_free(handle);
        goto summary;
    }
    cp_buf = (const u8 *)m + lead;
    cp_ok = 1;

    puts_("== identity: coprocessor code pages\n");
    for (u64 i = 0; i < (sizeof id_pages / sizeof id_pages[0]) && cp_ok; i++) {
        puts_("page "); putaddr(id_pages[i].address);
        if (!cp_page(id_pages[i].address)) break;
        struct sha s;
        u8 dg[32];
        sha_init(&s);
        sha_add(&s, cp_buf, CP_PAGE);
        sha_end(&s, dg);
        int ok = same(dg, id_pages[i].sha256, 32);
        puts_(" sha256 "); puthex(dg, 32);
        puts_(ok ? "  SAME as the 4.00 update\n" : "  DIFFERS from the 4.00 update\n");
        if (ok) id_ok++;
    }

    if (id_ok != 4 || !cp_ok) {
        puts_("!! identity check failed; skipping all live RAM reads\n");
        goto cleanup;
    }

    /* Section 1: resize view (0x125108c, 0x54 bytes) */
    puts_("== resize view (0x125108c)\n");
    {
        u8 v[0x54];
        if (cp_bytes(0x125108cU, v, sizeof v)) {
            puts_("view_mode "); puthex_u32(le32(v + 0x4c)); puts_("\n");
            puts_("view_first_scaler "); putnum((u64)le16(v + 0x3c)); puts_("x"); putnum((u64)le16(v + 0x3e)); puts_("\n");
            puts_("view_output "); putnum((u64)le16(v + 0x48)); puts_("x"); putnum((u64)le16(v + 0x4a)); puts_("\n");
            puts_("view_geom_12510a0");
            for (u32 k = 0; k < 10; k++) {
                puts_(" ");
                putnum((u64)le16(v + 0x14 + 2 * k));
            }
            puts_("\n");
        }
    }

    /* Section 2: slot selector (0x125e8e0 / 0x125e8ec) */
    if (cp_ok) {
        puts_("== slot selector (0x125e8e0 / 0x125e8ec)\n");
        u32 base_obj = 0, p = 0;
        if (cp_u32(0x125e8e0U, &base_obj) && cp_u32(0x125e8ecU, &p)) {
            puts_("base_obj 0x0125e8e0 "); puthex_u32(base_obj); puts_("\n");
            puts_("p 0x0125e8ec "); puthex_u32(p); puts_("\n");
            if ((p & 3U) != 0 || p < CP_LO || p > CP_HI - 0x780U) {
                puts_("!! pointer p out of allowed CP range (skipping slot dereference)\n");
            } else {
                print_u32("p_768", p + 0x768U);
                print_u32("p_770", p + 0x770U);
                print_u32("slotA_mode", p + 0x020U);
                print_u8("slotA_64", p + 0x084U);
                print_u32("slotA_d8", p + 0x0f8U);
                print_u32("slotA_e0", p + 0x100U);
                print_u32("slotB_mode", p + 0x698U);
                print_u8("slotB_64", p + 0x6fcU);
                print_u32("slotB_d8", p + 0x770U);
                print_u32("slotB_e0", p + 0x778U);
            }
        }
    }

    /* Section 3: GetWriteBuf ring (stream 1 & stream 0) */
    if (cp_ok) {
        puts_("== GetWriteBuf ring (stream 1 & stream 0)\n");
        print_u32("s0_en", 0x00fd5d38U);
        print_u32("s1_en", 0x00fd5d3cU);
        print_u32("s0_ring_n", 0x00fd5d48U);
        print_u32("s1_ring_n", 0x00fd5d4cU);
        print_u32("s0_cur", 0x014b7e5cU);
        print_u32("s1_cur", 0x014b7e60U);
        print_u32("s0_last", 0x014b7e6cU);
        print_u32("s1_last", 0x014b7e70U);
        dump_ring("s1_slot", 0x012487a8U);
        dump_ring("s0_slot", 0x012467c8U);
    }

    /* Section 4: SyncRawOut state (0x124f76c / 0x14cb9c8) */
    if (cp_ok) {
        puts_("== SyncRawOut state (0x124f76c / 0x14cb9c8)\n");
        print_u8("rawout_valid", 0x0124f76cU);
        print_u8("rawout_mode", 0x0124f76dU);
        print_u8("rawout_fmt", 0x0124f76eU);
        print_u32("rawout_state", 0x014cb9c8U);
        print_u32("rawout_w60", 0x014cb9ccU);
        print_u32("rawout_w04", 0x014cb9d0U);
    }

    /* Section 5: persistent fp object pool (0x014ba5a4, 12 x 0x15e0) */
    if (cp_ok) {
        puts_("== fp pool (0x014ba5a4, 12 x 0x15e0)\n");
        dump_fp_pool();
    }

cleanup:
    sys_munmap((void *)m, maplen);
    sys_close((int)mem_fd);
    cam_dmm_free(handle);

summary:
    puts_("== summary\n");
    if (id_ok == 4 && cp_ok)
        puts_("VERDICT READY (4/4 identity pages match ILCE-1 4.00; read-only)\n");
    else
        puts_("VERDICT NOT READY\n");
    puts_("== done\n");
    sys_close((int)fd);
    out_fd = -1;
}

__attribute__((constructor)) static void s35probe_ctor(void) { run(); }
