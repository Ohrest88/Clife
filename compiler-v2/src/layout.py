"""layout.py - gates, memory and screen -> tiles, checked wire by wire -> a Life pattern"""
import json, os, pickle, subprocess, sys, time, numpy as np
from front import BUILD, die
import bigmem, celllib as cl, lifetiles as lt, place as pl, screen as sc, tilestore
from sim import base, nxt
T = 150; START = 20000                                                 # ticks until all loops of the memory are open
SHAPE = {10: (16, 24), 11: (16, 24), 12: (16, 24), 13: (16, 24), 14: (16, 24), 15: (16, 24), 16: (22, 24), 17: (28, 42), 18: (40, 54), 19: (60, 74), 20: (152, 170)}      # words 2**A -> distance of the loops, their height
def problem(d):
    """what place.py wants to know. Registers that never get a clock stay 0; the ones that always get one have no switch"""
    I, O, info = d["I"], d["O"], d["info"]; regs = [n for n in d["regs"] if n not in d["stuck"]]; on = {n: g for n, g in d["on"].items() if n in regs and O[g] != "1"}; have = set(regs); groups = sorted(set(on.values()))
    vis = ["go"] + [n for n in O if n[:4] in ("srow", "scol", "sdh[")] if info["screen"] else ["go"]
    return dict(ins=[(n, b) for n, b in I.items() if n in d["regs"] or n[:5] == "mem_q"], outs=[(n + "'", O[nxt(n)]) for n in regs] + [(g + "'", O[g]) for g in groups] + [(n + "'", O[n]) for n in vis], gates=d["gates"], regs=regs, pins=[], outmap={n: n for n in regs}, on=on, info=info), {n: 0 for n in d["stuck"]}
def build(d, work, log=print, pitch=None, effort=4, seed=1):
    q, pins = problem(d); info = d["info"]; A = info["A"] - 2; p_, H = SHAPE[A]; dots = info["screen"]; rows = iter(range(8, 10**6, 2)); q["wires"], q["pulses"] = [], []
    if dots: c, r = dots; q["wires"] = [(f"srow[{j}]", next(rows)) for j in range(r)] + [(f"sdh[{j}]", next(rows)) for j in range(3)]; q["pulses"] = [(f"scol[{j}]", next(rows)) for j in range(c)]
    os.environ.update(MEMT="-60000", BOX="40", CAP="8", PASSES="60", PNR_TIMEOUT="3000", PNR_LOG=work + "/pnr.err", TMPDIR=work); os.environ.pop("STRETCH", None); os.environ.pop("PLACED", None); t = time.time()
    for P in [pitch] if pitch else (12, 14, 16, 20, 24):
        try: L = pl.Layout(q, pins, seed=seed, log=lambda *a, **k: None, pitch=P, fill=.9, effort=effort, tw=1, mem=dict(shape=dict(abits=A, H=H, pitch=p_), row=6)); break
        except RuntimeError as e: log(f"  the wires do not fit with {P} tiles per gate, trying more room"); seed += 1
    else: die("could not lay the wires")
    lat = max(L.mem.check(L.lib)[0]) / 2; step = max(256, L.mem.N // 8); answer = (lat + L.mem.N + L.need + 1500) / 5; scr = 0
    L.ring(step, max(answer, (START + L.mem.N + 3000) / 8)); L.log = None; log(f"laid out in {time.time()-t:.0f} s: {len(L.state)} registers, {P} tiles per gate, slowest way {L.need:.0f} ticks"); return q, L
def ships(L, words):
    """for every loop: when the ships of its bits have to come in"""
    m = L.mem; r, n, at = m.check(L.lib); N = m.N; drv = {x: (c, p) for c, (_, _, o) in enumerate(L.cells) for p, x in enumerate(o)}
    def ckat(c, i):
        n_, w = L.conn[c, i]; q, o = drv[n_]; t = L.cells[q][0]
        return w if t == "tap" else ckat(q, 1) + w + L.wait[4] if t == "cgp" else ckat(q, 0) + w + {"split": (5.5, 10.5), "turnR1": (5.5,), "turnL1": (5.5,)}[t][o]
    out = next(c for c, (t, i, _) in enumerate(L.cells) if t == "mout" and i[0] == L.cells[L.goes][2][0]); t_ck = 2*L.period - 18.5 + ckat(L.goes, 1) + L.wait[4] + L.conn[out, 0][1] + 10; assert t_ck == int(t_ck) and 8*L.period % N == 0; W = np.asarray(words, np.uint32); res = []
    for i, (x, y) in enumerate(m.cells):
        k = (t_ck + m.w_or[i]/2 - m.t_or[i]/2) % N; assert k == int(k); on = np.nonzero(W >> np.uint32(i) & 1)[0]; q = (int(k) + on) % N; res.append(q + (-(-(START - q) // N)) * N)
    assert START + N + 2000 < 9*L.period, "the memory is not full when the program starts"; return res
def display(q, L):
    """the screen, and a check that every dot gets its data before the pulse and keeps it until after"""
    info = q["info"]; c, r = info["screen"]; y = dict(q["wires"] + q["pulses"]); name = {n: k for k, n in L.name.items()}; x0 = L.W + pl.M + 1; H = sc.Screen.PY*r
    row, data, pulse = [y[f"srow[{j}]"] for j in range(r)], [y[f"sdh[{j}]"] for j in range(3)], [y[f"scol[{j}]"] for j in range(c)]; top = 5
    while True:                                                        # the first height at which no wire has to go through the bend of another one
        try: s = sc.Screen(L.lib, c, r, x0, top, row, data, pulse); break
        except AssertionError:
            top += 1
            if top > 130: raise
    w = s.follow(); X = {}; drv = {x: (k, p) for k, (_, _, o) in enumerate(L.cells) for p, x in enumerate(o)}
    port = {yy: L.conn[k, 0][1] for _, yy, k in L.outs}; s.late = 0
    if c*r > 40*32: return s                                            # the big one: checked with Doom
    R, D, P = {}, {}, {}; far = lambda e: e[-3:]
    for j in range(r):
        for e, t in w((x0, row[j], 0)): R[e[2], e[3]] = t + port[row[j]]
    for b in range(3):
        for e, t in w((x0, data[b], 0)): D[e[1], e[2], e[3]] = t + port[data[b]]
    for k in range(c):
        for e, t in w((x0, pulse[k], 0)): P[e[2], e[3]] = t + port[pulse[k]]
    for (k, j), t in P.items():                                        # address and data stand still from one clock before the pulse to six clocks after
        assert R[k, j] < t + L.period - 1500 and t < R[k, j] + 5*L.period - 1500, "row and pulse do not meet"
        for b in range(3): assert D[k, j, b] < t + L.period - 1500 and t < D[k, j, b] + 5*L.period - 1500, "data and pulse do not meet"
    s.late = max(P.values()); return s
def write(q, L, mem, out, log=print):
    """all pieces with their places -> macrocell file"""
    info = q["info"]; words = np.frombuffer(mem, np.uint32); sh_ = ships(L, words); scr = display(q, L) if info["screen"] else None; allt = [L.tiles] + ([scr.t] if scr else []); boxes = [(min(x for x, _ in t), min(y for _, y in t)) if isinstance(t, dict) else t.box()[:2] for t in allt]
    ox = -min(b[0] for b in boxes) + 1; oy = -min(b[1] for b in boxes) + 1; ox = max(ox, int(max((int(q_.max()) for q_ in sh_ if len(q_)), default=0))*30//T + 2 - L.org[0]); num, shapes, put = {}, [], []
    def add(key, cells, x, y):
        if key not in num: num[key] = len(shapes); shapes.append(f"{len(cells)} " + " ".join(f"{a} {b}" for a, b in cells))
        put.append(f"{num[key]} {x} {y}")
    for t in allt:
        for (x, y), l in (t.items() if isinstance(t, dict) else t.items(wires=False)):
            for n, k in l:
                if n not in ("wire", "body"): add((n, k), sorted(L.lib[n, k][0]), T*(x+ox), T*(y+oy))
    E = sorted(lt.SHIP["E"]); assert 5*(L.W + pl.M - L.cx - 1) > pl.PULSE
    for n in range(1, pl.PULSE + 1): add("ship", E, T*(L.cx+1+ox) + 30*n, T*(L.org[1]+oy) + 75)
    for x, y in L.clockships(): add("back", sorted(lt.SHIP["W"]), x + T*(L.org[0]+ox), y + T*(L.org[1]+oy))
    tape = []
    for i, q_ in enumerate(sh_): x, y, _ = L.mem.inp[f"tape{i}"]; tape.append((T*(L.memat - x + ox) - 30*q_, T*(L.memtop - y + oy) + 75))
    f_ = out + ".pieces"
    with open(f_, "w") as f:
        f.write("\n".join([str(len(shapes))] + shapes + [str(len(put) + sum(len(x) for x, _ in tape))] + put) + "\n")
        for x, y in tape: f.write("".join(f"{num['ship']} {a} {y}\n" for a in x.tolist()))
    r = subprocess.run([BUILD + "/mcwrite", out], stdin=open(f_), capture_output=True, text=True); os.remove(f_); assert r.returncode == 0, r.stderr[-400:]
    m = dict(ox=ox, oy=oy, period=L.period, clock=60*L.period, tiles=[L.size[0], L.size[1]], memory=int(1 + max((q__[0] for q__ in L.mem.g.t), default=0)) if isinstance(L.mem.g.t, dict) else L.mem.g.t.box()[2], block=[L.W, L.H])
    if scr: m.update(screen=[T*(scr.cx[0]+ox), T*(scr.cy[0]+oy)], pitch=[T*scr.PX, T*scr.PY], dots=info["screen"])
    json.dump(m, open(out + ".json", "w")); return m, r.stdout.strip()
