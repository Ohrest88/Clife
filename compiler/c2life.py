#!/usr/bin/env python3
"""c2life.py - general C program to a self-running Life circuit.

  python3 c2life.py prog.c --top main_ [--in V] [--arg a=5] [--outbits 32]
     [--check N]                         compare N outputs with gcc
     [--life CLOCKS --gates DIR --bgolly BIN]   build it and run it in Life

prog.c -> c2fsm (logic+registers) -> yosys -> register sweep -> yosys -> seq
"""
import argparse, json, os, random, subprocess, sys
import c2fsm, tileplace as tp

OBS = ("out_new", "out", "scr_new", "scr_x", "scr_bits", "scr_hi")      # registers the outside world can see

def yosys(script):
    r = subprocess.run(["yowasp-yosys", "-q", "-p", script], capture_output=True, text=True)
    if r.returncode: sys.exit("yosys: " + (r.stderr or r.stdout)[-600:])

def synth(v, j):
    yosys(f"read_verilog {v}; synth -flatten -top top; abc -g AND,OR,XOR; opt_clean; abc -g AND,OR,XOR; opt_clean; write_json {j}")
    return tp.read_yosys(j)

def bitsim(gates, v, mask):
    for op, i, o in gates:
        a = v[i[0]]
        v[o] = ~a & mask if op == "not" else a & v[i[1]] if op == "and" else a | v[i[1]] if op == "or" else a ^ v[i[1]]

def sweep(ins, outs, gates, regs, steps=400, lanes=64):
    """Find register bits that are always 0 or always equal another one.
    Guess from simulation, then prove by induction with a SAT solver: assume
    every guess holds now, show every guess holds after one clock."""
    from pysat.solvers import Cadical153, Glucose4
    I = dict(ins); O = dict(outs); r = random.Random(1); mask = (1 << lanes) - 1
    free = [n for n in I if n not in regs]; st = {n: 0 for n in regs}; sig = {n: [] for n in regs}
    pins = {n: r.getrandbits(lanes) for n in free}
    for k in range(steps):
        for n in regs: sig[n].append(st[n])
        v = {"0": 0, "1": mask, "x": 0, **{I[n]: x for n, x in {**pins, **st}.items()}}
        bitsim(gates, v, mask); st = {n: v[O[n + "'"]] for n in regs}
        if k % 7 == 0:
            for n in free:
                if n.startswith("in_pins"): pins[n] = r.getrandbits(lanes)
    cls = {}
    for n in regs: cls.setdefault(tuple(sig[n]), []).append(n)
    zero = tuple([0] * steps); groups = [["0"] + cls.pop(zero, [])] + list(cls.values())
    ids = {}; S = Glucose4()
    lit = lambda n: ids.setdefault(n, len(ids) + 1)
    S.add_clause([-lit("0")]); S.add_clause([lit("1")]); S.add_clause([-lit("x")])
    for op, i, o in gates:
        y, a = lit(o), lit(i[0]); b = lit(i[1]) if len(i) > 1 else 0
        for c in {"not": [[y, a], [-y, -a]], "and": [[-y, a], [-y, b], [y, -a, -b]], "or": [[y, -a], [y, -b], [-y, a, b]],
                  "xor": [[-y, a, b], [-y, -a, -b], [y, -a, b], [y, a, -b]]}[op]: S.add_clause(c)
    fresh = 10**6 + len(ids); cur = lambda n: lit("0") if n == "0" else lit(I[n]); nxt = lambda n: lit("0") if n == "0" else lit(O[n + "'"])
    for n in regs: cur(n); nxt(n)
    while True:
        fresh += 1; act = fresh; diffs = []
        for g in groups:
            for n in g[1:]: S.add_clause([-act, -cur(g[0]), cur(n)]); S.add_clause([-act, cur(g[0]), -cur(n)])
            for n in g[1:]:
                fresh += 1; d = fresh; a, b = nxt(g[0]), nxt(n)
                S.add_clause([-d, a, b]); S.add_clause([-d, -a, -b]); diffs.append(d)
        S.add_clause([-act] + diffs)
        if not diffs or not S.solve(assumptions=[act]): break
        val = {abs(x): x > 0 for x in S.get_model()}; S.add_clause([-act]); new = []
        for g in groups:                       # split every guess this counterexample breaks
            t = [n for n in g if not val[nxt(n)]]; u = [n for n in g if val[nxt(n)]]
            new += [x for x in (t, u) if x]
        groups = new
    rep = {n: g[0] for g in groups for n in g}
    return rep

def build(src, top, outbits, inbits, work, opt="-Os", clang="clang", log=print):
    os.makedirs(work, exist_ok=True); W = lambda n: os.path.join(work, n)
    c = c2fsm.compile_file(src, top, outbits, inbits, clang, opt, keep=W("prog.ll"))
    open(W("a.v"), "w").write(c.verilog)
    ins, outs, gates = synth(W("a.v"), W("a.json"))
    outs = [(n.replace("_next", "", 1) + "'", b) for n, b in outs]
    names = [n[:-1] for n, _ in outs]; before = len(names)
    keep = [n for n, _ in ins if n not in names]
    # drop state nothing can observe, then sweep, until it stops shrinking
    k = 0; alias = {n: n for n in names}
    root = lambda n: "0" if n == "0" else n if alias[n] == n else root(alias[n])
    while True:
        rep = sweep(ins, outs, gates, names); drv = {o: i for _, i, o in gates}; O = dict(outs); inv = {b: n for n, b in ins}
        for n in names: alias[n] = rep[n]
        alive, st = set(), [rep[n] for n in names if n.split("[")[0] in OBS]
        while st:
            n = st.pop()
            if n in alive or n == "0": continue
            alive.add(n); seen, q = set(), [O[n + "'"]]
            while q:
                b = q.pop()
                if b in seen: continue
                seen.add(b); q += drv.get(b, [])
                if b in inv and inv[b] in rep: st.append(rep[inv[b]])
        left = [n for n in names if n in alive]
        # rewrite as a fresh netlist over the surviving registers
        k += 1; ren = {}; I = dict(ins)
        for n in names: ren[I[n]] = "1'b0" if rep[n] == "0" or rep[n] not in alive else f"s[{left.index(rep[n])}]"
        used_in = [n for n in keep]
        for i, n in enumerate(used_in): ren[I[n]] = f"p[{i}]"
        ren.update({"0": "1'b0", "1": "1'b1", "x": "1'b0"}); g = lambda b: ren.get(b, f"w{b}")
        op = {"and": "{} & {}", "or": "{} | {}", "xor": "{} ^ {}", "not": "~{}"}
        with open(W(f"r{k}.v"), "w") as f:
            f.write(f"module top(input [{max(len(left),1)-1}:0] s, input [{max(len(used_in),1)-1}:0] p, output [{max(len(left),1)-1}:0] t);\n")
            for o, i, y in gates: f.write(f"  wire w{y} = {op[o].format(*map(g, i))};\n")
            for i, n in enumerate(left): f.write(f"  assign t[{i}] = {g(O[n + chr(39)])};\n")
            f.write("endmodule\n")
        ins, outs, gates = synth(W(f"r{k}.v"), W(f"r{k}.json"))
        idx = lambda n: int(n.split("[")[1][:-1]) if "[" in n else 0
        ins = [((left if n[0] == "s" else used_in)[idx(n)], b) for n, b in ins if not (n[0] == "p" and not used_in) and not (n[0] == "s" and not left)]
        outs = [(left[idx(n)] + "'", b) for n, b in outs if left]
        if len(left) == len(names): break
        names = left
    log(f"{os.path.basename(src)}: {len(c.cuts)} clock steps, registers {before} -> {len(names)} bits, {len(gates)} gates")
    outmap = {n: root(n) for n in alias if n.split("[")[0] in OBS}
    return dict(ins=ins, outs=outs, gates=gates, regs=names, pins=keep, outmap=outmap, cuts=c.cuts)

def run(d, pins, clocks, want=None):
    """simulate the gate list; list of (clock, value) written by out()"""
    I = dict(d["ins"]); st = {n: 0 for n in d["regs"]}; res = []; om = d["outmap"]; trace = []
    ob = sorted((n for n in om if n.split("[")[0] == "out"), key=lambda n: int(n.split("[")[1][:-1]) if "[" in n else 0)
    for k in range(clocks):
        g = lambda n: st.get(om[n], 0); trace.append(dict(st))
        if g("out_new"):
            res.append((k, sum(g(n) << i for i, n in enumerate(ob))))
            if want and len(res) >= want: break
        v = {"0": 0, "1": 1, "x": 0, **{I[n]: x for n, x in {**{p: pins[p] for p in d["pins"]}, **st}.items()}}
        bitsim(d["gates"], v, 1); st = {n[:-1]: v[b] for n, b in d["outs"]}
    return res, trace

def native(src, top, args, inp, n, work):
    """the same program under gcc: first n outputs (fewer if it ends)"""
    h = os.path.join(work, "h.c"); e = os.path.join(work, "h")
    body = open(src).read(); isvoid = bool(__import__("re").search(r"\bvoid\s+" + top + r"\s*\(", body))
    call = f"{top}({', '.join(map(str, args))})"
    open(h, "w").write('extern int printf(const char*,...); extern void exit(int); static int N_;\n'
        f'void out(unsigned v){{ printf("%u\\n",v); if(++N_>={n}) exit(0); }}\nunsigned in(void){{ return {inp}; }}\nvoid screen(unsigned x,unsigned b){{ out(x); out(b); out(0); }}\nvoid screen2(unsigned x,unsigned b,unsigned h){{ out(x); out(b); out(h); }}\nvoid tick(void){{}}\n'
        f'#include "{os.path.abspath(src)}"\nint main(void){{ {call+";" if isvoid else "out((unsigned)"+call+");"} return 0; }}\n')
    subprocess.run(["gcc", "-w", "-O1", "-fwrapv", "-o", e, h], check=True)
    return [int(x) for x in subprocess.run([e], capture_output=True, text=True, timeout=10).stdout.split()]

def pinvals(d, args, inp):
    p = {}
    for n in d["pins"]:
        b, i = n.split("[")[0], int(n.split("[")[1][:-1]) if "[" in n else 0
        p[n] = (inp if b == "in_pins" else args.get(b, 0)) >> i & 1
    return p

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("src"); ap.add_argument("--top", default="main_")
    ap.add_argument("--in", dest="inp", type=int, default=0); ap.add_argument("--arg", action="append", default=[])
    ap.add_argument("--outbits", type=int, default=32); ap.add_argument("--inbits", type=int, default=8)
    ap.add_argument("--check", type=int, default=20); ap.add_argument("--max-clocks", type=int, default=20000)
    ap.add_argument("--life", type=int); ap.add_argument("--gates"); ap.add_argument("--bgolly"); ap.add_argument("--work", default="work")
    ap.add_argument("--screen", help="attach a screen, e.g. 4x4 (columns x rows)")
    ap.add_argument("--emit", help="only write the starting pattern (.rle) to open in Golly")
    ap.add_argument("--staircase", action="store_true", help="old layout"); ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--mem", type=int, default=4500, help="MB for bgolly; its own default of 256 is far too small")
    ap.add_argument("--clang", default="clang"); ap.add_argument("--opt", default="-Os")
    a = ap.parse_args(); args = {x.split("=")[0]: int(x.split("=")[1]) for x in a.arg}
    d = build(a.src, a.top, a.outbits, a.inbits, a.work, a.opt, a.clang)
    if a.screen:
        os.environ["GATES"] = a.gates or ""; import runscreen as rs; rs.B = a.bgolly; cols, rows = map(int, a.screen.split("x")); pins = pinvals(d, args, a.inp)
        w = rs.writes(d, pins, a.max_clocks)[:a.check]; n = native(a.src, a.top, list(args.values()), a.inp, 3*a.check, a.work); ok = w == [(x & 255) << 16 | b & 65535 for x, b in zip(n[::3], n[1::3])][:len(w)]
        print(f"screen writes, gates vs gcc: {len(w)} {'all equal' if ok else 'DIFFERENT'}")
        if not ok: sys.exit(1)
        if a.emit or a.life: built = rs.build(d, pins, cols, rows, seed=a.seed)
        if a.emit:
            _, _, L, scr, _ = built; tp.write_rle(L.bake() | scr.cells(-L.org[0], -L.org[1]), a.emit); print("wrote", a.emit); return
        if a.life: hist, r = rs.go(*built, a.life, work=a.work, show=True); sys.exit(r[0] > 0)
        return
    want = [x & ((1 << a.outbits) - 1) for x in native(a.src, a.top, list(args.values()), a.inp, a.check, a.work)]
    pins = pinvals(d, args, a.inp); got, _ = run(d, pins, a.max_clocks, a.check)
    ok = [v for _, v in got] == want
    print(f"gates vs gcc: {len(want)} outputs, {'all equal' if ok else 'DIFFERENT'}   {want[:14]}")
    if got: print("clocks until each output:", [k for k, _ in got][:14])
    if not ok: print("got", [v for _, v in got][:14]); sys.exit(1)
    if a.life:
        if a.staircase:
            import seq; sys.exit(seq.run_program(d, pins, a.life, a.gates, a.bgolly, a.work))
        os.environ["GATES"] = a.gates; import pack
        L = pack.layout(d, pins, multiple=1024, seed=a.seed); print("Life:", L.summary(), flush=True)
        sys.exit(pack.run(L, pins, a.life, a.bgolly, a.work, mem=a.mem, stop_after=len(want) or None)[0] > 0)

if __name__ == "__main__": main()
