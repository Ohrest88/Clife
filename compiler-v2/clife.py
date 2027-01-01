#!/usr/bin/env python3
"""clife.py - a C program -> a Game of Life pattern that runs it, without a computer in between.

    python3 clife.py program.c --screen 40x30 -o program.mc

Variables and arrays live in one memory, so malloc, recursion, pointers to functions, float and big arrays all work.
Small programs that draw with screen2() are much faster with the compiler in ../compiler.
"""
import argparse, os, re, subprocess, sys, time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE + "/src")
def bytes_(t):
    m = re.fullmatch(r"(\d+)([kKmM]?)[bB]?", t)
    if not m: raise argparse.ArgumentTypeError("for example 16K or 1M")
    return int(m[1]) << {"": 0, "k": 10, "m": 20}[m[2].lower()]
def dots(t):
    m = re.fullmatch(r"(\d+)x(\d+)", t)
    if not m or not 1 <= int(m[1]) <= 124 or not 1 <= int(m[2]) <= 63: raise argparse.ArgumentTypeError("columns x rows, at most 124x63")
    return int(m[1]), int(m[2])
def tools(gates):
    """the fast parts are C++ and are compiled on the first run; clang, opt, llvm-link and yosys have to be there"""
    import shutil
    need = [("clang", "clang"), ("opt", "llvm"), ("llvm-link", "llvm"), ("g++", "g++-multilib"), ("yowasp-yosys", "")]; miss = [(p, k) for p, k in need if not shutil.which(p)]
    if miss: sys.exit("clife: missing: " + ", ".join(p for p, _ in miss) + "\n  sudo apt install " + " ".join(sorted({k for _, k in need if k})) + "\n  pip install yowasp-yosys numpy")
    if not os.path.exists(gates + "/and-en-e.rle"): sys.exit(f"clife: no gates in {gates}. Get them with: git clone https://github.com/CakeML/game-of-life  (or use --gates path/to/game-of-life/gates)")
    os.makedirs(HERE + "/build", exist_ok=True)
    for n in ("gsim", "mcwrite", "pnr"):
        f, o = f"{HERE}/src/{n}.cpp", f"{HERE}/build/{n}"
        if not os.path.exists(o) or os.path.getmtime(o) < os.path.getmtime(f): print("compiling", n, flush=True); subprocess.run(["g++", "-O3", "-march=native", "-w", "-pthread", "-o", o, f], check=True)
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("src", nargs="+", help="one or more C files"); ap.add_argument("-o", "--out"); ap.add_argument("--screen", type=dots, required=True, help="columns x rows")
    ap.add_argument("--memory", type=bytes_, metavar="SIZE", help="4K to 4M, a power of two. Without it: as small as possible. More only helps malloc()")
    ap.add_argument("--stack", type=bytes_, metavar="SIZE", help="room for functions that call themselves (normally 2K)")
    ap.add_argument("--start", metavar="FILE", help="the memory at the start, filled on the PC. Also needed: FILE.names (from nm -S) and FILE.pictures (what has to be drawn)")
    ap.add_argument("--registers", type=int, default=8, metavar="N", help="how many variables stay out of the memory (normally 8); more is faster and larger"); ap.add_argument("--steps", type=int, help="steps per picture (normally: a bit more than the slowest picture in the test)")
    ap.add_argument("--pictures", type=int, default=6, help="pictures to compare with the PC before anything is built"); ap.add_argument("--clocks", type=int, help="longest test"); ap.add_argument("-D", dest="defs", action="append", default=[]); ap.add_argument("--gates", default=os.environ.get("GATES") or HERE + "/game-of-life/gates", help="the folder with the gates"); ap.add_argument("--work", default="work"); ap.add_argument("--check-only", action="store_true", help="stop after the test")
    a = ap.parse_args(); a.gates = os.path.abspath(a.gates); tools(a.gates); os.environ["GATES"] = a.gates; t0 = time.time(); say = lambda *x: print(f"[{time.time()-t0:4.0f} s]", *x, flush=True); name = os.path.splitext(os.path.basename(a.src[0]))[0]; out = a.out or name + ".mc"; work = os.path.join(os.path.abspath(a.work), name); os.makedirs(work, exist_ok=True)
    import front, sim, layout, start; image = start.Image(a.start, a.start + ".names") if a.start else None
    stack, memory_ = a.stack, a.memory or 0
    while True:
        p = front.compile(a.src, work, memory_ or None, a.screen, stack, grow=not a.memory, defs=a.defs, nvar=a.registers, image=image); i = p.info
        say(f"{i['steps']} steps, {i['functions']} functions; memory {p.bytes:,} bytes" + (f", {i['heap'][1]-i['heap'][0]:,} of them for malloc" if i["heap"] else f", {p.used:,} used") + (f"; can call themselves: {', '.join(i['recursive'][:6])}" if i["recursive"] else ""))
        d = sim.synth(p, work); say(f"{len(d['gates']):,} gates, {len(d['regs'])-len(d['stuck']):,} registers"); want = sim.wanted(a.start + ".pictures", a.pictures) if a.start else sim.native(a.src, work, a.screen, 2_000_000, a.pictures, a.defs); ev, note = sim.simulate(d, work, p.mem, a.clocks or max(40, 8*a.pictures)*1_000_000, a.pictures, grow=not (a.memory or a.stack)); n, k, g, h = sim.compare(ev, want)
        top = [int(x) for x in re.findall(r"TOP (\d+)", note)]; tight = any(t > e - i["room"]//4 for t, e in zip(top, i["tops"])); full = "FULL" in note
        if tight and not a.stack and i["room"] < 1 << 20: stack = 2*i["room"]; say(f"functions that call themselves need more than {i['room']:,} bytes of stack: trying {stack:,}"); continue
        if full and not a.memory and memory_ < 1 << 22: memory_ = 2*p.bytes; say(f"malloc() needs more: trying {memory_:,} bytes of memory"); continue
        if tight: say("careful: the stack is nearly full, or was; use a larger --stack")
        if full: say("careful: malloc() had nothing left and gave back 0; use a larger --memory")
        if k is not None: sys.exit(f"clife: the circuit and the PC differ at event {k}: {g} instead of {h}." + ("" if tight or full else " This is a bug in clife (or the program uses something that C leaves open)"))
        if "outside" in note: sys.exit("clife: the program used an address outside its memory:\n" + note)
        break
    F = [e[1] for e in ev if e[0] == "F"]; say(f"the first {n:,} dots" + (f" ({len(F)} pictures)" if F else "") + " are the same as on the PC"); beat = None
    if i["wait"] is not None and F:
        long = max(b - c for b, c in zip(F, [0] + F)); beat = a.steps or -(-long * 115 // 800); say(f"clocks per picture: {min(b - c for b, c in zip(F, [0] + F)):,} to {long:,}" + ("" if len(F) >= a.pictures else f" (only {len(F)} pictures tested: use --steps if later ones are much slower)")); d = sim.netlist(work, beat)
    elif i["wait"] is None: say("no frame() in the program: pictures will not all take the same time")
    if a.check_only: return
    q, L = layout.build(d, work, log=say); say(L.summary()); m, r = layout.write(q, L, p.mem, out); say(f"wrote {out}: {os.path.getsize(out):,} bytes")
    print(f"One clock is {m['clock']:,} generations." + (f"\nPicture every: {beat*8*m['clock']}     ({beat*8:,} clocks)" if beat else ""))
if __name__ == "__main__": main()
