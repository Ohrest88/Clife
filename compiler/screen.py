"""screen.py - a programmable screen as a separate block.

Interface: one data wire per row, one write pulse per column (screen(x, bits)
in C). Beside every pixel sits a one-bit register; the pulse on column x makes
that column's registers copy the row data and then hold it.

One screen cell, in 150-cell tiles (S = pitch):
   row -1   column pulse branches off, one tile right, and turns down
   row  0   data bus running right, splitting off at tile 4
   rows 1-4 register (rotated: data, pulse and output all run down)
   row  5+  the pixel, entered from the top at tile 4
"""
import pack, pixel, celllib as cl, tileplace as tp
STEP = cl.STEP
class Screen:
    def __init__(s, lib, cols, rows, data, pulse, n=24, x0=0, y0=0):
        """data: {row: port tile row}, pulse: {column: port tile row}; wires arrive eastbound at tile x0"""
        s.cols, s.rows, s.lib = cols, rows, lib; s.px, _, s.size, s.box = pixel.pixel(lib, n=n, pitch=90, half=30, entry="N")
        w = -(-(s.size + 150) // 150); S = s.pitch = w + 5; s.t = {}; nets = [("d", y, r) for y, r in data.items()] + [("w", x, r) for x, r in pulse.items()]
        def put(x, y, g, k):
            l = s.t.setdefault((x, y), []); assert not l or (g == "wire" and l[0][0] == "wire" and l[0][1] % 2 != k % 2 and len(l) == 1), f"clash {(x,y)} {l} {g}"; l.append((g, k))
        def h(xa, xb, y):
            for x in range(xa, xb): put(x, y, "wire", 0)
        def v(ya, yb, x):
            for y in range(min(ya, yb)+1, max(ya, yb)): put(x, y, "wire", 1 if yb > ya else 3)
        ch = x0 + 1 + len(nets) + 1; s.cx = [ch + S*c for c in range(cols)]
        top = y0 + len(pulse) + 3; top += (top + min(list(data.values()) + list(pulse.values()))) % 2 == 0      # bus rows and port rows never coincide
        s.cy = [top + (S+1)//2*2*r for r in range(rows)]
        for k, (kind, i, r) in enumerate(nets):
            c = x0 + 1 + k; tgt = s.cy[i] if kind == "d" else y0 + 0 + 0 + 0 + (len(pulse) - 1 - i)
            if kind == "w": tgt = y0 + i
            h(x0, c, r); down = tgt > r; put(c, r, "turnR" if down else "turnL", 0); v(r, tgt, c); put(c, tgt, "turnL" if down else "turnR", 1 if down else 3)
            if kind == "d":
                h(c+1, s.cx[0], tgt); last = cols - 1
                for q in range(cols):
                    a = s.cx[q]; h(a, a+4, tgt); put(a+4, tgt, "turnR" if q == last else "forkR", 0)
                    if q < last: h(a+5, s.cx[q+1], tgt)
            else:
                a = s.cx[i]; h(c+1, a, tgt); put(a, tgt, "turnR", 0); prev = tgt
                for q in range(rows):
                    b = s.cy[q] - 1; v(prev, b, a); put(a, b, "turnL" if q == rows-1 else "forkL", 1); put(a+1, b, "turnR", 0); prev = b
        s.at = {}
        for q in range(cols):
            for r in range(rows):
                a, b = s.cx[q]+1, s.cy[r]+1; s.at[q, r] = (s.cx[q]+4, s.cy[r]+5)
                if q in pulse:
                    put(a, b-1, "wire", 1)                              # the pulse crosses the data bus
                if q in pulse and r in data:
                    for x, y, g, k in pack.variants()["reg"][2][1][5]: put(a+x, b+y, g, k)
                else: raise ValueError("every column and row must be driven")
        s.extent = (s.cx[-1] + S, s.cy[-1] + S)
        s.check(x0, data, pulse)
    def check(s, x0, data, pulse):
        """follow every wire and compare arrival times"""
        inp = {}
        def ports(x, y, g, k): return ([(x, y, k)], [(x, y, k)], [5.]) if g == "wire" else ([(x+a, y+b, d) for a, b, d in cl.shape(g, k)[2]], [(x+a, y+b, d) for a, b, d in cl.shape(g, k)[3]], None)
        for (x, y), l in s.t.items():
            for g, k in l:
                for j, p in enumerate(ports(x, y, g, k)[0]): inp[p] = (x, y, g, k, j)
        regin = {}
        for (q, r) in s.at:
            a, b = s.cx[q]+1, s.cy[r]+1; regin[a+3, b, 1] = ("d", q, r); regin[a, b, 1] = ("ck", q, r)
        s.delay = {}
        for kind, i, r in [("d", y, r) for y, r in data.items()] + [("w", x, r) for x, r in pulse.items()]:
            st = [((x0, r, 0), 0.)]; got = 0
            while st:
                p, t = st.pop()
                if p in regin:
                    kk, q, rr = regin[p]; assert (kk == "d" and kind == "d" and rr == i) or (kk == "ck" and kind == "w" and q == i), "screen wired wrongly"
                    s.delay[kk, q, rr] = t; got += 1; continue
                x, y, g, k, j = inp[p]; _, o, _ = ports(x, y, g, k)
                for m, (a, b, d) in enumerate(o): st.append(((a+STEP[d][0], b+STEP[d][1], d), t + (5. if g == "wire" else s.lib[g, k][1][j, m][1])))
            assert got == (s.cols if kind == "d" else s.rows), "a pixel is not connected"
        for (q, r) in s.at:                                              # register output must meet the pixel's input
            X, Y = s.at[q, r]; assert (s.cx[q]+4, s.cy[r]+4) in s.t and (X, Y-1) == (s.cx[q]+4, s.cy[r]+4)
        s.tdata = max(v for (k, *_), v in s.delay.items() if k == "d"); s.tpulse = (min(v for (k, *_), v in s.delay.items() if k == "ck"), max(v for (k, *_), v in s.delay.items() if k == "ck"))
    def cells(s, ox, oy):
        """live cells; (ox, oy) = position of tile (0,0) in tiles"""
        out = set()
        for (x, y), l in s.t.items():
            for g, k in l:
                if g != "wire": out |= {(a + 150*(x+ox), b + 150*(y+oy)) for a, b in s.lib[g, k][0]}
        for X, Y in s.at.values(): out |= {(a + 150*(X+ox), b + 150*(Y+oy)) for a, b in s.px}
        return out
