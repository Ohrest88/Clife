"""lifetiles.py - load, rotate, warm up and certify the 150x150 tiles.

Ports sit at edge midpoints. Ships cross E/W ports at gen 0 mod 60 and N/S
ports at gen 30 mod 60. A signal is one bit per 60 generations ("tick").
certify() drives a tile with random bit streams and finds the exact delay of
every input, or raises.
"""
import itertools, os, random
import numpy as np
from tileplace import parse_rle

T, PAD = 150, 20
# ship shape relative to the port centre, by direction of travel
SHIP = {
 "E": [(0,-4),(3,-4),(4,-3),(0,-2),(4,-2),(1,-1),(2,-1),(3,-1),(4,-1)],
 "W": [(-5,0),(-4,0),(-3,0),(-2,0),(-5,1),(-1,1),(-5,2),(-4,3),(-1,3)],
 "S": [(1,0),(3,0),(0,1),(0,2),(0,3),(3,3),(0,4),(1,4),(2,4)],
 "N": [(-3,-5),(-2,-5),(-1,-5),(-4,-4),(-1,-4),(-1,-3),(-1,-2),(-4,-1),(-2,-1)]}
CW = {"E": "S", "S": "W", "W": "N", "N": "E"}
AND, OR = (lambda a, b: a & b), (lambda a, b: a | b)
# name: file, quarter turns, inputs, {output: function}   (before turning)
SPEC = {
 "wire_E": (None,0,"E",{"E":None}), "wire_S": (None,1,"E",{"E":None}),
 "wire_W": (None,2,"E",{"E":None}), "wire_N": (None,3,"E",{"E":None}),
 **{f"turn_{n}": ("turn-e-n.rle",k,"E",{"N":None}) for k,n in enumerate(("en","se","ws","nw"))},
 **{f"turn_{n}": ("fast-turn-e-s.rle",k,"E",{"S":None}) for k,n in enumerate(("es","sw","wn","ne"))},
 "turn_es1": ("turn-e-s.rle",0,"E",{"S":None}), "turn_es2": ("slow-turn-e-s.rle",0,"E",{"S":None}),
 "slow_S": ("slow-wire-e-e.rle",1,"E",{"E":None}),
 "fork_es": ("fork-e-es.rle",0,"E",{"E":None,"S":None}),
 "fork_en": ("fork-e-en.rle",0,"E",{"E":None,"N":None}),
 "fork_se": ("fork-e-en.rle",1,"E",{"E":None,"N":None}),      # S -> S + E
 "and": ("and-es-e.rle",0,"ES",{"E":AND}),
 "and_nw": ("and-en-e.rle",3,"EN",{"E":AND}),                 # N, W -> N
 "or_en": ("or-en-e.rle",0,"EN",{"E":OR}),
 "or_s": ("or-en-e.rle",1,"EN",{"E":OR}),                     # S, E -> S
 "not": ("not-e-e.rle",0,"E",{"E":lambda a: 1-a}),
}

def ports(name):
    _, k, i, o = SPEC[name]
    def turn(d):
        for _ in range(k): d = CW[d]
        return d
    return [turn(d) for d in i], {turn(d): f for d, f in o.items()}

def life(g):
    n = sum(np.roll(np.roll(g, a, 0), b, 1) for a in (-1,0,1) for b in (-1,0,1) if a or b)
    return ((n == 3) | ((n == 2) & (g == 1))).astype(np.uint8)

def entry(d): return {"E":(0,75),"W":(T,75),"S":(75,0),"N":(75,T)}[d]
def exit_(d): return {"E":(T,75),"W":(0,75),"S":(75,T),"N":(75,0)}[d]

class Sim:
    """One tile with test equipment on its ports."""
    def __init__(s, cells, ins, outs, phase=0):
        s.g = np.zeros((T+2*PAD,)*2, np.uint8)
        for x, y in cells: s.g[y+PAD, x+PAD] = 1
        s.ins, s.outs, s.t = ins, outs, phase
    def service(s, drive):
        """Read+remove output ships, then insert input ships, at this phase."""
        ew = s.t % 60 == 0; got = {}
        for d in s.outs:
            if (d in "EW") == ew:
                x, y = exit_(d); box = s.g[y-6+PAD:y+6+PAD, x-6+PAD:x+6+PAD]
                live = {(int(b)-6, int(a)-6) for a, b in zip(*np.nonzero(box))}
                got[d] = 0 if not live else 1 if live == set(SHIP[d]) else "?"
                box[:] = 0
        for d in s.ins:
            if (d in "EW") == ew and drive(d, s.t // 60):
                x, y = entry(d)
                for a, b in SHIP[d]: s.g[y+b+PAD, x+a+PAD] = 1
        return got
    def run30(s):
        for _ in range(30): s.g = life(s.g)
        s.t += 30
        m = s.g.copy(); m[PAD-8:-PAD+8, PAD-8:-PAD+8] = 0
        return int(m.sum())       # cells found outside the tile
    def tile(s):
        return {(int(x)-PAD, int(y)-PAD) for y, x in zip(*np.nonzero(s.g))
                if 0 <= x-PAD < T and 0 <= y-PAD < T}

def load(gates_dir, name):
    fn, k, _, _ = SPEC[name]
    if fn is None: return frozenset()
    cells = parse_rle(open(os.path.join(gates_dir, fn)).read())
    cells = {(x,y) for x,y in cells if 0 <= x < T and 0 <= y < T} - {(0,0)}
    ins, outs = ports(name)
    for _ in range(k): cells = {(T-1-y, x) for x, y in cells}
    s = Sim(cells, ins, outs, 30 * (k % 2))
    # warm up with no input until the tile repeats, so t=0 holds no debris
    prev = None
    for _ in range(40):
        while True:
            s.service(lambda d, t: 0); s.run30()
            if s.t % 60 == 0: break
        s.service(lambda d, t: 0)
        now = s.tile()
        if now == prev: return frozenset(now)
        prev = now
    raise SystemExit(f"{name}: never became periodic")

def certify(cells, name, ticks=70, seed=1):
    """Exact delay in half ticks for every (input, output); checks containment."""
    ins, outs = ports(name); r = random.Random(seed)
    bits = {d: [r.getrandbits(1) for _ in range(ticks+1)] for d in ins}
    s = Sim(cells, ins, outs); rec = {d: [] for d in outs}; esc = 0
    while s.t < 60 * ticks:
        for d, v in s.service(lambda d, t: bits[d][t]).items(): rec[d].append(v)
        esc = max(esc, s.run30())
    if esc: raise SystemExit(f"{name}: leaks cells outside its tile")
    res = {}
    for o, f in outs.items():
        f = f or (lambda a: a); hits = []
        for ds in itertools.product(range(0, 14), repeat=len(ins)):
            if all(rec[o][t] == f(*(bits[i][t-x] for i, x in zip(ins, ds))) for t in range(16, ticks)):
                hits.append(ds)
        if len(hits) != 1: raise SystemExit(f"{name}: output {o} has {len(hits)} delay fits; saw {rec[o][16:40]}")
        for i, x in zip(ins, hits[0]):
            res[i, o] = 2*x + (o in "NS") - (i in "NS")
    return res

if __name__ == "__main__":
    import sys
    for n in SPEC:
        c = load(sys.argv[1], n); print(f"{n:9s}", {f'{i}->{o}': d/2 for (i,o),d in certify(c, n).items()}, "ticks")
