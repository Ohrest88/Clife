/* bubble sort of an ordinary array, then print it, forever */
void out(unsigned);
static unsigned char a[5]={9,3,14,1,6};
void main_(void){
  for(;;){
    int swapped;
    do { swapped=0;
      for(int i=0;i<4;i++) if(a[i]>a[i+1]){ unsigned char t=a[i]; a[i]=a[i+1]; a[i+1]=t; swapped=1; }
    } while(swapped);
    for(int i=0;i<5;i++) out(a[i]);
    for(int i=0;i<5;i++) a[i]=(a[i]*5+3)&15;
  } }
