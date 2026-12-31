/* one of everything: the numbers have to be the same as on the PC */
struct node { int key; struct node *l, *r; }; typedef struct { short a; int b[3]; char c; } big;
static int depth(struct node *n){ if (!n) return 0; int a = depth(n->l), b = depth(n->r); return 1 + (a > b ? a : b); }
static struct node *put(struct node *n, int k){ if (!n){ n = malloc(sizeof *n); n->key = k; n->l = n->r = 0; return n; } if (k < n->key) n->l = put(n->l, k); else n->r = put(n->r, k); return n; }
static void walk(struct node *n){ if (n){ walk(n->l); out(n->key); walk(n->r); } }
static void drop(struct node *n){ if (n){ drop(n->l); drop(n->r); free(n); } }
static int add(int a, int b){ return a + b; } static int sub(int a, int b){ return a - b; } static int mul(int a, int b){ return a * b; } static int dv(int a, int b){ return b ? a / b : 0; }
static int (*const OPS[4])(int, int) = { add, sub, mul, dv };
static int bysize(const void *a, const void *b){ return *(const int*)a - *(const int*)b; }
static void sort(int *v, int n, int (*cmp)(const void*, const void*)){ for (int i = 1; i < n; i++) for (int j = i; j && cmp(v + j - 1, v + j) > 0; j--){ int t = v[j]; v[j] = v[j-1]; v[j-1] = t; } }
static int hanoi(int n, int a, int b){ char used[4] = { 0, 0, 0, 0 }; if (!n) return 0; used[a] = used[b] = 1; int c = !used[0] ? 0 : !used[1] ? 1 : 2; return hanoi(n-1, a, c) + 1 + hanoi(n-1, c, b); }
static int change(big x, int k){ x.b[1] += k; x.a = -7; return x.b[1] + x.a + x.c; }
int main(void){
  struct node *t = 0; srand(5); for (int i = 0; i < 12; i++) t = put(t, rand() % 1000); walk(t); out(depth(t)); drop(t);
  void *p = malloc(100); void *q = malloc(30); free(p); int *z = calloc(5, 4); out(z[4]); z[4] = 3; z = realloc(z, 200); out(z[4]); free(z); free(q);
  for (int i = 0; i < 4; i++) out(OPS[i](1234567 + i, -89));
  int v[9] = { 5, -3, 77, 2, 1000000, -8, 0, 4, 9 }; sort(v, 9, bysize); for (int i = 0; i < 9; i++) out(v[i]);
  out(hanoi(5, 0, 2)); big b = { 3, { 1, 2, 3 }, 'x' }; out(change(b, 40)); out(b.b[1]); big c = b; c.b[2] = 9; out(b.b[2] + c.b[2]);
  unsigned long long u = 0x123456789abcdefull; for (int i = 1; i < 5; i++){ u = u * 6364136223846793005ull + i; out(u >> 32); out((unsigned)(u / (i * 1000000007ull))); out(u % 1000003); out((unsigned)(u >> (i * 9))); }
  long long s = -1234567890123ll; out((unsigned)(s / 1000)); out((int)(s % 1000)); out(s < 5); out(s >> 40);
  float f = 1.5f; for (int i = 0; i < 6; i++){ f = f * 3.3f - 7.25f / f; out((int)(f * 1000)); } out((int)(sqrtf(2.f) * 1e6f)); out((int)(sinf(1.f) * 1e4f + .5f)); out(floorf(-2.5f) == -3.f);
  double d = .1; for (int i = 0; i < 4; i++){ d = d * d + 1.7 / (d + 3); out((int)(d * 1e9)); } out((int)(sqrt(3.) * 1e8)); out(d > 1e300);
  char w[20]; strcpy(w, "Game of "); strcat(w, "Life"); out(strlen(w)); out(strcmp(w, "Game of Death") > 0); out(strchr(w, 'L') - w); memmove(w + 2, w, 12); out(w[5]); out(w[13]);
  out(__builtin_clz(12345) + 100 * __builtin_ctz(48) + 10000 * __builtin_popcount(0xf0f1)); out(abs(-5) << (v[3] & 7)); return 0; }
