/* rt.c - the C library of a program without a computer. Everything here becomes part of the circuit, but only if it is used. */
typedef unsigned int u32; typedef int i32; typedef unsigned long long u64; typedef long long i64; typedef unsigned char u8;
/* ---- the arithmetic units: they do 4 bits (multiply) or 8 bits (divide) per step ---- */
void hw_mula(i32); i32 hw_mulb(i32); i32 hw_mulhi(void); void hw_divn(u32); void hw_divd(u32); void hw_run(void); u32 hw_divq(void);
i32 mul32(i32 a, i32 b){ hw_mula(a); return hw_mulb(b); }
static u32 umulh(u32 a, u32 b, u32 *lo){ hw_mula(a); *lo = hw_mulb(b); u32 h = hw_mulhi(); if ((i32)a < 0) h += b; if ((i32)b < 0) h += a; return h; }
u32 udiv32(u32 a, u32 b){ hw_divn(a); hw_divd(b); hw_run(); hw_run(); hw_run(); hw_run(); return hw_divq(); }
i32 sdiv32(i32 a, i32 b){ u32 q = udiv32(a < 0 ? -a : a, b < 0 ? -b : b); return (a ^ b) < 0 ? -q : q; }
u32 urem32(u32 a, u32 b){ return a - (u32)mul32(udiv32(a, b), b); }
i32 srem32(i32 a, i32 b){ return a - mul32(sdiv32(a, b), b); }
i32 __keep(i32);                                            /* disappears in the end; until then clang must not see through it */
i32 shlv(i32 a, i32 n){ if (n & 16) a = __keep(a << 16); if (n & 8) a = __keep(a << 8); if (n & 4) a = __keep(a << 4); if (n & 2) a = __keep(a << 2); if (n & 1) a = __keep(a << 1); return a; }
i32 lshrv(u32 a, i32 n){ if (n & 16) a = __keep(a >> 16); if (n & 8) a = __keep(a >> 8); if (n & 4) a = __keep(a >> 4); if (n & 2) a = __keep(a >> 2); if (n & 1) a = __keep(a >> 1); return a; }
i32 ashrv(i32 a, i32 n){ if (n & 16) a = __keep(a >> 16); if (n & 8) a = __keep(a >> 8); if (n & 4) a = __keep(a >> 4); if (n & 2) a = __keep(a >> 2); if (n & 1) a = __keep(a >> 1); return a; }
/* ---- the screen: an address with its highest bit on belongs to a dot instead of the memory ---- */
#ifdef SCREEN
void pixel(u32 x, u32 y, u32 s){ *(volatile u8*)(SCREEN + (y << 7) + x) = s; }
__attribute__((noinline)) void frame(void){ *(volatile u32*)(SCREEN + 0x1FFC) = 1; }
void screen2(u32 x, u32 lo, u32 hi){ u32 a = SCREEN + x; for (u32 r = 0; r < SCREEN_ROWS; r++){ *(volatile u8*)a = (lo & 1) | (hi & 1) << 1; lo >>= 1; hi >>= 1; a += 128; } if (x == SCREEN_COLS - 1) frame(); }          /* programs for ../compiler have no frame(): the last column ends the picture */
#endif
void tick(void){}
void out(u32 v){ *(volatile u32*)(SCREEN + 0x1FF8) = v; }
/* ---- memory: first fit, neighbours that are free are joined. A block: its size (bit 0: in use), then the data ---- */
u32 __heap_lo = 0, __heap_hi = 0;                              /* filled in when the size of everything else is known */
static u32 heap_ready, first_free;                              /* everything before first_free is in use */
static void heap_init(void){ u32 *p = (u32*)__heap_lo; *p = __heap_hi - __heap_lo - 4; *(u32*)(__heap_hi - 4) = 1; heap_ready = 1; first_free = __heap_lo; }
__attribute__((noinline)) void *malloc(u32 n){
  if (!heap_ready) heap_init();
  n = (n + 4 + 7) & ~7u; if (n < 8) return 0; u32 p = first_free, q = p;
  for (;;){
    u32 z = *(u32*)p; if (z == 1){ *(volatile u32*)(SCREEN + 0x1FF4) = n; return 0; }          /* nothing left; the test on the PC notices the write */
    if (z & 1){ p += z - 1; continue; }
    for (;;){ u32 y = *(u32*)(p + z); if (y & 1) break; z += y; }
    if (z >= n){ if (z - n >= 8) *(u32*)(p + n) = z - n; else n = z; *(u32*)p = n | 1; if (p == q) first_free = p + n; return (void*)(p + 4); }
    *(u32*)p = z; p += z; } }
void free(void *q){ if (q){ u32 p = (u32)q - 4; *(u32*)p &= ~1u; if (p < first_free) first_free = p; } }
void *memset(void*, int, u32); void *memcpy(void*, const void*, u32);
void *calloc(u32 a, u32 b){ u32 n = a * b; void *p = malloc(n); if (p) memset(p, 0, n); return p; }
void *realloc(void *q, u32 n){ if (!q) return malloc(n); u32 z = *(u32*)((u32)q - 4) - 5; if (z >= n) return q; void *p = malloc(n); if (p){ memcpy(p, q, z); free(q); } return p; }
__attribute__((noinline)) void *memset(void *p, int c, u32 n){ u8 *q = p; u32 v = (c & 255) * 0x1010101u; while (n && ((u32)q & 3)){ *q++ = c; n--; } while (n >= 4){ *(u32*)q = v; q += 4; n -= 4; } while (n){ *q++ = c; n--; } return p; }
__attribute__((noinline)) void *memcpy(void *d, const void *s, u32 n){ u8 *a = d; const u8 *b = s; if (!(((u32)a | (u32)b) & 3)) while (n >= 4){ *(u32*)a = *(const u32*)b; a += 4; b += 4; n -= 4; } while (n--) *a++ = *b++; return d; }
__attribute__((noinline)) void *memmove(void *d, const void *s, u32 n){ u8 *a = d; const u8 *b = s; if (a < b || a >= b + n) return memcpy(d, s, n); while (n--) a[n] = b[n]; return d; }
int memcmp(const void *x, const void *y, u32 n){ const u8 *a = x, *b = y; for (; n--; a++, b++) if (*a != *b) return *a - *b; return 0; }
u32 strlen(const char *s){ u32 n = 0; while (s[n]) n++; return n; }
int strcmp(const char *a, const char *b){ while (*a && *a == *b){ a++; b++; } return *(const u8*)a - *(const u8*)b; }
int strncmp(const char *a, const char *b, u32 n){ for (; n--; a++, b++){ if (*a != *b) return *(const u8*)a - *(const u8*)b; if (!*a) break; } return 0; }
char *strcpy(char *d, const char *s){ char *r = d; while ((*d++ = *s++)); return r; }
char *strcat(char *d, const char *s){ char *r = d; while (*d) d++; while ((*d++ = *s++)); return r; }
char *strchr(const char *s, int c){ for (;; s++){ if (*s == (char)c) return (char*)s; if (!*s) return 0; } }
i32 fixmul(i32 a, i32 b){ hw_mula(a); u32 l = hw_mulb(b), h = hw_mulhi(); return h << 16 | l >> 16; }
i32 fixdiv(i32 a, i32 b){ hw_divn(a < 0 ? -a : a); hw_divd(b < 0 ? -b : b); hw_run(); hw_run(); hw_run(); hw_run(); hw_run(); hw_run(); u32 q = hw_divq(); return (a ^ b) < 0 ? -q : q; }
int abs(int x){ return x < 0 ? -x : x; }
static u32 seed = 1; int rand(void){ seed = seed * 1103515245u + 12345u; return seed >> 16 & 32767; } void srand(u32 s){ seed = s; }
u32 __ctz(u32 x){ u32 n = 0; if (!x) return 32; while (!(x & 1)){ x >>= 1; n++; } return n; }
u32 __clz(u32 x){ u32 n = 0; if (!x) return 32; if (!(x >> 16)){ n += 16; x <<= 16; } if (!(x >> 24)){ n += 8; x <<= 8; } if (!(x >> 28)){ n += 4; x <<= 4; } while (!(x >> 31)){ n++; x <<= 1; } return n; }
u32 __pop(u32 x){ u32 n = 0; while (x){ x &= x - 1; n++; } return n; }
u32 __bswap(u32 x){ x = __keep(x >> 16 | x << 16); return (x & 0xff00ff) << 8 | (x >> 8 & 0xff00ff); }
/* ---- 64 bits: every number is two registers; these are for what is not just two of the same ---- */
u64 __mul64(u64 a, u64 b){ u32 l, h = umulh(a, b, &l); h += (u32)a * (u32)(b >> 32) + (u32)(a >> 32) * (u32)b; return (u64)h << 32 | l; }
static u64 umul64(u32 a, u32 b){ u32 l, h = umulh(a, b, &l); return (u64)h << 32 | l; }
u64 __shl64(u64 a, u32 n){ u32 l = a, h = a >> 32; if (n & 32){ h = l << (n & 31); l = 0; } else if (n){ h = h << n | l >> (32 - n); l <<= n; } return (u64)h << 32 | l; }
u64 __lshr64(u64 a, u32 n){ u32 l = a, h = a >> 32; if (n & 32){ l = h >> (n & 31); h = 0; } else if (n){ l = l >> n | h << (32 - n); h >>= n; } return (u64)h << 32 | l; }
u64 __ashr64(u64 a, u32 n){ u32 l = a; i32 h = a >> 32; if (n & 32){ l = h >> (n & 31); h >>= 31; } else if (n){ l = l >> n | (u32)h << (32 - n); h >>= n; } return (u64)(u32)h << 32 | l; }
static u64 rem64;
__attribute__((noinline)) u64 __udiv64(u64 a, u64 b){ if (!(a >> 32) && !(b >> 32)){ u32 q = udiv32(a, b); rem64 = (u32)a - (u32)mul32(q, b); return q; }
  u64 r = 0; for (int i = 0; i < 64; i++){ r = r << 1 | a >> 63; a <<= 1; if (r >= b){ r -= b; a |= 1; } } rem64 = r; return a; }
u64 __urem64(u64 a, u64 b){ __udiv64(a, b); return rem64; }
i64 __sdiv64(i64 a, i64 b){ u64 q = __udiv64(a < 0 ? -a : a, b < 0 ? -b : b); return (a ^ b) < 0 ? -q : q; }
i64 __srem64(i64 a, i64 b){ u64 r = __urem64(a < 0 ? -a : a, b < 0 ? -b : b); return a < 0 ? -r : r; }
/* ---- float: sign, 8 bits of exponent, 23 of fraction, rounded as on a PC ---- */
#define NaN 0x7fc00000u
/* m has its highest bit at 30 (or below, for tiny numbers); 7 bits are too many. e: exponent if bit 30 is on */
static u32 fpack(u32 s, i32 e, u32 m){
  if (!m) return s; while (!(m >> 30)){ m <<= 1; e--; }
  if (e >= 255) return s | 0x7f800000u;
  if (e <= 0){ i32 k = 1 - e; if (k > 31) return s; m = m >> k | ((m << (32 - k)) != 0); e = 0; m += 63 + (m >> 7 & 1); return s | m >> 7; }
  m += 63 + (m >> 7 & 1); if (m >> 31){ m >>= 1; e++; if (e >= 255) return s | 0x7f800000u; } return s | (u32)e << 23 | (m >> 7 & 0x7fffff); }
#define FEXP(x) ((x) >> 23 & 255)
#define FMAN(x, e) ((e) ? ((x) & 0x7fffff) | 0x800000 : ((x) & 0x7fffff) << 1)
__attribute__((noinline)) u32 __fadd(u32 a, u32 b){
  if ((b & 0x7fffffff) > (a & 0x7fffffff)){ u32 t = a; a = b; b = t; }
  u32 s = a & 0x80000000u; i32 e = FEXP(a), f = FEXP(b); if (e == 255) return (a & 0x7fffff) || (f == 255 && (a ^ b) >> 31) ? NaN : a;
  u32 m = FMAN(a, e) << 6, n = FMAN(b, f) << 6; i32 k = e - f; if (k > 31) n = n != 0; else if (k) n = n >> k | ((n << (32 - k)) != 0);
  if ((a ^ b) >> 31){ m -= n; if (!m) return 0; } else m += n;
  if (!m) return s; if (m >> 30) return fpack(s, e + 1, m); return fpack(s, e + 1, m); }
u32 __fsub(u32 a, u32 b){ return __fadd(a, b ^ 0x80000000u); }
__attribute__((noinline)) u32 __fmul(u32 a, u32 b){
  u32 s = (a ^ b) & 0x80000000u; i32 e = FEXP(a), f = FEXP(b); a &= 0x7fffffff; b &= 0x7fffffff;
  if (e == 255 || f == 255) return a > 0x7f800000 || b > 0x7f800000 || !a || !b ? NaN : s | 0x7f800000u;
  if (!a || !b) return s; u32 l, h, m = FMAN(a, e), n = FMAN(b, f); while (!(m >> 23)){ m <<= 1; e--; } while (!(n >> 23)){ n <<= 1; f--; } h = umulh(m << 8, n << 7, &l); return fpack(s, e + f - 126, h | (l != 0)); }
__attribute__((noinline)) u32 __fdiv(u32 a, u32 b){
  u32 s = (a ^ b) & 0x80000000u; i32 e = FEXP(a), f = FEXP(b); a &= 0x7fffffff; b &= 0x7fffffff;
  if (e == 255) return a > 0x7f800000 || f == 255 ? NaN : s | 0x7f800000u; if (f == 255) return b > 0x7f800000 ? NaN : s;
  if (!b) return a ? s | 0x7f800000u : NaN; if (!a) return s;
  u32 m = FMAN(a, e), n = FMAN(b, f), q = 0; while (!(n >> 23)){ n <<= 1; f--; } while (!(m >> 23)){ m <<= 1; e--; }
  for (int i = 0; i < 28; i++){ q <<= 1; if (m >= n){ m -= n; q |= 1; } m <<= 1; } return fpack(s, e - f + 127 + 3, q | (m != 0)); }
__attribute__((noinline)) i32 __fcmp(u32 a, u32 b){                     /* -1, 0, 1, or 2 if one of them is not a number */
  u32 x = a & 0x7fffffff, y = b & 0x7fffffff; if (x > 0x7f800000 || y > 0x7f800000) return 2; if (!(x | y) || a == b) return 0;
  if (a >> 31) return b >> 31 ? (x < y ? 1 : -1) : -1; return b >> 31 ? 1 : x < y ? -1 : 1; }
static u32 u2f(u32 s, u32 x){ i32 e = 127 + 30; if (x >> 31){ x = x >> 1 | (x & 1); e++; } return fpack(s, e, x); }
u32 __ui2f(u32 x){ return u2f(0, x); }
u32 __si2f(i32 x){ return x < 0 ? u2f(0x80000000u, -(u32)x) : u2f(0, x); }
u32 __f2ui(u32 a){ i32 e = FEXP(a) - 150; u32 m = (a & 0x7fffff) | 0x800000; if (e < -23 || a >> 31) return 0; if (e >= 9) return ~0u; return e >= 0 ? m << e : m >> -e; }
i32 __f2si(u32 a){ i32 e = FEXP(a) - 150; u32 m = (a & 0x7fffff) | 0x800000; if (e < -23) return 0; if (e >= 8) return 0x80000000u; m = e >= 0 ? m << e : m >> -e; return a >> 31 ? -m : m; }
/* ---- double: the same with two registers per number ---- */
#define DEXP(x) ((i32)((x) >> 52) & 2047)
#define DTOP (1ull << 52)
#define DMAN(x, e) ((e) ? ((x) & (DTOP - 1)) | DTOP : ((x) & (DTOP - 1)) << 1)
#define DINF 0x7ff0000000000000ull
#define DNAN 0x7ff8000000000000ull
#define DABS 0x7fffffffffffffffull
static u64 dpack(u64 s, i32 e, u64 m){                                   /* highest bit at 62, 10 too many */
  if (!m) return s; while (!(m >> 62)){ m <<= 1; e--; }
  if (e >= 2047) return s | DINF;
  if (e <= 0){ i32 k = 1 - e; if (k > 63) return s; m = m >> k | ((m << (64 - k)) != 0); m += 511 + (m >> 10 & 1); return s | m >> 10; }
  m += 511 + (m >> 10 & 1); if (m >> 63){ m >>= 1; e++; if (e >= 2047) return s | DINF; } return s | (u64)e << 52 | (m >> 10 & (DTOP - 1)); }
__attribute__((noinline)) u64 __dadd(u64 a, u64 b){
  if ((b & DABS) > (a & DABS)){ u64 t = a; a = b; b = t; }
  u64 s = a & ~DABS; i32 e = DEXP(a), f = DEXP(b); if (e == 2047) return (a & (DTOP - 1)) || (f == 2047 && (a ^ b) >> 63) ? DNAN : a;
  u64 m = DMAN(a, e) << 9, n = DMAN(b, f) << 9; i32 k = e - f; if (k > 63) n = n != 0; else if (k) n = n >> k | ((n << (64 - k)) != 0);
  if ((a ^ b) >> 63){ m -= n; if (!m) return 0; } else m += n;
  if (!m) return s; return dpack(s, e + 1, m); }
u64 __dsub(u64 a, u64 b){ return __dadd(a, b ^ ~DABS); }
__attribute__((noinline)) u64 __dmul(u64 a, u64 b){
  u64 s = (a ^ b) & ~DABS; i32 e = DEXP(a), f = DEXP(b); a &= DABS; b &= DABS;
  if (e == 2047 || f == 2047) return a > DINF || b > DINF || !a || !b ? DNAN : s | DINF; if (!a || !b) return s;
  u64 m = DMAN(a, e), n = DMAN(b, f); while (!(m >> 52)){ m <<= 1; e--; } while (!(n >> 52)){ n <<= 1; f--; } m <<= 9; n <<= 9; u32 ml = m, mh = m >> 32, nl = n, nh = n >> 32; u64 ll = umul64(ml, nl), x = umul64(mh, nl) + (ll >> 32), y = umul64(ml, nh) + (u32)x, h = umul64(mh, nh) + (x >> 32) + (y >> 32);
  return dpack(s, e + f - 1019, h | (((u32)y | (u32)ll) != 0)); }
__attribute__((noinline)) u64 __ddiv(u64 a, u64 b){
  u64 s = (a ^ b) & ~DABS; i32 e = DEXP(a), f = DEXP(b); a &= DABS; b &= DABS;
  if (e == 2047) return a > DINF || f == 2047 ? DNAN : s | DINF; if (f == 2047) return b > DINF ? DNAN : s; if (!b) return a ? s | DINF : DNAN; if (!a) return s;
  u64 m = DMAN(a, e), n = DMAN(b, f), q = 0; while (!(n >> 52)){ n <<= 1; f--; } while (!(m >> 52)){ m <<= 1; e--; }
  for (int i = 0; i < 57; i++){ q <<= 1; if (m >= n){ m -= n; q |= 1; } m <<= 1; } return dpack(s, e - f + 1023 + 6, q | (m != 0)); }
__attribute__((noinline)) i32 __dcmp(u64 a, u64 b){ u64 x = a & DABS, y = b & DABS; if (x > DINF || y > DINF) return 2; if (!(x | y) || a == b) return 0; if (a >> 63) return b >> 63 ? (x < y ? 1 : -1) : -1; return b >> 63 ? 1 : x < y ? -1 : 1; }
static u64 l2d(u64 s, u64 x){ i32 e = 1023 + 62; if (x >> 63){ x = x >> 1 | (x & 1); e++; } return dpack(s, e, x); }
u64 __ul2d(u64 x){ return l2d(0, x); }
u64 __sl2d(i64 x){ return x < 0 ? l2d(~DABS, -(u64)x) : l2d(0, x); }
u64 __ui2d(u32 x){ return __ul2d(x); }
u64 __si2d(i32 x){ return __sl2d(x); }
u32 __sl2f(i64 x){ u32 s = x < 0 ? 0x80000000u : 0; u64 v = x < 0 ? -(u64)x : x; i32 e = 127 + 62; if (v >> 63){ v = v >> 1 | (v & 1); e++; } if (!v) return 0; while (!(v >> 62)){ v <<= 1; e--; } return fpack(s, e, (u32)(v >> 32) | ((u32)v != 0)); }
u32 __ul2f(u64 v){ i32 e = 127 + 62; if (v >> 63){ v = v >> 1 | (v & 1); e++; } if (!v) return 0; while (!(v >> 62)){ v <<= 1; e--; } return fpack(0, e, (u32)(v >> 32) | ((u32)v != 0)); }
u64 __d2ul(u64 a){ i32 e = DEXP(a) - 1075; u64 m = (a & (DTOP - 1)) | DTOP; if (e < -52 || a >> 63) return 0; if (e >= 12) return ~0ull; return e >= 0 ? m << e : m >> -e; }
i64 __d2sl(u64 a){ i32 e = DEXP(a) - 1075; u64 m = (a & (DTOP - 1)) | DTOP; if (e < -52) return 0; if (e >= 11) return ~DABS; m = e >= 0 ? m << e : m >> -e; return a >> 63 ? -m : m; }
u32 __d2ui(u64 a){ return __d2ul(a); }
i32 __d2si(u64 a){ return __d2sl(a); }
i64 __f2sl(u32); u64 __f2d(u32 a){ u64 s = (u64)(a >> 31) << 63; i32 e = FEXP(a); u32 m = a & 0x7fffff; if (e == 255) return m ? DNAN : s | DINF; if (!e && !m) return s; if (!e){ e = 1; while (!(m >> 23)){ m <<= 1; e--; } m &= 0x7fffff; } return s | (u64)(e + 896) << 52 | (u64)m << 29; }
u64 __f2ul(u32 a){ return __d2ul(__f2d(a)); }
i64 __f2sl(u32 a){ return __d2sl(__f2d(a)); }
u32 __d2f(u64 a){ u32 s = (u32)(a >> 32) & 0x80000000u; i32 e = DEXP(a); a &= DABS; if (e == 2047) return a > DINF ? NaN : s | 0x7f800000u; if (!e) return s; u64 m = ((a & (DTOP - 1)) | DTOP) << 10; return fpack(s, e - 896, (u32)(m >> 32) | ((u32)m != 0)); }
/* ---- a little mathematics ---- */
float fabsf(float x){ return x < 0 ? -x : x; } double fabs(double x){ return x < 0 ? -x : x; }
static u32 fb(float x){ union { float f; u32 u; } v = { x }; return v.u; } static float bf(u32 x){ union { u32 u; float f; } v = { x }; return v.f; }
float floorf(float x){ u32 u = fb(x); i32 e = FEXP(u); if (e >= 150 || !(u << 1)) return x; i32 n = (i32)x; if ((float)n > x) n--; return n || !(u >> 31) ? (float)n : bf(0x80000000u); }
float ceilf(float x){ return -floorf(-x); }
double floor(double x){ if (fabs(x) >= 4503599627370496.0 || x == 0 || x != x) return x; i64 n = (i64)x; if ((double)n > x) n--; return (double)n; } double ceil(double x){ return -floor(-x); }
float sqrtf(float x){ u32 a = fb(x); i32 e = FEXP(a); if (!(a << 1) || (a > 0x7f800000 && a < 0x80000000u) || a == 0x7f800000) return x; if (a >> 31) return bf(NaN); u32 m = FMAN(a, e); while (!(m >> 23)){ m <<= 1; e--; }
  e -= 127; if (e & 1) m <<= 1; e >>= 1; u32 q = 0, r = 0; u32 h = m << 7; for (int i = 0; i < 26; i++){ r = r << 2 | h >> 30; h <<= 2; u32 t = q << 2 | 1; q <<= 1; if (r >= t){ r -= t; q |= 1; } } return bf(fpack(0, e + 127, q << 5 | (r != 0))); }
double sqrt(double x){ if (!(x > 0)) return x == 0 ? x : 0.0 / 0.0; double y = sqrtf((float)x); y = .5 * (y + x / y); return .5 * (y + x / y); }
double sin(double x){ double k = floor(x * 0.31830988618379067 + .5); x = (x - k * 3.1415926535897931) - k * 1.2246467991473532e-16; double z = x * x, r = x * (1 + z * (-1/6. + z * (1/120. + z * (-1/5040. + z * (1/362880. + z * (-1/39916800. + z * (1/6227020800. + z * (-1/1307674368000. + z * (1/355687428096000.))))))))); return (i64)k & 1 ? -r : r; }
double cos(double x){ return sin(x + 1.5707963267948966); }
float sinf(float x){ float k = floorf(x * 0.318309886f + .5f); x = (x - k * 3.140625f) - k * 9.67653589793e-4f; float z = x * x, r = x * (1 + z * (-1/6.f + z * (1/120.f + z * (-1/5040.f + z * (1/362880.f))))); return (i32)k & 1 ? -r : r; }
float cosf(float x){ return sinf(x + 1.57079633f); }
