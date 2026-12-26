"""screen4.py - programmable screen with four shades per pixel.

Interface: two data wires per row (lo, hi) and one write pulse per column.
One screen cell, in 150-cell tiles, x to the right of the column's pulse wire:
   row -1     the pulse branches off to both registers (x = 1 and x = 5)
   rows 0, 1  data buses lo and hi, splitting off at x = 4 and x = 8
   rows 2-5   the two registers, side by side
   rows 6-8   lo AND hi, and the three wires lined up at x = 6, 7, 8
   row  9+    the pixel's rings; its corner is at (8, 11)
"""
import pack, pixel4, celllib as cl
STEP = cl.STEP
LEVELS = {0: (), 1: (2,), 2: (0,), 3: (0, 1, 2)}          # shade -> rings lit
class Screen4:
    def __init__(s, lib, cols, rows, data, pulse, n=24, x0=0, y0=0, beam=pixel4.BEAM):
        """data: {(row, plane): port row}, pulse: {column: port row}; all arrive eastbound at tile x0"""
        s.cols, s.rows, s.lib = cols, rows, lib; s.px, s.inner, s.inputs, _ = pixel4.pixel(lib, n=n, pitch=beam); s.levels = LEVELS
        w = -(-s.inner // 150); s.pitch, s.pitchy = 8 + w + 2, 11 + w + 3; s.t = {}; s.size = 150*(w + 4); s.lead = 300
        def put(x, y, g, k):
            l = s.t.setdefault((x, y), []); assert not l or (g == "wire" and l[0][0] == "wire" and l[0][1] % 2 != k % 2 and len(l) == 1), f"clash {(x,y)} {l} {g}"; l.append((g, k))
        def h(xa, xb, y):
            for x in range(xa, xb): put(x, y, "wire", 0)
        def v(ya, yb, x):
            for y in range(min(ya, yb)+1, max(ya, yb)): put(x, y, "wire", 1 if yb > ya else 3)
        # wires with lower ports turn off first, so a port's row is free again where a bus needs it
        nets = sorted([(r, "d", k) for k, r in data.items()] + [(r, "w", c) for c, r in pulse.items()]); K = len(nets)
        s.cx = [x0 + K + 3 + s.pitch*c for c in range(cols)]; top = max(y0 + len(pulse) + 3, min(data.values()) + 2)
        s.cy = [top + s.pitchy*r for r in range(rows)]
        for k, (r, kind, i) in enumerate(nets):
            c = x0 + K - k; tgt = s.cy[i[0]] + i[1] if kind == "d" else y0 + i; down = tgt > r; assert tgt != r and (down == (kind == "d"))
            h(x0, c, r); put(c, r, "turnR" if down else "turnL", 0); v(r, tgt, c); put(c, tgt, "turnL" if down else "turnR", 1 if down else 3)
            if kind == "d":
                q0 = 4 + 4*i[1]; h(c+1, s.cx[0], tgt)
                for q in range(cols):
                    a = s.cx[q]; last = q == cols-1; h(a, a+q0, tgt); put(a+q0, tgt, "turnR" if last else "forkR", 0)
                    if not last: h(a+q0+1, s.cx[q+1], tgt)
                    if i[1] == 0: put(a+4, tgt+1, "wire", 1)                 # lo passes the hi bus
            else:
                a = s.cx[i]; h(c+1, a, tgt); put(a, tgt, "turnR", 0); prev = tgt
                for q in range(rows):
                    b = s.cy[q] - 1; v(prev, b, a); put(a, b, "turnL" if q == rows-1 else "forkL", 1); prev = b
                    put(a+1, b, "forkR", 0); h(a+2, a+5, b); put(a+5, b, "turnR", 0)
                    for x in (1, 5): put(a+x, b+1, "wire", 1); put(a+x, b+2, "wire", 1)
        reg = pack.variants()["reg"][2][1][5]; s.at = {}
        for q in range(cols):
            for r in range(rows):
                a, b = s.cx[q], s.cy[r]; s.at[q, r] = (a+8, b+11)
                for m in (1, 5):
                    for x, y, g, k in reg: put(a+m+x, b+2+y, g, k)
                put(a+4, b+6, "wire", 1); put(a+4, b+7, "forkL", 1); h(a+5, a+7, b+7); put(a+7, b+7, "andL", 1)
                put(a+8, b+6, "forkR", 1); put(a+7, b+6, "turnL", 2); put(a+8, b+7, "wire", 1); put(a+8, b+8, "wire", 1); put(a+7, b+8, "wire", 1)
                put(a+4, b+8, "turnL", 1); put(a+5, b+8, "wire", 0); put(a+6, b+8, "turnR", 0)
        s.extent = (s.cx[-1] + s.pitch, s.cy[-1] + s.pitchy); s.check(x0, data, pulse)
    def check(s, x0, data, pulse):
        """follow every wire from the interface to the registers, and from the registers to the rings"""
        inp = {}
        def ports(x, y, g, k):
            if g == "wire": return [(x, y, k)], [(x, y, k)]
            _, _, i, o = cl.shape(g, k); return [(x+a, y+b, d) for a, b, d in i], [(x+a, y+b, d) for a, b, d in o]
        for (x, y), l in s.t.items():
            for g, k in l:
                for j, p in enumerate(ports(x, y, g, k)[0]): assert p not in inp; inp[p] = (x, y, g, k, j)
        ends = {}
        for (q, r) in s.at:
            a, b = s.cx[q], s.cy[r]
            for pl in (0, 1): ends[a+4+4*pl, b+2, 1] = ("d", pl, q, r); ends[a+1+4*pl, b+2, 1] = ("ck", pl, q, r)
            for j, x in ((2, 6), (1, 7), (0, 8)): ends[a+x, b+9, 1] = ("ring", j, q, r)
        def follow(p, stop=("and",)):
            out, st = [], [(p, 0.)]
            while st:
                p, t = st.pop()
                if p in ends: out.append((ends[p], t)); continue
                x, y, g, k, j = inp[p]; o = ports(x, y, g, k)[1]
                if g == "andL": out.append((("and", x, y), t))
                else:
                    for m, (a, b, d) in enumerate(o): st.append(((a+STEP[d][0], b+STEP[d][1], d), t + (5. if g == "wire" else s.lib[g, k][1][j, m][1])))
            return out
        s.dt, s.pt = {}, {}                     # travel time from the interface to (column, row, plane): data, pulse
        for (r, pl), port in data.items():
            f = follow((x0, port, 0)); assert sorted(e for e, _ in f) == sorted(("d", pl, q, r) for q in range(s.cols)), "data wire goes wrong"; s.dt.update({(q, r, pl): t for (_, _, q, _), t in f})
        for q, port in pulse.items():
            f = follow((x0, port, 0)); assert sorted(e for e, _ in f) == sorted(("ck", pl, q, r) for r in range(s.rows) for pl in (0, 1)), "pulse wire goes wrong"; s.pt.update({(q, r, pl): t for (_, pl, _, r), t in f})
        assert sorted(pulse) == list(range(s.cols)), "a column has no write pulse"
        for (q, r) in s.at:
            a, b = s.cx[q], s.cy[r]; g = ("and", a+7, b+7)
            assert sorted(e for e, _ in follow((a+4, b+6, 1))) == sorted([("ring", 2, q, r), g]) and sorted(e for e, _ in follow((a+8, b+6, 1))) == sorted([("ring", 0, q, r), g])
            assert [e for e, _ in follow((a+7, b+8, 1))] == [("ring", 1, q, r)]
        assert set(s.dt) <= set(s.pt)      # a data wire that never changes is left out: its pixels stay dark
    def cells(s, ox, oy):
        """live cells; (ox, oy) = position of tile (0,0) in tiles"""
        out = set()
        for (x, y), l in s.t.items():
            for g, k in l:
                if g != "wire": out |= {(a + 150*(x+ox), b + 150*(y+oy)) for a, b in s.lib[g, k][0]}
        for X, Y in s.at.values(): out |= {(a + 150*(X+ox), b + 150*(Y+oy)) for a, b in s.px}
        return out
