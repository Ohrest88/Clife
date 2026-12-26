#!/usr/bin/env python3
"""c2mc.py - one command from a C program with a four-shade screen to a fast Game of Life pattern.

    python3 c2mc.py prog.c --screen 32x32 -o prog.mc --gates game-of-life/gates --bgolly path/to/bgolly

1. C -> logic and registers, checked against gcc.     3. Find where wires flicker and put filters there (flick.cpp).
2. A first layout, to learn the real wire delays.      4. The final layout, checked, written as an .mc file.
"""
import argparse, os, pickle, subprocess, sys, time
import numpy as np
ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("src"); ap.add_argument("--top", default="main_"); ap.add_argument("--screen", required=True, help="columns x rows, at most 32 rows")
ap.add_argument("-o", "--out"); ap.add_argument("--gates", required=True); ap.add_argument("--bgolly", required=True); ap.add_argument("--work", default="work")
ap.add_argument("--clocks", type=int, default=3000, help="clocks to compare with gcc"); ap.add_argument("--seed", type=int, default=1)
ap.add_argument("--no-filters", action="store_true"); a = ap.parse_args(); os.environ["GATES"] = a.gates
import c2life, flick, hint, pack, runscreen4 as rs
rs.B = a.bgolly; C, R = map(int, a.screen.split("x")); os.makedirs(a.work, exist_ok=True); t0 = time.time(); out = a.out or os.path.splitext(os.path.basename(a.src))[0] + ".mc"
say = lambda *x: print(f"[{time.time()-t0:4.0f} s]", *x, flush=True); quiet = lambda *x, **k: None
detail = open(os.path.join(a.work, "layout.log"), "w"); log = lambda *x, **k: print(*x, file=detail, flush=True)

d = c2life.build(a.src, a.top, 1, 8, a.work, log=quiet); pins = c2life.pinvals(d, {}, 0); say(f"logic: {len(d['gates'])} gates, {len(d['regs'])} registers")
w = rs.writes(d, pins, a.clocks); n = 3*len(w); want = c2life.native(a.src, a.top, [], 0, n, a.work); assert n and [v for q in w for v in q[1:]] == want, "the circuit and gcc disagree"
say(f"the first {len(w)} columns drawn are the same as with gcc")
# frame length: the first column may come a little earlier or later in each frame, but on average the frames must keep in step
first = [q[0] for q in w if q[1] == 0]; frame = None
if len(first) > 2:
    f = round((first[-1] - first[0]) / (len(first) - 1)); off = [x - f*k for k, x in enumerate(first)]
    if max(off) - min(off) < f/4: frame = f

def attempt(**k):
    try: return rs.build(d, pins, C, R, log=log, **k)
    except (RuntimeError, AssertionError) as e: log("  gave up:", str(e)[-200:]); return None
best = None
for s in range(4):
    best = attempt(seed=a.seed + s, pitch=7, fill=.85)
    if best: break
assert best, "no layout found"
L0 = best[2]; rep = flick.choose(L0, pins, limit=1e9, phases=0)[0]; say("first layout:", rep[0][5:])
if not a.no_filters:
    tree = sum(L0.ckarr.values()) / len(L0.ckarr); plans = []
    for ticks in (8192, 16384):
        if L0.need + 250 < ticks:
            rep, P, F = flick.choose(L0, pins, limit=ticks - 250); plans.append((float(rep[-1].split("wire ")[1].split("k")[0]) * (1 if ticks == 8192 else 1.2), ticks, rep[-1], P, F))
    done = False
    for score, ticks, r, P, F in sorted(plans, key=lambda q: q[0]):
        if not F and (L0.period in (8192, 16384)): break
        say(f"plan for a clock of {60*ticks:,} generations:", r)
        for s in range(3 if ticks == 8192 else 6):
            new = attempt(seed=a.seed + s, pitch=7, fill=(1.0, .85, .75)[s] if ticks == 8192 else (.85, .85, .75, .75, .7, .7)[s], filters=([p - tree for p in P], F), period=ticks)
            if new: best = new; done = True; break
        if done: say("final layout:", flick.choose(best[2], pins, limit=1e9, phases=0)[0][0][5:]); break
        say("did not fit")
d, pins, L, scr, lib = best; L.log = None; pickle.dump((d, pins, L, scr, lib), open(os.path.join(a.work, "layout.pkl"), "wb")); say(L.summary())
ox, oy = -L.org[0], -L.org[1]; W = lambda f: os.path.join(a.work, f)
rs.write_rle([np.array(sorted(L.bake()), np.int32)] + rs.screen_cells(scr, ox, oy), W("start.rle"))
subprocess.run([a.bgolly, "-a", "HashLife", "-M", "2000", "-q", "-q", "-m", "0", "-o", W("start.mc"), W("start.rle")], capture_output=True, check=True); os.remove(W("start.rle"))
white = {(x, y) for y, x in np.argwhere(rs.refs(lib, scr)[3][150:, 300:])}; hint.add(W("start.mc"), out, hint.hint(scr, L, white))
say(f"wrote {out}. One clock is {60*L.period:,} generations.")
if frame:
    lastw = max((q[0] - 1) % frame + 1 for q in w); ok = lastw + scr.delay + 1 <= frame
    print(f"Every frame takes {frame} clocks: draw a picture every {frame} * {60*L.period} = {frame*60*L.period} generations." + ("" if ok else " The last column appears just after that; add a few more waiting clocks at the end of a frame."))
else: print("Frames take different numbers of clocks, so no single number of generations shows only finished pictures.")
