"""sim.py - Verilog to gates; the gates in a simulator, next to the same program on the PC"""
import json, os, re, subprocess, sys
import tileplace as tp
from front import HERE, ROOT, BUILD, LOOSE, run, die
def synth(p, work):
    W = lambda n: os.path.join(work, n); open(W("comb.v"), "w").write(p.comb)
    import shutil; shutil.copy(HERE + "/lcu.v", W("lcu.v")); s = "abc -script +strash;dc2;dc2;strash;map,-a -g AND,OR,XOR"
    run("yowasp-yosys", "-q", "-p", f"read_verilog comb.v; hierarchy -top top; proc; opt_expr; opt_clean; peepopt; opt_clean; wreduce; opt_clean; alumacc; techmap -map lcu.v; techmap; opt -fast; {s}; opt_clean; {s}; opt_clean; write_json gates.json", cwd=work)
    return netlist(work)
base = lambda n: n.split("[")[0]; nxt = lambda n: n.replace("[", "_next[") if "[" in n else n + "_next"
def netlist(work, beat=None):
    """gates and registers that something visible depends on. beat: every picture takes this many steps of 8 clocks"""
    ins, outs, gates = tp.read_yosys(work + "/gates.json"); info = json.load(open(work + "/info.json"))
    info["beat"] = beat
    if beat and info["wait"] is not None: ins, outs, gates = pace(ins, outs, gates, info, beat)
    I = dict(ins); O = dict(outs); by = {o: i for _, i, o in gates}; reg = {b: n for n, b in ins if n[:5] != "mem_q"}; on = {n: f"on{info['group'][base(n)]}" for n in reg.values() if base(n) in info["group"]}
    vis = [O["go"], O["goany"]] + [b for n, b in outs if n[:4] in ("scol", "srow", "sdh[")]; mem = [b for n, b in ins if base(n) in ("dh", "lw") or n in [f"ah[{k}]" for k in range(2, info["A"] if info["screen"] else info["AB"])]]; seen = set(); st = vis + mem + [I[f"t{info['halt']}"]]
    while st:
        b = st.pop()
        if b in seen or b in ("0", "1", "x"): continue
        seen.add(b)
        if b in reg: n = reg[b]; st.append(O[nxt(n)]); n in on and st.append(O[on[n]])
        elif b in by: st += by[b]
    regs = [n for b, n in reg.items() if b in seen]; stuck = {n for n in regs if n in on and O[on[n]] == "0"}
    return dict(I=I, O=O, regs=regs, on={n: on[n] for n in regs if n in on}, gates=[g for g in gates if g[2] in seen], info=info, stuck=stuck, mem=mem)
def pace(ins, outs, gates, info, beat):
    """after frame() the program waits for a counter of steps that starts again after `beat`: every picture takes the same time"""
    ins, outs, gates = list(ins), list(outs), [tuple(g) for g in gates]; I = dict(ins); O = dict(outs); n = [10**7]; t = f"t{info['wait']}"; g7 = info["group"][t]
    def g(op, *i): n[0] += 1; gates.append((op, list(i), n[0])); return n[0]
    def reg(x): n[0] += 1; ins.append((x, n[0])); info["group"][base(x)] = g7; return n[0]
    k = beat.bit_length(); q = [reg(f"beat[{j}]") for j in range(k)]; w = reg("twait"); end = None; c = None
    for j in range(k):                                                 # is it the last step of the round?
        b = q[j] if beat - 1 >> j & 1 else g("not", q[j]); end = b if end is None else g("and", end, b)
    go = g("not", end)
    for j in range(k):
        s = g("not", q[j]) if c is None else g("xor", q[j], c); c = q[j] if c is None else g("and", q[j], c); outs.append((f"beat_next[{j}]", g("and", s, go)))
    outs.append(("twait_next", g("or", O[t + "_next"], g("and", w, go)))); new = g("and", w, end); return ins, [(a, new if a == t + "_next" else b) for a, b in outs], gates
def simulate(d, work, mem, clocks, pictures=0, name="mem.bin", grow=False):
    """returns what happened: ('P', place, shade), ('F', clock), ('O', value, clock)"""
    I, O, info = d["I"], d["O"], d["info"]; num = {"0": 0, "1": 1, "x": 0}; k = [1]
    def id_(b):
        if b not in num: k[0] += 1; num[b] = k[0]
        return num[b]
    for b in I.values(): id_(b)
    g = [({"and": 0, "or": 1, "xor": 2, "not": 3}[op], id_(i[0]), id_(i[-1]), id_(o)) for op, i, o in d["gates"]]
    regs = [(id_(I[n]), id_(O[nxt(n)]), id_(O[d["on"][n]]) if n in d["on"] else -1) for n in d["regs"]]; bus = lambda n, w: [id_(I.get(f"{n}[{i}]", I.get(n) if w == 1 else "0")) for i in range(w)]
    L = [f"{k[0]+1} {len(g)} {len(regs)} 0"] + [" ".join(map(str, x)) for x in g + regs] + [str(info["AB"]), " ".join(map(str, bus("ah", info["AB"]) + bus("dh", 32) + bus("lw", 4) + bus("mem_q", 32))), f"{id_(O['goany'])} {id_(I['t%d' % info['halt']])}", "0", "0"]; L[0] = f"{k[0]+1} {len(g)} {len(regs)} 0"
    open(work + "/net.txt", "w").write("\n".join(L)); open(work + "/" + name, "wb").write(mem); live = [f"t{i}" for i in range(info["halt"]+1)]; open(work + "/steps.txt", "w").write(" ".join(str(id_(I[t])) for t in live if t in d["regs"])); env = {**os.environ, "SCREEN": f"{info['SC']},{pictures or 1 << 30}"}
    tops = [f"ram{j}" for name_ in ("@stack", "@__frames") for j, x in enumerate(info["ram"]) if x[2] == name_]; open(work + "/tops.txt", "w").write(" ".join(" ".join(map(str, bus(t, 32))) for t in tops)); env["TOPS"] = "tops.txt"; env.update(dict(LIMITS=" ".join(map(str, info["tops"]))) if grow and info["tops"] else {}, **(dict(STOPFULL="1") if grow else {}))        # with the wrong size there is no point in going on
    r = subprocess.run([BUILD + "/gsim", "net.txt", "0", str(len(mem)), str(clocks), name], cwd=work, capture_output=True, text=True, env=env); ev = []
    for l in open(work + "/screen.txt"): a = l.split(); ev.append((a[0], *map(int, a[1:])))
    return ev, (r.stdout + r.stderr[-600:]).strip()
HARNESS = '''
#include <stdio.h>
#include <stdlib.h>
static long N_; static void ev(void){ if (++N_ >= MAX_) exit(0); }
void pixel(unsigned x, unsigned y, unsigned s){ printf("P %u %u\\n", (y << 7 | x) & 8191, s & 3); ev(); } void frame(void){ static int n; puts("F"); if (++n >= PICS_) exit(0); }
void screen2(unsigned x, unsigned lo, unsigned hi){ for (unsigned r = 0; r < ROWS_; r++) pixel(x, r, (lo >> r & 1) | (hi >> r & 1) << 1); if (x == C_ - 1) frame(); } void tick(void){ if (++N_ > 50*MAX_) exit(0); } void out(unsigned v){ printf("O %u\\n", v); ev(); }
int fixmul(int a, int b){ return (long long)a * b >> 16; } int fixdiv(int a, int b){ return b ? ((long long)a << 16) / b : (a ^ b) < 0 ? 1 : -1; }
static unsigned seed = 1; int rand(void){ seed = seed * 1103515245u + 12345u; return seed >> 16 & 32767; } void srand(unsigned s){ seed = s; }
int TOP_(); int main(void){ TOP_(); return 0; }
'''
def wanted(f, pictures):
    """what has to be drawn, out of a file"""
    ev = [(a[0], *map(int, a[1:])) for a in (l.split() for l in open(f))]; n = [i for i, e in enumerate(ev) if e[0] == "F"]
    if len(n) < pictures: die(f"{f} has only {len(n)} pictures: use --pictures {len(n)}")
    return ev[:n[pictures-1]+1]
def native(src, work, screen, events, pictures, defs=()):
    """the same program on the PC"""
    W = lambda n: os.path.join(work, n); open(W("h.c"), "w").write(HARNESS); src = [src] if isinstance(src, str) else src; t = "\n".join(open(f, encoding="latin1").read() for f in src); top = "main" if re.search(r"\bmain\s*\(", t) else "main_"; c, r = screen or (1, 1); F = ["-m32", "-msse2", "-mfpmath=sse", "-O1", "-w", "-fwrapv", "-fno-strict-aliasing", "-fno-builtin", "-ffp-contract=off"]
    o = [W(f"u{i}.o") for i in range(len(src))]
    for f, x in zip(src, o): run("clang", *F, "-fcommon", *LOOSE, "-c", "-Dmain=c_main", "-DCLIFE=1", f"-DCOLS_={c}", f"-DROWS_={r}", *[f"-D{x}" for x in defs], "-include", ROOT + "/lib/clife.h", f, "-o", x)
    run("clang", *F, f"-DTOP_={'c_main' if top == 'main' else top}", f"-DROWS_={r}", f"-DC_={c}", f"-DMAX_={events}", f"-DPICS_={pictures or 1 << 30}", W("h.c"), *o, "-lm", "-o", W("native"))
    o = subprocess.run([W("native")], capture_output=True, text=True, timeout=60).stdout; return [(a[0], *map(int, a[1:])) for a in (l.split() for l in o.splitlines())]
def compare(got, want):
    g = [e[:{"F": 1, "O": 2, "P": 3}[e[0]]] for e in got]; n = min(len(g), len(want)); k = next((i for i in range(n) if g[i] != want[i]), None)
    return n, k, g[k-1:k+3] if k else g[:3], want[k-1:k+3] if k else want[:3]
