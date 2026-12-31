/* A shaded ball with a light that goes round it. All in float: square roots, sine and cosine. */
#ifndef COLS_
#define COLS_ 24
#define ROWS_ 18
#endif
int main(void){
  static const unsigned char DOTS[4] = { 0, 2, 3, 1 };                       /* a pattern of dots gives shades in between */
  for (float t = 0;; t += .35f){
    float lx = sinf(t) * .8f, lz = cosf(t) * .8f, ly = -.6f, r = ROWS_ * .46f;
    for (int y = 0; y < ROWS_; y++) for (int x = 0; x < COLS_; x++){
      float u = (x - (COLS_ - 1) * .5f) / r, v = (y - (ROWS_ - 1) * .5f) / r, q = 1.f - u*u - v*v; int s = 0;
      if (q > 0){ float l = u*lx + v*ly + sqrtf(q)*lz; s = l > 0 ? (int)(l * 11.f) + 2 : 1; s = (s + DOTS[(y & 1) << 1 | (x & 1)]) >> 2; if (s > 3) s = 3; }
      pixel(x, y, s); }
    frame(); } }
