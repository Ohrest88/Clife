"""flick.py - how much do the wires of a layout flicker, and where would filters help? (front end of flick.cpp)"""
import os, subprocess, sys, c2life, pack
HERE = os.path.dirname(os.path.abspath(__file__))
def trace(L, pins, clocks):
    d = L.d; I = dict(d["ins"]); st = {n: 0 for n in d["regs"]}; out = []
    for _ in range(clocks):
        out.append(st); v = {"0": 0, "1": 1, "x": 0, **{I[n]: x for n, x in {**{p: pins[p] for p in d["pins"]}, **st}.items()}}
        c2life.bitsim(d["gates"], v, 1); st = {n[:-1]: v[b] for n, b in d["outs"]}
    return out
def choose(L, pins, clocks=150, skip=20, lam=500, limit=8000, phases=3, margin=250):
    """-> (report, [phase times], {net: (phase number, [(cell, pin) it feeds])})"""
    sts = trace(L, pins, clocks + skip)[skip:]; drv = {n: c for c, (_, _, o) in enumerate(L.cells) for n in o}; order, seen = [], set()
    kind = {"and": 0, "or": 1, "not": 2, "ha": 3, "pad": 4, "src": 5, "filt": 6}
    for c0, (t, _, _) in enumerate(L.cells):
        st = [(c0, 0)]
        while st:
            c, j = st.pop(); t, i, o = L.cells[c]
            if t not in kind or (j == 0 and c in seen): continue
            seen.add(c)
            if j < (1 if t == "filt" else len(i)): st.append((c, j+1)); st.append((drv[i[j]], 0)) if i[j] >= 0 else None
            else: order.append(c)
    wl = {}
    for (c, p), (n, w) in L.conn.items(): wl[n] = wl.get(n, 0) + w
    regs = [(n, c) for n, c in L.regcell.items()]; lines = [f"{L.nn} {len(order)} {len(regs)} {len(sts)}"]
    for c in order:
        t, i, o = L.cells[c]; i = i[:1] if t == "filt" else i; lines.append(f"{kind[t]} {len(i)} {len(o)} " + " ".join(f"{n} {L.conn[c, p][1]}" for p, n in enumerate(i)) + (f" {L.farr[c]}" if t == "filt" else "") + " " + " ".join(map(str, o)))
    lines.append(" ".join(str(wl.get(n, 0)) for n in range(L.nn))); lines += [f"{L.cells[c][2][0]} {L.ckarr[c]}" for _, c in regs]
    lines += [" ".join(str(s[n]) for n, _ in regs) for s in sts]
    ends = [(L.cells[c][1][0], L.conn[c, 0][1] - L.ckarr[c] - pack.CK2D) for _, c in regs if L.cells[c][1][0] >= 0]
    ends += [(L.cells[c][1][0], L.conn[c, 0][1] - L.wr[q]) for q, c in L.gate.items()]; lines.append(str(len(ends))); lines += [f"{n} {w}" for n, w in ends]
    r = subprocess.run([os.path.join(HERE, "flick"), str(lam), str(limit), str(phases), str(margin)], input="\n".join(lines), capture_output=True, text=True, check=True).stdout
    P, F, rep = [], {}, []
    for l in r.splitlines():
        if l[0] == "P": P = list(map(float, l.split()[1:]))
        elif l.startswith("F "): q = list(map(int, l.split()[1:])); F[q[0]] = (q[1], [(order[a], b) for a, b in zip(q[2::2], q[3::2])])
        else: rep.append(l)
    used = sorted({j for j, _ in F.values()}); F = {n: (used.index(j) + 1, q) for n, (j, q) in F.items()}; P = [P[j-1] for j in used]   # a phase may have lost all its filters
    return rep, P, F
if __name__ == "__main__":
    import pickle, time
    for f in sys.argv[2:]:
        d, pins, L, scr, lib = pickle.load(open(f, "rb")); t = time.time(); rep, P, F = choose(L, pins, limit=float(sys.argv[1])); print(f, *rep, P, f"{time.time()-t:.0f} s", sep="\n   ", flush=True)
