#!/usr/bin/env python3
"""place.py - gates and registers get a place and wires; then every wire and every delay is checked.

REGISTER cell, 4x4 tiles, one clock input (d and ck enter from the left):
    d ->  wire  and   or    fork -> q     q' = (d AND ck) OR (q AND NOT ck)
          .     |     and   turn          or/fork/turn/and is the 22-tick storage loop
          turn3 turn  not   .
    ck -> fork  slow  turn  .
ck and NOT ck meet at the OR on exactly the same tick (checked below). Even one
tick of mismatch makes a hole in q at every clock, which a distant pixel can
catch while it is being written.
"""
import collections, tempfile, os, signal, subprocess, sys, time
import celllib as cl, lifetiles as lt, tileplace as tp, bigmem
T, PULSE, M = 150, 24, 3
MEMHOLD = 740                # read data stays this long after the memory's next start
CK2D, CK2Q = 20.0, 42.0      # ticks from the ck port: d sampled at its port / q appears
STEP = cl.STEP
REG = {(0,0):("wire",0), (1,0):("andL",0), (2,0):("or",0), (3,0):("forkR",0), (3,1):("turnR",1), (2,1):("andL",3),
       (1,1):("wire",3), (1,2):("turnL",0), (0,2):("turnR3",3), (0,3):("forkL",0), (1,3):("slow",0), (2,3):("turnL",0), (2,2):("not",3)}
RW = RH = 4
WAIT4 = [(0,0,"wire",0), (1,0,"slower",0), (5,0,"turnR",0), (5,1,"turnR",1), (1,1,"slower",2), (0,1,"turnL",2), (0,2,"turnL",1), (1,2,"slower",0), (5,2,"turnR",0), (5,3,"turnR",1), (1,3,"slower",2), (0,3,"turnL",2), (0,4,"turnL",1)]
def waits(lib):
    """ticks lost in front of regp's register, on its clock wire, on its output, and in cgp: enable, clock (to the end of the cell)"""
    d = lambda n, k, i=0, o=0: 5.0 if n == "wire" else lib[n, k][1][i, o][1]; w = sum(d(q, k) for _, _, q, k in WAIT4)
    c = [d("wire", 0), d("slower", 0), d("turnR", 0), d("turnR", 1), d("slower", 2), d("turnL", 2), d("turnL", 1)]; a = cl.shape("andL", 0)[2]; e, k = a.index((0,0,0)), 1 - a.index((0,0,0))
    return w, 5.0, 5.0, sum(c) + d("andL", 0, e) + 20, 5.0 + d("turnL", 0) + d("andL", 0, k) + 20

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
    V["mout"] = (0, 1, [(1, 1, "3", [(0,0,2)], [], [(0,0,"wire",2)])])     # a wire to the memory, leaving to the left
    V["min"] = (0, 1, [(1, 1, "3", [], [(0,0,0)], [(0,0,"wire",0)])])      # read data coming in from there
    r = []
    for k in range(4):
        w = h = 4; m = ["0"]*16; tl = []
        for (x, y), (n, q) in REG.items():
            X, Y, _ = cl.rot((x, y, 0), RW, RH, k); d = (q + k) % 4; tl.append((X, Y, n, d))
            m[Y*w+X] = "3" if n != "wire" else "12"[d % 2]
        r.append((w, h, "".join(m), [cl.rot(p, RW, RH, k) for p in ((0,0,0), (0,3,0))], [cl.rot((3,0,0), RW, RH, k)], tl))
    V["reg"] = V["filt"] = (CK2Q, 1, r)
    def build(w, h, tl, ins, outs):
        """a cell out of several tiles, in all four rotations. tl: (x, y, gadget, direction)"""
        r = []
        for k in range(4):
            W, H = (w, h) if k % 2 == 0 else (h, w); m = ["0"]*(W*H); t = []
            for x, y, n, q in tl:
                a, b = cl.shape(n, q)[:2] if n != "wire" else (1, 1); d = (q + k) % 4; c = [cl.rot((x+i, y+j, 0), w, h, k)[:2] for i in range(a) for j in range(b)]
                for X, Y in c: m[Y*W+X] = "3" if n != "wire" else "12"[d % 2]
                t.append((min(X for X, _ in c), min(Y for _, Y in c), n, d))
            r.append((W, H, "".join(m), [cl.rot(p, w, h, k) for p in ins], [cl.rot(p, w, h, k) for p in outs], t))
        return r
    # a register that waits about 650 ticks before it looks at its input: so nothing can change too early
    V["regp"] = (CK2Q, 1, build(6, 8, WAIT4 + [(x+1, y+4, n, k) for (x, y), (n, k) in REG.items()] + [(0, 7, "wire", 0), (5, 4, "wire", 0)], [(0,0,0), (0,7,0)], [(5,4,0)]))
    # a clock switch: enable (waits about 320 ticks) AND clock
    V["cgp"] = (0, 1, build(6, 4, [(0,0,"wire",0), (1,0,"slower",0), (5,0,"turnR",0), (5,1,"turnR",1), (1,1,"slower",2), (0,1,"turnL",2), (0,2,"turnL",1), (1,2,"andL",0), (0,3,"wire",0), (1,3,"turnL",0)] + [(x,2,"wire",0) for x in (2,3,4,5)], [(0,0,0), (0,3,0)], [(5,2,0)]))
    return V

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
    def __init__(s, d, pins, pitch=5, fill=0.8, seed=1, effort=8, tw=1.0, log=print, ports=(), screen=None, filters=None, period=None, mem=None, center=False, only=None):
        # ports: [(register name, tile row)] - bits brought out on the right-hand side
        # screen: (columns, rows, first port row): brings out row data and one gated write pulse per column
        # filters: ([time of each phase], {net: (phase number from 1, gate inputs it feeds)}) from flick.py, needs a fixed period (in ticks)
        s.d, s.log, s.V = d, log, variants(); s.want = period; s.taps = []; s.lib = cl.library(os.environ.get("GATES", "")); check_register(s.lib)
        I = dict(d["ins"]); s.state = d["regs"]; nxt = {n[:-1]: b for n, b in d["outs"]}
        raw = list(d["gates"]); keep = {n: nxt[n] for n in s.state}; om = d["outmap"]; sel = []; ports = list(ports); keep.update({k: v for k, v in nxt.items() if k not in keep})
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
        if d.get('mem') is not None and d.get('bankbits', 0): keep.update({f'we{j}': n for j, n in enumerate(d['bankwe'])})
        gates, nxt, val = fold(raw, {I[n]: v for n, v in pins.items() if n in I}, keep)
        s.cells = []; net = {}; nid = lambda b: net.setdefault(b, len(net))
        for op, i, o in tp.share_half_adders(gates):
            if op == "ha":
                c = o[1] if o[1] is not None else ("carry", o[0]); s.cells.append(["ha", [nid(n) for n in i], [nid(o[0]), nid(c)]])
            else: s.cells.append([op, [nid(n) for n in i], [nid(o[0])]])
        s.ck = nid("CK"); s.regcell = {}; s.en = {}; on = d["on"]
        for n in s.state:
            b = nxt[n]
            if b in val: b = "one" if val[b] else None
            s.regcell[n] = len(s.cells); s.cells.append(["regp", [nid(b) if b is not None else -1, s.ck], [nid(I[n])]])
        for r, g in on.items():                                # registers with a clock switch
            if r in s.regcell: b = nxt[g]; assert b not in val, (r, g, "never or always on"); s.en[s.regcell[r]] = nid(b)
        s.mem = None; s.memrow = {}; s.fixm = {}
        def switch(e, out): s.cells.append(["cgp", [nid(nxt[e]), s.ck], [nid(out)]]); return len(s.cells) - 1
        if mem:                                                # the memory stands left of the block, turned round, its wires on fixed rows
            s.mem = bigmem.BigMem(s.lib, **mem["shape"]); (y0_, y1_) = (min(y for _, y in s.mem.g.t), max(y for _, y in s.mem.g.t)) if isinstance(s.mem.g.t, dict) else s.mem.g.t.box()[1::2]; s.memtop = mem.get("row", 6) + y1_; s.goes = switch("go", "GO")
            s.memrow = {k: s.memtop - q[1] for k, q in {**s.mem.inp, **s.mem.outp}.items() if k[:4] != "tape"}
            for k, y in s.memrow.items():
                if k[0] == "q": b = I.get(f"mem_q[{k[1:]}]"); t = "min"
                else: b = "GO" if k == "ck" else I[f"ah[{int(k[1:])+2}]"] if k[0] == "a" else I[f"lw[{k[2:]}]"] if k[:2] == "we" else I[f"dh[{k[1:]}]"]; t = "mout"
                if b in net: s.cells.append([t, [], [nid(b)]] if t == "min" else [t, [nid(b)], []]); s.fixm[len(s.cells)-1] = (-M, y, 0)
                else: print("not connected:", k)
            log(f"memory: {4 << s.mem.A} bytes, rows {s.memtop - y1_} to {s.memtop - y0_}")
        for g, y in d.get("pulses", []): switch(g, f"P {g}"); ports.append((f"P {g}", y))
        for g, y in d.get("wires", []): ports.append((nxt[g] if g in nxt else I[g], y)); nid(ports[-1][0])
        s.name = {v: k for k, v in net.items()}; s.outs = [(n, y, len(s.cells) + j) for j, (n, y) in enumerate(ports)]
        for n, y in ports: s.cells.append(["pout", [net[n]], []])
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
        side = max(int((area / fill) ** .5), 60, *[y + 4 for _, y, _ in s.outs] or [0], *([s.memtop - y0_ + 8] if s.mem else [])); side = max(side, int(os.environ.get("SIDE", 0))); side += (-side) % (2*pitch); s.W = s.H = side
        if center:                                             # large: memory and screen wires in the middle, so that no way gets too long
            s.center(side, y0_, y1_)
        t0 = time.time(); s.fix = {c: (side//2, -M, 0) if t == "tap" else (side+M-1, dict((c, y) for _, y, c in s.outs)[c], 0)
                                   for c, (t, _, _) in enumerate(s.cells) if t in ("tap", "pout")}; s.fix.update(s.fixm)
        goal = list(filters[0]) if filters else []
        if goal and os.environ.get('GOALS'): goal = list(map(float, os.environ['GOALS'].split(',')))
        s.taps = s.taps_at(goal)
        for j, q in enumerate(s.taps): s.fix[tap0+1+j] = q[1]
        keep = os.environ.get("PLACED", "")                  # a placement can be kept in a file, to try other wiring settings
        if keep and os.path.exists(keep): s.pos = [list(map(int, l.split())) for l in open(keep)]; assert len(s.pos) == len(s.cells)
        else:
            s.pos = s.pnr({**{c: None for c in range(len(s.cells))}, **s.fix}, place=True)
            if keep: open(keep, "w").writelines(" ".join(map(str, p)) + "\n" for p in s.pos)
        if only: return
        if keep and os.environ.get("STRETCH"):                    # the placement was made for a smaller distance between the gates
            q = int(os.environ["STRETCH"])
            for c, (x, y, v) in enumerate(s.pos):
                if c in s.fix: s.pos[c] = list(s.fix[c]); continue
                w, h = s.V[s.cells[c][0]][2][v][:2]; s.pos[c] = [x//q*pitch + (pitch-w)//2, y//q*pitch + (pitch-h)//2, v]
                if os.environ.get('WARP'):                        # crowded rows and columns get more room
                    import numpy as np; A, B = np.load(os.environ['WARP']).tolist(); i, j = x//q, y//q; s.pos[c] = [A[i] + (A[i+1]-A[i]-w)//2, B[j] + (B[j+1]-B[j]-h)//2, v]
        base = [[t, list(i), list(o)] for t, i, o in s.cells], s.nn, [list(p) for p in s.pos]
        misfits = 0
        for attempt in range(8):
            s.cells, s.nn, s.pos = [[t, list(i), list(o)] for t, i, o in base[0]], base[1], [list(p) for p in base[2]]
            for j, q in enumerate(s.taps): s.pos[tap0+1+j] = list(q[1])
            s.clocktree(); s.npads = 0
            for tries in range(14):                       # placement stays; only delay lines and wires change
                try:
                    for again in range(3):
                        try: s.pos = s.pnr({c: p for c, p in enumerate(s.pos)}); break
                        except RuntimeError:
                            if again == 2 or not goal: raise
                            log("  some wires did not fit: trying them in another order"); s.seed += 1
                except RuntimeError:                      # with other taps the last few wires may well fit
                    misfits += 1
                    if not goal or misfits > 1: raise
                    log("  some wires did not fit: moving the filters' clock a little"); fit = False; break
                fit = True; s.assemble(); s.lvs(); s.timing()
                log(f"  pass {tries+1}: path {s.need:.0f} ticks, clock spread {s.skew[1]-s.skew[0]:.0f}, {len(s.hold)} registers would change too early, {s.npads} delay lines")
                if os.environ.get("KEEP1") and tries == 0:
                    import pickle; pickle.dump(dict(cells=s.cells, pos=s.pos, conn=s.conn, hold=s.hold, ckarr=s.ckarr, name=s.name, en=s.en, need=s.need, slackd=s.slackd), open(os.environ["KEEP1"], "wb"))
                    if s.hold: raise SystemExit("kept")
                if not s.hold: break
                for c, m in s.hold: s.addpad(c)
            else: raise RuntimeError("could not meet hold timing")
            if not fit: goal = [q[0] + 45 for q in s.taps]; s.taps = s.taps_at(goal); continue
            if not goal: break
            log("  filters: clock taken from the ring at " + ", ".join(f"{q[0]:.0f} (needed {l:.0f})" for q, l in zip(s.taps, s.late)))
            if os.environ.get("KEEPL"): import pickle; lg, s.log = s.log, None; pickle.dump(s, open(os.environ["KEEPL"], "wb")); s.log = lg
            if all(q[0] >= l + 6 for q, l in zip(s.taps, s.late)) and s.need + PULSE + 6 <= s.want: break
            old = s.taps; goal = [q[0] for q in old]
            for mar in (400, 250, 120, 60):                  # later filters wait for earlier ones: follow that through on this wiring before moving anything
                g = [q[0] for q in old]
                for _ in range(30):
                    s.taps = [(a,) + tuple(q[1:]) for a, q in zip(g, old)]; s.timing(); n = [max(a, l + mar) for a, l in zip(g, s.late)]
                    if n == g: break
                    g = n
                log(f"  with {mar} ticks to spare: " + ", ".join(f"{a:.0f}" for a in g) + f", path {s.need:.0f}"); goal = g
                if s.need + PULSE + 300 <= s.want: break
            s.taps = old; s.taps = s.taps_at(goal)     # a filter's clock came too early or too late: move the taps
        else: raise RuntimeError("could not find the right moment for the filters")
        s.pnr_time = time.time() - t0

    def center(s, side, y0, y1):
        dy = max(0, side//2 - (s.memtop - (y0 + y1)//2)); s.memtop += dy; s.memrow = {k: y + dy for k, y in s.memrow.items()}; s.fixm = {c: (x, y + dy, v) for c, (x, y, v) in s.fixm.items()}
        r = [y for _, y, _ in s.outs]; dy = max(0, int(.46*side) - min(r)) & ~1; s.outs = [(n, y + dy, c) for n, y, c in s.outs]
        for k in ("wires", "pulses"): s.d[k] = [(n, y + dy) for n, y in s.d.get(k, [])]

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
        L.append(" ".join(map(str, s.cks))); env = dict(os.environ, **({"PLACE_ONLY": "1"} if place else {}), **({"MEMT": "-60000"} if s.mem else {}))
        if place and os.environ.get("DUMP"): open(os.environ["DUMP"], "w").write("\n".join(L))
        if not place and os.environ.get("DUMPR"): open(os.environ["DUMPR"], "w").write("\n".join(L)); raise SystemExit("written")
        if not place and os.environ.get("PROBLEM"): open(os.environ["PROBLEM"], "w").write("\n".join(L))
        if not place and os.environ.get("ROUTESTATE"):            # go on from the wires of last time
            f = os.environ["ROUTESTATE"]; env.update(SAVE=f + ".n", SAVEN="1", LOAD=f + ".n" if os.path.exists(f + ".n") else f, RESUME="1"); 
            if os.path.exists(f + ".n"): env["LOADN"] = "1"
        ef = open(os.environ.get("PNR_LOG", os.devnull), "a+"); e0 = ef.seek(0, 2)
        out = tempfile.TemporaryFile("w+", dir=os.environ.get("TMPDIR", "/tmp"))
        try: r = subprocess.run([os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "build", "pnr")], input="\n".join(L), stdout=out, stderr=ef if "PNR_LOG" in os.environ else subprocess.PIPE, text=True, env=env, timeout=float(os.environ.get("PNR_TIMEOUT", 200)))
        except subprocess.TimeoutExpired: raise RuntimeError("routing takes too long")
        if "PNR_LOG" in os.environ: ef.seek(e0); r.stderr = ef.read()
        ef.close(); s.trace = r.stderr
        if r.returncode: raise RuntimeError("place/route failed: " + r.stderr[-1500:])
        import numpy as np; pos = []; out.seek(0); R = []; part = []
        for l in out:
            if l[0] == "C": pos.append(list(map(int, l[2:].split())))
            else:
                part.append(l[2:])
                if len(part) == 1000000: R.append(np.array(" ".join(part).split(), np.int32).reshape(-1, 5)); part = []
        R.append(np.array(" ".join(part).split(), np.int32).reshape(-1, 5)); s.route = np.concatenate(R); out.close()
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
        s.en0 = getattr(s, "en0", dict(s.en)); s.en = dict(s.en0)
        body, need = s.occupancy(); g = 2*s.pitch
        deep = {(x+a+i*2*STEP[k][0], y+b+i*2*STEP[k][1]) for (t, _, _), (x, y, v) in zip(s.cells, s.pos) for i, l in ((-1, s.V[t][2][v][3]), (1, s.V[t][2][v][4])) for a, b, k in l}
        def spot(cx, cy, d, kind="split"):
            """nearest place to (cx, cy) for a splitter that blocks nobody's port"""
            w, h, _, ip, op, _ = s.V[kind][2][d]
            for r in range(0, 60):
                for x in range(cx-r, cx+r+1):
                    for y in range(cy-r, cy+r+1):
                        if max(abs(x-cx), abs(y-cy)) != r or not (1 <= x < s.W-2 and 1 <= y < s.H-2): continue
                        me = {(x+a, y+b) for a in range(w) for b in range(h)}
                        ac = {(x+a-STEP[k][0], y+b-STEP[k][1]) for a, b, k in ip} | {(x+a+STEP[k][0], y+b+STEP[k][1]) for a, b, k in op}
                        a2 = {(x+a-2*STEP[k][0], y+b-2*STEP[k][1]) for a, b, k in ip} | {(x+a+2*STEP[k][0], y+b+2*STEP[k][1]) for a, b, k in op}     # one more, or it ends in a dead end
                        if {(p+i, q+j) for p, q in me for i in (-1, 0, 1) for j in (-1, 0, 1)} & body: continue          # not wedged in between others
                        if me & body or me & need or ac & body or ac & need or a2 & body or me & deep: continue
                        last[0] = [z - o for z, o in ((me, body), (ac, need), (a2, deep))]; body.update(me); need.update(ac); deep.update(a2); return x, y
            raise RuntimeError("no room for the clock tree")
        last = [None]
        def undo(v):
            for z, o in zip(last[0], (body, need, deep)): o -= z
        sinks = [(c, 1) for c, (t, i, _) in enumerate(s.cells) if t in ("reg", "cgate", "regp", "cgp")]; s.local = []
        at = lambda c: (s.pos[c][0] + 1, s.pos[c][1] + 1)
        def add(net, group, x0, x1, y0, y1, d, off=(0, 0)):
            """serve `group` (all inside the box) from `net`, arriving in direction d"""
            if not group: return
            far = max(x1-x0, y1-y0) > int(os.environ.get("EVEN", 1 << 30))      # a lone register far away: the same detours as all others, or its clock comes too early
            if max(x1-x0, y1-y0) <= 2*g + 1 or len(group) == 1 and not far:
                by = {}
                for c, p in group: by.setdefault(s.en.get(c), []).append((c, p))
                for e, l in by.items():
                    if e is None:
                        for c, p in l: s.cells[c][1][p] = net
                        continue
                    ax, ay = (sum(at(c)[j] for c, _ in l)//len(l) for j in (0, 1)); best = None          # one clock switch for these registers, near them
                    for v in range(4):
                        w, h = s.V["cgp"][2][v][:2]; q = spot(ax - w//2, ay - h//2, v, "cgp"); r = abs(q[0] + w//2 - ax) + abs(q[1] + h//2 - ay); undo(v)
                        if best is None or r < best[0]: best = r, v
                    v = best[1]; w, h = s.V["cgp"][2][v][:2]; q = spot(ax - w//2, ay - h//2, v, "cgp"); s.local.append(len(s.cells)); s.cells.append(["cgp", [e, net], [s.nn]]); s.pos.append([*q, v])
                    for c, p in l: s.cells[c][1][p] = s.nn
                    s.nn += 1
                return
            cx, cy = (x0+x1)//2, (y0+y1)//2; horiz = d % 2 == 1             # arriving vertically: split left/right
            A = [q for q in group if (at(q[0])[0] < cx if horiz else at(q[0])[1] < cy)]; B = [q for q in group if q not in A]
            boxA = (x0, cx, y0, y1) if horiz else (x0, x1, y0, cy); boxB = (cx, x1, y0, y1) if horiz else (x0, x1, cy, y1)
            dA, dB = (2, 0) if horiz else (3, 1)                      # A: left or up, B: right or down
            right, left = (d + 1) % 4, (d + 3) % 4
            if (not A or not B) and not far:                                              # everything on one side: no splitter needed
                return add(net, group, *(boxA if A else boxB), dA if A else dB, off)
            if min(x1-x0, y1-y0) > 70: cx, cy = cx + off[0], cy + off[1]      # the clock trees of the filters split a little beside the main one, or all their wires meet in the same few tiles
            cx, cy = spot(cx, cy, d); nR, nL = s.nn, s.nn + 1; s.nn += 2
            GR, GL = (A, B) if right == dA else (B, A); bR, bL = (boxA, boxB) if right == dA else (boxB, boxA)
            k = len(s.cells); s.cells.append(["split", [net], [nR, nL]]); s.pos.append([cx, cy, d])
            for n, G, b, dd in ((nR, GR, bR, right), (nL, GL, bL, left)):
                if G: add(n, G, *b, dd, off)
                else:                                                   # nothing on this side: absorb it
                    s.cells[k][2][0 if n == nR else 1] = -1; s.dead.append((k, 0 if n == nR else 1))
        s.dead = []; full = list(sinks); import collections; many = collections.Counter(s.en.get(c) for c, _ in full if s.en.get(c) is not None); s.trees = 0
        for e, k in many.items():                                      # a switch with very many registers gets its own tree: one switch at the root
            if k < 1000 or os.environ.get("ONETREE"): continue
            mine = [q for q in full if s.en.get(q[0]) == e]; full = [q for q in full if s.en.get(q[0]) != e]; s.trees += 1
            q = spot(s.W//2 + 30*s.trees, 12, 1, "cgp"); s.cells.append(["cgp", [e, s.ck], [s.nn]]); s.pos.append([*q, 1]); n = s.nn; s.nn += 1; s.local.append(len(s.cells)-1)
            for c, _ in mine: del s.en[c]
            add(n, mine, 0, s.W, 0, s.H, 1, (15, 9)); s.log(f"own clock tree for {len(mine)} registers")
        add(s.ck, full, 0, s.W, 0, s.H, 1)
        for j, q in enumerate(s.taps): add(s.cks[j+1], [(c, 1) for c, p in s.phase.items() if p == j+1], 0, s.W, 0, s.H, (1, 2, 3, 0)[q[1][2]], ((22, 13), (-22, -13), (13, -22), (-13, 22))[j % 4])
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
        """s.tiles: all gadgets; s.way: for every tile and direction where a wire goes on (1 straight, 2 right, 4 left)"""
        import numpy as np; O = s.O = 8; H, W = s.H + 2*O, s.W + 2*O; s.tiles = {}; use = np.zeros((2, H, W), np.uint8); s.way = np.zeros((4, H, W), np.uint8)
        for (t, _, _), (x, y, v) in zip(s.cells, s.pos):
            w, h, m, _, _, tl = s.V[t][2][v]
            for j in range(h):
                for i in range(w):
                    q = int(m[j*w+i]); use[0, y+j+O, x+i+O] += q & 1; use[1, y+j+O, x+i+O] += q >> 1
            for a, b, n, k in tl:
                if n != "wire": assert (x+a, y+b) not in s.tiles; s.tiles[x+a, y+b] = [(n, k)]
        n, x, y, d, m = s.route.T; assert np.isin(m, (1, 2, 3, 4, 5)).all(); one = m == 1
        np.add.at(use, (d[one] & 1, y[one]+O, x[one]+O), 1)
        for l in (0, 1): np.add.at(use, (l, y[~one]+O, x[~one]+O), 1)
        assert use.max() == 1, "two things on one tile"
        s.way[d, y+O, x+O] = m
        for x_, y_, d_, m_ in s.route[~one][:, 1:].tolist():
            assert (x_, y_) not in s.tiles; s.tiles[x_, y_] = [({2: "turnR", 4: "turnL", 3: "forkR", 5: "forkL"}[m_], d_)]

    def lvs(s):
        """Layout versus netlist: follow every output through the wires to whatever it touches, and require exactly the intended connections"""
        import numpy as np; O = s.O; way = s.way; seen = np.zeros_like(way); pinof = {}; s.conn = {}; t_ = {}
        for k in range(4):
            for m in (1, 2, 3, 4, 5):
                n = {1: "wire", 2: "turnR", 4: "turnL", 3: "forkR", 5: "forkL"}[m]; oo = [k] if m == 1 else [z[2] for z in cl.shape(n, k)[3]]
                t_[m, k] = [(q, STEP[q][0], STEP[q][1], 5.0 if m == 1 else s.lib[n, k][1][0, j][1]) for j, q in enumerate(oo)]
        for c, ((t, i, o), (x, y, v)) in enumerate(zip(s.cells, s.pos)):
            for p, (a, b, d) in enumerate(s.V[t][2][v][3]): assert (x+a, y+b, d) not in pinof; pinof[x+a, y+b, d] = (c, p)
        for c, ((t, i, o), (x, y, v)) in enumerate(zip(s.cells, s.pos)):
            for p, (a, b, d) in enumerate(s.V[t][2][v][4]):
                st = [(x+a+STEP[d][0], y+b+STEP[d][1], d, 0.0)]
                while st:
                    x_, y_, d_, dl = st.pop(); e = pinof.get((x_, y_, d_))
                    if e: assert e not in s.conn, "two outputs drive one input"; s.conn[e] = (o[p], dl); continue
                    m = int(way[d_, y_+O, x_+O]); assert m, f"output of {t} at {(x, y)} runs into nothing"; assert not seen[d_, y_+O, x_+O]; seen[d_, y_+O, x_+O] = 1
                    for q, dx, dy, w in t_[m, d_]: st.append((x_+dx, y_+dy, q, dl + w))
        assert (seen == (way > 0)).all(), "a wire that belongs to nothing"
        for c, (t, i, o) in enumerate(s.cells):
            for p, n in enumerate(i):
                if n >= 0: assert s.conn.get((c, p), (None,))[0] == n, f"cell {c} {t} input {p} is wired to the wrong net"
                else: assert (c, p) not in s.conn

    def timing(s):
        """exact clock arrivals; longest and shortest register-to-register paths"""
        drv = {n: (c, p) for c, (_, _, o) in enumerate(s.cells) for p, n in enumerate(o)}
        cka = {}
        def ckat(c, i):
            """exact clock arrival at input i of cell c, following the tree back to the tap"""
            if (c, i) not in cka:
                n, w = s.conn[c, i]; k, o = drv[n]; t = s.cells[k][0]
                cka[c, i] = w if t == "tap" else ckat(k, 1) + w + s.wait[4] if t == "cgp" else ckat(k, 0) + w + {"split": (5.5, 10.5), "turnR1": (5.5,), "turnL1": (5.5,)}[t][o]
            return cka[c, i]
        s.wait = waits(s.lib); ar = {c: ckat(c, 1) + s.wait[1] for c, (t, _, _) in enumerate(s.cells) if t == "regp"}; s.ckarr = ar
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
            if t == "regp": r = (ar[c] + CK2Q + s.wait[2] - 1, ar[c] + CK2Q + s.wait[2])
            elif t == "filt": r = (s.farr[c] + CK2Q - 1, s.farr[c] + CK2Q)
            elif t in ("src", "tap", "cgate"): r = (1e9, 0.)
            elif t == "min": r = (1e9, 0.)                      # ready since long, and changes long after the clock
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
            lo, hi = arr(*drv[n]); w = s.conn[c, 0][1] + s.wait[0]; dset = hi + w - ar[c] - CK2D; s.slackd[c] = dset; s.need = max(s.need, dset)
            m = lo + w - (ar[c] + CK2D + PULSE)
            if m < 1: s.hold.append((c, m))
        # what comes out of the memory: how long after it is there do the last registers (and clock switches) have it, measured from the tap
        mq = {}
        def arq(c, o):
            if (c, o) in mq: return mq[c, o]
            t, i, _ = s.cells[c]; r = None
            if t == "min": r = 0.
            elif t not in ("regp", "filt", "src", "tap", "cgate"):
                for p, n in enumerate(i):
                    a = arq(*drv[n])
                    if a is not None: a += s.conn[c, p][1] + lim(t, s.pos[c][2], p, o)[1]; r = a if r is None else max(r, a)
            mq[c, o] = r; return r
        s.answer = -1e9
        if s.mem:
            for c, (t, i, _) in enumerate(s.cells):
                if t not in ("regp", "cgp") or i[0] < 0: continue
                a = arq(*drv[i[0]])
                if a is not None: s.answer = max(s.answer, a + s.conn[c, 0][1] + (s.wait[0] - ar[c] - CK2D if t == "regp" else s.wait[3] - ckat(c, 1) - s.wait[4]))
            k = next(c for c, (t, i, _) in enumerate(s.cells) if t == "mout" and i[0] == s.cells[s.goes][2][0]); s.answer += ckat(s.goes, 1) + s.wait[4] + s.conn[k, 0][1]          # ... and when the order goes off
        s.late = [0.]*len(s.taps)                     # earliest allowed tap position of each phase
        for c, j in s.phase.items():
            lo, hi = arr(*drv[s.cells[c][1][0]]); w = s.conn[c, 0][1]; s.late[j-1] = max(s.late[j-1], hi + w - CK2D - ckat(c, 1))
            assert lo + w + s.want > s.farr[c] + CK2D + PULSE + 1, "a filter is still open when the next clock begins"
        for c, (t, i, o) in enumerate(s.cells):       # clock switches: the enable has to be still while the clock pulse passes
            if t == "cgp":
                a = ckat(c, 1) + s.wait[4]; lo, hi = arr(*drv[i[0]]); w = s.conn[c, 0][1] + s.wait[3]; s.need = max(s.need, hi + w - a); m = lo + w - (a + PULSE)
                if m < 1: s.hold.append((c, m))
            elif t == "mout" or t == "pout":              # these have a whole clock to get to the memory or the screen
                if s.cells[drv[i[0]][0]][0] != "cgp": s.need = max(s.need, arr(*drv[i[0]])[1] + s.conn[c, 0][1])
        s.skew = (min(ar.values()), max(ar.values()))

    def ring_shape(s, want):
        """corners of the clock ring and number of slow tiles (4 ticks more than a wire) for a ring of `want` ticks, or None"""
        x0, x1, y0, y1 = -M-1, s.W+M, -M-1, s.H+M; base = 10*(x1-x0-1) + 22 + 10*(y1-y0-1); busy = {y for _, y, _ in s.outs} | set(s.memrow.values()); room = [(x1, y, 1) for y in range(y0+2, y1-1) if y not in busy] + [(x0, y, 3) for y in range(y1-2, y0+1, -1) if y not in busy]
        for h in range(0, 6000):
            left = want - base - 10*h
            if left >= 0 and left % 4 == 0 and left//4 <= len(room): s.slowat = [(x, y1+h if y is None else y, k) for x, y, k in room[:left//4]]; return x0, x1, y0, y1+h, left//4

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
        t += 5*(x1-x0-1) + 5.5; c += [(t + 5*(y1-1-y), (-M, y, 3), (x0, y, 3), []) for y in range(12, s.H-3) if not {y-1, y, y+1} & set(s.memrow.values())]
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
        # a ring that is too short to go round the block is made two (or three) laps of the clock long, with as many groups of ships on it
        s.trains = 1
        while not any(s.ring_shape(want*m) for m in (1, 2, 3)): want += multiple
        s.trains = next(m for m in (1, 2, 3) if s.ring_shape(want*m)); assert s.trains == 1 or not s.phase, "filters need a ring of one lap"
        x0, x1, y0, y1, nslow = s.ring_shape(want*s.trains); P = lambda: want
        s.period = P()
        s.step = 60*s.period & -(60*s.period)          # largest power of two dividing a clock
        for x in range(x0+1, x1): s.tiles[x, y0] = [("forkR", 0) if x == cx else ("wire", 0)]; s.tiles[x, y1] = [("wire", 2)]
        for y in range(y0+1, y1): s.tiles[x1, y] = [("wire", 1)]; s.tiles[x0, y] = [("wire", 3)]
        for _, y, _ in s.outs: s.tiles[x1, y] = [("wire", 1), ("wire", 0)]      # cross the clock ring
        for x, y, k in s.slowat: s.tiles[x, y] = [("slow", k)]
        for k, y in s.memrow.items(): assert s.tiles[x0, y] == [("wire", 3)]
        for k, (x, y) in enumerate(((x1,y0),(x1,y1),(x0,y1),(x0,y0))): s.tiles[x, y] = [("turnR", k)]
        for _, _, (x, y, k), w in s.taps:
            s.tiles[x, y] = [("forkR", k)]
            for a, b, q in w: s.tiles.setdefault((a, b), []); s.tiles[a, b] = [("turnR", 2)] if q == "turnR" else [z for z in s.tiles[a, b] if z != ("wire", q)] + [("wire", q)]
        s.org = (x0, y0); s.size = (x1-x0+1, y1-y0+1); s.cx = cx; s.extra = []
        if s.mem: s.addmem(x0)

    def addmem(s, x0):
        """the memory left of the clock ring"""
        s.memat = X = x0 - 1 - 2; top = s.memtop                  # its x = -2 lands right next to the ring
        big = not isinstance(s.mem.g.t, dict); wide = s.mem.g.t.box()[2] if big else max(x for x, _ in s.mem.g.t)
        for (x, y), l in (s.mem.g.t.items(wires=False) if big else s.mem.g.t.items()):
            if l[0][0] != "wire": s.tiles[X-x, top-y] = [(n, (k+2) % 4) for n, k in l]
        for k, y in s.memrow.items(): s.tiles[x0, y] = [("wire", 3), ("wire", 0 if k[0] == "q" else 2)]
        y0 = s.org[1]; west = X - wide; s.org = (west, y0); s.size = (s.W + M - west + 1, s.size[1])

    def clockships(s):
        """places of the clock's other groups of ships: exactly m clocks further along the ring, on its lower edge (flying west)"""
        res = []; ox, oy = s.org; T_ = s.trains
        for m in range(1, T_):
            x, y, d = s.cx, s.org[1], 0; t = 0.; at = {}; goal = [m*s.period + n for n in range(1, PULSE+1)]
            while len(at) < PULSE and t < T_*s.period + 99:
                x, y = x+STEP[d][0], y+STEP[d][1]; k = next((n for n, q in s.tiles[x, y] if q == d and n in ("wire", "slow", "forkR", "forkL")), "turnR")
                dt = {"wire": 5, "slow": 9, "turnR": 5.5, "forkR": 5, "forkL": 5}[k]
                for g in goal:
                    if t < g <= t + dt: assert k == "wire" and d == 2 and t == int(t), f"the clock ships would sit on {k} at {(x, y)}, direction {d}"; at[g] = (x, y, t + 5 - g)
                t += dt; d = (d+1) % 4 if k == "turnR" else d
            assert len(at) == PULSE
            for x, y, early in at.values(): cx, cy = cl.centre((x-ox, y-oy, 2), True); res.append((cx + int(30*early), cy))
        return res

    def bake(s):
        ox, oy = s.org; cells = set()
        for (x, y), l in s.tiles.items():
            for n, k in l:
                if n in ("wire", "body"): continue
                cells |= {(a + T*(x-ox), b + T*(y-oy)) for a, b in s.lib[n, k][0]}
        for x, y, n in getattr(s, "extra", []):
            for a, b in lt.SHIP["E"]: cells.add((T*(x-ox) - 30*n + a, T*(y-oy) + 75 + b))
        assert 5*(s.W+M-s.cx-1) > PULSE and s.skew[0] > 5
        for n in range(1, PULSE+1):
            for a, b in lt.SHIP["E"]: cells.add((T*(s.cx+1-ox) + 30*n + a, 75 + b))
        for x, y in s.clockships():
            for a, b in lt.SHIP["W"]: cells.add((x + a, y + b))
        return cells

    def read(s, mc, reg):
        """a register's bit, read inside its loop where ships cross an E/W edge"""
        x, y, v = s.pos[s.regcell[reg]]; ox, oy = s.org
        p = cl.rot((3,4,0) if v % 2 == 0 else (4,4,1), 6, 8, v); cx, cy = cl.centre((x+p[0]-ox, y+p[1]-oy, p[2]), True)
        live = {(a, b) for a in range(-6, 6) for b in range(-6, 6) if mc.get(cx+a, cy+b)}
        return 0 if not live else 1 if live == set(lt.SHIP["ESWN"[p[2]]]) else "?"

    def summary(s):
        return (f"{s.size[0]}x{s.size[1]} tiles = {T*s.size[0]:,}x{T*s.size[1]:,} cells, {60*int(s.period):,} generations per clock "
                f"(longest path {s.need:.0f} ticks, clock arrives {s.skew[0]:.0f}-{s.skew[1]:.0f}, {len(s.phase)} flicker filters, place+route {s.pnr_time:.0f} s)")

