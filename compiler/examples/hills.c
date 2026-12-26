/* A flight between rolling hills, on a 40x30 screen with four shades.

   For each screen column we look at the ground at 18 distances, from near to far. Each time, the height of the
   ground there tells how far up the screen it reaches, and whatever sticks out above the nearer ground is drawn.
   Hills are lit from the left, far hills are darker, and the valley floor is a checkerboard.
   Every frame takes exactly the same number of clocks.

   Lengths on the map: sideways 256 = one square of the checkerboard, forwards 4 = one square. */
void screen2(unsigned x, unsigned lo, unsigned hi);   /* shade of each pixel = 2*hi + lo */
void tick(void);                                      /* keeps a loop that only waits */
/* height of the land, 0..15: half squares from the middle of the valley, half squares forwards */
static const unsigned char HILL[24][16] = {
  {0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0},
  {0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0},
  {5, 4, 4, 3, 2, 1, 0, 0, 0, 0, 1, 2, 3, 4, 4, 5},
  {9, 8, 7, 5, 4, 2, 1, 0, 0, 1, 2, 4, 5, 7, 8, 9},
  {12, 11, 9, 7, 5, 3, 1, 0, 0, 1, 3, 5, 7, 9, 11, 12},
  {14, 13, 11, 8, 6, 3, 1, 0, 0, 1, 3, 6, 8, 11, 13, 14},
  {15, 14, 12, 9, 6, 3, 1, 0, 0, 1, 3, 6, 9, 12, 14, 15},
  {14, 13, 11, 9, 6, 3, 1, 0, 0, 1, 3, 6, 9, 11, 13, 14},
  {13, 12, 10, 8, 5, 3, 1, 0, 0, 1, 3, 5, 8, 10, 12, 13},
  {10, 9, 8, 6, 4, 2, 1, 0, 0, 1, 2, 4, 6, 8, 9, 10},
  {6, 5, 5, 3, 2, 1, 0, 0, 0, 0, 1, 2, 3, 5, 5, 6},
  {1, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 1},
  {0, 0, 0, 0, 1, 1, 2, 2, 2, 3, 3, 2, 2, 2, 1, 1},
  {0, 0, 0, 0, 1, 2, 3, 4, 4, 5, 5, 4, 4, 3, 2, 1},
  {1, 0, 0, 1, 1, 3, 4, 5, 6, 6, 6, 6, 5, 4, 3, 1},
  {1, 0, 0, 1, 2, 3, 5, 6, 7, 8, 8, 7, 6, 5, 3, 2},
  {1, 0, 0, 1, 2, 3, 5, 6, 7, 8, 8, 7, 6, 5, 3, 2},
  {1, 0, 0, 1, 2, 3, 5, 6, 7, 8, 8, 7, 6, 5, 3, 2},
  {1, 0, 0, 1, 2, 3, 4, 6, 7, 7, 7, 7, 6, 4, 3, 2},
  {1, 0, 0, 1, 1, 2, 4, 5, 5, 6, 6, 5, 5, 4, 2, 1},
  {0, 0, 0, 0, 1, 2, 2, 3, 4, 4, 4, 4, 3, 2, 2, 1},
  {0, 0, 0, 0, 0, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 0},
  {0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0},
  {0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0}};
/* distances: 5, 6, 7, 8, 9, 10, 11, 13, 15, 17, 19, 21, 23, 27, 31, 39, 47, 55. From each to the next is 1, 2, 4 or 8, given here as a power of two */
static const unsigned char GAP[24] = {0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 1, 1, 2, 2, 3, 3, 3, 0, 0, 0, 0, 0, 0, 0};
/* distance (the first one is at 2), height of the land -> the highest screen row it reaches */
static const unsigned char ROW[24][16] = {
  {31, 31, 31, 31, 31, 31, 31, 31, 31, 31, 31, 31, 31, 31, 31, 31},
  {31, 31, 31, 31, 31, 31, 31, 31, 31, 31, 31, 31, 31, 31, 31, 31},
  {30, 30, 30, 28, 26, 23, 20, 18, 15, 13, 10, 7, 5, 2, 0, 0},
  {30, 30, 27, 25, 23, 21, 19, 17, 14, 12, 10, 8, 6, 4, 1, 0},
  {29, 27, 25, 23, 21, 20, 18, 16, 14, 12, 10, 8, 7, 5, 3, 1},
  {27, 25, 23, 22, 20, 18, 17, 15, 14, 12, 10, 9, 7, 5, 4, 2},
  {25, 23, 22, 21, 19, 18, 16, 15, 13, 12, 10, 9, 8, 6, 5, 3},
  {23, 22, 21, 20, 18, 17, 16, 14, 13, 12, 10, 9, 8, 7, 5, 4},
  {22, 21, 20, 19, 18, 16, 15, 14, 13, 12, 11, 9, 8, 7, 6, 5},
  {21, 20, 19, 18, 17, 16, 15, 14, 13, 12, 11, 10, 9, 8, 7, 6},
  {19, 18, 18, 17, 16, 15, 14, 13, 12, 12, 11, 10, 9, 8, 7, 6},
  {18, 18, 17, 16, 15, 15, 14, 13, 12, 11, 11, 10, 9, 8, 8, 7},
  {18, 17, 16, 16, 15, 14, 13, 13, 12, 11, 11, 10, 9, 9, 8, 7},
  {17, 16, 16, 15, 14, 14, 13, 13, 12, 11, 11, 10, 10, 9, 8, 8},
  {16, 16, 15, 15, 14, 14, 13, 12, 12, 11, 11, 10, 10, 9, 9, 8},
  {16, 15, 15, 14, 14, 13, 13, 12, 12, 11, 11, 10, 10, 9, 9, 8},
  {15, 15, 14, 14, 13, 13, 13, 12, 12, 11, 11, 10, 10, 10, 9, 9},
  {14, 14, 14, 13, 13, 13, 12, 12, 12, 11, 11, 11, 10, 10, 10, 9},
  {14, 13, 13, 13, 13, 12, 12, 12, 11, 11, 11, 11, 10, 10, 10, 10},
  {13, 13, 13, 13, 12, 12, 12, 12, 11, 11, 11, 11, 10, 10, 10, 10},
  {31, 31, 31, 31, 31, 31, 31, 31, 31, 31, 31, 31, 31, 31, 31, 31},
  {31, 31, 31, 31, 31, 31, 31, 31, 31, 31, 31, 31, 31, 31, 31, 31},
  {31, 31, 31, 31, 31, 31, 31, 31, 31, 31, 31, 31, 31, 31, 31, 31},
  {31, 31, 31, 31, 31, 31, 31, 31, 31, 31, 31, 31, 31, 31, 31, 31}};
#define ALL 0x3FFFFFFFu
#ifndef WAIT
#define WAIT 7
#endif
void main_(void){
  unsigned char fly = 0;
  for (;;) {                                                   /* frames */
    signed char dx = -58;                                      /* the way this column looks: sideways per quarter square forwards */
    for (unsigned char col = 0; col < 40; col++) {                 /* screen columns */
      unsigned lo = 0, hi = 0, open = ALL;                     /* open: pixels not yet covered by nearer ground */
      short x = 5*dx; unsigned char y = fly + 5, out = 31, turn = 0, h = 0, row = 31, shade = 0;
      _Bool left = 0, square = 0, lit = 0, square2 = 0;
      #pragma clang loop unroll(disable)
      for (unsigned char i = 0; i < 18 + 3; i++) {             /* from near to far, one distance per clock */
        /* Like an assembly line: in every clock each distance under way gets one short step further, so read this from
           the last step to the first. One long sum per clock would make the wires in Life flicker. */
        unsigned ground = open & (ALL << row);                 /* 4: paint what is not hidden */
        if (shade & 1) lo |= ground;
        if (shade & 2) hi |= ground;
        open &= ~ground;
        row = ROW[i][h];                                       /* 3: how far up the screen does it reach, and how bright is it? */
        shade = h == 0 ? square2 : (i < 15 + 2) + 1 + lit;
        h = out < 24 ? HILL[out][turn] : 0;                    /* 2: height of the land there */
        lit = left ^ (out < 7 || (out >= 12 && out < 17));     /*    does this side of the hill face left? */
        square2 = square;
        left = x < 0;                                          /* 1: where are we looking? */
        out = (unsigned)(left ? ~x : x) >> 7;                  /*    half squares from the middle */
        turn = ((y >> 1) + (left ? 0 : 8)) & 15;               /*    left and right hills take turns */
        square = ((y >> 2) ^ ((unsigned)(x + 128) >> 8)) & 1;
        x += dx << GAP[i]; y += 1 << GAP[i];
      }
      screen2(col, lo, hi);
      dx += 3;
    }
    fly = (fly + 1) & 31;
    for (unsigned char n = WAIT; n; n--) tick();                    /* let the last column appear before the next frame */
  }
}
