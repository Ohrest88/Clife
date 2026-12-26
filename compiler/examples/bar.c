void screen2(unsigned x, unsigned lo, unsigned hi);
void tick(void);
void main_(void) {
  unsigned char bar = 0;
  for (;;) {
    for (unsigned char x = 0; x < 8; x++) screen2(x, x == bar ? 0xFF : 0, x == bar ? 0xFF : 0);
    bar = (bar + 1) & 7;
    for (unsigned char n = 7; n; n--) tick();       /* let the last column appear */
  }
}
