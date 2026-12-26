/* fire.c written the simple way: everything in one step */
void screen2(unsigned x, unsigned lo, unsigned hi);   /* shade of each pixel = 2*hi + lo */
void tick(void);                                      /* keeps a loop that only waits */
typedef unsigned char u8;
/* heights are in quarter pixels */
static const u8 WAVE1[32] = {13, 15, 18, 20, 22, 23, 25, 25, 26, 25, 25, 23, 22, 20, 18, 15, 13, 10, 8, 6, 4, 2, 1, 0, 0, 0, 1, 2, 4, 6, 8, 10};
static const u8 WAVE2[32] = {27, 25, 24, 22, 20, 17, 15, 12, 9, 7, 5, 3, 1, 1, 0, 0, 1, 2, 3, 5, 7, 10, 13, 15, 18, 20, 22, 24, 26, 27, 27, 27};
static const u8 WAVE3[32] = {9, 11, 12, 14, 15, 16, 17, 17, 18, 17, 17, 16, 15, 14, 12, 11, 9, 7, 5, 4, 3, 1, 1, 0, 0, 0, 1, 1, 3, 4, 5, 7};
static const u8 HEAP[64] = {59, 58, 55, 50, 46, 40, 35, 30, 26, 22, 18, 15, 12, 9, 7, 4, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 4, 7, 9, 12, 15, 18, 22, 26, 30, 35, 40, 46, 50, 55, 58, 59};      /* by distance from the middle, -32..31 */
static const signed char SWAY[8][8] = {{0, 0, 0, 0, 0, 0, 0, 0}, {0, 1, 1, 0, 0, -1, -1, 0}, {1, 1, 1, 1, -1, -1, -1, -1}, {1, 2, 2, 1, -1, -2, -2, -1}, {1, 3, 3, 1, -1, -3, -3, -1}, {1, 3, 3, 1, -1, -3, -3, -1}, {2, 4, 4, 2, -2, -4, -4, -2}, {2, 4, 4, 2, -2, -4, -4, -2}};            /* height, moment -> pixels to the side */
#ifndef WAIT
#define WAIT 7
#endif
/* four pixels, the lowest one in bit 3: how many of them does a flame of this height cover? */
static unsigned four(u8 high, u8 piece){
  u8 whole = high >> 4, rest = high >> 2 & 3;
  return whole > piece ? 15 : whole < piece ? 0 : rest == 3 ? 14 : rest == 2 ? 12 : rest == 1 ? 8 : 0;
}
void main_(void){
  u8 t = 0;
  for (;;) {
    for (u8 col = 0; col < 32; col++) {
      unsigned lo = 0, hi = 0;
      #pragma clang loop unroll(disable)
      for (u8 n = 0; n < 8; n++) {
        u8 s = col - 16 + SWAY[n][((6*n - 5*t) >> 2) & 7];
        u8 top = HEAP[s & 63] + WAVE1[(3*s + 5*t) & 31] + WAVE2[(5*s - 9*t) & 31] + WAVE3[(2*s + 13*t) & 31];
        top = top < 17 ? 0 : top - 17;
        unsigned dark = four(top, n), light = four((top >> 1) + (top >> 3), n), white = four((top >> 2) + (top >> 3), n);
        unsigned here = 0xF0000000u >> 4*n;
        lo |= (dark & ~light | white) * 0x11111111u & here;
        hi |= light * 0x11111111u & here;
      }
      screen2(col, lo, hi);
    }
    t = (t + 1) & 31;
    for (u8 n = WAIT; n; n--) tick();
  }
}
