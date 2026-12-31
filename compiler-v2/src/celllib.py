"""celllib.py - every gadget as a cell with ports, in all four rotations.
Directions: 0=E 1=S 2=W 3=N (direction a ship is travelling).
certify() checks each one in Life: containment, function, exact/worst delay."""
import itertools, os, pickle, random, sys
import numpy as np
from tileplace import parse_rle
import lifetiles as lt
T, PAD, D = 150, 20, "ESWN"
STEP = [(1,0),(0,1),(-1,0),(0,-1)]
# name: file, w, h, inputs [(tilex,tiley,dir)], outputs [(tilex,tiley,dir)]
BASE = {
 "turnR": ("fast-turn-e-s.rle",1,1,[(0,0,0)],[(0,0,1)]),
 "turnL": ("turn-e-n.rle",1,1,[(0,0,0)],[(0,0,3)]),
 "turnR3": ("slow-turn-e-s.rle",1,1,[(0,0,0)],[(0,0,1)]),      # two ticks slower than turnR
 "forkR": ("fork-e-es.rle",1,1,[(0,0,0)],[(0,0,0),(0,0,1)]),
 "forkL": ("fork-e-en.rle",1,1,[(0,0,0)],[(0,0,0),(0,0,3)]),
 "andL":  ("and-en-e.rle",1,1,[(0,0,0),(0,0,3)],[(0,0,0)]),
 "andR":  ("and-es-e.rle",1,1,[(0,0,0),(0,0,1)],[(0,0,0)]),
 "andT":  ("and-ew-n.rle",1,1,[(0,0,2),(0,0,0)],[(0,0,3)]),
 "or":    ("or-en-e.rle",1,1,[(0,0,0),(0,0,3)],[(0,0,0)]),
 "not":   ("not-e-e.rle",1,1,[(0,0,0)],[(0,0,0)]),
 "slow":  ("slow-wire-e-e.rle",1,1,[(0,0,0)],[(0,0,0)]),
 "stop":  ("terminator-e.rle",1,1,[(0,0,0)],[]),
 "haP":   ("half-adder-ee-ee.rle",2,2,[(0,0,0),(0,1,0)],[(1,0,0),(1,1,0)]),
 "haC":   ("half-adder-ee-es.rle",2,2,[(0,0,0),(0,1,0)],[(1,0,0),(1,1,1)]),
 "slower":("slower-wire-e-e.rle",4,1,[(0,0,0)],[(3,0,0)]),
}
FUNC = {"and": lambda a,b: (a&b,), "or": lambda a,b: (a|b,), "not": lambda a: (1-a,), "ha": lambda a,b: (a^b, a&b),
        "tur": lambda a: (a,), "for": lambda a: (a,a), "slo": lambda a: (a,), "sto": lambda a: ()}
def func(n): return FUNC[n[:3]] if n[:2] != "ha" and n[:2] != "or" else FUNC[n[:2]]
def rot(p, w, h, k):
    for _ in range(k):
        x, y, d = p; p = (h-1-y, x, (d+1) % 4); w, h = h, w
    return p
def shape(n, k):
    _, w, h, i, o = BASE[n]
    return (*((w, h) if k % 2 == 0 else (h, w)), [rot(p, w, h, k) for p in i], [rot(p, w, h, k) for p in o])
def centre(p, out):
    """port centre in cells: where ships cross the tile edge"""
    x, y, d = p; dx, dy = STEP[d]; s = 1 if out else -1
    return T*x + 75 + s*75*dx, T*y + 75 + s*75*dy

class Sim:
    def __init__(s, cells, w, h, ins, outs, t=0):
        s.w, s.h, s.ins, s.outs, s.t = w, h, ins, outs, t
        s.g = np.zeros((T*h+2*PAD, T*w+2*PAD), np.uint8)
        for x, y in cells: s.g[y+PAD, x+PAD] = 1
    def service(s, drive):
        ew = s.t % 60 == 0; got = {}
        for k, p in enumerate(s.outs):
            if (p[2] % 2 == 0) == ew:
                x, y = centre(p, True); b = s.g[y-6+PAD:y+6+PAD, x-6+PAD:x+6+PAD]
                live = {(int(q)-6, int(r)-6) for r, q in zip(*np.nonzero(b))}
                got[k] = 0 if not live else 1 if live == set(lt.SHIP[D[p[2]]]) else "?"; b[:] = 0
        for k, p in enumerate(s.ins):
            if (p[2] % 2 == 0) == ew and drive(k, s.t // 60):
                x, y = centre(p, False)
                for a, b in lt.SHIP[D[p[2]]]: s.g[y+b+PAD, x+a+PAD] = 1
        return got
    def run30(s):
        for _ in range(30): s.g = lt.life(s.g)
        s.t += 30; m = s.g.copy(); m[PAD-8:-PAD+8, PAD-8:-PAD+8] = 0; return int(m.sum())
    def cells(s):
        return frozenset((int(x)-PAD, int(y)-PAD) for y, x in zip(*np.nonzero(s.g)) if 0 <= x-PAD < T*s.w and 0 <= y-PAD < T*s.h)

def make(gates_dir, n, k):
    fn, w, h, _, _ = BASE[n]
    c = {(x, y) for x, y in parse_rle(open(os.path.join(gates_dir, fn)).read()) if 0 <= x < T*w and 0 <= y < T*h} - {(0,0)}
    W, H = w, h
    for _ in range(k): c = {(T*H-1-y, x) for x, y in c}; W, H = H, W
    w, h, i, o = shape(n, k); s = Sim(c, w, h, i, o, 30*(k % 2)); prev = None
    for _ in range(200):
        while True:
            s.service(lambda *_: 0); s.run30()
            if s.t % 60 == 0: break
        s.service(lambda *_: 0); now = s.cells()
        if now == prev: return now
        prev = now
    raise SystemExit(f"{n} rot {k} never settles")

def certify(cells, n, k):
    w, h, i, o = shape(n, k); r = random.Random(5); nt = 90 if n != "slower" else 330
    exact = n[:2] != "ha"; hold = 1 if exact else 25; f = func(n)
    raw = [[r.getrandbits(1) for _ in range(nt)] for _ in i]; bits = lambda q, t: raw[q][t // hold] if t >= 0 else 0
    s = Sim(cells, w, h, i, o); rec = [[] for _ in o]; esc = 0
    while s.t < 60*nt:
        for q, v in s.service(bits).items(): rec[q].append(v)
        esc = max(esc, s.run30())
    if esc: raise SystemExit(f"{n} rot {k}: leaks")
    ns = lambda p: p[2] % 2; res = {}
    for q in range(len(o)):
        if exact:
            rng = range(0, 14) if n != "slower" else range(140, 170); lo = rng[-1] + 2
            hits = [ds for ds in itertools.product(rng, repeat=len(i)) if all(rec[q][t] == f(*(bits(j, t-x) for j, x in enumerate(ds)))[q] for t in range(lo, nt))]
            if len(hits) != 1: raise SystemExit(f"{n} rot {k} out {q}: {len(hits)} fits")
            for j, x in enumerate(hits[0]): res[j, q] = (x + (ns(o[q]) - ns(i[j]))/2,)*2
        else:   # several internal paths: right once inputs have been still for 19 ticks, unchanged for the first few
            first = min(d for d in range(25) for b in range(1, nt//hold) if rec[q][b*hold+d] != rec[q][b*hold-1] or d == 24)
            for b in range(1, nt//hold):
                for d in range(20, hold):
                    if rec[q][b*hold+d] != f(*(bits(j, b*hold) for j in range(2)))[q]: raise SystemExit(f"{n} rot {k}: wrong")
            for j in range(2): res[j, q] = (first - .5, 20.5)
    return res

def library(gates_dir, cache=os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "build", "cells.pkl"), verbose=False):
    if os.path.exists(cache): return pickle.load(open(cache, "rb"))
    L = {}
    for n in BASE:
        for k in range(4):
            c = make(gates_dir, n, k); L[n, k] = (c, certify(c, n, k))
            if verbose: print(n, k, L[n, k][1], flush=True)
    pickle.dump(L, open(cache, "wb")); return L
if __name__ == "__main__": library(sys.argv[1], verbose=True)
