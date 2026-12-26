/* A solid cube turning and tilting in space, on a 32x32 screen, with a different grey on each visible side.

   Seen from straight above, the cube is a square. Two of its edges face us; each is a straight line, so going
   to the next screen column only takes one addition per line. That gives, for every column, how near the front
   edge and the back edge are. Tilting the cube turns "nearer" into "lower on the screen", and that is all that is
   needed to draw a whole column at once: the side in the middle, and the top or the bottom next to it.
   Every frame takes exactly the same number of clocks. */
void screen2(unsigned x, unsigned lo, unsigned hi);   /* shade of each pixel = 2*hi + lo */
void tick(void);                                      /* keeps a loop that only waits */
typedef short s16; typedef signed char s8; typedef unsigned char u8;
/* for 16 directions within a quarter turn, in 1/8 pixels: the two front edges at the leftmost column, */
static const s16 EDGE1[16] = {64, 54, 44, 34, 25, 15, 6, -5, -17, -30, -46, -67, -98, -148, -259, -796};
static const s16 EDGE2[16] = {3601, 1197, 714, 506, 389, 314, 261, 222, 191, 166, 145, 127, 112, 98, 86, 74};
/* their change from one column to the next, */
static const s16 NEXT1[16] = {0, 1, 2, 2, 3, 4, 5, 6, 8, 9, 12, 15, 19, 28, 47, 142};
static const s16 NEXT2[16] = {-142, -47, -28, -19, -15, -12, -9, -8, -6, -5, -4, -3, -2, -2, -1, 0};
/* and how far behind them the opposite edges are */
static const s16 BACK1[16] = {138, 139, 142, 146, 152, 160, 171, 186, 205, 231, 268, 322, 408, 566, 938, 2804};
static const s16 BACK2[16] = {2804, 938, 566, 408, 322, 268, 231, 205, 186, 171, 160, 152, 146, 142, 139, 138};
static const s8 TILT[32] = {1, 2, 3, 4, 5, 6, 7, 7, 7, 7, 6, 5, 4, 3, 2, 1, -1, -2, -3, -4, -5, -6, -7, -7, -7, -7, -6, -5, -4, -3, -2, -1};       /* the cube nods: 8 * sine of the tilt */
static const u8 HALF[8] = {34, 34, 33, 32, 30, 27, 23, 17};       /* half its height on the screen, by tilt, in quarter pixels */
#ifndef WAIT
#define WAIT 6
#endif
#define ALL 0xFFFFFFFFu
/* all rows from y (in quarter pixels) down */
static unsigned below(int y){ return y >= 126 ? 0 : ALL << ((unsigned)(y + 2) >> 2 & 31); }
static s16 limit(s16 v){ return v > 127 ? 127 : v < -127 ? -127 : v; }
/* v times 0..7 eighths, from 1/8 to quarter pixels */
static s8 eighths(s8 v, u8 m){ return ((m & 4 ? v : 0) + (m & 2 ? v >> 1 : 0) + (m & 1 ? v >> 2 : 0)) >> 2; }
void main_(void){
  u8 turn = 3, nod = 12;
  for (;;) {                                                       /* frames */
    u8 dir = turn & 15;
    s16 e1 = EDGE1[dir], e2 = EDGE2[dir];
    for (u8 n = 2; n; n--) tick();                                 /* gives the look-ups a clock of their own */
    s16 n1 = NEXT1[dir], n2 = NEXT2[dir], b1 = BACK1[dir], b2 = BACK2[dir];
    s8 tilt = TILT[nod >> 2]; u8 steep = tilt < 0 ? -tilt : tilt; u8 half = HALF[steep & 7];
    for (u8 col = 0; col < 32; col++) {
      _Bool first = 0, inside = 0; s16 front = 0, back1 = 0, back2 = 0; s8 f = 0, b = 0, f1 = 0, b1_ = 0, fy = 0, by = 0;
      u8 ytop = 0, ybottom = 0, yrim = 0;
      #pragma clang loop unroll(disable)
      for (u8 n = 0; n < 6; n++) {
        /* Every clock repeats all steps, each using what the step before it had a clock ago, so read this from the last
           to the first. After 6 clocks all are right. One long sum per clock would make the wires in Life flicker. */
        ytop = 64 - half + fy; ybottom = 64 + half + fy; yrim = (tilt < 0 ? 64 + half : 64 - half) + by;       /* 6 */
        fy = tilt < 0 ? -f1 : f1; by = tilt < 0 ? -b1_ : b1_;                                /* 5: which way does it tilt? */
        f1 = eighths(f, steep); b1_ = eighths(b, steep);                                     /* 4: and how much */
        f = limit(front); b = limit(back1 > back2 ? back1 : back2); inside = front > back1 && front > back2;   /* 3 */
        front = first ? e1 : e2; back1 = e1 - b1; back2 = e2 - b2;                           /* 2 */
        first = e1 < e2;                                                                     /* 1: which of the two sides do we see here? */
      }
      unsigned top = below(ytop), bottom = below(ybottom), rim = below(yrim);
      unsigned side = inside ? top & ~bottom : 0, cap = inside ? (tilt < 0 ? bottom & ~rim : rim & ~top) : 0;
      _Bool white = first ^ (turn >> 4 & 1);
      screen2(col, cap | (white ? side : 0), side);
      e1 += n1; e2 += n2;
    }
    for (u8 n = WAIT; n; n--) tick();                              /* let the last column appear before the next frame */
    turn = (turn + 1) & 63; nod = (nod + 3) & 127;
  }
}
