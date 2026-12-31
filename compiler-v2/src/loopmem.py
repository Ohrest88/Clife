"""loopmem.py - a real memory: many bits flying round in one long loop.

A register keeps one bit in a loop of 22 ticks. Here every loop is N = 2**A ticks long and keeps N bits, one per tick.
There is one loop per data bit. All of them share one "opener": once per clock a single ship is made. For each address bit
it takes a way that is 2**k ticks longer, or not, so it arrives at the loops exactly when the wanted bit comes by.

    opener ->  [a0: +1] [a1: +2] [a2: +4] ... ->  P   lets the bit out: read = loop AND P
                                                  W = P AND write-enable:  loop = (loop AND NOT W) OR (data AND W)

One ship is too short for a register, so what was read is stretched to 32 ticks and kept in a latch until the next clock.

Interface, all on the left: address, write enable, data (in), read data (out), clock (in). Signals must be still from
SETTLE ticks after the clock. The read data is ready `ready` ticks after the clock and stays until the next one."""
import collections
import celllib as cl
STEP = cl.STEP
START = 1000                       # ticks until every loop is open: NOT W has to reach all of them first

class Grid:
    def __init__(s, lib): s.t = {}; s.lib = lib; s.open = set()
    def put(s, x, y, g, k):
        if not isinstance(s.t, dict): s.t.add(x, y, g, k); return x, y
        l = s.t.setdefault((x, y), []); assert not l or (g == "wire" and len(l) == 1 and l[0][0] == "wire" and l[0][1] % 2 != k % 2), f"clash {(x, y)} {l} {g}{k}"
        l.append((g, k)); return x, y
    def run(s, x, y, k, n, extra=0):
        """n tiles straight on from (x, y); `extra` ticks slower (0, 2, 4, ... by slow wires and an OR with nothing on its side)"""
        e = extra; dx, dy = STEP[k]
        for i in range(n):
            g = "wire"
            if (x, y) not in s.t:
                if e >= 4: g = "slow"; e -= 4
                elif e >= 2: g = "or"; e -= 2; s.open.add((x, y, (3+k) % 4))
            s.put(x, y, g, k); x += dx; y += dy
        assert e == 0, f"no room for {extra} extra ticks in {n} tiles"; return x, y

def extras(r):
    """r ticks as (one odd tick, the even rest)"""
    return int(r) % 2, int(r) - int(r) % 2

def snake(ticks, H, end=lambda m: 0, least=1):
    """a way of exactly ticks + end(m) that goes down and up in m pairs of columns, with bends at most H+1 below the top.
    Returns m, the straight tiles in each pair, and the ticks left over (0 to 9) for slower tiles."""
    for m in range(least, 4000):
        rest = ticks + end(m) - 11*(2*m-1) - 10
        if rest < 10*m: continue
        n, r = int(rest // 10), int(rest % 10); assert rest == 10*n + r, "half a tick is missing"
        if n <= m*H: return m, [n//m + (i < n % m) for i in range(m)], r
    raise RuntimeError("snake does not fit")

def lay_snake(g, x, y, m, hs, r):
    odd, even = extras(r); big = hs.index(max(hs))
    for i in range(m):
        h = hs[i]; a, b = x + 2*i, x + 2*i + 1; e = even if i == big else 0
        if i == 0: g.put(a, y, "wire", 1)
        else: g.put(a, y, "turnR", 0)
        q = min(e, 4*h); q = q if h else 0
        g.run(a, y+1, 1, h, q); e -= q
        if odd and i == big: g.put(a, y+h+1, "forkL", 1); g.put(a, y+h+2, "stop", 1)
        else: g.put(a, y+h+1, "turnL", 1)
        g.put(b, y+h+1, "turnL", 0); g.run(b, y+h, 3, h, e)
        if i == m-1: g.put(b, y, "wire", 3)
        else: g.put(b, y, "turnR", 3)
    return x + 2*m - 1

class LoopMem:
    def __init__(s, lib, abits=8, bits=8, period=8192, settle=300, H=24, pitch=16, pad=None, lead=None):
        pad = pad or (90, 0, 14)                                 # extra ticks for P, for W, for NOT W
        g = s.g = Grid(lib); s.A, s.B, s.N, s.period = abits, bits, 2**abits, period; s.ready = 2**abits + (4500 if abits > 13 else {13: 3300, 12: 3100, 11: 2700}.get(abits, 2900)); assert period % s.N == 0
        s.inp, s.outp = {}, {}                                  # name -> (x, y, direction) of the port
        P = g.put; pre = 4
        # ---- the opener: the first of the 24 clock ships, then wait until the address is still. Row 0, to the east.
        top = -(abits + 3)
        s.inp["ck"] = (0, 0, 0)
        P(0, 0, "forkR", 0); P(1, 0, "forkR", 0)                # (0,0) side: the clear signal for the latches; (1,0) side: NOT ck, one tick late
        clr = (0, 1)
        # side: down, NOT, up into an AND from below, 50 ticks; straight on: 49. So only the first ship gets through.
        P(1, 1, "forkL", 1); P(1, 2, "stop", 1); P(2, 1, "not", 0); g.run(3, 1, 0, 3); P(6, 1, "turnL", 0)
        g.run(2, 0, 0, 4, 14); P(6, 0, "andL", 0)
        x = 7
        # ---- waiting line
        m, hs, r = snake(settle, H); P(x, 0, "turnR", 0); xe = lay_snake(g, x, 1, m, hs, r); P(xe, 0, "turnR", 3); x = xe + 1
        g.run(x, 0, 0, 2); x += 2
        # ---- one stage per address bit: straight on, or 2**k ticks longer
        s.addr_x = []; low = H + 4
        for k in range(abits): x = s.stage(x, k, 2**k, H, top + k)
        s.muxend = x; s.top = top
        for k, a in enumerate(s.addr_x): g.run(0, top+k, 0, a); P(a, top+k, "turnR", 0); g.run(a, top+k+1, 1, -2-top-k); s.inp[f"a{k}"] = (0, top+k, 0)
        # ---- the opener goes back to the left edge and becomes three rails running down: P (read), W (write), N (NOT W)
        R = max(y for _, y in g.t) + 2; xW, xP, xN = 3, 10, 18; c0 = xN + 2; R1 = R + 27; p = max(12, pitch)
        P(x, 0, "turnR", 0); g.run(x, 1, 1, R-1); P(x, R, "turnR", 1); g.run(x-1, R, 2, x-1-xP)
        P(xP, R, "forkL", 2); P(xP, R+2, "wire", 1); g.run(xP-1, R, 2, xP-xW-1, pad[1]); P(xW, R, "forkL", 2); P(xW-1, R, "stop", 2)      # one tick slower than a turn
        g.run(0, R+1, 0, xW); s.inp["we"] = (0, R+1, 0); P(xW, R+1, "andL", 1); P(xW, R+2, "forkL", 1)
        g.run(xW+1, R+2, 0, xN-xW-2, pad[2]); P(xN-1, R+2, "not", 0); P(xN, R+2, "turnR", 0)
        g.run(xP, R+1, 1, 1); g.run(xP, R+3, 1, R1-R-3, pad[0]); g.run(xW, R+3, 1, R1-R-3); g.run(xN, R+3, 1, R1-R-3)
        g.run(0, 1, 1, R1-2); P(0, R1-1, "not", 1)
        s.cells = []; at = {0: 9, xP: 6, xW: 4, xN: 0}
        for i in range(bits):
            Y = R1 + p*i; last = i == bits-1; Q = lambda x, y, n, k: P(c0+x, Y+y, n, k)
            for rail, row in at.items():
                for y in range(p):
                    if y == row: P(rail, Y+y, "forkL", 1)
                    else: P(rail, Y+y, "wire", 1)
                if last: P(rail, Y+p, "stop", 1)
            def tap(rail, row, to):                            # from a rail to column c0+to
                g.run(rail+1, Y+row, 0, c0+to-rail-1)
            # the loop: row 2 to the right, round the bends, row 1 back
            Q(0, 1, "turnL", 2); Q(0, 2, "turnL", 1); Q(1, 2, "forkR", 0); Q(2, 2, "wire", 0); Q(3, 2, "andR", 0); Q(4, 2, "wire", 0); Q(5, 2, "or", 0)
            tap(xN, 0, 3); Q(3, 0, "turnR", 0); Q(3, 1, "wire", 1)                                    # NOT W closes the loop for one tick
            tap(xW, 4, 3); Q(3, 4, "andL", 0); Q(4, 4, "wire", 0); Q(5, 4, "turnL", 0); Q(5, 3, "wire", 3)     # W lets the data in
            g.run(0, Y+5, 0, c0+3); Q(3, 5, "turnL", 0); s.inp[f"d{i}"] = (0, Y+5, 0)
            tap(xP, 6, 1); g.run(c0+1, Y+3, 1, 3); Q(1, 6, "andL" if 0 else "andR", 0)                  # P lets one bit out
            xs = c0 + 28; known = 5.5+5.5+5+5+5+5+7                  # turnL, turnL, splitter, wire, AND, wire, OR
            back = lambda m: 5*(xs - c0 - 6) + 5.5-5 + 0.5 + 5.5 + 5*(xs + 2*m - 2 - c0) - 0.5 + 2
            m, hs, r = snake(s.N - known, p-5, lambda m: -back(m))
            g.run(c0+6, Y+2, 0, xs-c0-6); xb = lay_snake(g, xs, Y+2, m, hs, r); g.t[xs, Y+2] = [("turnR", 0)]; g.t[xb, Y+2] = [("or", 3)]; s.inp[f"tape{i}"] = (xb, Y+2, 2)
            P(xb, Y+1, "turnL", 3); g.run(xb-1, Y+1, 2, xb-1-c0); s.right = xb
            # stretch one ship to 32, row 6 and below
            x = c0 + 2
            for D, w in ((1, 3), (2, 2), (4, 2), (8, 1), (16, 2)):
                e = D - 10; odd = e % 2; e -= odd; xo = x + w + 1
                P(x, Y+6, "forkR", 0); g.run(x+1, Y+6, 0, w, max(0, -e)); P(xo, Y+6, "or", 0); g.run(x+1, Y+7, 0, w, max(0, e)); P(xo, Y+7, "turnL", 0)
                if odd: P(x, Y+7, "forkL", 1); P(x, Y+8, "stop", 1)
                else: P(x, Y+7, "turnL", 1)
                x = xo + 1
            # the latch: a register's loop, filled by the stretched pulse, emptied by the next clock
            P(x, Y+6, "or", 0); P(x+1, Y+6, "forkR", 0); P(x+1, Y+7, "turnR", 1); P(x, Y+7, "andL", 3)
            tap(0, 9, x-c0); P(x, Y+9, "turnL", 0); P(x, Y+8, "wire", 3)
            P(x+2, Y+6, "turnR", 0); g.run(x+2, Y+7, 1, 3); P(x+2, Y+10, "turnR", 1); g.run(x+1, Y+10, 2, x+2); s.outp[f"q{i}"] = (0, Y+10, 2)
            s.cells.append((c0+5, Y+2))                          # the loop's OR
    def stage(s, x0, k, D, H, row):
        g = s.g; P = g.put; xa, xn = x0+1, x0+3
        P(x0, 0, "forkR", 0); P(x0, 1, "turnL", 1); P(xa, 0, "wire", 0); P(xa, 0, "wire", 1); P(xa, 1, "andR", 0)
        P(xa, -1, "forkL", 1); P(x0+2, -1, "not", 0); P(xn, -1, "turnR", 0); P(xn, 0, "andR", 0)
        s.addr_x.append(xa)
        # straight way after the fork: x0+1 wire, x0+2 .., AND at x0+3, ..., OR at xo.   side way: turnL, AND, ..., up into the OR
        if D <= 32:
            xo = x0 + (6 if D < 32 else 9)                          # free tiles on the straight way: x0+2, x0+4, x0+5
            d = D - 10; odd = d % 2; e = d - odd                    # even part: >0 slows the side way, <0 the straight way
            up = max(0, -e); side = max(0, e)
            a = min(up, 4); g.run(x0+2, 0, 0, 1, a if a in (0, 2, 4) else 4); up -= a; g.run(x0+4, 0, 0, xo-x0-4, up)
            if odd: del g.t[x0, 1]; P(x0, 1, "forkL", 1); P(x0, 2, "stop", 1)
            g.run(x0+2, 1, 0, xo-x0-2, side); P(xo, 1, "turnL", 0); P(xo, 0, "or", 0)
        else:
            # side: 5.5 + 5.5 + 5(and) + turnR 5.5 at (x0+2,1), snake from row 2, wire N at row 1?, OR side 5.5 ; straight: 5 + 5 + 5 + 5(and) + wires + 7
            end = lambda m: (5.5+5.5+5+5.5+5+5.5) - (5+5+5+5 + 5*(x0+2+2*m-1 - xn - 1) + 7)
            m, hs, r = snake(D, H, lambda m: -end(m), 2); P(x0+2, 1, "turnR", 0); xo = lay_snake(g, x0+2, 2, m, hs, r); P(xo, 1, "wire", 3); P(xo, 0, "or", 0)
            g.run(x0+2, 0, 0, 1); g.run(xn+1, 0, 0, xo - xn - 1)
        # the address bit: in from the left on its own row, then down
        return xo + 1

def ports(x, y, n, k):
    if n == "wire": return [(x, y, k)], [(x, y, k)]
    _, _, i, o = cl.shape(n, k); return [(x+a, y+b, d) for a, b, d in i], [(x+a, y+b, d) for a, b, d in o]

def netlist_big(t, lib, inputs, open_ok=()):
    """the same as netlist() for tilestore.Tiles: wires are followed on the field itself"""
    out = {}; inp = {}; idx = {}; nodes = []
    for (x, y), l in t.items(wires=False):
        (n, k), = l; i, o = ports(x, y, n, k)
        for j, p in enumerate(o): assert p not in out; out[p] = (x, y, n, k, j)
        for j, p in enumerate(i): assert p not in inp; inp[p] = (x, y, n, k, j)
        if n[:2] in ("an", "or", "no"): idx[x, y, n, k] = len(nodes); nodes.append([n[:3].rstrip("LRT"), None, (x, y, k)])
    code = [t.no.get(("wire", k), 255) for k in range(4)]; A, B = t.a; x0, y0 = t.x0, t.y0; seen = [0]; mark = __import__("numpy").zeros((4, t.h, t.w), bool)
    def back(p):
        d = 0
        while True:
            if p in inputs: return inputs[p], d
            x, y, k = p; dx, dy = STEP[k]; c = code[k]; x -= dx; y -= dy
            i, j = x - x0, y - y0
            if 0 <= i < t.w and 0 <= j < t.h and (A[j, i] == c or B[j, i] == c): d += 10; mark[k, j, i] = True; p = (x, y, k); continue
            if (x, y, k) not in out: assert p in open_ok, f"input {p} is open"; return None, d
            x, y, n, k, j = out[x, y, k]
            if (x, y, n, k) in idx: return idx[x, y, n, k], d
            i = ports(x, y, n, k)[0][0]; d += int(2*lib[n, k][1][0, j][1]); p = i
    for (x, y, n, k), c in idx.items():
        ins = []
        for j, p in enumerate(ports(x, y, n, k)[0]):
            a, d = back(p); ins.append((a, d + int(2*lib[n, k][1][j, 0][1])))
        nodes[c][1] = ins
    return nodes, back, mark

def netlist(t, lib, inputs, open_ok=()):
    """what the tiles really do: nodes (gates, forks and turns are plain delays) with exact input delays.
    inputs: port -> name. Returns [(kind, [(driver, half ticks)], port)], driver = index, or a name for an input."""
    inp = {}
    for (x, y), l in t.items():
        for n, k in l:
            for j, p in enumerate(ports(x, y, n, k)[0]): assert p not in inp; inp[p] = (x, y, n, k, j)
    drv = {}                                                    # input port -> output port that feeds it
    for (x, y), l in t.items():
        for n, k in l:
            for p in ports(x, y, n, k)[1]:
                q = (p[0]+STEP[p[2]][0], p[1]+STEP[p[2]][1], p[2])
                if q in inp: assert q not in drv; drv[q] = p
                else: drv.setdefault("loose", []).append(p) if False else None
    out = {}
    for (x, y), l in t.items():
        for n, k in l:
            for j, p in enumerate(ports(x, y, n, k)[1]): out[p] = (x, y, n, k, j)
    loose = [p for p in out if (p[0]+STEP[p[2]][0], p[1]+STEP[p[2]][1], p[2]) not in inp]
    nodes = []; idx = {}
    for (x, y), l in t.items():
        for n, k in l:
            if n[:2] in ("an", "or", "no"): idx[x, y, n, k] = len(nodes); nodes.append([n[:3].rstrip("LRT"), None, (x, y, k)])
    def back(p):
        """input port -> (driver, delay in half ticks)"""
        d = 0
        while True:
            if p in inputs: return inputs[p], d
            if p not in drv:
                assert p in open_ok, f"input {p} of {inp[p]} is open"; return None, d
            x, y, n, k, j = out[drv[p]]
            if (x, y, n, k) in idx: return idx[x, y, n, k], d
            i = ports(x, y, n, k)[0][0]; d += 10 if n == "wire" else int(2*lib[n, k][1][0, j][1]); p = i
    for (x, y, n, k), c in idx.items():
        ins = []
        for j, p in enumerate(ports(x, y, n, k)[0]):
            a, d = back(p); ins.append((a, d + int(2*lib[n, k][1][j, 0][1])))
        nodes[c][1] = ins
    return nodes, back, loose

