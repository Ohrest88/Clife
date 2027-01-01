"""front.py - a C file -> gates and registers around one memory, and what is in the memory at the start"""
import collections, json, os, re, subprocess, sys, time
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE); BUILD = ROOT + "/build"; sys.path.insert(0, HERE)
import lower, start, steps
from ir import P, size
from lower import die
LOOSE = "-Wno-implicit-function-declaration -Wno-implicit-int -Wno-int-conversion -Wno-incompatible-function-pointer-types".split()         # old C programs
CL = "-m32 -msse2 -mfpmath=sse -std=gnu11 -O1 -Xclang -disable-llvm-passes -w -fcommon -fwrapv -fno-strict-aliasing -ffreestanding -fno-builtin -fno-jump-tables -fno-discard-value-names -fno-stack-protector -fno-pic -fno-math-errno -ffp-contract=off -S -emit-llvm".split() + LOOSE
OPT = ["opt", "-S", "-passes=globaldce,default<O2>", "-inline-threshold=20", "-vectorize-loops=false", "-vectorize-slp=false", "-unroll-threshold=0", "-unroll-allow-peeling=false", "-disable-lftr", "-indvars-widen-indvars=false", "-cvp-max-functions-per-value=12"]
def run(*a, **k):
    r = subprocess.run(a, capture_output=True, text=True, **k)
    if r.returncode and "bits/libc-header-start.h" in r.stderr or "cannot find -lgcc" in r.stderr: die("the test on the PC needs 32-bit libraries: sudo apt install g++-multilib")
    if r.returncode: sys.stderr.write(r.stderr[-3000:]); die(f"{os.path.basename(a[0])} stopped")
    return r.stdout
def roots(ll, image, top):
    """with a start memory: only main() and the functions that it points to; nothing else is seen from outside"""
    if not image: return None
    return {top} | set(image.pointed(ll))
def line_type(l): return re.sub(r", align.*$|zeroinitializer.*$", "", re.search(r"\bglobal (.*)$", l)[1]).strip().split(" ")[0] if not re.search(r"\bglobal [\[{%<]", l) else "big"
def together(src, D, d):
    """all C files in one"""
    a = [tidy(run("clang", *CL, *D, "-include", ROOT + "/lib/clife.h", f, "-o", "-")) for f in src]
    if len(a) == 1: return a[0]
    n = [f"{d}/c{i}.ll" for i in range(len(a))]
    for f, t in zip(n, a): open(f, "w").write(t)
    return run("llvm-link", "-S", *n, "-o", "-")
def hide(ll, keep): return re.sub(r'^(define|@(?!__heap_|__frames)"?[\w.$-]+"? =) (?!internal|private)(?:dso_local |linkonce_odr |common |local_unnamed_addr |weak )*([^\n]*)$', lambda m: m[0] if m[1] == "define" and re.search(r'@"?([\w.$-]+)"?\(', m[2])[1] in keep else m[0] if m[2].startswith(("external ", "available_externally")) else f"{m[1]} internal {m[2]}", ll, flags=re.M)
def opt(ll, d, inline=20, keep=None):
    if keep: ll = hide(ll, keep)
    open(d + "/x.ll", "w").write(ll); return run(*[f"-inline-threshold={inline}" if x.startswith("-inline") else x for x in OPT], d + "/x.ll", "-o", "-")
def tidy(ll):
    """what only matters to a real processor"""
    return re.sub(r"^\s+(tail )?call void asm[^\n]*\n", "", ll, flags=re.M)
def declare(ll):
    """functions of the library are only known by their calls"""
    have = set(re.findall(r'^(?:define|declare)[^\n]*?@"?([\w.$-]+)"?\(', ll, re.M)); new = {}
    for m in re.finditer(r'call (?:fastcc )?(?:\w+ )*?(void|ptr|i\d+) @([\w.$-]+)\(([^\n]*)\)', ll):
        if m[2] not in have: new[m[2]] = f"declare {m[1]} @{m[2]}(" + ", ".join(x.split(" ")[0] for x in lower.split(m[3])) + ")"
    ll = re.sub(r"^declare [^\n]*@(\w+)\([^\n]*$", lambda m: "" if m[1] in new else m[0], ll, flags=re.M)
    return ll + "\n" + "\n".join(new.values()) + "\n"
def honest(ll):
    """clang notes which functions touch no memory; that is no longer true when half of the result comes back in a variable"""
    return re.sub(r"\b(memory\([^)]*\)|speculatable|readnone|readonly|writeonly)(?=[^\n]*\})", "", ll) if "@__hi" in ll else ll
def smaller(ll):
    ll = re.sub(rf"^\s+(?:({lower.ID}) = )?(?:tail )?call i32 (?:\((?:ptr, )+\.\.\.\) )?@(printf|fprintf|puts|fflush)\([^\n]*$", lambda m: f"  {m[1]} = or i32 0, 0" if m[1] else "", ll, flags=re.M)
    ll = honest(lower.floats(ll)); ll = honest(lower.halves(ll)); ll = lower.bits(ll); return declare(ll)
def wide(t):
    """products and quotients of small numbers: in 32 bits"""
    def f(m):
        D, op, w, a, b = m.groups(); d = lower.part(D); e = "sext" if op[0] == "s" else "zext"; L = []
        def up(v, k):
            if re.fullmatch(r"-?\d+", v): return v if op[0] == "s" else str(int(v) % (1 << int(w)))
            L.append(f"  {d}.w{k} = {e} i{w} {v} to i32"); return f"{d}.w{k}"
        a, b = up(a, 1), up(b, 2); return "\n".join(L + [f"  {d}.w3 = {op} i32 {a}, {b}", f"  {D} = trunc i32 {d}.w3 to i{w}"])
    k = [0]
    def one(m):                                                        # a yes/no in memory is a byte
        k[0] += 1
        if m[1]: return f"  %yn{k[0]} = load i8, {m[2]}\n  {m[1]} = trunc i8 %yn{k[0]} to i1"
        return f"  store i8 {dict(true='1', false='0')[m[3]]}, {m[4]}" if m[3] in ("true", "false") else f"  %yn{k[0]} = zext i1 {m[3]} to i8\n  store i8 %yn{k[0]}, {m[4]}"
    t = re.sub(r"^  (?:(%[\w.$-]+) = load i1, (ptr [^\n]*)|store i1 (\S+), (ptr [^\n]*))$", one, t, flags=re.M)
    t = re.sub(r"^  (%[\w.$-]+) = (sdiv|srem|udiv|urem|mul)(?: exact| nuw| nsw)* i(\d|[12]\d|3[01]) ([^,]+), (\S+)$", f, t, flags=re.M)
    def sh(m):                                                         # shifts of small numbers by a variable
        D, op, w, a, b = m.groups(); d = lower.part(D); e = "sext" if op == "ashr" else "zext"; L = []
        if re.fullmatch(r"-?\d+", a): x = str(int(a) if op == "ashr" else int(a) % (1 << int(w)))
        else: x = d + ".w1"; L.append(f"  {x} = {e} i{w} {a} to i32")
        return "\n".join(L + [f"  {d}.w2 = zext i{w} {b} to i32", f"  {d}.w3 = {op} i32 {x}, {d}.w2", f"  {D} = trunc i32 {d}.w3 to i{w}"])
    return re.sub(r"^  (%[\w.$-]+) = (shl|lshr|ashr)(?: exact| nuw| nsw)* i(\d|[12]\d|3[01]) ([^,]+), (%\S+)$", sh, t, flags=re.M)
class Program: pass
def compile(src, work, memory=None, screen=None, stack=None, grow=False, nvar=8, tune=1., defs=(), inline=20, log=print, image=None):
    """src: one or more C files. memory: bytes, or None for as much as is needed. screen: (columns, rows) or None. image: start.Image or None"""
    os.makedirs(work, exist_ok=True); W = lambda n: os.path.join(work, n); A = memory and memory.bit_length() - 1
    if memory and (memory != 1 << A or not 4096 <= memory <= 1 << 24): die("--memory has to be a power of two from 4K to 16M")
    src = [src] if isinstance(src, str) else list(src); text = "\n".join(open(f, encoding="latin1").read() for f in src); guess = A or 12
    if image: guess = max(guess, image.bits)
    while True:
        p = attempt(src, W, guess, screen, stack, nvar, tune, defs, inline, text, image)
        if p.used <= 1 << guess: break
        if A and not grow: die(f"the program needs {p.used:,} bytes; --memory gives it {1 << A:,}")
        guess = p.used.bit_length() if p.used & (p.used - 1) else p.used.bit_length() - 1
    p.A = guess; p.bytes = 1 << guess; finish(p); json.dump(p.info, open(W("info.json"), "w")); return p
def attempt(src, W, A, screen, stack, nvar, tune, defs, inline, text, image=None):
    AB = max(14, A + 1); SC = 1 << AB - 1; cols, rows = screen or (1, 1); D = [f"-I{os.path.dirname(os.path.abspath(f))}" for f in src[:1]] + [f"-DSCREEN={SC}u", f"-DSCREEN_ROWS={rows}u", f"-DSCREEN_COLS={cols}u", f"-DCOLS_={cols}", f"-DROWS_={rows}", "-DCLIFE=1", f"-I{ROOT}/lib"] + [f"-D{x}" for x in defs]
    top = "main" if re.search(r"\bmain\s*\(", text) else "main_"; d = os.path.dirname(W("x"))
    a = together(src, D, d); r = tidy(run("clang", *CL, *D, ROOT + "/lib/rt.c", "-o", "-"))
    a = lower.by_value(a); a = image.variables(a) if image else a; a = opt(a, d, inline, roots(a, image, top)) if "@" + top + "(" in a else die("no main() found"); a = smaller(a); r = smaller(opt(re.sub(r"\bglobaldce,", "", r), d)); names = []
    for n, t in (("a", a), ("r", r)):
        t = re.sub(r"^@__hi = internal global", "@__hi = linkonce_odr global", t, flags=re.M); open(W(n + ".ll"), "w").write(t)
    ll = run("llvm-link", "-S", "--only-needed", W("a.ll"), W("r.ll"), "-o", "-") if False else run("llvm-link", "-S", W("a.ll"), W("r.ll"), "-o", "-")
    keep = {top, "mul32", "udiv32", "sdiv32", "urem32", "srem32", "shlv", "lshrv", "ashrv"}
    if image: keep |= set(image.pointed(ll))
    ll = hide(ll, keep)
    for _ in range(3): ll = image.compare(ll) if image else ll; ll = lower.bits(honest(lower.halves(lower.floats(opt(declare(ll) if "ctlz" in ll else ll, d, inline)))))
    if image: ll = image.compare(ll)
    ll = wide(ll); ll, deep = lower.frames(ll, 0); ll = opt_light(ll, d) if deep else ll; ll = wide(ll)
    ll = re.sub(r'= (?:tail )?call i32 @__keep\(i32 (?:\w+ )*(\S+)\)[^\n]*', r'= or i32 \1, 0', ll)
    und = [n for n in re.findall(r"^declare [^\n]*@([\w.$-]+)\(", ll, re.M) if not n.startswith(("llvm.", "hw_")) and re.search(rf"call [^\n]*@{re.escape(n)}\(", ll)]
    if und: die("not in the program and not in the library: " + ", ".join(n + "()" for n in und))
    # ---- addresses ----
    used = set(); todo = [top]; body = {m[1]: m[0] for m in re.finditer(r'^define [^\n]*?@"?([\w.$-]+)"?\(.*?^\}', ll, re.S | re.M)}; line = {m[1]: m[0] for m in re.finditer(r'^@"?([\w.$-]+)"? = .*$', ll, re.M)}
    if re.search(r"= [us]?(div|rem) ", ll) or 1: todo += [f for f in keep if f in body]
    while todo:
        f = todo.pop()
        if f in used: continue
        used.add(f); todo += re.findall(r'@"?([\w.$-]+)"?', body.get(f, "") + line.get(f, ""))
    ll = "\n".join(l for l in ll.split("\n") if not (l[:1] == "@" and re.match(r'@"?([\w.$-]+)"?', l)[1] not in used))
    addr = {}; at = 4
    for f in body: addr[f] = at; at += 4
    if image: addr.update((f, image.addr[f]) for f in body if f in image.addr)
    at = max(64, at + 15 & ~15); types = {m[1]: m[2] for m in re.finditer(r'^%"?([\w.$-]+)"? = type (.*)$', ll, re.M)}; G = {}
    for n, l in line.items():
        if n not in used: continue
        m = re.search(r"\b(global|constant) (.*)$", l); q = P(re.sub(r", (align|section|comdat)\b.*$", "", m[2]), types); G[n] = [q, q.type(), m[1]]
    use = collections.Counter(re.findall(r'(?:load|store) [^\n]*ptr @([\w.$-]+)(?:,|$)', ll, re.M)); vs = [v for v, _ in use.most_common() if v in G and re.fullmatch(r"\('i', 32\)", str(G[v][1])) and G[v][2] == "global"]
    must = [v for v in ("__hi", "__frames") if v in vs]; vs = must + [v for v in vs if v not in must][:nvar]
    mine = [n for n in vs + [g for g in G if g not in vs] if not (image and n in image.addr and G[n][2] == "global" and image.kind.get(n) == line_type(line[n]))]
    if image: addr.update((n, image.place(n, size(G[n][1]))) for n in G if n not in mine)
    for n in mine: addr[n] = at; at += max(4, size(G[n][1]) + 3 & ~3)
    tables = set(re.findall(r'@"?([\w.$-]+)"?', ' '.join(l.split(' = ', 1)[1] for n, l in line.items() if n in used)))
    p = Program(); p.G, p.addr, p.top, p.ll = G, addr, top, ll; open(W("p.ll"), "w").write(ll)
    N = steps.Steps; N.AB = AB; N.size = (cols, rows); N.shows = bool(screen); N.targets = callees(ll); os.environ["TUNE"] = str(tune); N.tune.__defaults__ = (tune,)
    c = p.c = N(ll, top, addr, lambda a, n: b"\0" * n, regvars=vs, taken=[f for f in body if f in tables or image and f in image.hit], live_start=True, local_base=at, stack=None); p.screen, p.SC, p.AB = screen, SC, AB
    rec = bool(c.recursive); p.stack = c.stack if rec else c.local + 3 & ~3; room = p.room = stack or 2048; e = p.stack + (room if rec else 0); p.frames = e; e += room if deep else 0; p.heap = e + 7 & ~7; p.uses_heap = "__heap_lo" in G; p.image = image
    if image and p.heap > image.low: die(f"the first {p.heap:,} bytes of the start memory are needed, but its variables begin at {image.low:,}")
    p.mine = set(mine); p.used = p.heap + (2048 if p.uses_heap else 0); return p
def callees(ll):
    """calls through pointers of which LLVM found out where they can go"""
    md = {m[1]: re.findall(r"@([\w.$-]+)", m[2]) for m in re.finditer(r"^!(\d+) = !\{((?:ptr @[\w.$-]+(?:, )?)+)\}$", ll, re.M)}; r = {}; f = None
    for l in ll.split("\n"):
        if m := re.match(r'define[^@]*@"?([\w.$-]+)"?\(', l): f = m[1]
        elif (m := re.search(r"call [^@%]*%([\w.$-]+)\(.*!callees !(\d+)", l)) and m[2] in md: r[f"%{f}${m[1]}"] = md[m[2]]
    return r
def opt_light(ll, d):
    open(d + "/x.ll", "w").write(ll); return run("opt", "-S", "-passes=instcombine<no-verify-fixpoint>,early-cse", d + "/x.ll", "-o", "-")
def rec_(c): return int('@stack' in c.ram)
def finish(p):
    """the memory at the start, and the description of the circuit for the next steps"""
    c = p.c; p.comb = c.comb(); M = bytearray(p.bytes)
    if p.image: M[:len(p.image.mem)] = p.image.mem
    c.objs.update({"@" + n: dict(base=a, size=0) for n, a in p.addr.items() if "@" + n not in c.objs}); c.types = c.types
    for n, (q, t, _) in p.G.items():
        if n not in p.mine: continue
        b = bytearray(size(t)); c.const(q, t, b, 0); M[p.addr[n]:p.addr[n]+len(b)] = b
    w = lambda n, v: M.__setitem__(slice(p.addr[n], p.addr[n]+4), v.to_bytes(4, "little"))
    for n, v in (("__heap_lo", p.heap), ("__heap_hi", p.image.low & ~7 if p.image else p.bytes), ("__frames", p.frames)):
        if n in p.G: w(n, v)
    for a, v in c.start.items(): M[a:a+4] = int(v).to_bytes(4, "little")
    wait = None
    f = [b for b in c.cuts if c.fn_of[b] == "frame"]
    if f: last = [b for b in f if c.blocks[b][-1].startswith("ret")]; assert len(last) == 1, f; wait = c.num[last[0]]
    p.mem = bytes(M); p.info = dict(group=c.group, ram=[[c.objs[o]["base"], c.objs[o]["size"], o] for o in c.ram], start={}, halt=c.halt, fetched=[c.ram.index(o) for o in c.fetched], wait=wait, screen=p.screen, SC=p.SC, AB=p.AB, A=p.A, steps=len(c.cuts), functions=len(c.fns), used=p.used, heap=[p.heap, p.bytes] if p.uses_heap else None, tops=[p.stack + p.room]*rec_(c) + [p.frames + p.room]*('__frames' in p.G), room=p.room, recursive=c.recursive)
