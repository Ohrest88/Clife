"""runscreen4.py - build and run a circuit with a four-shade screen (screen2 in C)."""
import os, subprocess, tempfile, numpy as np
import c2life, pack, screen4, celllib as cl, tileplace as tp
B = "bgolly"

def writes(d, pins, clocks):
    """(column, lo, hi) of every screen2() call made by the gate list, with its clock"""
    om = d["outmap"]; _, tr = c2life.run(d, pins, clocks); g = lambda st, n: st.get(om.get(n, "0"), 0)
    w = lambda st, n, k: sum(g(st, f"{n}[{i}]") << i for i in range(k))
    return [(f, w(st, "scr_x", 8), w(st, "scr_bits", 32), w(st, "scr_hi", 32)) for f, st in enumerate(tr) if g(st, "scr_new")]

def write_rle(parts, path):
    """parts: integer arrays (n, 2) of live cells"""
    a = np.concatenate(parts); o = np.lexsort((a[:, 0], a[:, 1])); x, y = a[o, 0].astype(np.int64), a[o, 1].astype(np.int64); del a, o
    assert x.min() >= 0 and y.min() >= 0
    new = np.ones(len(x), bool); new[1:] = (y[1:] != y[:-1]) | (x[1:] != x[:-1] + 1)
    s = np.flatnonzero(new); L = np.diff(np.append(s, len(x))); X, Y = x[s], y[s]; w, h = int(x.max())+1, int(y.max())+1
    assert not ((y[1:] == y[:-1]) & (x[1:] == x[:-1])).any(), "two gadgets overlap"
    with open(path, "w") as f:
        f.write(f"#CXRLE Pos=0,0\nx = {w}, y = {h}, rule = B3/S23\n"); py = 0; end = 0; buf = []
        for a, b, l in zip(X.tolist(), Y.tolist(), L.tolist()):
            if b != py: buf.append(f"{b-py}$"); py = b; end = 0
            if a != end: buf.append(f"{a-end}b")
            buf.append(f"{l}o"); end = a + l
            if len(buf) > 60000:
                k = len(buf) // 12 * 12; f.writelines("".join(buf[i:i+12]) + "\n" for i in range(0, k, 12)); buf = buf[k:]
        f.writelines("".join(buf[i:i+12]) + "\n" for i in range(0, len(buf), 12)); f.write("!\n")
    return len(x)

def screen_cells(scr, ox, oy):
    """live cells of the whole screen as arrays"""
    arr = {k: np.array(sorted(v[0]), np.int32).reshape(-1, 2) for k, v in scr.lib.items()}; px = np.array(sorted(scr.px), np.int32); out = []
    for (x, y), l in scr.t.items():
        for g, k in l:
            if g != "wire": out.append(arr[g, k] + np.array([150*(x+ox), 150*(y+oy)], np.int32))
    return out + [px + np.array([150*(X+ox), 150*(Y+oy)], np.int32) for X, Y in scr.at.values()]

def build(d, pins, cols, rows, n=24, seed=1, log=print, multiple=1024, **kw):
    r0 = cols + 6; lib = cl.library(os.environ.get("GATES", ""))
    L = pack.layout(d, pins, multiple=multiple, screen=(cols, rows, r0, 2), seed=seed, log=log, **kw)
    return attach(d, pins, L, cols, rows, n, log, multiple)

def attach(d, pins, L, cols, rows, n=24, log=print, multiple=1024, **kw):
    """put a screen next to a finished layout"""
    r0 = cols + 6; lib = L.lib
    pulse = {int(m[1:]): y for m, y, _ in L.outs if m[0] == "@"}
    scr = screen4.Screen4(lib, cols, rows, L.data, pulse, n=n, x0=L.W + pack.M + 1, y0=r0 - cols - 1, **kw)
    # every pixel on its own. A write pulse leaves one clock after its data, and the data stays for at least three clocks
    wire = {m: L.conn[c, 0][1] for m, _, c in L.outs}; q0, q1 = min(L.ckarr.values()) + pack.CK2Q, max(L.ckarr.values()) + pack.CK2Q
    port = {y: wire[m] for m, y, _ in L.outs}; need = hold = late = 0
    for (q, r, pl), t in scr.pt.items():
        if (r, pl) not in L.data: continue
        d1 = port[L.data[r, pl]] + scr.dt[q, r, pl]; p1 = L.wr[q] + wire[f"@{q}"] + t
        need = max(need, q1 + d1 + 24 - p1); hold = max(hold, (p1 + pack.CK2D + pack.PULSE + 10 - q0 - d1)/2); late = max(late, p1)
    log(f"clock needs: logic {L.need:.0f}, screen {need:.0f}, screen hold {hold:.0f} ticks"); p0 = L.period; L.ring(multiple, max(need, hold) + 40); assert L.period == p0, 'the screen needs a longer clock: raise multiple'
    fill = 5*scr.size/30*1.5 + 150; scr.delay = 1 + int((late + 60 + fill) // L.period)     # clocks until a write is visible
    log("Life: " + L.summary()); log(f"screen: {cols}x{rows}, 4 shades, cell {150*scr.pitch} x {150*scr.pitchy}, {len(L.outs)} wires in; a write is visible after {scr.delay} clock(s)")
    return d, pins, L, scr, lib

def refs(lib, scr):
    """one pixel alone in each shade, for cell-by-cell comparison"""
    R = []; tmp = tempfile.mkdtemp(); m = 1200
    for sh in range(4):
        c = set(scr.px)
        for r in scr.levels[sh]: c |= {(x + scr.inputs[r] - 75, y - 450) for x, y in lib["not", 1][0]}
        tp.write_rle({(x+m, y+m) for x, y in c}, tmp + "/r.rle")
        subprocess.run([B, "-a", "HashLife", "-M", "2000", "-q", "-q", "-i", "60", "-m", "96000", "-o", tmp + "/r.mc", tmp + "/r.rle"], capture_output=True, check=True)
        R.append(region(tp.Macrocell(tmp + "/r.mc"), m, m, scr))
    return R

def region(mc, x, y, scr):
    """picture of a pixel's cells: inside its rings, plus the rings on the right and below"""
    return tp.raster(mc, x - 300, y - 150, x + scr.inner + 300, y + scr.inner + 300)

def go(d, pins, L, scr, lib, clocks, work, keep=None, name="scr", every=100, stop=None, log=print):
    ox, oy = -L.org[0], -L.org[1]; R = refs(lib, scr); C, Rw = scr.cols, scr.rows; om = d["outmap"]; g = lambda st, n: st.get(om.get(n, "0"), 0)
    w = lambda st, n, k: sum(g(st, f"{n}[{i}]") << i for i in range(k)); n = [0, 0, 0]; fb = np.zeros((C, Rw), int); pend = []; os.makedirs(work, exist_ok=True)
    extra = screen_cells(scr, ox, oy)
    def look(mc, q, r):
        X, Y = scr.at[q, r]; z = region(mc, 150*(X+ox), 150*(Y+oy), scr)
        for k in range(4):
            if np.array_equal(z, R[k]): return k
        return -1
    def watch(f, mc, st):
        new = set()
        while pend and pend[0][0] <= f:
            _, x, lo, hi = pend.pop(0)
            if x < C: fb[x] = [(lo >> y & 1) + 2*(hi >> y & 1) for y in range(Rw)]; new.add(x)
        busy = {p[1] for p in pend}                         # columns whose write is still on its way
        full = f % every == every - 1
        for q in (range(C) if full else new):
            if q in busy: continue
            for r in range(Rw):
                n[0] += 1; k = look(mc, q, r)
                if k != fb[q][r]: n[1] += 1; log(f"clock {f}: pixel {(q, r)} is {k}, expected {fb[q][r]}", flush=True)
        if g(st, "scr_new"): pend.append((f + scr.delay, w(st, "scr_x", 8), w(st, "scr_bits", 32), w(st, "scr_hi", 32)))
        if keep: keep(f, fb, mc, bool(new))
    r = pack.run(L, pins, clocks, B, work, quiet=True, extra=extra, watch=watch, name=name, log=log, writer=write_rle)
    log(f"screen: {n[0]:,} pixel checks, cell for cell, {n[1]} wrong"); return r, n
