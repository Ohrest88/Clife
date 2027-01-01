"""screen.py - a screen on which every dot can be written by itself, in four steps of brightness.

A dot is a window with 31 upright beams (streams of ships) that run down through empty space, in three groups. Black: no beam.
Then the first group, the first two, or all three. So a brighter dot has more living cells, and every Life program shows it.
The three bits are kept in three registers in the dot's upper edge. Connections: one wire per row (row select), three data wires,
one write pulse per column. A dot listens when its row wire is on and the pulse of its column passes."""
import celllib as cl
from place import REG
STEP = cl.STEP
class Screen:
    PX, PY = 110, 122                                                     # tiles per dot
    BEAMS = {0: [i for i in range(31) if i % 10 in (0, 1)], 1: [i for i in range(31) if i % 10 in (2, 3, 4)], 2: [i for i in range(31) if i % 10 > 4]}
    REGX = {0: 6, 1: 13, 2: 20}                                           # where the register of each group stands
    BUS = {0: 12, 1: 13, 2: 14}                                           # the row on which it is handed to its beams
    beam = staticmethod(lambda i: 16 + 3*i)
    def __init__(s, lib, cols, rows, x0, top, row, data, pulse):
        """row[j], data[b], pulse[c]: the tile rows on which these wires arrive (eastbound) at column x0. top: first row of the screen"""
        s.lib, s.cols, s.rows = lib, cols, rows; s.t = {}; n = rows + 4 + cols; X0 = x0 + n + 8; s.cx = [X0 + s.PX*c for c in range(cols)]; s.cy = [top + s.PY*r for r in range(rows)]
        if cols*rows > 500: import tilestore; s.t = tilestore.Tiles(x0, top-4-cols, n + 9 + s.PX*cols, s.PY*rows + 5 + cols)
        def put(x, y, g, k):
            if not isinstance(s.t, dict): s.t.add(x, y, g, k); return
            l = s.t.setdefault((x, y), []); assert not l or (g == "wire" and len(l) == 1 and l[0][0] == "wire" and l[0][1] % 2 != k % 2), f"clash {(x, y)} {l} {g}{k}"; l.append((g, k))
        def h(xa, xb, y, k=0):
            for x in range(xa, xb): put(x, y, "wire", k)
        def v(ya, yb, x):                                     # strictly between the two rows
            for y in range(min(ya, yb)+1, max(ya, yb)): put(x, y, "wire", 1 if yb > ya else 3)
        def lead(c, r, tgt):                                  # from the port to row tgt, in column c of the space between circuit and screen
            h(x0, c, r); down = tgt > r; assert tgt != r; put(c, r, "turnR" if down else "turnL", 0); v(r, tgt, c); return down
        c = x0 + 1
        for j in range(rows): d = lead(c, row[j], s.cy[j]); put(c, s.cy[j], "turnL" if d else "turnR", 1 if d else 3); h(c+1, X0, s.cy[j]); c += 1
        for q in range(cols): t = top - 3 - q; lead(c, pulse[q], t); put(c, t, "turnR", 3); h(c+1, s.cx[q], t); put(s.cx[q], t, "turnR", 0); v(t, top, s.cx[q]); c += 1
        for b in range(len(data)):                                    # the data wires come in in the middle and go up and down
            r = data[b]; up = [y for y in s.cy if y + 2 + b < r]; dn = [y for y in s.cy if y + 2 + b > r]; assert len(up) + len(dn) == rows
            h(x0, c, r); put(c, r, "forkL", 0); put(c+1, r, "turnR", 0); prev = r
            for y in reversed(up): t = y + 2 + b; v(prev, t, c); put(c, t, "turnR" if y == up[0] else "forkR", 3); h(c+1, X0, t); prev = t
            prev = r
            for y in dn: t = y + 2 + b; v(prev, t, c+1); put(c+1, t, "turnL" if y == dn[-1] else "forkL", 1); h(c+2, X0, t); prev = t
            c += 2
        assert c < X0
        for q in range(cols):
            for r in range(rows): s.pixel(put, h, v, s.cx[q], s.cy[r], q == cols-1, r == rows-1)
    def pixel(s, put, h, v, X, Y, lastx, lasty):
        P = lambda x, y, g, k: put(X+x, Y+y, g, k); H = lambda a, b, y, k=0: h(X+a, X+b, Y+y, k); V = lambda a, b, x: v(Y+a, Y+b, X+x); end = s.PX
        P(0, 0, "wire", 1); P(0, 1, "turnL" if lasty else "forkL", 1)
        if not lasty: V(1, s.PY, 0)
        H(0, 2, 0); P(2, 0, "turnR" if lastx else "forkR", 0)                     # row select: joins the pulse
        if not lastx: H(3, end, 0)
        P(1, 1, "wire", 0); P(2, 1, "andR", 0); x = 3; order = sorted(s.REGX.items(), key=lambda z: z[1])
        for b, R in order:                                                         # the pulse goes to all four registers
            last = R == order[-1][1]; H(x, R-2, 1); P(R-2, 1, "turnR" if last else "forkR", 0); V(1, 10, R-2); P(R-2, 10, "turnL", 1); P(R-1, 10, "wire", 0); x = R-1
            H(0, R-1, 2+b); P(R-1, 2+b, "turnR" if lastx else "forkR", 0); V(2+b, 7, R-1); P(R-1, 7, "turnL", 1)
            if not lastx: H(R, end, 2+b)
            for (i, j), (g, k) in REG.items(): P(R+i, 7+j, g, k)
            y = s.BUS[b]; q = R+4; P(q, 7, "turnR", 0); V(7, y, q); B = [s.beam(i) for i in s.BEAMS[b]]
            P(q, y, "turnL", 1); a = q+1                                               # one splitter per beam
            for z in B: H(a, z, y); P(z, y, "turnR" if z == B[-1] else "forkR", 0); a = z+1
            for z in B: V(y, s.PY-1, z); P(z, s.PY-1, "stop", 1)
    def follow(s):
        """travel time from the ports to every register: {(kind, number): {(column, row, bit): ticks}}, found by walking through the tiles"""
        def ports(x, y, g, k):
            if g == "wire": return [(x, y, k)], [(x, y, k)]
            _, _, i, o = cl.shape(g, k); return [(x+a, y+b, d) for a, b, d in i], [(x+a, y+b, d) for a, b, d in o]
        near = sorted(((a, b) for a in range(5) for b in range(5)), key=sum)
        def inp(p):
            """the piece that a wire enters here"""
            x, y, d = p
            for a, b in near:
                for g, k in s.t.get((x-a, y-b), ()):
                    if g == "wire" and (a or b or k != d): continue
                    i = ports(x-a, y-b, g, k)[0]
                    if p in i: return x-a, y-b, g, k, i.index(p)
            raise KeyError(p)
        end = {}; both = {}
        for q in range(s.cols):
            for r in range(s.rows):
                X, Y = s.cx[q], s.cy[r]; both[X+2, Y+1] = (q, r)
                for b, R in s.REGX.items(): end[X+R, Y+7, 0] = ("d", q, r, b); end[X+R, Y+10, 0] = ("ck", q, r, b)
        def walk(p):
            out, st = [], [(p, 0.)]
            while st:
                p, t = st.pop()
                if p in end: out.append((end[p], t)); continue
                x, y, g, k, j = inp(p); o = ports(x, y, g, k)[1]
                if (x, y) in both and g == "andR": out.append((("and", j, *both[x, y]), t)); continue
                assert g[:2] in ("wi", "tu", "fo", "st"), (x, y, g)
                for m, (a, b, d) in enumerate(o): st.append(((a+STEP[d][0], b+STEP[d][1], d), t + (5. if g == "wire" else s.lib[g, k][1][j, m][1])))
            return out
        return walk
