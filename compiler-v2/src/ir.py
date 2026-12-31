#!/usr/bin/env python3
"""ir.py - reads LLVM's text: types, constants, structs, variables, blocks, and which value is needed where.
steps.py builds on it. (It began as c2fsm.py of the compiler in ../compiler; what only that one needs is still in here.)"""
import argparse, json, os, re, subprocess, sys, tempfile

FLAGS = ["--target=riscv32", "-fsigned-char", "-ffreestanding", "-fno-builtin", "-fwrapv", "-w", "-S", "-emit-llvm",
         "-fno-vectorize", "-fno-slp-vectorize", "-fno-discard-value-names", "-fno-jump-tables", "-fno-unroll-loops"]
for o in ("inline-threshold=1000000", "unroll-threshold=0", "unroll-allow-peeling=false", "disable-lftr", "indvars-widen-indvars=false"):
    FLAGS += ["-mllvm", "-" + o]
PTR = 32
TIMER = 16           # bits of timer()
ROWS = 32            # height of the screen, for screen_add
def die(m): sys.exit("clife: " + m)

# ---------------- types and constants ----------------
OPT = set(os.environ.get("OPT", "").split(","))
class P:
    """tiny cursor parser for LLVM types and constants"""
    def __init__(s, t, types): s.t, s.i, s.types = t, 0, types
    def ws(s):
        while s.i < len(s.t) and s.t[s.i] in " \n\t": s.i += 1
    def eat(s, x):
        s.ws()
        if s.t.startswith(x, s.i): s.i += len(x); return True
        return False
    def need(s, x):
        if not s.eat(x): die(f"cannot parse '{s.t[s.i:s.i+50]}' (wanted {x})")
    def re(s, r):
        s.ws(); m = re.compile(r).match(s.t, s.i)
        if m: s.i = m.end()
        return m
    def type(s):
        if m := s.re(r"i(\d+)\b"): return ("i", int(m[1]))
        if s.re(r"ptr\b"): return ("i", PTR)
        if s.eat("["):
            n = int(s.re(r"\d+")[0]); s.need("x"); t = s.type(); s.need("]"); return ("a", n, t)
        pk = s.eat("<{")
        if pk or s.eat("{"):
            f = []
            while not s.eat("}>" if pk else "}"): f.append(s.type()); s.eat(",")
            return ("s", tuple(f), pk)
        if m := s.re(r'%"?([\w.$-]+)"?'): return P(s.types[m[1]], s.types).type()
        if s.re(r"void\b"): return ("void",)
        die(f"unsupported type near '{s.t[s.i:s.i+40]}' (floats and vectors are not supported)")

def split(t):
    """split at commas that are not inside brackets"""
    out, d, cur = [], 0, ""
    for ch in t:
        if ch in "([{<": d += 1
        if ch in ")]}>": d -= 1
        if ch == "," and d == 0: out.append(cur.strip()); cur = ""
        else: cur += ch
    return out + [cur.strip()]

def size(t): 
    if t[0] == "i": return max(1, (t[1] + 7) // 8)
    if t[0] == "a": return t[1] * size(t[2])
    return layout(t)[1]
def align(t):
    if t[0] == "i": return size(t)
    if t[0] == "a": return align(t[2])
    return 1 if t[2] else max([align(f) for f in t[1]] or [1])
def layout(t):
    off, o = [], 0
    for f in t[1]:
        a = 1 if t[2] else align(f); o = -(-o // a) * a; off.append(o); o += size(f)
    a = align(t); return off, -(-o // a) * a

class Compiler:
    def __init__(s, ll, top, outw, inw):
        s.lines, s.outw, s.inw, s.n = [], outw, inw, 0; s.adds = []; s.hastimer = '@timer(' in ll
        s.sw = ROWS if "@screen_add(" in ll else 64 if re.search(r"call void @screen2?\([^\n]*i64", ll) else 32      # rows one display call can carry
        s.types = {m[1]: m[2] for m in re.finditer(r'^%"?([\w.$-]+)"? = type (.*)$', ll, re.M)}
        s.objs = {}                 # name -> dict(base,size,init,const)
        s.parse_globals(ll)
        m = re.search(r"^define[^\n]*? (?:i(\d+)|void|ptr) @" + re.escape(top) + r"\((.*?)\)[^\n]*\{\n(.*?)^\}", ll, re.S | re.M)
        if not m: die(f"function {top} not found")
        s.args = {}
        for a in filter(None, (x.strip() for x in m[2].split(","))):
            q = re.match(r"i(\d+)\b.*?(%[\w.]+)$", a) or die(f"parameter '{a}' is not an integer")
            s.args[q[2]] = int(q[1])
        s.parse_body(m[3])
        s.analyse(); s.emit()

    # ---- memory objects ----
    def add_obj(s, name, sz, init, const):
        s.objs[name] = dict(base=(len(s.objs) + 1) << 16, size=sz, init=init, const=const)
    def parse_globals(s, ll):
        todo = []
        for m in re.finditer(r'^@"?([\w.$-]+)"? = ([^\n]*?)\b(global|constant) (.*)$', ll, re.M):
            if "external" in m[2]: die(f"external variable {m[1]}")
            p = P(m[4], s.types); t = p.type(); s.add_obj("@" + m[1], size(t), None, m[3] == "constant"); todo.append(("@" + m[1], p, t))
        for n, p, t in todo:
            b = bytearray(size(t)); s.const(p, t, b, 0); s.objs[n]["init"] = b
    def const(s, p, t, b, o):
        if p.eat("zeroinitializer") or p.eat("undef") or p.eat("poison"): return
        if t[0] == "i":
            v = s.const_int(p); b[o:o+size(t)] = (v % (1 << 8*size(t))).to_bytes(size(t), "little"); return
        if p.eat('c"'):
            for k in range(t[1]):
                if p.t[p.i:p.i+2] == "\\\\": b[o+k] = 92; p.i += 2
                elif p.t[p.i] == "\\": b[o+k] = int(p.t[p.i+1:p.i+3], 16); p.i += 3
                else: b[o+k] = ord(p.t[p.i]); p.i += 1
            p.need('"'); return
        end = "]" if t[0] == "a" else "}>" if t[2] else "}"
        p.need("[" if t[0] == "a" else "<{" if t[2] else "{"); k = 0
        while not p.eat(end):
            f = p.type(); s.const(p, f, b, o + (k*size(t[2]) if t[0] == "a" else layout(t)[0][k])); k += 1; p.eat(",")
    def const_int(s, p):
        if m := p.re(r"-?\d+"): return int(m[0])
        for w, v in (("true", 1), ("false", 0), ("null", 0), ("undef", 0), ("poison", 0)):
            if p.re(w + r"\b"): return v
        if m := p.re(r'@"?([\w.$-]+)"?'):
            if "@" + m[1] not in s.objs: die(f"address of {m[1]} (function pointers are not supported)")
            return s.objs["@" + m[1]]["base"]
        if p.re(r"getelementptr\b[\w ]*(?:\([^()]*\) )?\("):
            t = p.type(); p.need(","); p.type(); base = s.const_int(p); idx = []
            while p.eat(","): p.re("inrange "); p.type(); idx.append(s.const_int(p))
            p.need(")"); return base + sum(c + (0 if i is None else int(i) * k) for c, i, k in s.gep_terms(t, [str(i) for i in idx]))
        die(f"unsupported constant '{p.t[p.i:p.i+50]}'")
    def gep_terms(s, t, idx):
        """byte offset as [(constant, index-or-None, scale)]"""
        r = [(0, idx[0], size(t))]
        for i in idx[1:]:
            if t[0] == "a": t = t[2]; r.append((0, i, size(t)))
            else: r.append((layout(t)[0][int(i)], None, 0)); t = t[1][int(i)]
        return r

    # ---- function body ----
    def parse_body(s, body):
        body = re.sub(r"\[\n(.*?)\n\s*\]", lambda k: "[" + k[1].replace("\n", " ") + "]", body, flags=re.S)
        s.blocks, cur, nout, s.screen, s.scr = {}, None, 0, False, []; s.mems = []; s.usemem = False; s.cuts = []; s.typ = dict(s.args); s.deff = {}
        origin = {}
        for raw in body.splitlines():
            l = re.sub(r";.*$", "", raw).strip(); l = re.sub(r"(, | )![\w.]+ .*$|, !\S+.*$|( #\d+)+$", "", l).strip()
            if not l or l.startswith("#dbg"): continue
            if k := re.match(r'"?([\w.$-]+)"?:$', l): cur = orig = "%" + k[1]; s.blocks[cur] = []; origin[cur] = cur; continue
            if cur is None: cur = orig = "%entry"; s.blocks[cur] = []; origin[cur] = cur
            if re.match(r"(tail |notail )?call void @llvm\.(assume|lifetime|experimental|dbg)", l): continue
            if re.search(r"call [^@]*@out\(", l):
                nout += 1; new = f"{cur}.out{nout}"
                s.blocks[cur] += [l, f"br label {new}"]; s.blocks[new] = []; s.cuts.append(new)
                origin[orig] = new; cur = new; continue
            if re.search(r"call [^@]*@screen_add\(", l):
                nout += 1; a = f"{cur}.add{nout}"; s.blocks[cur] += [l, f"br label {a}"]; s.blocks[a] = []; s.cuts.append(a); origin[orig] = a; cur = a; continue
            if re.search(r"call [^@]*@screen(2|_show)?\(", l):       # two clocks, so the data lines hold still while the pixels latch
                nout += 1; a, b2 = f"{cur}.scr{nout}", f"{cur}.scr{nout}b"
                s.blocks[cur] += [l, f"br label {a}"]; s.blocks[a] = [f"br label {b2}"]; s.blocks[b2] = []; s.cuts += [a, b2]
                origin[orig] = b2; cur = b2; s.screen = True; continue
            if q := re.search(r"call [^@]*@mem_(get|set)\(", l):     # the address needs one clock to itself; what was read is kept in a register
                nout += 1; a = f"{cur}.mem{nout}"; s.usemem = True; g = q[1] == "get"
                s.blocks[cur] += ([re.sub(r"^%\S+ = ", "", l)] if g else [l]) + [f"br label {a}"]; s.cuts.append(a)
                if g:
                    b2 = a + "b"; s.blocks[a] = [l.split(" = ")[0] + " = call i8 @mem_q()", f"br label {b2}"]; s.blocks[b2] = []; s.cuts.append(b2); a = b2
                else: s.blocks[a] = []
                origin[orig] = a; cur = a; continue
            if m := re.match(r"(%[\w.$-]+) = alloca (.*?)(?:, align \d+)?$", l):
                p = P(m[2], s.types); t = p.type()
                if p.t[p.i:].strip(" ,"): die("variable-length array")
                s.add_obj(m[1], size(t), None, False); continue
            s.blocks[cur].append(l)
        s.phi_from = origin          # a phi names the original predecessor; its last piece is what branches
        s.entry = next(iter(s.blocks))
        s.again()
        s.succ = {b: list(dict.fromkeys(re.findall(r"label (%[\w.$-]+)", v[-1]))) for b, v in s.blocks.items()}
        for b, v in s.blocks.items():
            for l in v:
                if m := re.match(r"(%[\w.$-]+) = ", l): s.deff[m[1]] = b
    def again(s):
        """a value that is only another one shifted, cut or widened is worked out again where it is needed, not kept in a register"""
        cheap = re.compile(r"(%[\w.$-]+) = (?:(?:zext|sext|trunc|freeze)\b.*|(?:shl|lshr|ashr|and|or|xor|add)\b[\w ]* i\d+ %[\w.$-]+, -?\d+" + getattr(s, "CHEAP", "") + r")$")
        n = 0; ph = re.compile(r"\[ ?([^,\]]+), (%[\w.$-]+) ?\]")
        while True:
            defs = {}; new = 0
            for b, v in s.blocks.items():
                for l in v:
                    if m := cheap.match(l): defs[m[1]] = (b, l)
            for b, v in s.blocks.items():
                k = next((i for i, l in enumerate(v) if " = phi " not in l), len(v)); add = {}; own = {}
                def copy(x, where, at_end):
                    nonlocal n, new
                    if (x, where) in made: return made[x, where]
                    n += 1; new += 1; y = f"%again{n}"; made[x, where] = y; l = y + defs[x][1][len(x):]
                    if at_end: s.blocks[where].insert(len(s.blocks[where]) - 1, l)
                    else: s.blocks[where].insert(next((i for i, q in enumerate(s.blocks[where]) if " = phi " not in q), 0), l)
                    return y
                made = {}
                for i, l in enumerate(list(v)):
                    if " = phi " in l:
                        def f(m):
                            p = s.phi_from.get(m[2], m[2]); x = m[1].strip()
                            return m[0] if x not in defs or defs[x][0] == p or p not in s.blocks or p == b else f"[ {copy(x, p, True)}, {m[2]} ]"
                        q = ph.sub(f, l)
                    else:
                        head, eq, rest = l.partition(" = ") if re.match(r"%[\w.$-]+ = ", l) else ("", "", l)
                        q = head + eq + re.sub(r"%[\w.$-]+", lambda m: copy(m[0], b, False) if m[0] in defs and defs[m[0]][0] != b else m[0], rest)
                    if q != l: v[v.index(l)] = q
            if not new: break
        while True:                                  # drop what nobody uses any more
            used = {x for v in s.blocks.values() for l in v for x in re.findall(r"%[\w.$-]+", l.partition(" = ")[2] if re.match(r"%[\w.$-]+ = ", l) else l)}; gone = 0
            for b, v in s.blocks.items():
                w = [l for l in v if not ((m := cheap.match(l)) and m[1] not in used)]; gone += len(v) - len(w); s.blocks[b] = w
            if not gone: break
    def analyse(s):
        col, st = {}, [(s.entry, iter(s.succ[s.entry]))]; col[s.entry] = 1; heads = set()
        while st:                                   # back edges of a DFS cut every cycle
            b, it = st[-1]
            for x in it:
                if col.get(x) == 1: heads.add(x)
                elif x not in col: col[x] = 1; st.append((x, iter(s.succ[x]))); break
            else: col[b] = 2; st.pop()
        s.blocks = {b: v for b, v in s.blocks.items() if b in col}
        s.cuts = [s.entry] + [b for b in s.blocks if b != s.entry and (b in heads or b in s.cuts)]
        if s.entry in heads: die("internal: entry is a loop header")
        ce = set(s.cuts); s.pred = {b: [p for p in s.blocks if b in s.succ[p]] for b in s.blocks}
        indeg = {b: 0 if b in ce else len(s.pred[b]) for b in s.blocks}
        todo, s.order = [b for b in s.blocks if not indeg[b]], []
        while todo:
            b = todo.pop(); s.order.append(b)
            for x in s.succ[b]:
                if x not in ce:
                    indeg[x] -= 1
                    if not indeg[x]: todo.append(x)
        # liveness of SSA values
        s.phis, use, phiuse = {}, {b: set() for b in s.blocks}, {b: set() for b in s.blocks}
        for b, v in s.blocks.items():
            s.phis[b] = []
            for l in v:
                if m := re.match(r"(%[\w.$-]+) = phi (.*?) \[ ?(.*)$", l):
                    w = P(m[2], s.types).type()[1]; s.typ[m[1]] = w
                    arms = {s.phi_from.get(pb, pb): x for x, pb in (split(y) for y in re.split(r" \], \[ ", m[3].rstrip("] ")))}
                    s.phis[b].append((m[1], w, arms))
                    for pb, x in arms.items():
                        if x in s.deff and pb in s.blocks: phiuse[pb].add(x)
                else:
                    rhs = l.split(" = ", 1)[-1] if re.match(r"%\S+ = ", l) else l
                    use[b] |= {x for x in re.findall(r"%[\w.$-]+", rhs) if x in s.deff}
        dfn = {b: {v for v, d in s.deff.items() if d == b} for b in s.blocks}
        live = {b: set() for b in s.blocks}; ch = True
        while ch:
            ch = False
            for b in s.blocks:
                o = set(phiuse[b])
                for x in s.succ[b]: o |= live[x]
                n = (o | use[b]) - dfn[b]
                if n != live[b]: live[b] = n; ch = True
        s.live = live
        s.reach = {}                                  # blocks reachable inside one clock
        for d in s.blocks:
            seen, st = {d}, [d]
            while st:
                for x in s.succ[st.pop()]:
                    if x not in ce and x not in seen: seen.add(x); st.append(x)
            s.reach[d] = seen

    # ---- verilog ----
    def wire(s, w, e):
        s.n += 1; n = f"n{s.n}"; s.lines.append(f"  wire [{w-1}:0] {n} = {e};"); return n
    def val(s, x, w, b):
        """operand x of width w as seen from block b"""
        x = x.strip()
        if x in s.args: return s.argw[x]
        if x in s.objs: return f"{w}'d{s.objs[x]['base']}"
        if not x.startswith("%"): return f"{w}'d{s.const_int(P(x, s.types)) % (1 << w)}"
        if x not in s.deff: die(f"unknown value {x}")
        k = (x, b)
        if k in s.cache: return s.cache[k]
        d = s.deff[x]; cs = []                        # cuts that can get to b this clock without passing d
        for c in s.cuts:
            if c == d: continue
            seen, st = {c}, [c]
            while st:
                for y in s.succ[st.pop()]:
                    if y != d and y not in s.cuts and y not in seen: seen.add(y); st.append(y)
            if b in seen: cs.append(c)
        if d == b: cs = []
        r = None
        for c in cs:
            if x not in s.slot[c]: continue           # value not needed on that path
            q = s.slotwire(s.slot[c][x])
            r = q if r is None or r == q else s.wire(w, f"{s.at[c]} ? {q} : {r}")
        if b in s.reach[d] or d == b:
            r = s.vals[x] if r is None else s.wire(w, f"{s.act[d]} ? {s.vals[x]} : {r}")
        if r is None: die(f"internal: no source for {x} in {b}")
        s.cache[k] = r; return r
    def slotwire(s, k): return f"r{k}"
    def points_to(s):
        """which objects can each pointer reach (flow-insensitive)"""
        src = {}; al = set(s.objs)
        for b, v in s.blocks.items():
            for l in v:
                if m := re.match(r"(%[\w.$-]+) = (.*)$", l): src[m[1]] = set(re.findall(r'[%@][\w.$-]+', re.sub(r"\], |label %\S+", " ", m[2]))), m[2].startswith("load ")
        pt = {v: set() for v in src}; ch = True
        while ch:
            ch = False
            for v, (ops, isload) in src.items():
                n = set()
                if isload: n = al if m_ptr.get(v) else set()
                else:
                    for o in ops: n |= {o} if o in al else pt.get(o, set())
                if not n <= pt[v]: pt[v] |= n; ch = True
        s.pt = pt
    def targets(s, x):
        t = {o for o in re.findall(r'[%@][\w.$-]+', x) if o in s.objs}
        for o in re.findall(r"%[\w.$-]+", x): t |= s.pt.get(o, set())
        return sorted(t, key=list(s.objs).index)
    def load(s, w, ptr, b, mem):
        nb = max(1, (w+7)//8); a = s.val(ptr, PTR, b); arms = []
        ts = s.targets(ptr)
        if not ts: die(f"load through unknown pointer {ptr}")
        for o in ts:
            O = s.objs[o]; cnt = O["size"] // nb
            if cnt == 0: continue
            bits = max(1, (cnt-1).bit_length()); sh = nb.bit_length() - 1
            s.n += 1; q = f"m{s.n}"; ix = s.wire(PTR, f"{a} - {PTR}'d{O['base']}")
            s.lines += [f"  reg [{8*nb-1}:0] {q};", f"  always @* case ({ix}[{bits+sh-1}:{sh}])"]
            for k in range(cnt):
                e = (f"{8*nb}'d{int.from_bytes(O['init'][k*nb:k*nb+nb], 'little')}" if O["const"] else f"{mem[o]}[{8*nb*k+8*nb-1}:{8*nb*k}]")
                s.lines.append(f"    {bits}'d{k}: {q} = {e};" if k < cnt-1 or cnt == 1 << bits else f"    default: {q} = {e};")
            if cnt == 1: s.lines.append(f"    default: {q} = {q if False else e};")
            s.lines.append("  endcase"); arms.append((O["base"] >> 16, q))
        r = arms[-1][1]
        for base, q in arms[:-1]: r = s.wire(8*nb, f"{a}[31:16] == 16'd{base} ? {q} : {r}")
        return s.wire(w, f"{r}[{w-1}:0]")
    def store(s, w, v, ptr, b, mem, a=None):
        nb = max(1, (w+7)//8); a = a or s.val(ptr, PTR, b); ts = s.targets(ptr)
        if not ts: die(f"store through unknown pointer {ptr}")
        v = s.wire(8*nb, v)
        for o in ts:
            O = s.objs[o]; cnt = O["size"] // nb
            if O["const"]: continue
            parts = [f"({a} == {PTR}'d{O['base'] + k*nb} ? {v} : {mem[o]}[{8*nb*k+8*nb-1}:{8*nb*k}])" for k in range(cnt)]
            if O["size"] > cnt*nb: parts.append(f"{mem[o]}[{8*O['size']-1}:{8*nb*cnt}]")
            mem[o] = s.wire(8*O["size"], "{" + ", ".join(reversed(parts)) + "}")
    def emit(s):
        s.argw = {a: re.sub(r"\W", "_", a[1:]) for a in s.args}
        ports = [f"input [{w-1}:0] {s.argw[a]}" for a, w in s.args.items()]
        s.scan_types(); s.points_to()
        # one slot table per cut; slots are shared between cuts to save registers
        # values that pass into each other (through a phi) get the same slot when they are never needed at the same moment,
        # so that a value stays where it is instead of moving from register to register
        at = {}                                                     # value -> cuts where it is kept
        for c in s.cuts:
            for v in ([v for v, _, _ in s.phis[c]] if c != s.entry else []) + sorted(s.live[c]): at.setdefault(v, set()).add(c)
        up = {}; mem_ = {}
        def find(v):
            while up.setdefault(v, v) != v: v = up[v]
            return v
        W_ = {}; kept = {}
        def info(v):
            r = find(v)
            if r not in mem_: mem_[r] = set(at.get(v, ())); W_[r] = s.typ[v]
            return r
        for ph in sorted(((b, p) for b in s.blocks for p in s.phis[b]), key=lambda q: (q[0] not in s.cuts, -q[1][1])):
            for x in ph[1][2].values():
                if x not in s.typ or x in s.args: continue
                a, b = info(ph[1][0]), info(x)
                if a != b and W_[a] == W_[b] and not mem_[a] & mem_[b]: up[b] = a; mem_[a] |= mem_[b]
        slots, busy, home = [], [], {}
        for r in sorted({info(v) for v in at}, key=lambda r: (-len(mem_[r]), r)):
            k = next((k for k, w in enumerate(slots) if w == W_[r] and not busy[k] & mem_[r]), None)
            if k is None: slots.append(W_[r]); busy.append(set()); k = len(slots) - 1
            busy[k] |= mem_[r]; home[r] = k
        s.slot = {c: {} for c in s.cuts}
        for v, cs in at.items():
            for c in cs: s.slot[c][v] = home[find(v)]
        halt = len(s.cuts); pcw = halt.bit_length()
        rams = [o for o, O in s.objs.items() if not O["const"]]
        regs = [("pc", pcw), ("out_new", 1), ("out", s.outw)] + ([("scr_new", 1), ("scr_x", 8), ("scr_bits", s.sw), ("scr_hi", s.sw)] if s.screen else []) + ([("mem_we", 1), ("mem_a", 16), ("mem_d", 8)] if s.usemem else []) + ([("timer", TIMER)] if s.hastimer else []) + [(f"r{k}", w) for k, w in enumerate(slots)] + \
               [(f"ram{i}", 8*s.objs[o]["size"]) for i, o in enumerate(rams)]
        s.cache, s.vals, s.act, s.at = {}, {}, {}, {}
        for i, c in enumerate(s.cuts): s.at[c] = s.wire(1, f"pc == {pcw}'d{i}")
        edges = {}; memout = {}; outs = []; rets = []
        for b in s.order:
            if b in s.cuts:
                s.act[b] = s.at[b]
                mem = {o: f"ram{i}" for i, o in enumerate(rams)}
                if b == s.entry:
                    mem = {o: s.wire(8*s.objs[o]["size"], f"{8*s.objs[o]['size']}'h{int.from_bytes(s.objs[o]['init'] or b'', 'little'):x}") for o in rams}
                else:
                    for v, w, _ in s.phis[b]: s.vals[v] = s.slotwire(s.slot[b][v])
            else:
                es = [(p, edges[p, b]) for p in s.pred[b]]
                s.act[b] = s.wire(1, " | ".join(e for _, e in es))
                mem = {}
                for o in rams:
                    r = memout[es[-1][0]][o]
                    for p, e in es[:-1]:
                        if memout[p][o] != r: r = s.wire(8*s.objs[o]["size"], f"{e} ? {memout[p][o]} : {r}")
                    mem[o] = r
                for v, w, arms in s.phis[b]:
                    good = [(p, e) for p, e in es if arms[p] not in ("undef", "poison")] or es
                    r = s.val(arms[good[-1][0]], w, good[-1][0])
                    for p, e in good[:-1]: r = s.wire(w, f"{e} ? {s.val(arms[p], w, p)} : {r}")
                    s.vals[v] = r
            mem = dict(mem)
            for l in s.blocks[b]:
                if " = phi " in l: continue
                s.inst(l, b, mem, edges, outs, rets)
            memout[b] = mem
        # next state
        ce = [(p, h, edges[p, h]) for p in s.order for h in s.succ[p] if h in s.cuts]
        def mux(w, arms, hold):
            r = hold
            if arms and hold is None: r = arms[-1][1]; arms = arms[:-1]
            for e, v in arms:
                if v != r: r = s.wire(w, f"{e} ? {v} : {r}")
            return r
        nx = {"pc": mux(pcw, [(e, f"{pcw}'d{s.cuts.index(h)}") for _, h, e in ce] + [(e, f"{pcw}'d{halt}") for e, _ in rets], "pc")}
        ov = outs + [(e, v) for e, v in rets if v]
        nx["out_new"] = s.wire(1, " | ".join([e for e, _ in ov] or ["1'd0"])); nx["out"] = mux(s.outw, ov, "out")
        if s.screen:
            nx["scr_new"] = s.wire(1, " | ".join(e for e, *_ in s.scr))
            nx["scr_x"] = mux(8, [(e, x) for e, x, _, _ in s.scr], "scr_x")
            if s.adds:
                e = s.wire(1, " | ".join(q for q, _ in s.adds)); v = s.adds[0][1] if len(s.adds) == 1 else mux(8, s.adds, None)
                for nm, k in (("scr_bits", 0), ("scr_hi", 1)): nx[nm] = s.wire(s.sw, f"{e} ? {{{v}[{6+k}], {v}[{4+k}], {v}[{2+k}], {v}[{k}], {nm}[{s.sw-1}:4]}} : {nm}")
            else:
                nx["scr_bits"] = mux(s.sw, [(e, v) for e, _, v, _ in s.scr], "scr_bits"); nx["scr_hi"] = mux(s.sw, [(e, v) for e, _, _, v in s.scr], "scr_hi")
        if s.hastimer: nx["timer"] = s.wire(TIMER, f"timer + {TIMER}'d1")
        if s.usemem:
            nx["mem_we"] = s.wire(1, " | ".join([e for e, _, v in s.mems if v] or ["1'd0"])); nx["mem_a"] = mux(16, [(e, x) for e, x, _ in s.mems], "mem_a")
            nx["mem_d"] = mux(8, [(e, v) for e, _, v in s.mems if v], "mem_d")
        for k, w in enumerate(slots):
            arms = []
            for p, h, e in ce:
                for v, kk in s.slot[h].items():
                    if kk != k: continue
                    ph = next((a for x, _, a in s.phis[h] if x == v), None)
                    arms.append((e, s.val(ph[p] if ph else v, w, p)))
            nx[f"r{k}"] = mux(w, arms, f"r{k}" if "hold" in OPT else f"{w}'d0" if "zero" in OPT else None)      # a value nobody needs any more stays as it is
        for i, o in enumerate(rams): nx[f"ram{i}"] = mux(8*s.objs[o]["size"], [(e, memout[p][o]) for p, h, e in ce], f"ram{i}")
        ports += [f"input [{s.inw-1}:0] in_pins"] + (["input [7:0] mem_q"] if s.usemem else []) + [f"input [{w-1}:0] {r}" for r, w in regs] + [f"output [{w-1}:0] {r}_next" for r, w in regs]
        s.verilog = "module top(" + ", ".join(ports) + ");\n" + "\n".join(s.lines) + "\n" + \
            "".join(f"  assign {r}_next = {nx[r]};\n" for r, _ in regs) + "endmodule\n"
        s.regs = regs; s.info = dict(cuts=s.cuts, bits=sum(w for _, w in regs))
    def scan_types(s):
        global m_ptr; m_ptr = {}
        for v in s.blocks.values():
            for l in v:
                if m := re.match(r"(%[\w.$-]+) = (.*)$", l):
                    d, o = m[1], m[2]
                    if o.startswith("icmp"): w = 1
                    elif o.startswith("getelementptr") or o.startswith("alloca"): w = PTR
                    elif q := re.search(r" to (i\d+|ptr)$", o): w = PTR if q[1] == "ptr" else int(q[1][1:])
                    elif q := re.match(r"select i1 \S+, (i\d+|ptr)", o): w = PTR if q[1] == "ptr" else int(q[1][1:])
                    elif q := re.match(r"(?:load(?: volatile)?|phi|freeze|(?:tail |notail )?call|\w+)\b.*?\b(i\d+|ptr)\b", o):
                        w = PTR if q[1] == "ptr" else int(q[1][1:]); m_ptr[d] = q[1] == "ptr"
                    else: die(f"unsupported: {l}")
                    s.typ[d] = w
    BIN = {"add":"+","sub":"-","mul":"*","and":"&","or":"|","xor":"^","shl":"<<","lshr":">>","udiv":"/","urem":"%"}
    CMP = {"eq":"==","ne":"!=","gt":">","ge":">=","lt":"<","le":"<="}
    def inst(s, l, b, mem, edges, outs, rets):
        A = s.act[b]; m = re.match(r"(%[\w.$-]+) = (.*)$", l); d, op = (m[1], m[2]) if m else (None, l)
        op = re.sub(r"\b(nuw|nsw|exact|disjoint|nneg|samesign|noundef|signext|zeroext|tail|notail|inbounds|volatile|inrange|nusw)\b ?|range\([^)]*\) ?", "", op)
        op = re.sub(r", align \d+", "", op).strip()
        W = lambda t: PTR if t == "ptr" else int(t[1:]); V = lambda x, w: s.val(x, w, b)
        def put(e): s.vals[d] = s.wire(s.typ[d], e)
        def edge(t, c): edges[b, t] = c if (b, t) not in edges else s.wire(1, f"{edges[b, t]} | {c}")
        if r := re.match(r"br label (\S+)$", op): return edge(r[1], A)
        if r := re.match(r"br i1 (\S+), label (\S+), label (\S+)$", op):
            c = V(r[1], 1); edge(r[2], s.wire(1, f"{A} & {c}")); return edge(r[3], s.wire(1, f"{A} & ~{c}"))
        if r := re.match(r"switch i(\d+) (\S+), label (\S+) \[(.*)\]$", op):
            w = int(r[1]); x = V(r[2], w); h = []
            for v, t in re.findall(r"i\d+ (\S+), label (\S+)", r[4]):
                h.append(s.wire(1, f"{x} == {V(v, w)}")); edge(t, s.wire(1, f"{A} & {h[-1]}"))
            return edge(r[3], s.wire(1, f"{A} & ~({' | '.join(h or [chr(49)+chr(39)+'d0'])})"))
        if op == "unreachable": return
        if op == "ret void": return rets.append((A, None))
        if r := re.match(r"ret (i\d+) (.*)$", op): return rets.append((A, s.resize(V(r[2], W(r[1])), W(r[1]), s.outw)))
        if r := re.match(r"call void @out\(i(\d+) (.*)\)$", op): return outs.append((A, s.resize(V(r[2], int(r[1])), int(r[1]), s.outw)))
        if r := re.match(r"call void @screen2?\((.*)\)$", op):
            v = [s.resize(V(z.split(" ")[1], W(z.split(" ")[0])), W(z.split(" ")[0]), k) for z, k in zip(split(r[1]), (8, s.sw, s.sw))]
            return s.scr.append((A, v[0], v[1], v[2] if len(v) > 2 else f"{s.sw}'d0"))
        if r := re.match(r"call void @screen_add\(i(\d+) (.*)\)$", op): return s.adds.append((A, s.resize(V(r[2], int(r[1])), int(r[1]), 8)))
        if r := re.match(r"call void @screen_show\(i(\d+) (.*)\)$", op): return s.scr.append((A, s.resize(V(r[2], int(r[1])), int(r[1]), 8), None, None))
        if op == "call i32 @timer()": s.usetimer = True; return put(s.resize("timer", TIMER, 32))
        if op == "call i8 @mem_q()": return put("mem_q")
        if r := re.match(r"call (?:void|i8) @mem_(get|set)\((.*)\)$", op):
            z = [s.resize(V(q.split(" ")[1], W(q.split(" ")[0])), W(q.split(" ")[0]), k) for q, k in zip(split(r[2]), (16, 8))]
            return s.mems.append((A, z[0], z[1] if r[1] == "set" else None))
        if r := re.match(r"call i(\d+) @in\(", op): return put(s.resize("in_pins", s.inw, int(r[1])))
        if r := re.match(r"(\w+) (i\d+) (.+), (\S+)$", op):
            o, w = r[1], W(r[2])
            if o in s.BIN: return put(f"{V(r[3], w)} {s.BIN[o]} {V(r[4], w)}")
            if o == "ashr": return put(f"$signed({V(r[3], w)}) >>> {V(r[4], w)}")
            if o in ("sdiv", "srem"): return put(f"$signed({V(r[3], w)}) {'/' if o == 'sdiv' else '%'} $signed({V(r[4], w)})")
        if r := re.match(r"icmp (\w+) (i\d+|ptr) (.+)$", op):
            w = W(r[2]); x, y = (V(z, w) for z in split(r[3])); c = r[1]
            if c[0] == "s": x, y = f"$signed({x})", f"$signed({y})"
            return put(f"{x} {s.CMP[c[-2:]]} {y}")
        if op.startswith("select i1 "):
            c, x, y = split(op[10:]); w = W(x.split(" ")[0]); x, y = (z.split(" ", 1)[1] for z in (x, y))
            return put(f"{V(c, 1)} ? {V(x, w)} : {V(y, w)}")
        if r := re.match(r"(zext|sext|trunc|ptrtoint|inttoptr|bitcast) (i\d+|ptr) (.+) to (i\d+|ptr)$", op):
            return put(s.resize(V(r[3], W(r[2])), W(r[2]), W(r[4]), r[1] == "sext"))
        if r := re.match(r"freeze (i\d+|ptr) (.+)$", op): return put(V(r[2], W(r[1])))
        if op.startswith("getelementptr"):
            p = P(op[13:], s.types); t = p.type(); parts = []
            rest = p.t[p.i:].lstrip(", "); assert rest.startswith("ptr ")
            z = split(rest); idx = re.findall(r"i(\d+) ([^,\s]+)", ", ".join(z[1:])); e = V(z[0][4:], PTR)
            wd = [int(w) for w, _ in idx]; ix = [x for _, x in idx]
            for (c, i, k), w in zip(s.gep_terms(t, ix), wd):
                if c: e += f" + {PTR}'d{c}"
                if i is not None and i != "0": e += f" + {s.wire(PTR, s.resize(V(i, w), w, PTR, True))} * {PTR}'d{k}"
            return put(e)
        if r := re.match(r"load (i\d+|ptr), ptr (.+)$", op): s.vals[d] = s.load(W(r[1]), r[2], b, mem); return
        if op.startswith("store "):
            v, p = split(op[6:]); t, v = v.split(" ", 1); w = W(t); return s.store(w, V(v, w), p[4:], b, mem)
        if r := re.match(r"call void @llvm\.mem(set|cpy|move)\.\S+?\((.*)\)$", op):
            a = [re.sub(r"^(ptr|i\d+) (align \d+ |writeonly |readonly |nocapture |nonnull |dereferenceable\(\d+\) )*", "", x.strip()) for x in re.split(r", (?=ptr|i\d)", r[2])]
            if not a[2].isdigit(): die("memset/memcpy with a variable length")
            base = V(a[0], PTR); snap = dict(mem)
            for k in range(int(a[2])):
                if r[1] == "set": v = V(a[1], 8)
                else:
                    s.n += 1; t = f"%cp{s.n}"; s.deff[t] = b; s.pt[t] = set(s.targets(a[1])); s.vals[t] = s.wire(PTR, f"{V(a[1], PTR)} + {PTR}'d{k}")
                    v = s.load(8, t, b, snap)
                s.store(8, v, a[0], b, mem, s.wire(PTR, f"{base} + {PTR}'d{k}"))
            return
        if r := re.match(r"call i(\d+) @llvm\.(\w+(?:\.sat)?)\.i\d+\((.*)\)$", op):
            w, f = int(r[1]), r[2]; a = [V(re.sub(r"^i\d+ ", "", x.strip()), w if not x.strip().startswith("i1 ") else 1) for x in r[3].split(",")]
            x = a[0]; y = a[1] if len(a) > 1 else None; S = lambda q: f"$signed({q})"
            if f in ("umin", "umax"): return put(f"{x} {'<' if f=='umin' else '>'} {y} ? {x} : {y}")
            if f in ("smin", "smax"): return put(f"{S(x)} {'<' if f=='smin' else '>'} {S(y)} ? {x} : {y}")
            if f == "abs": return put(f"{x}[{w-1}] ? -{x} : {x}")
            if f == "ctpop": return put(" + ".join(f"{{{w-1}'d0, {x}[{k}]}}" for k in range(w)))
            if f == "bswap": return put("{" + ", ".join(f"{x}[{8*k+7}:{8*k}]" for k in range(w//8)) + "}")
            if f == "usub.sat": return put(f"{x} > {y} ? {x} - {y} : {w}'d0")
            if f == "uadd.sat": return put(f"{x} > ~{y} ? ~{w}'d0 : {x} + {y}")
            if f in ("fshl", "fshr"):
                sh = s.wire(w, f"{a[2]} % {w}'d{w}")
                e = f"({{{x}, {y}}} << {sh}) >> {w}" if f == "fshl" else f"{{{x}, {y}}} >> {sh}"
                return put(f"({{{w}'d0, {w}'d0}} | ({e}))")
            if f in ("ctlz", "cttz"):
                e = f"{w}'d{w}"
                for k in (range(w) if f == "ctlz" else reversed(range(w))): e = f"{x}[{k}] ? {w}'d{w-1-k if f=='ctlz' else k} : ({e})"
                return put(e)
        if m := re.search(r"call .*?@([\w.]+)\(", op): die(f"call to {m[1]}(): recursion, library calls and malloc are not supported")
        die(f"unsupported: {l}")
    def resize(s, x, f, t, signed=False):
        if t == f: return x
        x = s.wire(f, x)
        if t < f: return s.wire(t, f"{x}[{t-1}:0]")
        return s.wire(t, f"{{{{{t-f}{{{x}[{f-1}]}}}}, {x}}}" if signed else f"{{{t-f}'d0, {x}}}")

def compile_file(src, top, outw=32, inw=8, clang="clang", opt="-Os", keep=None):
    with tempfile.TemporaryDirectory() as t:
        o = os.path.join(t, "o.ll"); r = subprocess.run([*clang.split(), opt, *FLAGS, src, "-o", o], capture_output=True, text=True)
        if r.returncode: die(r.stderr)
        ll = open(o).read()
    if keep: open(keep, "w").write(ll)
    ll = re.sub(r"^.*@tick\(.*\n", "", ll, flags=re.M)     # tick() only stops clang from deleting a waiting loop; the loop itself takes the clocks
    return Compiler(ll, top, outw, inw)
