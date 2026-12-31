/* A maze that is dug and then solved, again and again, always a new one.
   It uses malloc and free, functions that call themselves, and a list of pointers. */
#define W 15
#define H 11
struct room { unsigned char x, y, open, seen; struct room *next[4]; };      /* the rooms and the doors between them */
struct step { struct room *r; struct step *back; };                          /* the way from the start, as a list */
static const signed char DX[4] = { 1, 0, -1, 0 }, DY[4] = { 0, 1, 0, -1 };
static struct room *room[H][W];
static void show(struct room *r, int d, int shade){ pixel(2*r->x + 1 + (d < 4 ? DX[d] : 0), 2*r->y + 1 + (d < 4 ? DY[d] : 0), shade); }
static void dig(struct room *r){                                             /* go into a random new room, and on from there */
  r->open = 1; show(r, 4, 1);
  for (int k = 0, d = rand() & 3, s = rand() & 2 ? 1 : 3; k < 4; k++, d = (d + s) & 3){
    unsigned x = r->x + DX[d], y = r->y + DY[d];
    if (x < W && y < H && !room[y][x]->open){ struct room *n = room[y][x]; r->next[d] = n; n->next[d ^ 2] = r; show(r, d, 1); frame(); dig(n); } } }
static int find(struct room *r, struct step *back){                          /* is the end behind this room? */
  struct step *s = malloc(sizeof *s); s->r = r; s->back = back; r->seen = 1; show(r, 4, 2); frame();
  if (r->x == W-1 && r->y == H-1){ for (; s; s = s->back) show(s->r, 4, 3); frame(); return 1; }
  for (int d = 0; d < 4; d++) if (r->next[d] && !r->next[d]->seen){ show(r, d, 2); if (find(r->next[d], s)){ show(r, d, 3); free(s); return 1; } show(r, d, 1); }
  show(r, 4, 1); free(s); return 0; }
int main(void){
  for (int game = 1;; game++){
    srand(game);
    for (int y = 0; y < H; y++){ for (int x = 0; x < W; x++){ struct room *r = calloc(1, sizeof *r); r->x = x; r->y = y; room[y][x] = r; } frame(); }
    dig(room[0][0]); find(room[0][0], 0); for (int k = 0; k < 8; k++) frame();
    for (int y = 0; y < 2*H + 1; y++){ for (int x = 0; x < 2*W + 1; x++) pixel(x, y, 0); frame(); }
    for (int y = 0; y < H; y++){ for (int x = 0; x < W; x++) free(room[y][x]); frame(); }
  } }
