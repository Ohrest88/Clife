"""spread.py - room for the wires of a large circuit. The gates were placed close together. After a first rough wiring it is known how many
wires go through every row and column of gates; crowded ones get more room and empty ones less, and then the real wiring begins."""
import numpy as np
M = 3
def used(prob, state):
    """for both directions: is there a wire or a gate? From the wiring problem and the wires that pnr stored"""
    f = open(prob); W, H, P, *_, nt = f.readline().split(); W, H, P, nt = int(W), int(H), int(P), int(nt); T = []
    for _ in range(nt):
        nv = int(f.readline().split()[-1]); T.append([(lambda q: (int(q[0]), int(q[1]), q[2]))(f.readline().split()) for _ in range(nv)])
    nc, nn = map(int, f.readline().split()); XW, XH = W + 2*M, H + 2*M; use = np.zeros((2, XH*XW), np.int16); B = np.zeros((2, XH, XW), np.int8)
    for _ in range(nc):
        q = f.readline().split(); x, y = int(q[2]) + M, int(q[3]) + M; w, h, m = T[int(q[0])][int(q[4])]; a = np.array([int(z) for z in m], np.int8).reshape(h, w); B[0, y:y+h, x:x+w] |= a & 1; B[1, y:y+h, x:x+w] |= a >> 1
    b = np.memmap(state, np.uint8, "r"); at = 12; n = int(b[at:at+4].view(np.int32)[0]); assert n == nn, (n, nn); at += 4 + 8*XW*XH; buf = []; size = 0
    def flush():
        a = np.concatenate(buf).reshape(-1, 2); buf.clear(); t, d, one = a[:, 0]//4, a[:, 0] % 4, a[:, 1] == 1
        for l in (0, 1): np.add.at(use[l], t[one & (d % 2 == l)], 1); np.add.at(use[l], t[~one], 1)
    for _ in range(nn):
        k = int(np.frombuffer(b[at:at+4], np.int32)[0]); at += 4; buf.append(np.frombuffer(b[at:at+8*k], np.int32)); at += 8*k; size += k; q = int(np.frombuffer(b[at:at+4], np.int32)[0]); at += 4 + 8*q
        if size > 3e6: flush(); size = 0
    if buf: flush()
    return use.reshape(2, XH, XW) + B
def lines(u, cuts):
    """u[along, across]: how many tracks every strip between two cuts needs, where it is most crowded"""
    S = np.cumsum(np.pad(u[M:-M, M:-M], ((0, 0), (1, 0))).astype(np.int32), 1); win = 60
    return np.array([np.percentile(np.convolve((S[:, e] - S[:, a]).astype(float), np.ones(win)/win, "valid")[::10], 97) for a, e in zip(cuts, cuts[1:])])
def cuts(prob, state, old, side, target=.65, lo=13, hi=60, soft=.5):
    """old: [cuts of the columns, cuts of the rows] of the rough wiring. Returns new ones that add up to `side`, and how full the fullest was"""
    u = used(prob, state); n = [lines(u[1], old[0]), lines(u[0].T, old[1])]; load = [float((a / np.diff(c)).max()) for a, c in zip(n, old)]; res = []
    for a in n:
        w = np.clip(np.ceil(a / target), lo, hi).astype(float)
        w = (w / w.mean()) ** soft                                                                  # not all the way: wide strips make the ways longer
        for _ in range(50): w = np.maximum(w * side / w.sum(), lo)                                  # to the right sum, but nothing gets too narrow
        q = np.maximum(np.floor(w).astype(int), lo); r = side - q.sum()
        if r > 0: q[np.argsort(q - w)[:r % len(q)]] += 1; q += r // len(q)
        while r < 0: i = int(np.argmax(q)); q[i] -= 1; r += 1
        assert q.sum() == side; res.append([0] + np.cumsum(q).tolist())
    return res, load
