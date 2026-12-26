/* A maze raycaster in plain C, drawing on a 40x30 screen with four shades. Written to need little circuit.
   Above: the maze. Walls facing one way are white, the others light grey, one shade darker when far away. The floor
   is dark, the ceiling black, and black lines mark the corners and the foot of the walls. In front of it a gun, and
   below a status bar, as in the old shooters.
   The player stops at a corner, turns, and walks on. The walk repeats after 64 frames: by then we are on the other side
   of the maze, which looks exactly the same.
   Every frame takes exactly the same number of clocks, so a viewer can show finished pictures only.

   map      ########
            #...#..#
            #......#
            ##.##..#
            #..##.##
            #......#
            #..#...#
            ######## */
void screen2(unsigned x, unsigned lo, unsigned hi);   /* shade of each pixel = 2*hi + lo */
void tick(void);                                      /* keeps a loop that only waits */
typedef unsigned short u16; typedef short s16; typedef unsigned char u8;
/* by moment: where we are, and the ray through the leftmost column, half a square long, and the
   change from one column to the next. A square is 64 units; rays have 3 more bits */
static const u16 POSX[64] = {365, 365, 365, 365, 365, 365, 365, 365, 365, 365, 365, 362, 357, 349, 339, 327, 316, 304, 293, 282, 270, 259, 248, 236, 225, 214, 202, 191, 179, 170, 162, 158, 157, 157, 157, 157, 157, 157, 157, 157, 157, 157, 157, 157, 156, 156, 156, 155, 155, 154, 153, 153, 152, 152, 151, 151, 150, 150, 149, 149, 148, 148, 147, 147};
static const u16 POSY[64] = {166, 166, 166, 166, 166, 166, 166, 166, 166, 166, 166, 166, 166, 165, 164, 164, 163, 162, 161, 160, 159, 158, 157, 157, 156, 155, 154, 153, 152, 151, 151, 151, 150, 150, 150, 150, 150, 150, 150, 150, 150, 150, 151, 153, 158, 165, 175, 186, 196, 207, 218, 228, 239, 250, 260, 271, 282, 292, 303, 314, 324, 334, 340, 344};
static const s16 RAYX[64] = {-202, -202, -209, -226, -253, -267, -304, -321, -336, -325, -326, -301, -290, -274, -275, -256, -256, -256, -256, -256, -275, -275, -275, -275, -275, -275, -275, -275, -275, -275, -275, -275, -275, -275, -275, -256, -234, -188, -135, -94, -26, 28, 83, 118, 168, 190, 206, 215, 221, 222, 220, 214, 206, 202, 202, 202, 202, 202, 202, 202, 202, 202, 202, 202};
static const s16 RAYY[64] = {-275, -275, -256, -236, -214, -187, -134, -93, -26, 26, 80, 114, 162, 183, 199, 208, 213, 215, 213, 207, 199, 195, 195, 195, 195, 195, 195, 195, 195, 195, 195, 195, 195, 195, 202, 220, 248, 263, 301, 320, 336, 326, 328, 303, 291, 274, 256, 256, 256, 256, 256, 256, 256, 275, 275, 275, 275, 275, 275, 275, 275, 275, 275, 275};
static const signed char NEXTX[64] = {11, 11, 11, 11, 11, 10, 10, 9, 8, 6, 5, 3, 2, 1, 1, 0, 0, 0, 0, 0, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 0, -1, -3, -5, -6, -8, -9, -10, -10, -11, -11, -11, -11, -11, -11, -11, -11, -11, -11, -11, -11, -11, -11, -11, -11, -11, -11, -11, -11};
static const signed char NEXTY[64] = {1, 1, 0, -1, -2, -3, -5, -6, -8, -9, -10, -10, -11, -11, -11, -11, -11, -11, -11, -11, -11, -11, -11, -11, -11, -11, -11, -11, -11, -11, -11, -11, -11, -11, -11, -11, -11, -10, -10, -9, -8, -6, -5, -3, -2, -1, 0, 0, 0, 0, 0, 0, 0, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1};
static const u8 MAP[8] = {255, 145, 129, 155, 217, 129, 137, 255};
static const u8 HALF[128] = {12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 11, 10, 10, 9, 9, 9, 8, 8, 8, 7, 7, 7, 7, 6, 6, 6, 6, 6, 5, 5, 5, 5, 5, 5, 5, 5, 4, 4, 4, 4, 4, 4, 4, 4, 4, 4, 4, 4, 3, 3, 3, 19, 19, 19, 19, 19, 19, 19, 19, 19, 19, 19, 19, 19, 19, 19, 19, 19, 19, 19, 18, 18, 18, 18, 18, 18, 18, 18, 18, 18, 18, 18, 18, 18, 18, 18, 18, 18, 18, 18, 18, 18, 18, 18, 18, 18, 18, 18, 18, 18, 18, 18, 18, 18, 18, 18, 18, 18, 18, 18, 18, 18, 18, 18, 18, 18, 18, 18, 18, 18, 18};   /* distance in 1/16 squares -> half the height of the wall, plus 16 when far */
static const unsigned BAR[16] = {0, 6144, 15360, 32256, 65280, 130944, 262080, 524256, 1048560, 2097144, 4194300, 8388606, 16777215, 16777215, 16777215, 16777215};
/* gun and status bar, column by column: which pixels they cover, and the two bits of their shade */
static const unsigned COVER[40] = {1056964608, 1056964608, 1056964608, 1056964608, 1056964608, 1056964608, 1056964608, 1056964608, 1056964608, 1056964608, 1056964608, 1056964608, 1056964608, 1056964608, 1056964608, 1065353216, 1069547520, 1072693248, 1073610752, 1073676288, 1073676288, 1073610752, 1072693248, 1069547520, 1065353216, 1056964608, 1056964608, 1056964608, 1056964608, 1056964608, 1056964608, 1056964608, 1056964608, 1056964608, 1056964608, 1056964608, 1056964608, 1056964608, 1056964608, 1056964608};
static const unsigned FRONTLO[40] = {603979776, 1040187392, 536870912, 0, 1040187392, 570425344, 1040187392, 0, 1040187392, 570425344, 1040187392, 0, 838860800, 134217728, 637534208, 0, 469762048, 1040187392, 1040187392, 1054998528, 1042153472, 1040187392, 1040187392, 1040187392, 469762048, 0, 0, 0, 0, 33554432, 973078528, 100663296, 0, 771751936, 704643072, 973078528, 0, 838860800, 134217728, 637534208};
static const unsigned FRONTHI[40] = {603979776, 1040187392, 536870912, 0, 1040187392, 570425344, 1040187392, 0, 1040187392, 570425344, 1040187392, 0, 838860800, 134217728, 637534208, 0, 8388608, 12582912, 351272960, 270401536, 285081600, 284164096, 348127232, 8388608, 0, 0, 0, 0, 0, 33554432, 973078528, 100663296, 0, 771751936, 704643072, 973078528, 0, 838860800, 134217728, 637534208};
#ifndef STEPS
#define STEPS 391          /* 391 + 40 x 3 + 1 = 512 clocks a frame */
#endif
#define FLOOR 16769024u
#define WORLD 511
#define SMALL(v) ((s16)((v) << 6) >> 6)   /* rays fit in 10 bits: this keeps their registers that small */
static _Bool wall(u16 x, u16 y){ return (MAP[(y >> 6) & 7] >> ((x >> 6) & 7)) & 1; }
void main_(void){
  u8 t = 0;
  for (;;) {                                                 /* frames */
    u16 left = STEPS;                                        /* ray steps this frame may use; the rest is waited out below */
    s16 rx = SMALL(RAYX[t]), ry = SMALL(RAYY[t]);
    _Bool before = 0; u8 deep = 0;                           /* the column to the left: which face, how far */
    for (u8 col = 0; col < 40; col++) {                      /* screen columns */
      u16 x = POSX[t], y = POSY[t]; s16 vx = SMALL(rx), vy = SMALL(ry);
      u8 far = 0, fine = 0;                                  /* half squares walked; then three more bits, behind a 1 */
      do {                                                   /* walk along the ray, always staying in front of the wall */
        u16 nx = (x + (vx >> 3)) & WORLD, ny = (y + (vy >> 3)) & WORLD;
        _Bool hit = wall(nx, ny);
        if (!hit) { x = nx; y = ny; }
        if (fine) fine = (fine << 1 | !hit) & 15;                   /* close to the wall: halve the step every time */
        else if (hit) fine = 1; else far = (far + 1) & 15;
        if (hit || fine) { vx = SMALL(vx >> 1); vy = SMALL(vy >> 1); }
        left = (left - 1) & 511;
      } while (!(fine & 8));
      _Bool wx = wall(x + (vx >> 1), y), wy = wall(x, y + (vy >> 1));
      _Bool side = wx == wy && col ? before : wx;              /* which face of the block? If in doubt, the same as next to it */
      u8 size = HALF[(far << 3 | (fine & 7)) & 127];
      u8 more = far > deep ? far - deep : deep - far;
      _Bool edge = col && (side != before || more >= 3);       /* another wall begins here: a black line */
      before = side; deep = far;
      unsigned b = BAR[size & 15], w = edge ? 0 : b, foot = b << 1;
      _Bool dark = size >> 4;                                  /* shades: 3 and 2 close by, 2 and 1 far away */
      _Bool one = side == dark, two = !(side && dark);
      screen2(col, ((one ? w : 0) | (FLOOR & ~b & ~foot)) & ~COVER[col] | FRONTLO[col], (two ? w : 0) & ~COVER[col] | FRONTHI[col]);
      rx = SMALL(rx + NEXTX[t]); ry = SMALL(ry + NEXTY[t]);
    }
    while (left) { left = (left - 1) & 511; tick(); }                 /* every frame takes the same time */
    t = t == 63 ? 0 : t + 1;
  }
}
