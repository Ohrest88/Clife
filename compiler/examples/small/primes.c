/* ordinary C: prints the primes below 16, over and over */
void out(unsigned);
void main_(void){
  for (;;)
    for (unsigned n = 2; n < 16; n++) {
      unsigned prime = 1;
      for (unsigned d = 2; d < n; d++) {
        unsigned r = n; while (r >= d) r -= d;
        if (r == 0) { prime = 0; break; }
      }
      if (prime) out(n);
    } }
