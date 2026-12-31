"""the tiles of a big block, 2 bytes per tile instead of 300; used like a dict (x, y) -> [(gadget, direction), ...]"""
import numpy as np
class Tiles:
    def __init__(s, x0, y0, w, h): s.x0, s.y0, s.w, s.h = x0, y0, w, h; s.a = np.zeros((2, h, w), np.uint8); s.no = {}; s.names = [None]; s.n = 0
    def code(s, z):
        if z not in s.no: s.no[z] = len(s.names); s.names.append(z); assert len(s.names) < 256
        return s.no[z]
    def __contains__(s, q): x, y = q[0]-s.x0, q[1]-s.y0; return 0 <= x < s.w and 0 <= y < s.h and s.a[0, y, x] > 0
    def __getitem__(s, q):
        x, y = q[0]-s.x0, q[1]-s.y0
        if not (0 <= x < s.w and 0 <= y < s.h) or not s.a[0, y, x]: raise KeyError(q)
        a, b = int(s.a[0, y, x]), int(s.a[1, y, x]); return [s.names[a], s.names[b]] if b else [s.names[a]]
    def get(s, q, e=None): return s[q] if q in s else e
    def __setitem__(s, q, l):
        x, y = q[0]-s.x0, q[1]-s.y0; assert 0 <= x < s.w and 0 <= y < s.h, ("outside", q); s.n += not s.a[0, y, x]; s.a[0, y, x] = s.code(l[0]); s.a[1, y, x] = s.code(l[1]) if len(l) > 1 else 0
    def add(s, x, y, g, k):
        x -= s.x0; y -= s.y0; assert 0 <= x < s.w and 0 <= y < s.h, ("outside", x+s.x0, y+s.y0); a = int(s.a[0, y, x])
        if not a: s.a[0, y, x] = s.code((g, k)); s.n += 1; return
        l = s.names[a]; assert g == "wire" and not s.a[1, y, x] and l[0] == "wire" and l[1] % 2 != k % 2, f"clash {(x+s.x0, y+s.y0)} {l} {g}{k}"; s.a[1, y, x] = s.code((g, k))
    def __len__(s): return s.n
    def box(s): ys, xs = np.nonzero(s.a[0].any(1))[0], np.nonzero(s.a[0].any(0))[0]; return int(xs[0])+s.x0, int(ys[0])+s.y0, int(xs[-1])+s.x0, int(ys[-1])+s.y0
    def items(s, wires=True):
        m = s.a[0] > 0
        if not wires: m = np.array([z is not None and z[0] != "wire" for z in s.names] + [False]*(256-len(s.names)))[s.a[0]]
        for y in range(s.h):
            for x in np.nonzero(m[y])[0].tolist(): q = (x+s.x0, y+s.y0); yield q, s[q]
    def __iter__(s):
        for q, _ in s.items(): yield q
    def __delitem__(s, q): x, y = q[0]-s.x0, q[1]-s.y0; assert s.a[0, y, x]; s.a[:, y, x] = 0; s.n -= 1
    def setdefault(s, q, l): raise TypeError("use add")
