/* Tetris that plays a built-in game for ever, on a 12x19 screen with four shades. Written to need little circuit.

   The list GAME says which piece comes next and where it should go. Everything else is worked out while it runs:
   moving, turning, falling, where a piece lands, the growing stack, and which rows are full and disappear.
   The game was chosen so that it never leaves a hole and ends on an empty board. The board is therefore known from
   ten heights, one for each column, instead of 180 squares, and the rows that are full are those below the lowest one.

   Each frame goes over the columns once, drawing and calculating together, and always takes 40 clocks. */
void screen2(unsigned x, unsigned lo, unsigned hi);   /* shade of each pixel = 2*hi + lo */
void tick(void);                                      /* keeps a loop that only waits */
typedef unsigned char u8; typedef unsigned short u16;
/* piece, quarter turns, column -> how far above the ground this column starts, and 4 x how many squares it has */
static const u8 SHAPE[128] = {4, 4, 4, 4, 16, 0, 0, 0, 4, 4, 4, 4, 16, 0, 0, 0, 8, 8, 0, 0, 8, 8, 0, 0, 8, 8, 0, 0, 8, 8, 0, 0, 4, 8, 4, 0, 12, 5, 0, 0, 5, 8, 5, 0, 5, 12, 0, 0, 4, 8, 5, 0, 9, 8, 0, 0, 4, 8, 5, 0, 9, 8, 0, 0, 5, 8, 4, 0, 8, 9, 0, 0, 5, 8, 4, 0, 8, 9, 0, 0, 8, 4, 4, 0, 12, 6, 0, 0, 5, 5, 8, 0, 4, 12, 0, 0, 4, 4, 8, 0, 12, 4, 0, 0, 8, 5, 5, 0, 6, 12, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0};
/* piece + 8 x turns + 32 x screen column of its left side */
static const u16 GAME[32] = {160, 317, 257, 70, 162, 246, 277, 118, 130, 108, 193, 262, 192, 173, 72, 67, 40, 45, 224, 99, 164, 258, 76, 107, 45, 196, 146, 228, 318, 33, 0, 0};
#define PIECES 30
#define FLOOR 0x40000u
#define ALL 0x3FFFFu
#define STACK(n) (ALL & ~(ALL >> (n)))                /* a column of n squares, from the bottom up */
enum { FALL, LAND, FULL };                            /* what happens in this frame */
#ifndef WAIT
#define WAIT 3
#endif
void main_(void){
  /* The ten heights go round in a ring: the next column is always at the bottom. Four numbers of ten bits hold
     one binary digit of every height each. */
  u16 h1 = 0, h2 = 0, h4 = 0, h8 = 0;
  u8 n = 0, x = 5, y = 16, turns = 0, now = FALL, rows = 0;
  for (;;) {                                          /* frames */
    u8 gap = 15, least = 15, part = 0;
    #pragma clang loop unroll(disable)
    for (u8 c = 0; c < 12; c = (c + 1) & 15) {        /* screen columns; each takes two steps, as on an assembly line */
      u8 h = (h1 & 1) | (h2 & 1) << 1 | (h4 & 1) << 2 | (h8 & 1) << 3;
      _Bool wall = c == 0 || c == 11, some = part >> 2;      /* 2: this column of the piece was looked up last time */
      u8 from = (y + (part & 3)) & 31, to = (from + (part >> 2)) & 31;
      _Bool full = now == FULL;                               /* then the full rows light up in place of the piece */
      unsigned light = STACK(full ? rows : to) & ~STACK(full ? 0 : from);
      screen2(c, wall ? ALL | FLOOR : light | FLOOR, wall ? 0 : light | STACK(h));
      u8 g = (from - h) & 31; gap = some && g < gap ? g & 15 : gap;
      u8 k = (now == LAND && some ? to : h - rows) & 15;
      least = !wall && k < least ? k : least;
      h1 = wall ? h1 : h1 >> 1 | (k & 1) << 9;      h2 = wall ? h2 : h2 >> 1 | (k >> 1 & 1) << 9;
      h4 = wall ? h4 : h4 >> 1 | (k >> 2 & 1) << 9; h8 = wall ? h8 : h8 >> 1 | (k >> 3 & 1) << 9;
      u8 i = (c + 1 - x) & 15;                               /* 1: look up the next column of the piece */
      part = i < 4 && now != FULL ? SHAPE[(GAME[n & 31] & 7) << 4 | (turns & 3) << 2 | i] & 31 : 0;
    }
    u8 toturn = GAME[n & 31] >> 3 & 3, tox = GAME[n & 31] >> 5 & 15;
    _Bool there = x == tox && turns == toturn, fall = now == FALL, clear = now == LAND && least, next = !fall && !clear;
    u8 down = gap == 0 ? 0 : there && gap > 1 ? 2 : 1;
    _Bool lands = there && gap == down;
    rows = clear ? least & 7 : 0;
    now = fall ? (lands ? LAND : FALL) : clear ? FULL : FALL;
    n = next ? (n == PIECES - 1 ? 0 : (n + 1) & 31) : n;
    y = next ? 16 : fall ? (y - down) & 31 : y;
    x = next ? 5 : fall ? (x + (x < tox) - (x > tox)) & 15 : x;
    turns = next ? 0 : fall && turns != toturn ? (turns + 1) & 3 : turns;
    #pragma clang loop unroll(disable)
    for (u8 k = WAIT; k; k = (k - 1) & 3) tick();     /* let the last column appear before the next frame */
  }
}
