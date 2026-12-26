#!/usr/bin/env python3
"""pack.py - compact layout: gates + registers -> placed, routed, checked, run.

REGISTER cell, 4x4 tiles, one clock input (d and ck enter from the left):
    d ->  wire  and   or    fork -> q     q' = (d AND ck) OR (q AND NOT ck)
          .     |     and   turn          or/fork/turn/and is the 22-tick storage loop
          turn3 turn  not   .
    ck -> fork  slow  turn  .
ck and NOT ck meet at the OR on exactly the same tick (checked below). Even one
tick of mismatch makes a hole in q at every clock, which a distant pixel can
catch while it is being written.
"""
import collections, os, signal, subprocess, sys, time
import celllib as cl, lifetiles as lt, tileplace as tp
T, PULSE, M = 150, 24, 3
CK2D, CK2Q = 20.0, 42.0      # ticks from the ck port: d sampled at its port / q appears
STEP = cl.STEP
REG = {(0,0):("wire",0), (1,0):("andL",0), (2,0):("or",0), (3,0):("forkR",0), (3,1):("turnR",1), (2,1):("andL",3),
       (1,1):("wire",3), (1,2):("turnL",0), (0,2):("turnR3",3), (0,3):("forkL",0), (1,3):("slow",0), (2,3):("turnL",0), (2,2):("not",3)}
RW = RH = 4

def check_register(lib):
    d = lambda n, k, i=0, o=0: 5.0 if n == "wire" else lib[n, k][1][i, o][1]
    q = lambda xy, i=0, o=0: d(*REG[xy], i, o)
    ck = q((0,3), 0, 1) + q((0,2)) + q((1,2)) + q((1,1)) + q((1,0), 1) + q((2,0), 0)
    nck = q((0,3), 0, 0) + q((1,3)) + q((2,3)) + q((2,2)) + q((2,1), 0) + q((2,0), 1)
    loop = q((2,0), 1) + q((3,0), 0, 1) + q((3,1)) + q((2,1), 1)
    assert ck == nck and loop == 22 and ck + q((3,0)) == CK2Q and ck - q((2,0), 0) - q((1,0), 0) - q((0,0)) == CK2D, (ck, nck, loop)

def variants():
    """type -> (max delay, starts/ends paths, [(w,h,mask,ins,outs,tiles)])"""
    V = {}
    def one(n, k, swap=False):
        w, h, i, o = cl.shape(n, k); i = i[::-1] if swap else i
        return (w, h, "3"*(w*h), i, o, [(0, 0, n, k)])
    V["and"] = (8.5, 0, [one(n, k, s) for n in ("andL","andR") for k in range(4) for s in (0,1)] + [one("andT", k, s) for k in range(4) for s in (0,1)])
    V["or"] = (7, 0, [one("or", k, s) for k in range(4) for s in (0,1)])
    V["not"] = (7, 0, [one("not", k) for k in range(4)])
    V["ha"] = (20.5, 0, [one(n, k, s) for n in ("haP","haC") for k in range(4) for s in (0,1)])
    V["stop"] = (0, 1, [one("stop", k) for k in range(4)])
    V["src"] = (0, 1, [(1, 1, "3", [], one("not", k)[4], [(0, 0, "not", k)]) for k in range(4)])
    V["pad"] = (155, 0, [one("slower", k) for k in range(4)])
    V["tap"] = (0, 1, [(1, 1, "3", [], [(0,0,k)], [(0,0,"wire",k)]) for k in (1, 2, 3, 0)])   # from the top, right, bottom, left
    V["cgate"] = (0, 1, V["and"][2])                                        # select AND clock
    sp = []                                                             # clock splitter: one in, right and left out
    for k in range(4):
        w, h = (2, 1) if k % 2 == 0 else (1, 2); a, b = cl.rot((0,0,0), 2, 1, k), cl.rot((1,0,0), 2, 1, k)
        sp.append((w, h, "33", [a], [cl.rot((0,0,1), 2, 1, k), cl.rot((1,0,3), 2, 1, k)], [(a[0], a[1], "forkR", k), (b[0], b[1], "turnL", k)]))
    V["split"] = (0, 1, sp)
    V["turnR1"] = (0, 1, [one("turnR", k) for k in range(4)]); V["turnL1"] = (0, 1, [one("turnL", k) for k in range(4)])
    V["pout"] = (0, 1, [(1, 1, "3", [(0,0,0)], [], [(0,0,"wire",0)])])     # wire leaving the block to the right
    r = []
    for k in range(4):
        w = h = 4; m = ["0"]*16; tl = []
        for (x, y), (n, q) in REG.items():
            X, Y, _ = cl.rot((x, y, 0), RW, RH, k); d = (q + k) % 4; tl.append((X, Y, n, d))
            m[Y*w+X] = "3" if n != "wire" else "12"[d % 2]
        r.append((w, h, "".join(m), [cl.rot(p, RW, RH, k) for p in ((0,0,0), (0,3,0))], [cl.rot((3,0,0), RW, RH, k)], tl))
    V["reg"] = V["filt"] = (CK2Q, 1, r); return V

def fold(gates, const, keep):
    """propagate constant inputs, drop gates nothing uses"""
    val = {"0": 0, "x": 0, "1": 1, **const}; al = {}; out = []
    f = lambda n: al.get(n, n)
    for op, i, o in gates:
        i = [f(n) for n in i]; v = [val.get(n) for n in i]
        if op == "not":
            if v[0] is not None: val[o] = 1 - v[0]
            else: out.append((op, i, o))
            continue
        if None not in v: val[o] = {"and": v[0]&v[1], "or": v[0]|v[1], "xor": v[0]^v[1]}[op]; continue
        if v == [None, None]:
            if i[0] == i[1]:
                if op == "xor": val[o] = 0
                else: al[o] = i[0]
            else: out.append((op, i, o))
            continue
        c, n = (v[0], i[1]) if v[1] is None else (v[1], i[0])
        if op == "and": val.__setitem__(o, 0) if c == 0 else al.__setitem__(o, n)
        elif op == "or": val.__setitem__(o, 1) if c == 1 else al.__setitem__(o, n)
        elif c == 0: al[o] = n
        else: out.append(("not", [n], o))
    keep = {k: f(n) for k, n in keep.items()}; live = {n for n in keep.values()}; res = []
    for g in reversed(out):
        if g[2] in live: res.append(g); live |= set(g[1])
    return res[::-1], keep, val

class Layout:
    def __init__(s, d, pins, pitch=5, fill=0.8, seed=1, effort=8, tw=1.0, log=print, ports=(), screen=None, filters=None, period=None):
        # ports: [(register name, tile row)] - bits brought out on the right-hand side
        # screen: (columns, rows, first port row): brings out row data and one gated write pulse per column
        # filters: ([time of each phase], {net: (phase number from 1, gate inputs it feeds)}) from flick.py, needs a fixed period (in ticks)
        s.d, s.log, s.V = d, log, variants(); s.want = period; s.taps = []; s.lib = cl.library(os.environ.get("GATES", "")); check_register(s.lib)
        I = dict(d["ins"]); s.state = d["regs"]; nxt = {n[:-1]: b for n, b in d["outs"]}
        raw = list(d["gates"]); keep = {n: nxt[n] for n in s.state}; om = d["outmap"]; sel = []; ports = list(ports)
        if screen:
            cols, rows, r0 = screen[:3]; planes = ["scr_bits", "scr_hi"][:screen[3] if len(screen) > 3 else 1]; reg = lambda n: I[om[n]] if om.get(n, "0") != "0" else "0"; nb = max(1, (cols-1).bit_length())
            for b in range(nb): raw.append(("not", [reg(f"scr_x[{b}]")], f"nx{b}"))
            for c in range(cols):
                cur = reg("scr_new")
                for b in range(nb): raw.append(("and", [cur, reg(f"scr_x[{b}]") if c >> b & 1 else f"nx{b}"], f"sel{c}.{b}")); cur = f"sel{c}.{b}"
                keep[f"@{c}"] = cur
            s.data = {}; k = 0                             # (row, plane) -> port row
            for y in range(rows):
                for q, pl in enumerate(planes):
                    if om.get(f"{pl}[{y}]", "0") != "0": s.data[y, q] = r0 + 2*k; ports.append((om[f"{pl}[{y}]"], r0 + 2*k))
                    k += 1
        gates, nxt, val = fold(raw, {I[n]: v for n, v in pins.items() if n in I}, keep)
        s.cells = []; net = {}; nid = lambda b: net.setdefault(b, len(net))
        for op, i, o in tp.share_half_adders(gates):
            if op == "ha":
                c = o[1] if o[1] is not None else ("carry", o[0]); s.cells.append(["ha", [nid(n) for n in i], [nid(o[0]), nid(c)]])
            else: s.cells.append([op, [nid(n) for n in i], [nid(o[0])]])
        s.ck = nid("CK"); s.regcell = {}
        for n in s.state:
            b = nxt[n]
            if b in val: b = "one" if val[b] else None
            s.regcell[n] = len(s.cells); s.cells.append(["reg", [nid(b) if b is not None else -1, s.ck], [nid(I[n])]])
        s.name = {v: k for k, v in net.items()}; s.outs = [(n, y, len(s.cells) + j) for j, (n, y) in enumerate(ports)]
        for n, y in ports: s.cells.append(["pout", [nid(I[n])], []])
        s.gate = {}
        if screen:
            for c in range(cols):
                if nxt[f"@{c}"] in val: continue
                s.gate[c] = len(s.cells); s.cells.append(["cgate", [nid(nxt[f"@{c}"]), s.ck], [nid(f"wr{c}")]])
                y = r0 + 2*rows*len(planes) + 2*c; s.outs.append((f"@{c}", y, len(s.cells))); s.cells.append(["pout", [nid(f"wr{c}")], []])
        used = {n for _, i, _ in s.cells for n in i}
        for b, n in list(net.items()):
            if n not in used: s.cells.append(["stop", [n], []])
        if "one" in net: s.cells.append(["src", [], [net["one"]]])
        s.nn = len(net); s.phase = {}; s.cks = [s.ck]
        if filters:
            assert period
            for _ in filters[0]: s.cks.append(s.nn); s.nn += 1
            for n, (j, sinks) in filters[1].items():        # net -> filter -> the late gates it feeds
                for c, p in sinks: assert s.cells[c][1][p] == n; s.cells[c][1][p] = s.nn
                s.phase[len(s.cells)] = j; s.cells.append(["filt", [n, s.cks[j]], [s.nn]]); s.nn += 1
        s.pitch = pitch; s.seed = seed; s.effort = effort; s.tw = tw
        tap0 = len(s.cells); s.cells += [["tap", [], [n]] for n in s.cks]
        area = sum((max(s.V[t][2][0][:2]) > pitch and 4 or 1) for t, _, _ in s.cells) * pitch**2
        side = max(int((area / fill) ** .5), 60, *[y + 4 for _, y, _ in s.outs] or [0]); side += (-side) % (2*pitch); s.W = s.H = side
        t0 = time.time(); s.fix = {c: (side//2, -M, 0) if t == "tap" else (side+M-1, dict((c, y) for _, y, c in s.outs)[c], 0)
                                   for c, (t, _, _) in enumerate(s.cells) if t in ("tap", "pout")}
        goal = list(filters[0]) if filters else []; s.taps = s.taps_at(goal)
        for j, q in enumerate(s.taps): s.fix[tap0+1+j] = q[1]
        s.pos = s.pnr({**{c: None for c in range(len(s.cells))}, **s.fix}, place=True)
        base = [[t, list(i), list(o)] for t, i, o in s.cells], s.nn, [list(p) for p in s.pos]
        misfits = 0
        for attempt in range(8):
            s.cells, s.nn, s.pos = [[t, list(i), list(o)] for t, i, o in base[0]], base[1], [list(p) for p in base[2]]
            for j, q in enumerate(s.taps): s.pos[tap0+1+j] = list(q[1])
            s.clocktree(); s.npads = 0
            for tries in range(14):                       # placement stays; only delay lines and wires change
                try: s.pos = s.pnr({c: p for c, p in enumerate(s.pos)})
                except RuntimeError:                      # with other taps the last few wires may well fit
                    misfits += 1
                    if not goal or misfits > 1: raise
                    log("  some wires did not fit: moving the filters' clock a little"); fit = False; break
                fit = True; s.assemble(); s.lvs(); s.timing()
                log(f"  pass {tries+1}: path {s.need:.0f} ticks, clock spread {s.skew[1]-s.skew[0]:.0f}, {len(s.hold)} registers would change too early, {s.npads} delay lines")
                if not s.hold: break
                for c, m in s.hold: s.addpad(c)
            else: raise RuntimeError("could not meet hold timing")
            if not fit: goal = [q[0] + 45 for q in s.taps]; s.taps = s.taps_at(goal); continue
            if not goal: break
            log("  filters: clock taken from the ring at " + ", ".join(f"{q[0]:.0f} (needed {l:.0f})" for q, l in zip(s.taps, s.late)))
            if all(q[0] >= l + 6 for q, l in zip(s.taps, s.late)) and s.need + PULSE + 6 <= s.want: break
            goal = [q[0] if q[0] >= l + 6 else l + 80 for q, l in zip(s.taps, s.late)]; s.taps = s.taps_at(goal)     # a filter's clock came too early or too late: move the taps
        else: raise RuntimeError("could not find the right moment for the filters")
        s.pnr_time = time.time() - t0

    def pnr(s, where, place=False):
        """call the C++ engine. where: cell -> (x, y, variant) or None if free to move"""
        types = list(s.V); L = [f"{s.W} {s.H} {s.pitch} {s.seed*7919+1} {s.effort} {s.tw} {len(types)}"]
        for t in types:
            dm, st, vs = s.V[t]; L.append(f"{t} {dm} {st} {len(vs)}")
            for w, h, m, i, o, _ in vs: L.append(f"{w} {h} {m} {len(i)} " + " ".join(f"{a} {b} {c}" for a, b, c in i) + f" {len(o)} " + " ".join(f"{a} {b} {c}" for a, b, c in o))
        L.append(f"{len(s.cells)} {s.nn}")
        for c, (t, i, o) in enumerate(s.cells):
            q = where[c]; X, Y, v = q or (0, 0, 0)
            L.append(f"{types.index(t)} {int(q is not None)} {X} {Y} {v} {len(i)} {' '.join(map(str, i))} {len(o)} {' '.join(map(str, o))}")
        L.append(" ".join(map(str, s.cks))); env = dict(os.environ, **({"PLACE_ONLY": "1"} if place else {}))
        try: r = subprocess.run([os.path.join(os.path.dirname(os.path.abspath(__file__)), "pnr")], input="\n".join(L), capture_output=True, text=True, env=env, timeout=200)
        except subprocess.TimeoutExpired: raise RuntimeError("routing takes too long")
        s.trace = r.stderr
        if r.returncode: raise RuntimeError("place/route failed: " + r.stderr[-1500:])
        pos, s.route = [], collections.defaultdict(dict)
        for l in r.stdout.splitlines():
            q = list(map(int, l.split()[1:]))
            if l[0] == "C": pos.append(q)
            else: s.route[q[0]][q[1], q[2], q[3]] = q[4]
        return pos

    def occupancy(s):
        """tiles covered by gadgets, and tiles their ports need kept clear"""
        body, need = set(), set()
        for (t, i, o), (x, y, v) in zip(s.cells, s.pos):
            w, h, m, ip, op, _ = s.V[t][2][v]
            body |= {(x+a, y+b) for a in range(w) for b in range(h) if m[b*w+a] != "0"}
            need |= {(x+a-STEP[d][0], y+b-STEP[d][1]) for a, b, d in ip} | {(x+a+STEP[d][0], y+b+STEP[d][1]) for a, b, d in op}
        return body, need

    def clocktree(s):
        """H-tree: split left/right, then up/down, ... so that every leaf is the
        same distance from the tap. Splitters sit where no gadget ever does."""
        body, need = s.occupancy(); g = 2*s.pitch
        def spot(cx, cy, d):
            """nearest place to (cx, cy) for a splitter that blocks nobody's port"""
            w, h, _, ip, op, _ = s.V["split"][2][d]
            for r in range(0, 30):
                for x in range(cx-r, cx+r+1):
                    for y in range(cy-r, cy+r+1):
                        if max(abs(x-cx), abs(y-cy)) != r or not (1 <= x < s.W-2 and 1 <= y < s.H-2): continue
                        me = {(x+a, y+b) for a in range(w) for b in range(h)}
                        ac = {(x+a-STEP[k][0], y+b-STEP[k][1]) for a, b, k in ip} | {(x+a+STEP[k][0], y+b+STEP[k][1]) for a, b, k in op}
                        if me & body or me & need or ac & body or ac & need: continue
                        body.update(me); need.update(ac); return x, y
            raise RuntimeError("no room for the clock tree")
        sinks = [(c, 1) for c, (t, i, _) in enumerate(s.cells) if t in ("reg", "cgate")]
        at = lambda c: (s.pos[c][0] + 1, s.pos[c][1] + 1)
        def add(net, group, x0, x1, y0, y1, d):
            """serve `group` (all inside the box) from `net`, arriving in direction d"""
            if not group: return
            if max(x1-x0, y1-y0) <= 2*g + 1 or len(group) == 1:
                for c, p in group: s.cells[c][1][p] = net
                return
            cx, cy = (x0+x1)//2, (y0+y1)//2; horiz = d % 2 == 1             # arriving vertically: split left/right
            A = [q for q in group if (at(q[0])[0] < cx if horiz else at(q[0])[1] < cy)]; B = [q for q in group if q not in A]
            boxA = (x0, cx, y0, y1) if horiz else (x0, x1, y0, cy); boxB = (cx, x1, y0, y1) if horiz else (x0, x1, cy, y1)
            dA, dB = (2, 0) if horiz else (3, 1)                      # A: left or up, B: right or down
            right, left = (d + 1) % 4, (d + 3) % 4
            if not A or not B:                                              # everything on one side: no splitter needed
                return add(net, group, *(boxA if A else boxB), dA if A else dB)
            cx, cy = spot(cx, cy, d); nR, nL = s.nn, s.nn + 1; s.nn += 2
            GR, GL = (A, B) if right == dA else (B, A); bR, bL = (boxA, boxB) if right == dA else (boxB, boxA)
            k = len(s.cells); s.cells.append(["split", [net], [nR, nL]]); s.pos.append([cx, cy, d])
            for n, G, b, dd in ((nR, GR, bR, right), (nL, GL, bL, left)):
                if G: add(n, G, *b, dd)
                else:                                                   # nothing on this side: absorb it
                    s.cells[k][2][0 if n == nR else 1] = -1; s.dead.append((k, 0 if n == nR else 1))
        s.dead = []; full = list(sinks); add(s.ck, full, 0, s.W, 0, s.H, 1)
        for j, q in enumerate(s.taps): add(s.cks[j+1], [(c, 1) for c, p in s.phase.items() if p == j+1], 0, s.W, 0, s.H, (1, 2, 3, 0)[q[1][2]])
        for k, o in s.dead:                                            # a one-sided splitter is just a turn
            t = s.cells[k]; t[0] = "turnR1" if o == 1 else "turnL1"; t[2] = [n for n in t[2] if n >= 0]

    def addpad(s, c):
        """put a 155-tick delay line in the nearest free spot before input 0 of cell c"""
        P = s.pitch; body, need = s.occupancy(); taken = body | need; s.npads += 1
        X, Y, v = s.pos[c]; best = None
        for sx in range(s.W//P):
            for sy in range(s.H//P):
                for k in range(4):
                    w, h = (4, 1) if k % 2 == 0 else (1, 4); x, y = sx*P + (P-w)//2, sy*P + (P-h)//2
                    dx, dy = STEP[k]; ends = [(x-1, y), (x+w, y)] if k % 2 == 0 else [(x, y-1), (x, y+h)]
                    if any((x+a, y+b) in taken for a in range(w) for b in range(h)) or any(e in taken for e in ends): continue
                    d = abs(x-X) + abs(y-Y)
                    if best is None or d < best[0]: best = (d, x, y, k)
        if best is None: raise RuntimeError("no room for a delay line")
        old = s.cells[c][1][0]; s.cells[c][1][0] = s.nn; s.cells.append(["pad", [old], [s.nn]]); s.nn += 1; s.pos.append(list(best[1:]))

    def assemble(s):
        s.tiles = {}                    # (x,y) -> list of (kind, rotation); two wires may share a tile
        def put(x, y, n, k):
            l = s.tiles.setdefault((x, y), [])
            assert not l or (n == "wire" and len(l) == 1 and l[0][0] == "wire" and l[0][1] % 2 != k % 2), f"tile clash {(x,y)} {l} {n}"
            l.append((n, k))
        s.big = set()
        for (t, _, _), (x, y, v) in zip(s.cells, s.pos):
            for a, b, n, k in s.V[t][2][v][5]:
                put(x+a, y+b, n, k); w, h, _, _ = cl.shape(n, k) if n != "wire" else (1, 1, 0, 0)
                for p in range(w):
                    for q in range(h):
                        if p or q: put(x+a+p, y+b+q, "body", 0)
        for r in s.route.values():
            for (x, y, d), m in r.items():
                n, k = {1: ("wire", d), 2: ("turnR", d), 4: ("turnL", d), 3: ("forkR", d), 5: ("forkL", d)}[m]; put(x, y, n, k)

    def ports(s, x, y, n, k):
        if n == "wire": return [(x, y, k)], [(x, y, k)]
        _, _, i, o = cl.shape(n, k); return [(x+a, y+b, d) for a, b, d in i], [(x+a, y+b, d) for a, b, d in o]

    def lvs(s):
        """Layout versus netlist, from the tiles alone: follow every port to
        whatever it touches, and require exactly the intended connections."""
        want = {}; s.inp = {}
        for (x, y), l in s.tiles.items():
            for n, k in l:
                if n == "body": continue
                for p in s.ports(x, y, n, k)[0]: assert p not in s.inp, "two inputs on one port"; s.inp[p] = (x, y, n, k)
        s.edges = {}; edge = {(s.W+M-1, r) for _, r, _ in s.outs}     # output port -> input port it drives
        for (x, y), l in s.tiles.items():
            for n, k in l:
                if n == "body": continue
                for (a, b, d) in s.ports(x, y, n, k)[1]:
                    if d == 0 and (a, b) in edge: continue
                    q = (a+STEP[d][0], b+STEP[d][1], d); assert q in s.inp, f"output of {n} at {(x,y)} runs into nothing"
                    s.edges[a, b, d] = q
        assert len(set(s.edges.values())) == len(s.edges), "two outputs drive one input"
        pinof = {}
        for c, ((t, i, o), (x, y, v)) in enumerate(zip(s.cells, s.pos)):
            for p, (a, b, d) in enumerate(s.V[t][2][v][3]): pinof[x+a, y+b, d] = (c, p)
        s.conn = {}                     # (cell, input pin) -> (net, wire delay)
        for c, ((t, i, o), (x, y, v)) in enumerate(zip(s.cells, s.pos)):
            for p, (a, b, d) in enumerate(s.V[t][2][v][4]):
                st = [((x+a, y+b, d), 0.0)]
                while st:
                    q, dl = st.pop(); e = s.edges[q]
                    if e in pinof: assert pinof[e] not in s.conn; s.conn[pinof[e]] = (o[p], dl); continue
                    X, Y, n, k = s.inp[e]; ii, oo = s.ports(X, Y, n, k); assert n in ("wire","turnR","turnL","forkR","forkL")
                    for j, z in enumerate(oo): st.append((z, dl + (5.0 if n == "wire" else s.lib[n, k][1][0, j][1])))
        for c, (t, i, o) in enumerate(s.cells):
            for p, n in enumerate(i):
                if n >= 0: assert s.conn.get((c, p), (None,))[0] == n, f"cell {c} {t} input {p} is wired to the wrong net"
                else: assert (c, p) not in s.conn
        driven = set(s.edges.values()); open_ = [p for p in s.inp if p not in driven]
        ok = {(x+a, y+b, d) for (t, i, o), (x, y, v) in zip(s.cells, s.pos) for p, (a, b, d) in enumerate(s.V[t][2][v][3]) if i[p] < 0}
        ok |= {q for (t, _, _), (x, y, v) in zip(s.cells, s.pos) if t in ("src","tap") for a, b, n, k in s.V[t][2][v][5] for q in s.ports(x+a, y+b, n, k)[0]}
        assert set(open_) == ok, "an input is left open"

    def timing(s):
        """exact clock arrivals; longest and shortest register-to-register paths"""
        drv = {n: (c, p) for c, (_, _, o) in enumerate(s.cells) for p, n in enumerate(o)}
        cka = {}
        def ckat(c, i):
            """exact clock arrival at input i of cell c, following the tree back to the tap"""
            if (c, i) not in cka:
                n, w = s.conn[c, i]; k, o = drv[n]; t = s.cells[k][0]
                cka[c, i] = w if t == "tap" else ckat(k, 0) + w + {"split": (5.5, 10.5), "turnR1": (5.5,), "turnL1": (5.5,)}[t][o]
            return cka[c, i]
        ar = {c: ckat(c, 1) for c, (t, _, _) in enumerate(s.cells) if t == "reg"}; s.ckarr = ar
        s.farr = {c: s.taps[j-1][0] + ckat(c, 1) for c, j in s.phase.items()}      # when each filter opens
        def lim(t, v, i, o):
            if t == "pad": return 155., 155.
            if t == "ha": return 10., 20.5
            n, k = s.V[t][2][v][5][0][2:]; q = s.V[t][2][v][3][i]; ii = cl.shape(n, k)[2].index(q); return s.lib[n, k][1][ii, o]
        memo = {}
        sys.setrecursionlimit(100000)
        def arr(c, o):
            if (c, o) in memo: return memo[c, o]
            t, i, _ = s.cells[c]
            if t == "reg": r = (ar[c] + CK2Q - 1, ar[c] + CK2Q)
            elif t == "filt": r = (s.farr[c] + CK2Q - 1, s.farr[c] + CK2Q)
            elif t in ("src", "tap", "cgate"): r = (1e9, 0.)
            else:
                lo, hi = 1e9, 0.
                for p, n in enumerate(i):
                    a = arr(*drv[n]); w = s.conn[c, p][1]; l = lim(t, s.pos[c][2], p, o); lo = min(lo, a[0]+w+l[0]); hi = max(hi, a[1]+w+l[1])
                r = (lo, hi)
            memo[c, o] = r; return r
        s.need, s.hold = 0., []; s.slackd = {}
        for c in ar:
            n = s.cells[c][1][0]
            if n < 0: continue
            lo, hi = arr(*drv[n]); w = s.conn[c, 0][1]; dset = hi + w - ar[c] - CK2D; s.slackd[c] = dset; s.need = max(s.need, dset)
            m = lo + w - (ar[c] + CK2D + PULSE)
            if m < 1: s.hold.append((c, m))
        s.late = [0.]*len(s.taps)                     # earliest allowed tap position of each phase
        for c, j in s.phase.items():
            lo, hi = arr(*drv[s.cells[c][1][0]]); w = s.conn[c, 0][1]; s.late[j-1] = max(s.late[j-1], hi + w - CK2D - ckat(c, 1))
            assert lo + w + s.want > s.farr[c] + CK2D + PULSE + 1, "a filter is still open when the next clock begins"
        s.wr = {}
        for col, c in s.gate.items():                 # select lines: same setup/hold rule, measured at the gate
            q = lambda i: s.lib[s.V["cgate"][2][s.pos[c][2]][5][0][2:]][1][cl.shape(*s.V["cgate"][2][s.pos[c][2]][5][0][2:])[2].index(s.V["cgate"][2][s.pos[c][2]][3][i]), 0][0]
            a = ckat(c, 1) + q(1) - q(0); lo, hi = arr(*drv[s.cells[c][1][0]]); w = s.conn[c, 0][1]
            s.need = max(s.need, hi + w - a); m = lo + w - (a + PULSE)
            if m < 1: s.hold.append((c, m))
            s.wr[col] = ckat(c, 1) + q(1)
        s.skew = (min(ar.values()), max(ar.values()))

    def ring_shape(s, want):
        """corners of the clock ring and number of slow tiles for a ring of `want` ticks, or None"""
        x0, x1, y0, y1 = -M-1, s.W+M, -M-1, s.H+M; base = 10*(x1-x0-1) + 22      # a 'slow' tile adds 4 ticks to a wire's 5
        for h in range(y1-y0-1, y1-y0+3000):
            for k in range(5):
                if base + 10*h + 4*k == want: return x0, x1, y0, y0+1+h, k

    def tap_at(s, goal, taps):
        """the first place along the clock ring where the pulse comes by at least `goal` ticks after the main tap:
        (delay, (x, y, variant) of the tap, (x, y, direction) of the splitter in the ring, wires in between)"""
        g = s.ring_shape(s.want); assert g, "the clock ring does not fit: choose a longer period"
        x0, x1, y0, y1, _ = g; cx = s.W//2; rows = {y+e for _, y, _ in s.outs for e in (-1, 0, 1)}; c = []; near = lambda a, b: abs(a[0]-b[0]) + abs(a[1]-b[1]) < 8
        t = 5*(x1-cx) + 5.5; c += [(t + 5*(y-y0-1), (s.W+M-1, y, 1), (x1, y, 1), []) for y in range(3, s.H-3) if y not in rows]
        t += 5*(y1-y0-1) + 5.5; up = [(y, 3) for y in range(s.H+M, y1)]
        tr = 5*(x1-cx) + 5.5; X = s.W - 20 - 24*sum(q[1][2] == 2 for q in taps)      # below the block: from the right side in, then up
        c += [(tr + 5*(y-y0-1) + 5*(x1-1-X) + 5.5 + 5*(y-s.H-M), (X, s.H+M-1, 2), (x1, y, 1), [(x, y, 2) for x in range(X+1, x1)] + [(X, y, "turnR")] + [(X, q, 3) for q in range(s.H+M, y)])
              for y in range(s.H+M+1, y1-2) if y not in rows and X > s.W//2]
        c += [(t + 5*(x1-1-x) + 5*len(up), (x, s.H+M-1, 2), (x, y1, 2), [(x, y, k) for y, k in up]) for x in range(3, s.W-3)]
        t += 5*(x1-x0-1) + 5.5; c += [(t + 5*(y1-1-y), (-M, y, 3), (x0, y, 3), []) for y in range(12, s.H-3)]
        c = [q for q in c if q[0] >= goal and not any(near(q[1], t[1]) or near(q[2], t[2]) or {w[:2] for w in q[3]} & {w[:2] for w in t[3]} for t in taps)]
        if not c: raise RuntimeError("no place on the clock ring for the filters: choose a longer period")
        return min(c, key=lambda q: q[0])

    def taps_at(s, goals):
        t = []
        for g in goals: t.append(s.tap_at(g, t))
        return t

    def ring(s, multiple=2, at_least=0):
        """the clock: a ring of empty tiles around the block, one splitter as tap"""
        cx = s.W//2; target = max(s.need + PULSE + 6, at_least); want = int(-(-target // multiple) * multiple)
        if s.want: assert target <= s.want, f"needs {target:.0f} ticks"; want = s.want
        while not s.ring_shape(want): want += multiple
        x0, x1, y0, y1, nslow = s.ring_shape(want); P = lambda: want
        s.period = P()
        s.step = 60*s.period & -(60*s.period)          # largest power of two dividing a clock
        for x in range(x0+1, x1): s.tiles[x, y0] = [("forkR", 0) if x == cx else ("wire", 0)]; s.tiles[x, y1] = [("wire", 2)]
        for y in range(y0+1, y1): s.tiles[x1, y] = [("wire", 1)]; s.tiles[x0, y] = [("wire", 3)]
        for _, y, _ in s.outs: s.tiles[x1, y] = [("wire", 1), ("wire", 0)]      # cross the clock ring
        for k in range(nslow): s.tiles[x0, y0+2+k] = [("slow", 3)]
        for k, (x, y) in enumerate(((x1,y0),(x1,y1),(x0,y1),(x0,y0))): s.tiles[x, y] = [("turnR", k)]
        for _, _, (x, y, k), w in s.taps:
            s.tiles[x, y] = [("forkR", k)]
            for a, b, q in w: s.tiles.setdefault((a, b), []); s.tiles[a, b] = [("turnR", 2)] if q == "turnR" else [z for z in s.tiles[a, b] if z != ("wire", q)] + [("wire", q)]
        s.org = (x0, y0); s.size = (x1-x0+1, y1-y0+1); s.cx = cx

    def bake(s):
        ox, oy = s.org; cells = set()
        for (x, y), l in s.tiles.items():
            for n, k in l:
                if n in ("wire", "body"): continue
                cells |= {(a + T*(x-ox), b + T*(y-oy)) for a, b in s.lib[n, k][0]}
        assert 5*(s.W+M-s.cx-1) > PULSE and s.skew[0] > 5
        for n in range(1, PULSE+1):
            for a, b in lt.SHIP["E"]: cells.add((T*(s.cx+1-ox) + 30*n + a, 75 + b))
        return cells

    def read(s, mc, reg):
        """a register's bit, read inside its loop where ships cross an E/W edge"""
        x, y, v = s.pos[s.regcell[reg]]; ox, oy = s.org
        p = cl.rot((2,0,0) if v % 2 == 0 else (3,0,1), RW, RH, v); cx, cy = cl.centre((x+p[0]-ox, y+p[1]-oy, p[2]), True)
        live = {(a, b) for a in range(-6, 6) for b in range(-6, 6) if mc.get(cx+a, cy+b)}
        return 0 if not live else 1 if live == set(lt.SHIP["ESWN"[p[2]]]) else "?"

    def summary(s):
        return (f"{s.size[0]}x{s.size[1]} tiles = {T*s.size[0]:,}x{T*s.size[1]:,} cells, {60*int(s.period):,} generations per clock "
                f"(longest path {s.need:.0f} ticks, clock arrives {s.skew[0]:.0f}-{s.skew[1]:.0f}, {len(s.phase)} flicker filters, place+route {s.pnr_time:.0f} s)")

def layout(d, pins, multiple=256, at_least=0, log=print, **kw):
    seed = kw.pop("seed", 1); pitch = kw.pop("pitch", 6); fill = kw.pop("fill", .72)
    for tries in range(10):
        try: L = Layout(d, pins, log=log, seed=seed, pitch=pitch, fill=fill, **kw)
        except RuntimeError as e:
            log(f"  layout failed ({str(e)[-60:]}...), trying again"); seed += 100; fill *= .93; continue
        L.ring(multiple, at_least); return L
    raise RuntimeError("could not build a layout")

def run(L, pins, clocks, bgolly, work, mem=4500, log=print, name="pack", stop_after=None, quiet=False, extra=(), watch=None, writer=None):
    """One uninterrupted bgolly run from the baked pattern. bgolly saves a
    snapshot at regular intervals; we only read them. Every register is
    compared with the gate-level model at every clock."""
    import glob
    d = L.d; ins = d["ins"]; os.makedirs(work, exist_ok=True); cur = os.path.join(work, name + ".rle"); 
    if writer: import numpy as np; writer([np.array(sorted(L.bake()), np.int32)] + list(extra), cur)
    else: tp.write_rle(L.bake() | set(extra), cur)
    for f in glob.glob(os.path.join(work, name + "-*.mc")): os.remove(f)
    clk = 60*L.period; step = clk; low = clk & -clk
    while low > 4096 and step % 2 == 0: step //= 2; low //= 2     # snapshot interval: k * 4096 generations
    per = clk // step; snap = lambda i: os.path.join(work, f"{name}-{i-1}.mc")   # numbered from 0
    p = subprocess.Popen([bgolly, "-a", "HashLife", "-M", str(mem), "-q", "-q", "-i", str(step), "-o", os.path.join(work, name + ".mc"), cur],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    st = {n: 0 for n in L.state}; om = d["outmap"]; bad = 0; said = []; done = 0; t0 = time.time(); marks = []; paused = False
    ob = sorted((n for n in om if n.split("[")[0] == "out"), key=lambda n: int(n.split("[")[1][:-1]) if "[" in n else 0)
    try:
        for i in range(1, clocks*per + 1):
            while not os.path.exists(snap(i+1)):          # snapshot i is complete once i+1 exists
                if p.poll() is not None: raise RuntimeError("bgolly stopped early")
                time.sleep(.02)
            if i % per: os.remove(snap(i)); continue
            if i % (8*per) == 0:                          # do not let bgolly run far ahead and fill the disk
                ahead = os.path.exists(snap(i + 40*per))
                if ahead and not paused: p.send_signal(signal.SIGSTOP); paused = True
            if paused and not os.path.exists(snap(i + 8*per)): p.send_signal(signal.SIGCONT); paused = False
            f = i//per - 1; mc = tp.Macrocell(snap(i)); assert mc.gen == clk*(f+1), "snapshot at the wrong generation"
            got = {n: L.read(mc, n) for n in L.state}; done += 1; marks.append(time.time() - t0)
            if got != st: bad += 1; log(f"  clock {f}: WRONG", {n: (got[n], st[n]) for n in L.state if got[n] != st[n]})
            if watch: watch(f, mc, st)
            if got.get(om["out_new"]) == 1:
                said.append(sum((got.get(om[n], 0) == 1) << j for j, n in enumerate(ob)))
                if not quiet: log(f"  clock {f}, generation {mc.gen:,}: out({said[-1]})   [{marks[-1]:.0f} s]", flush=True)
            if f % 50: os.remove(snap(i))
            if stop_after and len(said) >= stop_after: break
            v = [st[n] if n in st else pins[n] for n, _ in ins]; e = tp.evaluate(ins, d["outs"], d["gates"], v); st = {n[:-1]: x for (n, _), x in zip(d["outs"], e)}
    finally:
        p.kill(); p.wait()
    log(f"Life printed {said}; {done-bad}/{done} clocks had every register right; {marks[-1]:.0f} s in total, "
        f"{(marks[-1]-marks[0])/max(1,done-1):.2f} s per clock after a {marks[0]:.0f} s start")
    return bad, said, marks
