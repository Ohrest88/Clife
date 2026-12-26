/* Conway's Game of Life on a 4x4 wrap-around screen, running in the Game of Life.
   Each column is 4 bits; neighbours are added bit-parallel. */
void screen(unsigned x, unsigned bits);
static unsigned char col[4] = {4, 5, 6, 0};                  /* a glider */
static unsigned up(unsigned c){ return ((c << 1) | (c >> 3)) & 15; }
static unsigned dn(unsigned c){ return ((c >> 1) | (c << 3)) & 15; }
void main_(void){
  for (;;) {
    for (unsigned x = 0; x < 4; x++) screen(x, col[x]);
    unsigned first = col[0], left = col[3];
    for (unsigned x = 0; x < 4; x++) {
      unsigned me = col[x], right = x == 3 ? first : col[x + 1];
      unsigned v[8] = {up(left), left, dn(left), up(me), dn(me), up(right), right, dn(right)};
      unsigned one = 0, two = 0, four = 0;                    /* saturating 3-bit counters */
      #pragma clang loop unroll(full)
      for (int i = 0; i < 8; i++) { unsigned c1 = one & v[i], c2 = two & c1; one ^= v[i]; two ^= c1; four |= c2; }
      left = me; col[x] = two & ~four & (one | me) & 15;
    }
  } }
