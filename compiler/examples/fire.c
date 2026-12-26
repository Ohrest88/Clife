/* A camp fire on a 32x32 screen with four shades.

   Every screen column has a flame. Its height is a broad heap in the middle plus three waves that run sideways
   at different speeds. Going up, the flames sway more and more, which bends their tips. The bottom part of
   each flame is white hot, the middle is lighter grey and the tip is dark.
   A column is drawn in 8 pieces of 4 pixels, and every frame takes exactly the same number of clocks. */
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
  u8 t = 0, t1 = 0, t2 = 0, t3 = 0;                             /* time, and how far each wave has moved */
  for (;;) {                                                   /* frames */
    for (u8 col = 0; col < 32; col++) {                       /* screen columns */
      unsigned lo = 0, hi = 0;
      u8 s1 = 0, s2 = 0, a1 = 0, a2 = 0, a3 = 0, p = 0, q = 0, top = 0, dark = 0, light = 0, white = 0;
      #pragma clang loop unroll(disable)
      for (u8 n = 0; n < 13; n++) {                           /* from the bottom up */
        /* Like an assembly line: in every clock each piece under way gets one short step further, so read this from
           the last step to the first. One long sum per clock would make the wires in Life flicker hundreds of times. */
        u8 piece = n - 5 & 7;
        unsigned here = n >= 5 ? 0xF0000000u >> 4*piece : 0, l = four(light, piece);
        lo |= (four(dark, piece) & ~l | four(white, piece)) * 0x11111111u & here;                 /* 6: paint */
        hi |= l * 0x11111111u & here;
        dark = top; light = (top >> 1) + (top >> 3); white = (top >> 2) + (top >> 3);             /* 5: height of the three parts */
        u8 sum = p + q; top = sum < 17 ? 0 : sum - 17;                                            /* 4: height of the flame */
        p = HEAP[s2 & 63] + WAVE1[a1]; q = WAVE2[a2] + WAVE3[a3];                                 /* 3: look up the waves */
        a1 = (3*s1 + t1) & 31; a2 = (5*s1 + t2) & 31; a3 = (2*s1 + t3) & 31; s2 = s1;             /* 2: where are we in each wave? */
        s1 = col - 16 + SWAY[n & 7][((6*n - 5*t) >> 2) & 7];                                      /* 1: this piece has moved sideways */
      }
      screen2(col, lo, hi);
    }
    t = (t + 1) & 31; t1 = (t1 + 5) & 31; t2 = (t2 - 9) & 31; t3 = (t3 + 13) & 31;
    for (u8 n = WAIT; n; n--) tick();                          /* let the last column appear before the next frame */
  }
}
