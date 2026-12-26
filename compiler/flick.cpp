// flick: counts how often the wires of a circuit change inside a clock, and chooses flicker filters.
// A filter is a register on one net, clocked in the middle of the clock, after that net has settled.
// Input: see flick.py. Output: statistics, and one line "F net phase" per filter.
#include <cstdio>
#include <cstdlib>
#include <vector>
#include <algorithm>
#include <cmath>
using namespace std; typedef float T;
struct Cell { int t, ni, no, in[2], out[2]; T w[2]; char f[2] = {0,0}; };   // f: this input comes through the net's filter
               // 0 and, 1 or, 2 not, 3 half adder, 4 delay line, 5 constant 1, 6 filter already there (w[1]: when its clock arrives)
int NN, NC, NR, CK; vector<Cell> C; vector<T> len, flen, ar; vector<int> rnet; vector<vector<char>> val; vector<pair<int,T>> ends;
const T Q = 42, D[7][2] = {{8.5,0},{7,0},{7,0},{20.5,10},{155,0},{0,0},{0,0}};
vector<int> F; vector<T> phi; T MARGIN;                          // F[net]: phase + 1, or 0
struct Res { double ev, dist, need; int nf; };
vector<T> stat(double &need){                                    // latest possible arrival at every net's source
  vector<T> A(NN, 0); for (int r = 0; r < NR; r++) A[rnet[r]] = ar[r] + Q;
  for (auto &c : C) for (int o = 0; o < c.no; o++) { T a = 0; for (int i = 0; i < c.ni; i++) a = max(a, (c.f[i] && F[c.in[i]] ? phi[F[c.in[i]]-1] + Q : A[c.in[i]]) + c.w[i]); int n = c.out[o]; if (n < 0) continue; A[n] = c.t == 6 ? c.w[1] + Q : a + D[c.t][o]; }
  need = 0; for (int n = 0; n < NN; n++) if (F[n] && A[n] + 60 + MARGIN > phi[F[n]-1] + 1) need = 1e9;     // the filter would open too early
  for (auto &e : ends) need = max(need, (double)A[e.first] + e.second); return A; }
Res sim(vector<double> *per = 0){
  Res R = {0,0,0,0}; stat(R.need); static vector<vector<T>> W; W.resize(NN); vector<char> v0(NN); vector<pair<T,int>> tm; if (per) per->assign(NN, 0);
  for (int k = 1; k < CK; k++) {
    for (int n = 0; n < NN; n++) { W[n].clear(); }
    fill(v0.begin(), v0.end(), 0);
    for (int r = 0; r < NR; r++) { v0[rnet[r]] = val[k-1][r]; if (val[k-1][r] != val[k][r]) W[rnet[r]].push_back(ar[r] + Q); }
    for (auto &c : C) {
      if (c.t == 5) { v0[c.out[0]] = 1; continue; }
      if (c.t == 6) { int i = c.in[0], n = c.out[0]; v0[n] = v0[i]; if (W[i].size() & 1) W[n].push_back(c.w[1] + Q); continue; }
      tm.clear(); int cur[2] = {0,0};
      for (int i = 0; i < c.ni; i++) { cur[i] = v0[c.in[i]]; int m = c.in[i]; if (c.f[i] && F[m]) { if (W[m].size() & 1) tm.push_back({roundf(phi[F[m]-1] + Q + c.w[i]), i}); } else for (T x : W[m]) tm.push_back({roundf(x + c.w[i]), i}); }
      if (c.ni == 2) sort(tm.begin(), tm.end());
      for (int o = 0; o < c.no; o++) { int n = c.out[o]; if (n < 0) continue; int a = cur[0], b = cur[1];
        auto f = [&]{ switch (c.t) { case 0: return a & b; case 1: return a | b; case 2: return 1 - a; case 3: return o ? a & b : a ^ b; } return a; };
        int last = f(); v0[n] = last; auto &w = W[n];
        for (size_t i = 0; i < tm.size();) { T t = tm[i].first; while (i < tm.size() && tm[i].first == t) { (tm[i].second ? b : a) ^= 1; i++; } int y = f(); if (y != last) { last = y; w.push_back(t + D[c.t][o]); } }
        } }
    for (int n = 0; n < NN; n++) if (!W[n].empty()) { R.ev += W[n].size(); R.dist += W[n].size() * (F[n] ? len[n] - flen[n] + 10 : len[n]); if (F[n] && (W[n].size() & 1)) { R.ev++; R.dist += flen[n]; } if (per) (*per)[n] += W[n].size(); } }
  R.ev /= CK-1; R.dist /= CK-1; if (per) for (auto &x : *per) x /= CK-1; for (int f : F) R.nf += f > 0; return R; }
void cut(const vector<vector<int>> &sinks, const vector<int> &drv, double minch){    // full cut at every phase
  fill(F.begin(), F.end(), 0); fill(flen.begin(), flen.end(), 0); for (auto &c : C) c.f[0] = c.f[1] = 0; vector<double> per; double nd;
  for (size_t j = 0; j < phi.size(); j++) { auto A = stat(nd); sim(&per);
    for (int n = 0; n < NN; n++) if (!F[n] && drv[n] >= 0 && C[drv[n]].t < 4 && A[n] + 60 + MARGIN <= phi[j] && (j == 0 || A[n] > phi[j-1] + Q) && per[n] > minch) {
      bool late = false; for (int s : sinks[n]) if (C[s].t < 4) for (int o = 0; o < C[s].no; o++) if (C[s].out[o] >= 0 && A[C[s].out[o]] + 60 + MARGIN > phi[j]) { late = true; for (int i = 0; i < C[s].ni; i++) if (C[s].in[i] == n) { C[s].f[i] = 1; flen[n] += C[s].w[i]; } break; }
      if (late) F[n] = j + 1; } } }
int main(int ac, char **av){
  double lambda = atof(av[1]), limit = atof(av[2]); int maxph = atoi(av[3]); MARGIN = atof(av[4]);
  if (scanf("%d %d %d %d", &NN, &NC, &NR, &CK) != 4) return 1;
  C.resize(NC); for (auto &c : C) { scanf("%d %d %d", &c.t, &c.ni, &c.no); for (int i = 0; i < c.ni; i++) scanf("%d %f", &c.in[i], &c.w[i]); if (c.t == 6) scanf("%f", &c.w[1]); for (int o = 0; o < c.no; o++) scanf("%d", &c.out[o]); }
  len.resize(NN); for (auto &x : len) scanf("%f", &x);
  rnet.resize(NR); ar.resize(NR); for (int r = 0; r < NR; r++) scanf("%d %f", &rnet[r], &ar[r]);
  val.assign(CK, vector<char>(NR)); for (auto &v : val) for (auto &x : v) { int a; scanf("%d", &a); x = a; }
  int ne; scanf("%d", &ne); ends.resize(ne); for (auto &e : ends) scanf("%d %f", &e.first, &e.second);
  F.assign(NN, 0); flen.assign(NN, 0); vector<int> drv(NN, -1); vector<vector<int>> sinks(NN);
  for (int c = 0; c < NC; c++) { for (int o = 0; o < C[c].no; o++) if (C[c].out[o] >= 0) drv[C[c].out[o]] = c; for (int i = 0; i < C[c].ni; i++) sinks[C[c].in[i]].push_back(c); }
  auto cost = [&](const Res &r){ return r.dist + lambda * r.nf + (r.need > limit ? 1e9 + r.need : 0); };
  auto say = [&](const char *s, const Res &r){ printf("%s: %.0f changes, x wire %.0fk, path %.0f, %d filters\n", s, r.ev, r.dist/1000, r.need, r.nf); fflush(stdout); };
  Res r0 = sim(); say("now", r0); double best = cost(r0); if (r0.need > limit) best = 1e18; vector<int> bF = F; vector<Cell> bC = C; vector<T> bL = flen; vector<T> bP;
  T lo = 1e9; for (T a : ar) lo = max(lo == 1e9 ? 0 : lo, a);
  for (int np = 1; np <= maxph; np++) {                          // greedy: add one phase at a time, then nudge them all
    vector<T> base = bP; bool got = false; vector<T> keep = bP;
    for (T p = lo + 300; p < limit + lo; p += 250) { phi = base; phi.push_back(p); sort(phi.begin(), phi.end()); bool ok = true; for (size_t i = 1; i < phi.size(); i++) if (phi[i] - phi[i-1] < 200) ok = false; if (!ok) continue;
      cut(sinks, drv, .02); double nd; stat(nd); if (nd > limit) continue; Res r = sim(); if (cost(r) < best) { best = cost(r); bF = F; bC = C; bL = flen; keep = phi; got = true; } }
    if (!got) break; bP = keep;
    for (int it = 0; it < 2; it++) for (size_t j = 0; j < bP.size(); j++) for (T dp : {-500, -250, -120, 120, 250, 500}) { phi = bP; phi[j] += dp; bool ok = true; for (size_t i = 1; i < phi.size(); i++) if (phi[i] - phi[i-1] < 200) ok = false; if (!ok) continue;
      cut(sinks, drv, .02); double nd; stat(nd); if (nd > limit) continue; Res r = sim(); if (cost(r) < best) { best = cost(r); bF = F; bC = C; bL = flen; keep = phi; } if (it == 1 && dp == 500) {} }
    bP = keep; phi = bP; F = bF; C = bC; flen = bL; char b[60]; sprintf(b, "%d phase%s", np, np > 1 ? "s" : ""); say(b, sim()); }
  phi = bP; F = bF; C = bC; flen = bL; bool any = true;                             // drop filters that do not pay
  for (int it = 0; it < 2 && any && phi.size(); it++) { any = false; for (int n = 0; n < NN; n++) if (F[n]) { int f = F[n]; F[n] = 0; Res r = sim(); if (cost(r) <= best) { best = cost(r); any = true; } else F[n] = f; } }
  Res r = sim(); say("chosen", r); printf("P"); for (T p : phi) printf(" %.0f", p); puts(""); auto A = stat(r.need);
  for (int n = 0; n < NN; n++) if (F[n]) { printf("F %d %d", n, F[n]); for (int c = 0; c < NC; c++) for (int i = 0; i < C[c].ni; i++) if (C[c].f[i] && C[c].in[i] == n) printf(" %d %d", c, i); puts(""); }
}
