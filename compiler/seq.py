#!/usr/bin/env python3
"""seq.py - registers for tileplace.py:   for(;;) state = f(state);

usage: seq.py netlist.json --state state [--const key=2] --gates DIR --bgolly BIN --frames N [--out DIR]

One physical loop: result[i] is latched and fed back to state[i] once per
clock pulse. All registers start at 0. Nothing is injected while running.

REGISTER (per bit)  q' = (d AND ck) OR (q AND NOT ck)
  The bit lives in a 2x2-tile loop that takes 22 ticks to go round, so it holds
  22 slots. A clock pulse of >= 22 ticks rewrites every slot. ck and NOT ck must
  meet at the OR on exactly the same tick; that is asserted from the certified
  delays, not tuned.
CLOCK  a pulse of ships circling the whole circuit in a ring of empty tiles.
  period = ring length. Checked: period > slowest path (setup) and
  fastest feedback path > pulse (hold).
"""
import argparse, os, subprocess, sys, tempfile
import tileplace as tp, lifetiles as lt

LOOP, PULSE = 22, 24

def build(ins, outs, gates, state, const):
    core, row, w, h, settle = tp.place(ins, outs, gates)
    t = {}
    def put(c, r, n):
        old = t.get((c, r))
        if old and {old, n} in ({"wire_E","wire_S"}, {"wire_E","wire_N"}, {"wire_W","wire_S"}, {"wire_W","wire_N"}):
            t[c, r] = "wire_x"; return         # a perpendicular crossing
        assert old is None, f"clash at {(c, r)}: {old} / {n}"
        t[c, r] = n
    for (c, r), n in core.items(): t[c, r] = "wire_x" if n == "wire" else n
    inb, k = dict(ins), len(state)
    for name, v in const.items():
        if v: put(0, row[inb[name]], "not")
    if "1" in row: put(0, row["1"], "not")     # a constant-1 result needs a source
    seen = {}
    X = w + k + 1                              # clock bus column; registers sit right of it
    top0 = -4                                  # last register's lowest row
    base = [top0 - 5 * i for i in range(k)]    # data row of register i
    head = min(base) - 2 - 6                   # clock header row
    lo, hi = 0, 0
    for i, (sname, (_, net)) in enumerate(zip(state, outs)):
        r, b, c = row[net], base[i], w + i
        for x in range(seen.get(net, w), c): put(x, r, "wire_E")
        more = any(n == net for _, n in outs[i+1:])
        put(c, r, "fork_en" if more else "turn_en"); seen[net] = c + 1
        for y in range(b + 1, r): put(c, y, "wire_N")
        put(c, b, "turn_ne")
        for x in range(c + 1, X + 3): put(x, b, "wire_E")
        # the register
        put(X, b-1, "fork_se"); put(X+1, b-1, "wire_E"); put(X+2, b-1, "wire_E"); put(X+3, b-1, "turn_es2")
        put(X+2, b+2, "fork_se"); put(X+3, b+2, "wire_E"); put(X+4, b+2, "turn_en")
        put(X+3, b, "and"); put(X+4, b, "or_en"); put(X+5, b, "fork_es")
        put(X+5, b+1, "turn_sw"); put(X+4, b+1, "and_nw")
        # result back to the left edge
        put(X+6, b, "turn_en"); put(X+6, b-1, "wire_N"); put(X+6, b-2, "turn_nw")
        L = -1 - i; dst = row[inb[sname]]
        for x in range(L + 1, X + 6): put(x, b-2, "wire_W")
        put(L, b-2, "turn_ws")
        for y in range(b-1, dst): put(L, y, "wire_S")
        put(L, dst, "turn_se")
        for x in range(L + 1, 1): put(x, dst, "wire_E")
    # clock distribution: ck in column X, NOT ck in column X+2
    put(X, head, "fork_se"); put(X+1, head, "not"); put(X+2, head, "turn_es")
    for n, y in enumerate(range(head + 1, base[0] + 3)):
        if (X, y) not in t or t[X, y].startswith("wire"): put(X, y, "slow_S" if n < 5 else "wire_S")
        if t.get((X+2, y)) != "fork_se": put(X+2, y, "wire_S")
    put(X, base[0]+3, "stop_S"); put(X+2, base[0]+3, "stop_S")
    # clock ring
    x0, x1, y0, y1 = -k - 2, X + 8, head - 1, max(h, 1) + 1
    need = settle + 5 * (X + k + 8) + 10 * (h - head) + 60 + PULSE
    while 10 * (x1 - x0 - 1 + y1 - y0 - 1) + 22 <= need: y1 += 1   # empty space is free
    for x in range(x0 + 1, x1): put(x, y0, "fork_es" if x == X else "wire_E"); put(x, y1, "wire_W")
    for y in range(y0 + 1, y1): put(x1, y, "wire_S"); put(x0, y, "wire_N")
    for c, n in (((x1,y0),"turn_es"), ((x1,y1),"turn_sw"), ((x0,y1),"turn_wn"), ((x0,y0),"turn_ne")): put(*c, n)
    ring = 2 * 5 * (x1 - x0 - 1) + 2 * 5 * (y1 - y0 - 1) + 4 * 5.5
    # timing, in ticks, all from certified delays
    ck  = 5 + 5*9 + 6.5 + 10 + 7.5 + 5.5 + 7                  # to the OR's output, top register
    nck = 6.5 + 7 + 5.5 + 5*5 + 3*5 + 6.5 + 5 + 5.5 + 5.0 + 5.5
    assert ck == nck, f"clock branches differ by {ck - nck} ticks"
    span = h - head
    slow = settle + 5 * (X + k + 8) + 10 * span + 60          # logic + wire home + wire to register
    fast = 5 * 2 * w                                         # at least: once left, once right
    assert ring > slow + PULSE, f"setup: ring {ring} <= {slow + PULSE}"
    assert fast > PULSE, f"hold: {fast} <= {PULSE}"
    return t, row, dict(ring=int(ring), slow=slow, x=(x0, x1), y=(y0, y1), X=X, w=w, h=h, base=base, regs=k)

def bake(t, info, gates_dir):
    lib = {}
    def get(n):
        if n not in lib:
            if n.startswith("wire") or n == "ha.": lib[n] = frozenset()
            elif n == "ha": lib[n] = warm_ha(gates_dir)
            elif n in ("stop", "stop_S"): lib[n] = lt_stop(gates_dir, n)
            else: lib[n] = lt.load(gates_dir, n)
        return lib[n]
    (x0, _), (y0, _) = info["x"], info["y"]
    cells = {(x + 150*(c-x0), y + 150*(r-y0)) for (c, r), n in t.items() for x, y in get(n)}
    # the clock pulse: one ship per tick in the ring, just after the tap, so it
    # needs almost a full lap before it first fires
    c = info["X"] + 1 - x0
    assert 5 * (info["x"][1] - info["X"] - 1) > PULSE, "no room for the pulse"
    for n in range(1, PULSE + 1):
        for a, b in lt.SHIP["E"]: cells.add((150*c + 30*n + a, 75 + b))
    return cells

def lt_stop(gd, n):
    lt.SPEC["stop"] = ("terminator-e.rle", 0, "E", {}); lt.SPEC["stop_S"] = ("terminator-e.rle", 1, "E", {})
    return lt.load(gd, n)

def warm_ha(gd):
    """2x2 half adder: run it alone with no inputs until it repeats."""
    import numpy as np
    raw = tp.parse_rle(open(os.path.join(gd, "half-adder-ee-ee.rle")).read()) - {(0, 0)}
    P = 20; g = np.zeros((300+2*P,)*2, np.uint8)
    for x, y in raw:
        if 0 <= x < 300 and 0 <= y < 300: g[y+P, x+P] = 1
    prev = None
    for _ in range(60):
        for yy in (75, 225): g[P+yy-6:P+yy+6, P+294:P+306] = 0
        m = np.zeros_like(g); m[P:-P, P:-P] = g[P:-P, P:-P]; g = m
        key = g.tobytes()
        if key == prev: return frozenset((int(x)-P, int(y)-P) for y, x in zip(*np.nonzero(g)))
        prev = key
        for _ in range(60): g = lt.life(g)
    sys.exit("half adder never became periodic")

def read(mc, info, col, r):
    return tp.read_port(mc, col - info["x"][0], r - info["y"][0])

def run_program(d, pins, clocks, gates_dir, bgolly, work):
    """Bake a c2life program, run it in Life, compare every register each clock."""
    import time
    ins, gates = d["ins"], d["gates"]; state = d["regs"]; nxt = {n[:-1]: b for n, b in d["outs"]}
    outs = [(n, nxt[n]) for n in state]; I = dict(ins); om = d["outmap"]
    t, row, info = build(ins, outs, gates, state, {n: pins[n] for n, _ in ins if n not in state})
    nx, ny = info["x"][1]-info["x"][0]+1, info["y"][1]-info["y"][0]+1; P = info["ring"]
    print(f"Life: {len(gates)} gates + {len(state)} registers, {nx}x{ny} tiles = {150*nx:,}x{150*ny:,} cells, "
          f"{60*P:,} generations per clock", flush=True)
    cur = os.path.join(work, "life.rle"); tp.write_rle(bake(t, info, gates_dir), cur)
    st = {n: 0 for n in state}; bad = 0; said = []; t0 = time.time()
    ob = sorted((n for n in om if n != "out_new"), key=lambda n: int(n.split("[")[1][:-1]) if "[" in n else 0)
    for f in range(clocks):
        dst = os.path.join(work, f"life_{f%2}.mc")
        subprocess.run([bgolly, "-a", "HashLife", "-q", "-q", "-m", str(60*int(P*(f+.93))), "-o", dst, cur], check=True, capture_output=True)
        cur = dst; mc = tp.Macrocell(dst); got = {n: read(mc, info, 1, row[I[n]]) for n in state}
        ok = got == st; bad += not ok
        if not ok: print(f"  clock {f}: WRONG", {n: (got[n], st[n]) for n in state if got[n] != st[n]}, flush=True)
        if got.get(om["out_new"]) == 1:
            said.append(sum((got.get(om[n], 0) == 1) << i for i, n in enumerate(ob))); print(f"  clock {f}: out({said[-1]})", flush=True)
        v = [pins[n] if n not in st else st[n] for n, _ in ins]; st = dict(zip(state, tp.evaluate(ins, outs, gates, v)))
    print(f"Life printed {said}; {clocks-bad}/{clocks} clocks had every register right ({time.time()-t0:.0f} s)")
    return bad

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("netlist"); ap.add_argument("--state", required=True)
    ap.add_argument("--const", action="append", default=[])
    ap.add_argument("--gates", required=True); ap.add_argument("--bgolly", required=True)
    ap.add_argument("--frames", type=int, default=8); ap.add_argument("--out")
    a = ap.parse_args()
    ins, outs, gates = tp.read_yosys(a.netlist)
    state = [n for n, _ in ins if n == a.state or n.startswith(a.state + "[")]
    const = {}
    for c in a.const:
        name, v = c.split("=")
        for i, n in enumerate(n for n, _ in ins if n == name or n.startswith(name + "[")): const[n] = int(v) >> i & 1
    left = [n for n, _ in ins if n not in state and n not in const]
    if left: sys.exit(f"inputs with no value: {left}")
    if len(state) != len(outs): sys.exit(f"{len(state)} state bits but {len(outs)} result bits")
    t, row, info = build(ins, outs, gates, state, const)
    nx, ny = info["x"][1]-info["x"][0]+1, info["y"][1]-info["y"][0]+1
    print(f"{len(gates)} gates + {len(state)} registers, {nx}x{ny} tiles, "
          f"clock period {info['ring']} ticks = {60*info['ring']:,} generations (needs > {info['slow']:.0f})", flush=True)
    work = a.out or tempfile.mkdtemp(); os.makedirs(work, exist_ok=True)
    stem = os.path.join(work, os.path.splitext(os.path.basename(a.netlist))[0])
    cur = stem + ".rle"; tp.write_rle(bake(t, info, a.gates), cur)
    rows = [row[dict(ins)[n]] for n in state]; P = info["ring"]
    def model(s):
        vec = [s >> state.index(n) & 1 if n in state else const[n] for n, _ in ins]
        return sum(b << i for i, b in enumerate(tp.evaluate(ins, outs, gates, vec)))
    want, bad = 0, 0
    for f in range(a.frames):
        got = []
        # look twice per frame: just before the next pulse can arrive, and earlier
        for frac in (0.80, 0.93):
            gen = 60 * int(P * (f + frac)); dst = f"{stem}_f{f}_{int(100*frac)}.mc"
            subprocess.run([a.bgolly, "-a", "HashLife", "-q", "-q", "-m", str(gen), "-o", dst, cur],
                           check=True, capture_output=True)
            if cur.endswith(".mc") and not a.out: os.remove(cur)
            cur = dst; mc = tp.Macrocell(dst)
            got.append([read(mc, info, 1, r) for r in rows])
        ok = all(g == [want >> i & 1 for i in range(len(rows))] for g in got); bad += not ok
        val = "?" if "?" in got[1] else sum(b << i for i, b in enumerate(got[1]))
        print(f"  frame {f}: generation {gen:>12,}  state {val}  expected {want}  {'ok' if ok else 'WRONG ' + str(got)}", flush=True)
        want = model(want)
    print("all frames correct" if not bad else f"{bad} frames wrong"); sys.exit(bad > 0)

if __name__ == "__main__":
    main()
