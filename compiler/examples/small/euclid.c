/* ordinary C: a while loop with no fixed limit */
unsigned in(void);
unsigned main_(void){
  unsigned a = in() & 7, b = (in() >> 4) & 7;
  while (a != b) { if (a > b) a -= b; else b -= a; }
  return a; }
