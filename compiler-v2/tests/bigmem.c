/* fills all the memory that malloc has, reads it back, and shows a dot for every block: 3 = right, 1 = wrong */
int main(void){
  unsigned *b[64]; int n = 0; while (n < 32 && (b[n] = malloc(SIZE_ / 40))) n++;
  unsigned m = SIZE_ / 160, step = m / 8;
  for (int r = 0; r < 4; r++){
    for (int k = 0; k < 32; k++) for (unsigned i = k & 3; i < m; i += step) b[k][i] = (k << 20) + i * 2654435761u + r;
    for (int k = 0; k < 32; k++){ int ok = 1; for (unsigned i = k & 3; i < m; i += step) if (b[k][i] != (k << 20) + i * 2654435761u + r) ok = 0; pixel(k & 7, k >> 3, ok ? 3 - (r & 1) : 1); }
    frame(); }
  for (;;) frame(); }
