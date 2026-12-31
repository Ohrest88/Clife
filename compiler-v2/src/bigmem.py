"""bigmem.py - one large loop memory: 2**A words of 32 bits, one loop of 2**A ticks per bit, 4 byte lanes with their own write switch.
Built like loopmem.py, but it does not start by itself: it gets one clock pulse (ck) per access, long after the address is still.
One ship is made of the pulse; it takes a way that is 2**k ticks longer for every address bit k, and then runs down past all loops."""
import loopmem as lm, celllib as cl
from loopmem import Grid, snake, lay_snake, extras, START
class BigMem(lm.LoopMem):
    def __init__(s, lib, abits=18, lanes=4, bits=8, H=90, pitch=76, pad=(90, 0, 14)):
        g = s.g = Grid(lib); s.A, s.N, s.period = abits, 2**abits, 2**abits; s.inp, s.outp = {}, {}; P = g.put; top = -(abits + 3); p = pitch
        if abits > 18: import tilestore; P(0, 0, "wire", 0); s.g.t = tilestore.Tiles(-4, top-2, 90 + 2**abits//3//min(H, pitch-5), max(lanes*(bits*pitch + 31), H) + H + 60 - top)
        s.inp["ck"] = (0, 0, 0); P(0, 0, "forkR", 0); P(1, 0, "forkR", 0)
        P(1, 1, "forkL", 1); P(1, 2, "stop", 1); P(2, 1, "not", 0); g.run(3, 1, 0, 3); P(6, 1, "turnL", 0); g.run(2, 0, 0, 4, 14); P(6, 0, "andL", 0); g.run(7, 0, 0, 2); x = 9
        s.addr_x = []
        for k in range(abits): x = s.stage(x, k, 2**k, H, top + k)
        s.muxend = x; s.top = top
        for k, a in enumerate(s.addr_x): g.run(0, top+k, 0, a); P(a, top+k, "turnR", 0); g.run(a, top+k+1, 1, -2-top-k); s.inp[f"a{k}"] = (0, top+k, 0)
        xW, xP, xN = 3, 10, 18; c0 = xN + 2; at = {0: 9, xP: 6, xW: 4, xN: 0}; s.cells = []; s.right = 0
        R = max(y for _, y in g.t) + 2; P(x, 0, "turnR", 0); g.run(x, 1, 1, R-1); P(x, R, "turnR", 1); g.run(x-1, R, 2, x-1-xP); clear = 1
        for lane in range(lanes):
            R1 = R + 27                                         # the ship comes from the right on row R; three rails go down: P (read), W (write), N (NOT W)
            P(xP, R, "forkL", 2); P(xP, R+2, "wire", 1); g.run(xP-1, R, 2, xP-xW-1, pad[1]); P(xW, R, "forkL", 2); P(xW-1, R, "stop", 2)
            g.run(0, R+1, 0, xW); s.inp[f"we{lane}"] = (0, R+1, 0); P(xW, R+1, "andL", 1); P(xW, R+2, "forkL", 1)
            g.run(xW+1, R+2, 0, xN-xW-2, pad[2]); P(xN-1, R+2, "not", 0); P(xN, R+2, "turnR", 0)
            g.run(xP, R+1, 1, 1); g.run(xP, R+3, 1, R1-R-3, pad[0]); g.run(xW, R+3, 1, R1-R-3); g.run(xN, R+3, 1, R1-R-3)
            if lane == 0: g.run(0, clear, 1, R1-1-clear); P(0, R1-1, "not", 1)
            else: g.run(0, clear, 1, R1-clear)
            for i in range(bits):
                Y = R1 + p*i; n = lane*bits + i; last = i == bits-1; Q = lambda x, y, n, k: P(c0+x, Y+y, n, k)
                for rail, row in at.items():
                    for y in range(p): P(rail, Y+y, "forkL" if y == row else "wire", 1)
                    if last and (rail in (xW, xN) or lane == lanes-1): P(rail, Y+p, "stop", 1)
                def tap(rail, row, to): g.run(rail+1, Y+row, 0, c0+to-rail-1)
                Q(0, 1, "turnL", 2); Q(0, 2, "turnL", 1); Q(1, 2, "forkR", 0); Q(2, 2, "wire", 0); Q(3, 2, "andR", 0); Q(4, 2, "wire", 0); Q(5, 2, "or", 0)
                tap(xN, 0, 3); Q(3, 0, "turnR", 0); Q(3, 1, "wire", 1)
                tap(xW, 4, 3); Q(3, 4, "andL", 0); Q(4, 4, "wire", 0); Q(5, 4, "turnL", 0); Q(5, 3, "wire", 3)
                g.run(0, Y+5, 0, c0+3); Q(3, 5, "turnL", 0); s.inp[f"d{n}"] = (0, Y+5, 0)
                tap(xP, 6, 1); g.run(c0+1, Y+3, 1, 3); Q(1, 6, "andR", 0)
                xs = c0 + 28; known = 5.5+5.5+5+5+5+5+7; back = lambda m: 5*(xs - c0 - 6) + 5.5-5 + 0.5 + 5.5 + 5*(xs + 2*m - 2 - c0) - 0.5 + 2
                m, hs, r = snake(s.N - known, p-5, lambda m: -back(m))
                if int(r) // 2 % 2: m, hs, r = snake(s.N - known, p-5, lambda m: -back(m), m+1)     # 2 or 6 ticks left would need a gate as a filler: one more bend instead
                assert int(r) // 2 % 2 == 0
                g.run(c0+6, Y+2, 0, xs-c0-6); xb = lay_snake(g, xs, Y+2, m, hs, r); g.t[xs, Y+2] = [("turnR", 0)]; g.t[xb, Y+2] = [("or", 3)]; s.inp[f"tape{n}"] = (xb, Y+2, 2)
                P(xb, Y+1, "turnL", 3); g.run(xb-1, Y+1, 2, xb-1-c0); s.right = xb; x = c0 + 2
                for D, w in ((1, 3), (2, 2), (4, 2), (8, 1), (16, 2)):
                    e = D - 10; odd = e % 2; e -= odd; xo = x + w + 1
                    P(x, Y+6, "forkR", 0); g.run(x+1, Y+6, 0, w, max(0, -e)); P(xo, Y+6, "or", 0); g.run(x+1, Y+7, 0, w, max(0, e)); P(xo, Y+7, "turnL", 0)
                    if odd: P(x, Y+7, "forkL", 1); P(x, Y+8, "stop", 1)
                    else: P(x, Y+7, "turnL", 1)
                    x = xo + 1
                P(x, Y+6, "or", 0); P(x+1, Y+6, "forkR", 0); P(x+1, Y+7, "turnR", 1); P(x, Y+7, "andL", 3)
                tap(0, 9, x-c0); P(x, Y+9, "turnL", 0); P(x, Y+8, "wire", 3)
                P(x+2, Y+6, "turnR", 0); g.run(x+2, Y+7, 1, 3); P(x+2, Y+10, "turnR", 1); g.run(x+1, Y+10, 2, x+2); s.outp[f"q{n}"] = (0, Y+10, 2)
                s.cells.append((c0+5, Y+2))
            if lane < lanes-1:                                  # on to the next group: down, a little to the right, and in from the right again
                y = Y + p; R = y + 4; clear = y; g.run(xP, y, 1, 1); P(xP, y+1, "turnL", 1); g.run(xP+1, y+1, 0, 2); P(xP+3, y+1, "turnR", 0); g.run(xP+3, y+2, 1, 2); P(xP+3, R, "turnR", 1); g.run(xP+2, R, 2, 2)
        for k, (a, b, d) in list(s.inp.items()):
            if k[:4] != "tape": g.run(-2, b, 0, 2); s.inp[k] = (-2, b, 0)
        for k, (a, b, d) in list(s.outp.items()): g.run(-1, b, 2, 2); s.outp[k] = (-2, b, 2)
    def check(s, lib):
        """does every bit get read and written at the same place of its loop? Returns, for each bit, when address 0 passes, and the slowest answer"""
        pins = {v: k for k, v in s.inp.items()}; n, back, _ = (lm.netlist if isinstance(s.g.t, dict) else lm.netlist_big)(s.g.t, lib, pins, s.g.open); at = {q[:2]: i for i, (_, _, q) in enumerate(n)}; memo = {}
        def first(a):
            """when the ship arrives for address 0 (half ticks after ck); the second input of each switch is an address or an enable"""
            if a == "ck": return 0
            if isinstance(a, str) or a is None: return None
            if a not in memo:
                memo[a] = None; k, ins, q = n[a]; l = [first(b) + d for b, d in ins if first(b) is not None]
                memo[a] = None if not l else l[0] if len(l) == 1 else min(l) if k == "or" else max(l) if False else l[0]
            return memo[a]
        def way(a, d=0, seen=0):
            """along the first input that leads to ck"""
            while a != "ck":
                if isinstance(a, str) or a is None or seen > 4000: return None
                k, ins, q = n[a]; best = [z for z in ins if z[0] is not None and not (isinstance(z[0], str) and z[0] != "ck")]
                if not best: return None
                a, e = best[0]; d += e; seen += 1
            return d
        res = []
        for i, (x, y) in enumerate(s.cells):
            rd, keep, wr, o = at[x-4, y+4], at[x-2, y], at[x-2, y+2], at[x, y]; tp = at[s.inp[f"tape{i}"][:2]]
            def inp(a, want):
                """the way from gate `want` to an input of gate a, through ORs that are only there to wait"""
                for b, d in n[a][1]:
                    while b != want and isinstance(b, int) and sum(z[0] is not None for z in n[b][1]) == 1: b, e = next(z for z in n[b][1] if z[0] is not None); d += e
                    if b == want: return d
            P_ = [(b, d) for b, d in n[rd][1] if way(b, d) is not None and not (b == tp)][0]; W_ = [(b, d) for b, d in n[wr][1] if b != f"d{i}"][0]; N_ = [(b, d) for b, d in n[keep][1] if b != tp][0]
            tP = way(P_[0], P_[1]); tW = way(W_[0], W_[1]); tN = way(N_[0], N_[1])
            loop = inp(o, keep) + inp(tp, o) + inp(keep, tp); assert loop == 2*s.N, (i, loop)
            # the bit let in at the OR at tW + .. is seen by the read gate one way round later
            seen = tW + inp(o, wr) + inp(tp, o) + inp(rd, tp); hole = tN + inp(o, keep); assert hole == tW + inp(o, wr), (i, "hole and new bit do not fit", hole, tW + inp(o, wr))
            s.w_or = getattr(s, "w_or", [])[:i] + [tW + inp(o, wr)]; s.t_or = getattr(s, "t_or", [])[:i] + [next(d for b, d in n[tp][1] if b == f"tape{i}") + inp(keep, tp) + inp(o, keep)]
            assert (seen - tP) % (2*s.N) == 0, (i, "read and write at different places", (seen - tP) % (2*s.N)); res.append(tP)
        return res, n, at
