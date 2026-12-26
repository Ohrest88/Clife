/* A maze raycaster that draws on a 16x12 screen, in plain C.
   Walks a recorded route: 0 stay, 1 turn right, 2 turn left, 3 walk. */
void screen(unsigned x, unsigned bits);
static const signed char DX[64]={32,32,31,31,30,28,27,25,23,20,18,15,12,9,6,3,0,-3,-6,-9,-12,-15,-18,-20,-23,-25,-27,-28,-30,-31,-31,-32,-32,-32,-31,-31,-30,-28,-27,-25,-23,-20,-18,-15,-12,-9,-6,-3,0,3,6,9,12,15,18,20,23,25,27,28,30,31,31,32};
static const signed char DY[64]={0,3,6,9,12,15,18,20,23,25,27,28,30,31,31,32,32,32,31,31,30,28,27,25,23,20,18,15,12,9,6,3,0,-3,-6,-9,-12,-15,-18,-20,-23,-25,-27,-28,-30,-31,-31,-32,-32,-32,-31,-31,-30,-28,-27,-25,-23,-20,-18,-15,-12,-9,-6,-3};
static const unsigned char MAP[8] = {0xFF, 0x81, 0x85, 0x81, 0xB1, 0x81, 0x81, 0xFF};
static const unsigned short BAR[32] = {4095, 4095, 4095, 2046, 1020, 504, 504, 240, 240, 240, 96, 96, 96, 96, 96, 96, 96, 96, 96, 96, 96, 96, 96, 96, 96, 96, 96, 96, 96, 96, 96, 96};   /* distance -> wall column */
static const unsigned char ROUTE[16] = {3, 3, 3, 1, 1, 1, 1, 3, 3, 3, 1, 1, 1, 1, 3, 1};
static int wall(unsigned x, unsigned y){ return (MAP[(y >> 6) & 7] >> ((x >> 6) & 7)) & 1; }
void main_(void){
  unsigned short px = 352, py = 352; unsigned char ang = 32, t = 0;    /* 3.6 fixed point */
  for (;;) {                                                /* frames */
    for (unsigned col = 0; col < 16; col++) {               /* screen columns */
      unsigned short x = px, y = py; unsigned d = 0, a = (ang + col - 8) & 63;
      while (!wall(x, y)) { x = (x + DX[a]) & 511; y = (y + DY[a]) & 511; d++; }
      screen(col, BAR[d & 31]);
    }
    unsigned k = ROUTE[t]; t = (t + 1) & 15;
    if (k == 1) ang = (ang + 4) & 63;
    if (k == 2) ang = (ang - 4) & 63;
    if (k == 3) { unsigned short nx = (px + DX[ang]) & 511, ny = (py + DY[ang]) & 511;
                  if (!wall(nx, ny)) { px = nx; py = ny; } }
  } }
