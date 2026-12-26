/* ordinary C: an array, nested loops, do-while with no fixed limit */
void out(unsigned);
static unsigned char a[3] = {3, 1, 2};
void main_(void){
  int swapped;
  do { swapped = 0;
    for (int i = 0; i < 2; i++)
      if (a[i] > a[i+1]) { unsigned char t = a[i]; a[i] = a[i+1]; a[i+1] = t; swapped = 1; }
  } while (swapped);
  for (int i = 0; i < 3; i++) out(a[i]); }
