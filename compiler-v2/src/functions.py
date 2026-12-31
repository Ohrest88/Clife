#!/usr/bin/env python3
"""functions.py - whole programs: many functions, and pointers to anywhere in one big memory.

The compiler in ../compiler puts every call in line and keeps every variable in registers. That is fine for a small game, not
for a program of thousands of lines. Here
  * a function is built once. A call puts the arguments into registers, remembers which call it was, and jumps to the function.
    `ret` jumps back. What the caller still needs afterwards stays where it is meanwhile.
  * all global and local arrays live at fixed addresses in one memory, 4 bytes wide. A load takes two clocks, a store one.
  * single global variables (the names in `regvars`) are registers.
A function that calls itself keeps what it still needs on a stack in memory."""
import collections, re
import ir
from ir import P, split, size, die, PTR, Compiler
any_ = any
ID = r'%[\w.$-]+'
DROP = set()
ATTR = r"\b(?:noundef|nonnull|signext|zeroext|nocapture|readonly|readnone|writeonly|writable|returned|noalias|captures\(\w+\)|align \d+|align\(\d+\)|dereferenceable\(\d+\)|dereferenceable_or_null\(\d+\)|range\([^)]*\)|immarg|inreg)\s*"

class Whole(Compiler):
    def __init__(s, ll, top, addr, init, regvars=(), taken=(), live_start=False, local_base=0x100, stack=0x8000):
        ll = re.sub(r'ptrtoint \(ptr (@[\w.$-]+) to i32\)', r'\1', ll); ll = re.sub(r'inttoptr \(i32 (-?\d+) to ptr\)', r'\1', ll)
        s.lines, s.n, s.outw, s.inw = [], 0, 32, 8; s.level, s.units, s.tog, s.choice, s.ways, s.same = {}, {}, {}, {}, {}, {}; s.addr = addr; s.top = top; s.extra = list(taken); s.live_start = live_start; s.stack = stack; s.sw = 32; s.adds = []; s.scr = []; s.screen = False; s.hastimer = False
        s.types = {m[1]: m[2] for m in re.finditer(r'^%"?([\w.$-]+)"? = type (.*)$', ll, re.M)}
        s.objs = {}; s.local = local_base
        s.F = {}                                                          # name -> (return width, [(parameter, width)], body)
        for m in re.finditer(r'^define ([^\n]*?)@"?([\w.$-]+)"?\((.*?)\)[^\n]*\{\n(.*?)^\}', ll, re.S | re.M):
            r = re.search(r"(void|ptr|i\d+)\s*$", m[1])[1]; ps = []
            for a in filter(None, (re.sub(ATTR, "", x).strip() for x in split(m[3]))):
                t, x = a.split(" ")[:2]; ps.append((x, PTR if t == "ptr" else int(t[1:])))
            s.F[m[2]] = (0 if r == "void" else PTR if r == "ptr" else int(r[1:]), ps, m[4])
        for f in s.F: s.objs["@" + f] = dict(base=addr.get(f, 0), size=0, init=b"", const=True, fn=True)
        for m in re.finditer(r'^@"?([\w.$-]+)"? = ([^\n]*?)\b(global|constant) (.*)$', ll, re.M):
            t = P(m[4], s.types).type(); s.objs["@" + m[1]] = dict(base=addr.get(m[1], 0), size=size(t), init=None, const=m[3] == "constant")
        bodies = "\n".join(b for _, _, b in s.F.values()); s.ram = []
        for v in regvars:
            o = "@" + v
            if o not in s.objs: continue
            uses = len(re.findall(re.escape(o) + r'(?![\w.$-])', bodies)); plain = len(re.findall(r"(?:load (?:i\d+|ptr), ptr |store (?:i\d+|ptr) [^\n]*?, ptr )" + re.escape(o) + r"(?![\w.$-])", bodies))
            elsewhere = re.search(re.escape(o) + r"(?![\w.$-])", "\n".join(l.split(" = ", 1)[1] for l in ll.splitlines() if l.startswith("@") and " = " in l))
            if uses == plain and not elsewhere and s.objs[o]["size"] <= 4: s.ram.append(o); s.objs[o]["init"] = init(addr[v], s.objs[o]["size"])
        s.args = {}; s.start = {}; s.pair = {}; s.parse_all(); s.analyse()
        if s.recursive: s.scan_types(); s.own_stack(); s.analyse()
        s.back_end()
    HARD = False
    def back_end(s): s.emit()

    # ---- reading the program ----
    def parse_all(s):
        s.blocks, s.cuts, s.typ, s.deff, s.phi_from = {}, [], {}, {}, {}; s.calls = []; s.entry_of, s.fn_of, s.params = {}, {}, {}; k = 0
        todo, seen = [s.top], {s.top}
        while todo:
            f = todo.pop(0); rw, ps, body = s.F[f]
            nm = lambda t: re.sub(r'%"?([\w.$-]+)"?', lambda m: m[0] if m[1] in s.types else f"%{f}${m[1]}", t)
            body = re.sub(r"\[\n(.*?)\n\s*\]", lambda q: "[" + q[1].replace("\n", " ") + "]", body, flags=re.S)
            s.params[f] = [(nm(p), w) for p, w in ps]; cur = orig = None
            for p, w in s.params[f]: s.typ[p] = w
            def new(tag, cut=True):
                nonlocal cur, k
                k += 1; b = f"{cur}.{tag}{k}"; s.blocks[b] = []; s.fn_of[b] = f; s.phi_from[orig] = b
                if cut: s.cuts.append(b)
                return b
            def go(b):
                nonlocal cur
                s.blocks[cur].append(f"br label {b}"); cur = b
            def rd(d, t, p): 
                s.blocks[cur].append(f"mem_rd {p}"); go(new("rd")); go(new("q")); s.blocks[cur].append(f"{d} = call {t} @mem_q()")
            def part(p):
                nonlocal k
                k += 1; q = f"%{f}$hi{k}"; s.blocks[cur].append(f"{q} = getelementptr i8, ptr {p}, i32 4"); return q
            def rd64(d, p):
                q = part(p); rd(d + ".lo", "i32", p); rd(d + ".hi", "i32", q); s.pair[d] = (d + ".lo", d + ".hi")
                if s.HARD: return
                s.blocks[cur] += [f"{d}.a = zext i32 {d}.lo to i64", f"{d}.b = zext i32 {d}.hi to i64", f"{d}.c = shl i64 {d}.b, 32", f"{d} = or i64 {d}.a, {d}.c"]
            def wr64(v, p):
                nonlocal k
                q = part(p)
                if re.fullmatch(r"-?\d+", v): n = int(v) % (1 << 64); a, b = str(n & 0xffffffff), str(n >> 32)
                elif v in s.pair: a, b = s.pair[v]
                else: k += 1; a, b = f"%{f}$wa{k}", f"%{f}$wb{k}"; s.blocks[cur] += [f"{a} = trunc i64 {v} to i32", f"{b}.s = lshr i64 {v}, 32", f"{b} = trunc i64 {b}.s to i32"]
                wr("i32", a, p); wr("i32", b, q)
            def wr(t, v, p): s.blocks[cur].append(f"mem_wr {t} {v}, {p}"); go(new("wr"))
            for raw in body.splitlines():
                l = re.sub(r";.*$", "", raw).strip(); l = re.sub(r"(, | )![\w.]+ .*$|, !\S+.*$|( #\d+)+$", "", l).strip(); l = re.sub(r"( #\d+)+$", "", l)
                if not l or l.startswith("#dbg"): continue
                if q := re.match(r'"?([\w.$-]+)"?:$', l): cur = orig = f"%{f}${q[1]}"
                if q or cur is None:
                    cur = orig = cur or f"%{f}$entry"; s.blocks[cur] = []; s.fn_of[cur] = f; s.phi_from[cur] = cur; s.entry_of.setdefault(f, cur)
                    if q: continue
                l = nm(l); l = re.sub(r"\bvolatile ", "", l)
                if m := re.match(rf"({ID}) = ([us])(div|rem) (?:exact )?i32 (\S+), (\S+)$", l):            # dividing takes many clocks: a function
                    l = f"{m[1]} = call i32 @{m[2]}{m[3]}32(i32 {m[4]}, i32 {m[5]})"
                if s.HARD and (m := re.match(rf"({ID}) = (shl|lshr|ashr) (?:nuw |nsw |exact )*i32 (\S+), (%\S+)$", l)): l = f"{m[1]} = call i32 @{m[2]}v(i32 {m[3]}, i32 {m[4]})"
                if f not in ("mul32", "mulx") and (m := re.match(rf"({ID}) = mul (?:nuw |nsw )*i32 (%\S+), (%\S+)$", l)): l = f"{m[1]} = call i32 @mul32(i32 {m[2]}, i32 {m[3]})"
                if re.match(r"(tail |notail )?call void @llvm\.(assume|lifetime|experimental|dbg)", l): continue
                if m := re.match(rf"({ID}) = alloca (.*?)(?:, align \d+)?$", l):
                    t = P(m[2], s.types).type(); s.local = (s.local + 3) & ~3; s.objs[m[1]] = dict(base=s.local, size=size(t), init=None, const=False); s.local += size(t); continue
                if m := re.match(rf"({ID}) = load (i\d+|ptr), ptr (.+?)(?:, align \d+)?$", l):
                    if m[3] in s.ram: s.blocks[cur].append(f"{m[1]} = ram {m[2]} {m[3]}")
                    elif m[2] == "i64": rd64(m[1], m[3])
                    else: rd(m[1], m[2], m[3])
                    continue
                if l.startswith("store "):
                    v, p = split(re.sub(r", align \d+$", "", l[6:])); t, v = v.split(" ", 1); p = p[4:]
                    if p in s.ram: s.blocks[cur].append(f"ramset {t} {v}, {p}")
                    elif t == "i64": wr64(v, p)
                    else: wr(t, v, p)
                    continue
                if m := re.match(r"(?:tail |notail )?call void @llvm\.mem(set|cpy|move)\.\S+?\((.*)\)$", l):
                    a = [re.sub(ATTR, "", x).strip().split(" ", 1)[1].strip() for x in split(m[2])]; n = int(a[2]); o = 0
                    while o < n:
                        z = 4 if n - o >= 4 else 2 if n - o >= 2 else 1; k += 1; t = f"i{8*z}"; pd, ps_, x = f"%{f}$cpd{k}", f"%{f}$cps{k}", f"%{f}$cpx{k}"
                        s.blocks[cur].append(f"{pd} = getelementptr i8, ptr {a[0]}, i32 {o}")
                        if m[1] == "set": assert a[1] == "0"; wr(t, "0", pd)
                        else: s.blocks[cur].append(f"{ps_} = getelementptr i8, ptr {a[1]}, i32 {o}"); rd(x, t, ps_); wr(t, x, pd)
                        o += z
                    continue
                if (m := re.match(rf"(?:({ID}) = )?(?:tail |musttail |notail )?call (?:fastcc )?(.*?)(@[\w.$-]+|{ID})\((.*)\)$", l)) and not m[3].startswith("@llvm."):
                    if m[3][1:] in DROP: continue
                    if m[3].startswith("@hw_"):
                        a = re.sub(ATTR, "", m[4]).strip(); a = a.split(" ", 1)[1].strip() if a else ""; s.blocks[cur].append((f"{m[1]} = " if m[1] else "") + f"hw {m[3][4:]} {a}".rstrip()); continue
                    if m[3][0] == "@":
                        if m[3][1:] not in s.F: die(f"call to {m[3][1:]}(), which is not in the program")
                        tg = [m[3][1:]]
                    else: tg = [g for g in s.targets.get(m[3], []) if g in s.F] or s.targets_of(len(split(m[4])) if m[4].strip() else 0)
                    args = [re.sub(ATTR, "", x).strip().split(" ", 1)[1].strip() for x in split(m[4])] if m[4].strip() else []
                    for g in tg:
                        if g not in seen: seen.add(g); todo.append(g)
                    s.blocks[cur].append(f"callf {len(s.calls)} [{' ; '.join(args)}] {m[3] if m[3][0] == '%' else ''}"); pre = cur; post = new("ret"); cur = post
                    s.calls.append(dict(pre=pre, post=post, to=tg, args=args, ptr=m[3] if m[3][0] == "%" else None, by=f))
                    if m[1]: s.blocks[cur].append(f"{m[1]} = rv {re.search(r'(ptr|i[0-9]+)', m[2])[1]}")
                    continue
                s.blocks[cur].append(l)
        s.entry = s.entry_of[s.top]; s.phi_from.update({b: s.phi_from.get(b, b) for b in s.blocks})
        s.again()
        for v in s.blocks.values():
            for l in v:
                if m := re.match(r"callf (\d+) \[(.*)\] (.*)$", l): c = s.calls[int(m[1])]; c["args"] = m[2].split(" ; ") if m[2] else []; c["ptr"] = m[3] or None
        if s.PER: s.shorter()
        s.link()
    PER = 0
    QUICK = {"mulx", "divx"}
    def shorter(s):
        """at most PER calculations in one clock: every piece of program that calculates starts a new clock, and long ones become several"""
        heavy = lambda l: bool(re.match(rf"{ID} = (add|sub|icmp|getelementptr)\b", l)) and not re.match(rf"{ID} = icmp (eq|ne) i\d+ \S+, -?\d+$", l) or l.startswith("mem_")
        last = {}
        for b in list(s.blocks):
            if s.fn_of[b] in s.QUICK: continue
            v = s.blocks[b]; n = sum(map(heavy, v))
            if n and b not in s.cuts and b not in s.entry_of.values(): s.cuts.append(b)
            cur, piece, k = b, [], 0; s.blocks[b] = piece; f = s.fn_of[b]
            for l in v:
                if heavy(l):
                    k += 1
                    if k > s.PER:
                        x = f"{cur}.t{len(s.blocks)}"; piece.append(f"br label {x}"); piece = []; s.blocks[x] = piece; s.fn_of[x] = f; s.cuts.append(x); cur = x; k = 1
                piece.append(l)
            last[b] = cur
        s.phi_from = {k: last.get(v, v) for k, v in s.phi_from.items()}
        for c in s.calls: c["pre"] = last.get(c["pre"], c["pre"])
    def link(s):
        pre = {c["pre"]: c["post"] for c in s.calls}; s.deff = {}
        s.succ = {b: [pre[b]] if b in pre else list(dict.fromkeys(re.findall(r"label (%[\w.$-]+)", v[-1]))) for b, v in s.blocks.items()}
        for b, v in s.blocks.items():
            for l in v:
                if m := re.match(rf"({ID}) = ", l): s.deff[m[1]] = b
        s.source = {l.split(" = ")[0]: l for v in s.blocks.values() for l in v if re.match(rf"{ID} = ", l)}
        for f in s.entry_of:
            for p, _ in s.params[f]: s.deff[p] = s.entry_of[f]
    def own_stack(s):
        """a function that calls itself: what it still needs after the call moves into variables, and those go to a stack in memory during the call"""
        sp = "@stack"; s.objs[sp] = dict(base=s.stack, size=4, init=(s.stack + 64).to_bytes(4, "little"), const=False); s.ram.append(sp); s.start[s.stack] = s.stack + 64; n = 0
        for f in s.recursive:
            here = [c for c in s.calls_.values() if c["by"] == f and f in c["to"]]; assert not any_(g != f and f in s.inside[g] for g in s.inside[f]), "functions that call each other"
            need = sorted({v for c in here for v in s.live[c["post"]] if s.deff[v] != c["post"]}); var = {}
            for v in need:                                             # a value becomes a variable
                n += 1; o = var[v] = f"@keep{n}"; w = s.typ[v]; ty = f"i{w}"; s.objs[o] = dict(base=s.stack + 4*n, size=max(1, (w+7)//8), init=bytes(max(1, (w+7)//8)), const=False); s.ram.append(o); s.start[s.stack + 4*n] = 0; db = s.deff[v]
                def fetch(b, end):
                    nonlocal n
                    n += 1; x = f"{v}.k{n}"; s.typ[x] = w; k = len(s.blocks[b]) - 1 if end else next((i for i, l in enumerate(s.blocks[b]) if " = phi " not in l), 0); s.blocks[b].insert(k, f"{x} = ram {ty} {o}"); return x
                tok = re.compile(re.escape(v) + r"(?![\w.$-])")
                for b in list(s.blocks):
                    if s.fn_of.get(b) != f: continue
                    new = {}
                    for i, l in enumerate(list(s.blocks[b])):
                        if not tok.search(l): continue
                        if " = phi " in l:
                            def arm(m):
                                p = s.phi_from.get(m[2], m[2])
                                if m[1].strip() != v or p == db: return m[0]
                                if (p, 1) not in new: new[p, 1] = fetch(p, True)
                                return f"[ {new[p, 1]}, {m[2]} ]"
                            q = re.sub(r"\[ ?([^,\]]+), (%[\w.$-]+) ?\]", arm, l)
                        elif b == db: continue
                        else:
                            if 0 not in new: new[0] = fetch(b, False)
                            head, eq, rest = l.partition(" = ") if re.match(rf"{ID} = ", l) else ("", "", l); q = head + eq + tok.sub(lambda m: new[0], rest)
                        s.blocks[b][s.blocks[b].index(l)] = q
                L = s.blocks[db]; k = next((i + 1 for i, l in enumerate(L) if l.startswith(v + " = ")), 0)
                while k < len(L) and " = phi " in L[k]: k += 1
                L.insert(k, f"ramset {ty} {v}, {o}")
            for c in here:
                a, z = c["pre"], c["post"]; call = s.blocks[a].pop(); first = [l for l in s.blocks[z] if re.match(rf"{ID} = rv ", l)]; rest = [l for l in s.blocks[z] if l not in first]; cur = a; items = [("back", f)] + list(var.items())
                def addr(b, i, sub=0):
                    nonlocal n
                    n += 1; s.blocks[b] += [f"%sp{n} = ram i32 {sp}", f"%sa{n} = add i32 %sp{n}, {4*i - sub}"]; s.typ[f"%sp{n}"] = s.typ[f"%sa{n}"] = 32; return f"%sa{n}"
                def nxt(b, tag):
                    nonlocal n
                    n += 1; x = f"{b}.{tag}{n}"; s.blocks[b].append(f"br label {x}"); s.blocks[x] = []; s.fn_of[x] = f; s.cuts.append(x); return x
                for i, (v, o) in enumerate(items):
                    p = addr(cur, i); n += 1; x = f"%sv{n}"; w = 32 if v == "back" else s.typ[v]; s.typ[x] = w
                    s.blocks[cur] += [f"{x} = backget {f}" if v == "back" else f"{x} = ram i{w} {o}", f"mem_wr i{w} {x}, {p}"]; cur = nxt(cur, "push")
                p = addr(cur, len(items)); s.blocks[cur] += [f"ramset i32 {p}, {sp}", call]; s.phi_from = {k: cur if v == a else v for k, v in s.phi_from.items()}; c["pre"] = cur
                s.blocks[z] = first; cur = z; p = addr(cur, 0, 4*len(items)); s.blocks[cur].append(f"ramset i32 {p}, {sp}")
                for i, (v, o) in enumerate(items):
                    p = p if i == 0 else addr(cur, i); s.blocks[cur].append(f"mem_rd {p}"); cur = nxt(nxt(cur, "pop"), "pop"); n += 1; x = f"%sv{n}"; w = 32 if v == "back" else s.typ[v]; s.typ[x] = w
                    s.blocks[cur] += [f"{x} = call i{w} @mem_q()", f"backset {f} {x}" if v == "back" else f"ramset i{w} {x}, {o}"]
                s.blocks[cur] += rest; s.phi_from = {k: cur if v == z else v for k, v in s.phi_from.items()}
        s.link()
    CHEAP_ = r"|getelementptr [^%]*ptr %[\w.$-]+(?:, i32 -?\d+)+"
    def targets_of(s, n):
        """functions whose address is used somewhere: a call through a pointer can go to any of them that fits"""
        if not hasattr(s, "taken"):
            txt = "\n".join(re.sub(r"call [^@\n]*@[\w.$-]+\(", "call (", b) for _, _, b in s.F.values()); s.taken = [f for f in s.F if f in s.extra or re.search("@" + re.escape(f) + r"(?![\w.$-])", txt)]
        return [f for f in s.taken if len(s.F[f][1]) == n]

    def analyse(s):
        s.fns = list(s.entry_of); heads = set(); col = {}
        for f in s.fns:
            e = s.entry_of[f]; col[e] = 1; st = [(e, iter(s.succ[e]))]
            while st:
                b, it = st[-1]
                for x in it:
                    if col.get(x) == 1: heads.add(x)
                    elif x not in col: col[x] = 1; st.append((x, iter(s.succ[x]))); break
                else: col[b] = 2; st.pop()
        s.blocks = {b: v for b, v in s.blocks.items() if b in col}; s.calls_ = {c["pre"]: c for c in s.calls if c["pre"] in col}
        ent = [s.entry_of[f] for f in s.fns]; assert not heads & set(ent)
        cs = set(s.cuts) | heads; s.cuts = ent + [b for b in s.blocks if b in cs and b not in ent]; s.ce = ce = set(s.cuts)
        s.pred = {b: [] for b in s.blocks}
        for b in s.blocks:
            for x in s.succ[b]: s.pred[x].append(b)
        indeg = {b: 0 if b in ce else len(s.pred[b]) for b in s.blocks}; todo, s.order = [b for b in s.blocks if not indeg[b]], []
        while todo:
            b = todo.pop(); s.order.append(b)
            for x in s.succ[b]:
                if x not in ce:
                    indeg[x] -= 1
                    if not indeg[x]: todo.append(x)
        assert len(s.order) == len(s.blocks)
        s.phis, use, phiuse = {b: [] for b in s.blocks}, {b: set() for b in s.blocks}, {b: set() for b in s.blocks}
        for b, v in s.blocks.items():
            for l in v:
                if m := re.match(rf"({ID}) = phi (.*?) \[ ?(.*)$", l):
                    w = P(m[2], s.types).type()[1]; s.typ[m[1]] = w
                    arms = {s.phi_from.get(pb, pb): x for x, pb in (split(y) for y in re.split(r" \], \[ ", m[3].rstrip("] ")))}
                    s.phis[b].append((m[1], w, arms))
                    for pb, x in arms.items():
                        if x in s.deff and pb in s.blocks: phiuse[pb].add(x)
                else:
                    rhs = l.split(" = ", 1)[-1] if re.match(r"%\S+ = ", l) else l
                    use[b] |= {x for x in re.findall(ID, rhs) if x in s.deff}
        dfn = {b: set() for b in s.blocks}
        for v, d in s.deff.items():
            if d in dfn: dfn[d].add(v)
        live = {b: set() for b in s.blocks}; todo = list(s.blocks); inq = set(todo)
        while todo:
            b = todo.pop(); inq.discard(b); o = phiuse[b] | use[b]
            for x in s.succ[b]: o = o | live[x]
            o = o - dfn[b]
            if o != live[b]:
                live[b] = o
                for p in s.pred[b]:
                    if p not in inq: inq.add(p); todo.append(p)
        s.live = live
        for f in s.fns: s.phis[s.entry_of[f]] = [(p, w, None) for p, w in s.params[f]] + s.phis[s.entry_of[f]]
        # which functions run while a call is under way
        direct = {f: {g for c in s.calls_.values() if c["by"] == f for g in c["to"]} for f in s.fns}; s.inside = {}
        for f in s.fns:
            seen, st = set(), [f]
            while st:
                for g in direct[st.pop()]:
                    if g not in seen: seen.add(g); st.append(g)
            s.inside[f] = seen
        s.recursive = [f for f in s.fns if f in s.inside[f]]

    # ---- verilog ----
    def slotwire(s, k): return f"r{k}"
    def val(s, x, w, b):
        x = x.strip()
        if x in s.objs: return f"{w}'d{s.objs[x]['base']}"
        if not x.startswith("%"): return f"{w}'d{s.const_int(P(x, s.types)) % (1 << w)}"
        if x not in s.deff: die(f"unknown value {x}")
        k = (x, b)
        if k in s.cache: return s.cache[k]
        d = s.deff[x]; src, own, seen, st = [], b == d, {b}, [b] if b != d else []
        while st:                                                     # back to where it was worked out, or to the start of this clock
            y = st.pop()
            if y in s.ce: src.append(y); continue
            for p in s.pred[y]:
                if p == d: own = True
                elif p not in seen: seen.add(p); st.append(p)
        r = None
        for c in src:
            if x not in s.slot[c]: continue
            q = s.slotwire(s.slot[c][x]); r = q if r is None or r == q else s.wire(w, f"{s.at[c]} ? {q} : {r}")
        if own: r = s.vals[x] if r is None else s.wire(w, f"{s.act[d]} ? {s.vals[x]} : {r}")
        if r is None: die(f"internal: no source for {x} in {b}")
        s.cache[k] = r; return r
    # one adder serves many places, as long as they never need it in the same clock
    SHARE = True
    def wire(s, w, e):
        if (w, e) in s.same: return s.same[w, e]
        n = s.same[w, e] = super().wire(w, e); q = re.fullmatch(r"(\w+) \? (\w+|\d+'d\d+) : (\w+|\d+'d\d+)", e)
        if q and w >= 8: s.choice[n] = q.groups()
        s.level[n] = max((s.level.get(t, 0) for t in re.findall(r"[a-z]\w*", e)), default=0); return n
    def split_(s, e, v):
        """[(condition, value)]: a value that is itself chosen from two, as two cases"""
        if v not in s.choice: return [(e, v)]
        c, a, b = s.choice[v]; k = (e, c)
        if k not in s.ways: s.ways[k] = (s.wire(1, f"{e} & {c}"), s.wire(1, f"{e} & ~{c}"))
        return s.split_(s.ways[k][0], a) + s.split_(s.ways[k][1], b)
    def together(s, a, b):
        if a == b: return True
        k = (a, b) if a < b else (b, a)
        if k not in s.tog:
            r = False
            if s.from_cuts(a) & s.from_cuts(b):
                for p, q in ((a, b), (b, a)):
                    seen, st = {p}, [p]
                    while st and not r:
                        for x in s.succ[st.pop()]:
                            if x == q and x not in s.ce: r = True
                            elif x not in s.ce and x not in seen: seen.add(x); st.append(x)
            s.tog[k] = r
        return s.tog[k]
    def adder(s, b, x, y, sub):
        """x + y or x - y in block b; returns the unit"""
        A = s.act[b]; L = max(s.level.get(z, 0) for z in (A, x, y)); us = s.units.setdefault(L, [])
        u = next((u for u in us if (A, x, y, sub) in u["ops"]), None)
        if u is None:
            best = None
            for q in us:
                if any_(s.together(b, z) for z in q["in"]): continue
                for p, r in ((x, y), (y, x)) if not sub and "'d" not in y else ((x, y),):
                    c = sum(z not in q["x"] for z, _ in s.leaves(p)) + sum(z not in q["y"] for z, _ in s.leaves(r) if "'d" not in z)
                    if best is None or c < best[0]: best = (c, q, p, r)
            if best: u, x, y = best[1:]
        if u is None:
            u = dict(name=f"u{L}x{len(us)}", ops=[], x=set(), y=set()); u["in"] = set(); us.append(u)
            for t in "scze": s.level[f"{u['name']}{t}"] = L + 1
        if (A, x, y, sub) not in u["ops"]: u["ops"].append((A, x, y, sub))
        u["in"].add(b); u["x"] |= {z for z, _ in s.leaves(x)}; u["y"] |= {z for z, _ in s.leaves(y)}; return u["name"]
    def leaves(s, v): return [(v, 0)] if v not in s.choice else s.leaves(s.choice[v][1]) + s.leaves(s.choice[v][2])
    def plus(s, b, x, y):
        z = [q for q in (x, y) if q != "32'd0"]
        if not z: return "32'd0"
        if len(z) == 1: return z[0]
        c = [re.fullmatch(r"32'd(\d+)", q) for q in z]
        if all(c): return f"32'd{(int(c[0][1]) + int(c[1][1])) % (1 << 32)}"
        return s.adder(b, *(z if not c[0] else z[::-1]), False) + "s"
    LINES = 3
    def lines_(s, moves):
        """moves: target -> [(condition, value, block)]. A few common lines carry values to the registers, so that not every register needs a switch for every source"""
        todo = []
        for t, l in moves.items():
            for e, v, b in l:
                for e2, v2 in s.split_(e, v):
                    if v2 != t: todo.append([t, e2, v2, b, None])
        D, X = collections.Counter(), collections.Counter(); on = [{} for _ in range(s.LINES)]          # line -> {(block, condition): value}
        cand = [m for m in todo if not re.fullmatch(r"\d+'d\d+", m[2])]
        for m in cand: D[m[0], m[2]] += 1
        def free(i, m):
            for (b, e), v in on[i].items():
                if (b, e) == (m[3], m[1]):
                    if v[0] != m[2]: return False
                elif s.together(b, m[3]) and (b == m[3] or True):
                    if {b, e} != {m[3], m[1]} and not s.apart(e, m[1]): return False
            return True
        for turn in range(8):
            changed = 0
            for m in cand:
                t, e, v, b, i = m
                if i is None: D[t, v] -= 1
                else:
                    D[t, i] -= 1; X[i, v] -= 1; q = on[i][b, e]; q[1] -= 1
                    if not q[1]: del on[i][b, e]
                best = (0 if D[t, v] > 0 else 2 if turn else 99, -1, None)
                for j in range(s.LINES):
                    c = (0 if X[j, v] > 0 else 2) + (0 if D[t, j] > 0 else 2) - (.1 if turn < 2 else 0) - .001*sum(1 for q in on[j])*0
                    if c < best[0] and free(j, m): best = (c, j, j)
                m[4] = best[2]; changed += best[2] != i
                if best[2] is None: D[t, v] += 1
                else: j = best[2]; D[t, j] += 1; X[j, v] += 1; on[j].setdefault((b, e), [v, 0])[1] += 1
            if not changed: break
        ln = [s.wire(32, "32'd0") if not on[i] else s.pick(32, [(e, v[0]) for (b, e), v in on[i].items()], None, hold=False) for i in range(s.LINES)]
        out = {t: [] for t in moves}
        for t, e, v, b, i in todo: out[t].append((e, v if i is None else ln[i]))
        s.info2 = collections.Counter((m[0], m[4] if m[4] is not None else m[2]) for m in cand); s.linestat = (len(todo), sum(1 for m in cand if m[4] is not None), [len(o) for o in on]); return out
    def apart(s, a, b):
        """two conditions from the two sides of one choice"""
        def sides(e, d=0):
            for (p, c), (y, n) in s.ways.items():
                if e in (y, n): yield (p, c, e == y); yield from sides(p, d + 1)
        if not hasattr(s, "sid"): s.sid = {}
        for e in (a, b):
            if e not in s.sid: s.sid[e] = {(c, v) for _, c, v in sides(e)}
        return any_((c, not v) in s.sid[b] for c, v in s.sid[a])
    def close_units(s):
        out = []
        for L in sorted(s.units):
            for u in s.units[L]:
                n = u["name"]; X = s.pick(32, [q for a, x, _, _ in u["ops"] for q in s.split_(a, x)], None, hold=False); Y = s.pick(32, [q for a, _, y, _ in u["ops"] for q in s.split_(a, y)], None, hold=False); m = s.any(a for a, _, _, q in u["ops"] if q)
                Z = s.wire(32, f"{Y} ^ {{32{{{m}}}}}"); r = s.wire(33, f"{{1'd0, {X}}} + {{1'd0, {Z}}} + {{32'd0, {m}}}")
                s.lines += [f"  assign {n}s = {r}[31:0];", f"  assign {n}c = {r}[32];", f"  assign {n}e = {X} == {Y};", f"  assign {n}z = {r}[31] ^ (({X}[31] ^ {Y}[31]) & ({X}[31] ^ {r}[31]));"]; out.append(f"  wire [31:0] {n}s; wire {n}c, {n}e, {n}z;")
        s.lines = out + s.lines
    def inst(s, l, b, mem, edges, outs, rets):
        m = re.match(rf"({ID}) = (add|sub|icmp|getelementptr)\b(.*)$", l)
        if s.SHARE and m:
            d, op, r = m[1], m[2], re.sub(r"\b(nuw|nsw|samesign) ", "", m[3]).strip(); V = lambda x: s.val(x, 32, b)
            if op in ("add", "sub") and (q := re.match(r"i32 (\S+), (\S+)$", r)):
                x, y = V(q[1]), V(q[2]); c = re.fullmatch(r"32'd(\d+)", y)
                if op == "sub" and c: op = "add"; y = f"32'd{-int(c[1]) % (1 << 32)}"
                if op == "add": s.vals[d] = s.plus(b, x, y)
                else: s.vals[d] = s.adder(b, x, y, True) + "s"
                return
            if op == "getelementptr": x, y, c = s.where(d, b); s.vals[d] = s.plus(b, s.plus(b, x, y), c) if c == "32'd0" or y == "32'd0" else s.plus(b, s.plus(b, x, c), y); return
            if op == "icmp" and (q := re.match(r"(\w+) (i32|ptr) (.*)$", r)):
                x, y = (V(z) for z in split(q[3])); k = q[1]; cx, cy = (re.fullmatch(r"32'd(\d+)", z) for z in (x, y))
                if cy and k in ("eq", "ne"): return super().inst(l, b, mem, edges, outs, rets)
                if cy and k in ("slt", "sge") and cy[1] == "0": s.vals[d] = s.wire(1, f"{x}[31]" if k == "slt" else f"~{x}[31]"); return
                if cy and k in ("sgt", "sle") and cy[1] == str((1 << 32) - 1): s.vals[d] = s.wire(1, f"~{x}[31]" if k == "sgt" else f"{x}[31]"); return
                if k[1:] in ("gt", "le"): x, y = y, x; k = {"gt": k[0] + "lt", "le": k[0] + "ge"}[k[1:]]
                u = s.adder(b, x, y, True); s.vals[d] = {"eq": u + "e", "ne": s.wire(1, f"~{u}e") if k == "ne" else 0, "ult": s.wire(1, f"~{u}c") if k == "ult" else 0, "uge": u + "c", "slt": u + "z", "sge": s.wire(1, f"~{u}z") if k == "sge" else 0}[k]; return
        return super().inst(l, b, mem, edges, outs, rets)
    def any(s, es):
        es = list(dict.fromkeys(es))
        while len(es) > 12: es = [s.any(es[i:i+12]) for i in range(0, len(es), 12)]
        return "1'd0" if not es else es[0] if len(es) == 1 else s.wire(1, " | ".join(es))
    def pick(s, w, arms, own, hold=True):
        """arms: (condition, value), never two at once. Without any: stays as it is"""
        g = {}; s.arms = getattr(s, "arms", {}); s.arms[own] = (w, arms)
        for e, v in arms:
            if v != own: g.setdefault(v, []).append(e)
        if not g: return own if hold else f"{w}'d0"
        parts = [f"({{{w}{{{s.any(es)}}}}} & {v})" for v, es in g.items() if not re.fullmatch(r"\d+'d0", v)]
        if hold: parts.append(f"({{{w}{{~{s.any(e for es in g.values() for e in es)}}}}} & {own})")
        while len(parts) > 12: parts = [s.wire(w, " | ".join(parts[i:i+12])) for i in range(0, len(parts), 12)]
        return s.wire(w, " | ".join(parts) or f"{w}'d0")
    def emit(s):
        s.scan_types(); bit = {c: 1 << i for i, c in enumerate(s.cuts)}; of = {f: 0 for f in s.fns}
        for c in s.cuts: of[s.fn_of[c]] |= bit[c]
        at = {}
        for c in s.cuts:
            for v in [v for v, _, _ in s.phis[c]] + sorted(s.live[c]): at[v] = at.get(v, 0) | bit[c]
        held = {}                                                     # while other functions run
        for c in s.calls_.values():
            during = 0
            for g in c["to"]:
                for h in {g} | s.inside[g]: during |= of[h]
            for v in s.live[c["post"]]:
                if s.deff[v] != c["post"]: held[v] = held.get(v, 0) | during
        up = {}; mem_ = {}; far = {}; W_ = {}; clash = lambda a, b: mem_[a] & (mem_[b] | far[b]) or mem_[b] & far[a]
        def find(v):
            while up.setdefault(v, v) != v: v = up[v]
            return v
        def info(v):
            r = find(v)
            if r not in mem_: mem_[r] = at.get(v, 0); far[r] = held.get(v, 0); W_[r] = s.typ[v]
            return r
        for ph in sorted(((b, p) for b in s.blocks for p in s.phis[b] if p[2]), key=lambda q: (q[0] not in s.ce, -q[1][1])):
            for x in ph[1][2].values():
                if x not in s.typ: continue
                a, b = info(ph[1][0]), info(x)
                if a != b and W_[a] == W_[b] and not clash(a, b): up[b] = a; mem_[a] |= mem_[b]; far[a] |= far[b]
        for c in s.calls_.values():                                   # an argument would like to be where the function wants it
            for g in c["to"]:
                for (p, w), x in zip(s.params[g], c["args"]):
                    if x not in s.typ: continue
                    a, b = info(p), info(x)
                    if a != b and W_[a] == W_[b] and not clash(a, b): up[b] = a; mem_[a] |= mem_[b]; far[a] |= far[b]
        slots, busy, away, home, fed = [], [], [], {}, []; feeds = {}
        for v in at:
            r = info(v); f = feeds.setdefault(r, set()); l = s.source.get(v, "")
            if " @mem_q()" in l or " = rv " in l: f.add(l.split(" = ")[1])
            elif l and " = phi " not in l: f.add(v)
        for b in s.blocks:
            for v, w, arms in s.phis[b]:
                for x in (arms or {}).values():
                    if v in at and info(v) in feeds: feeds[info(v)].add(info(x) if x in s.typ and x in at else x)
        for c in s.calls_.values():
            for g in c["to"]:
                for (p, w), x in zip(s.params[g], c["args"]):
                    if p in at: feeds[info(p)].add(info(x) if x in s.typ and x in at else x)
        for r in sorted({info(v) for v in at}, key=lambda r: (-bin(mem_[r] | far[r]).count("1"), r)):
            mine = feeds.get(r, set()); can = [k for k, w in enumerate(slots) if w == W_[r] and not (busy[k] & (mem_[r] | far[r]) or mem_[r] & away[k])]
            k = min(can, key=lambda k: (sum(1 for x in mine if x not in fed[k] and home.get(x) != k), k)) if can else None
            if k is None: slots.append(W_[r]); busy.append(0); away.append(0); fed.append(set()); k = len(slots) - 1
            busy[k] |= mem_[r]; away[k] |= far[r]; home[r] = k; fed[k] |= mine
        s.slot = {c: {v: home[find(v)] for v in [v for v, _, _ in s.phis[c]] + sorted(s.live[c])} for c in s.cuts}
        num = s.num = s.numbering(); halt = len(s.cuts); pcw = halt.bit_length(); sites = {f: [c for c in s.calls_.values() if f in c["to"]] for f in s.fns}
        s.retw = {f: max(1, (len(sites[f]) - 1).bit_length()) for f in s.fns if len(sites[f]) > 1}
        s.regs = [("pc", pcw), ("rv", 32), ("mem_we", 1), ("mem_a", 32), ("mem_d", 32), ("mem_z", 2)] + [(f"back_{f}", w) for f, w in s.retw.items()] + [(f"r{k}", w) for k, w in enumerate(slots)] + [(f"ram{i}", 8*s.objs[o]["size"]) for i, o in enumerate(s.ram)]
        s.cache, s.vals, s.act, s.at = {}, {}, {}, {}; s.aligned = s.wire(32, "mem_q >> {mem_a[1:0], 3'd0}"); s.rd, s.wrs, s.rets, s.called, s.backs = [], [], [], [], []
        lo = [s.wire(1, f"pc[4:0] == 5'd{i}") for i in range(32)]; hi = [s.wire(1, f"pc[{pcw-1}:5] == {pcw-5}'d{i}") for i in range((halt >> 5) + 1)]
        for c in s.cuts: s.at[c] = s.wire(1, f"{lo[num[c] & 31]} & {hi[num[c] >> 5]}")
        halted = s.wire(1, f"{lo[halt & 31]} & {hi[halt >> 5]}")
        edges, memout = {}, {}; width = {o: 8*s.objs[o]["size"] for o in s.ram}
        for b in s.order:
            if b in s.ce:
                s.act[b] = s.at[b]
                mem = {o: f"{width[o]}'d{int.from_bytes(s.objs[o]['init'], 'little')}" for o in s.ram} if b == s.entry and not s.live_start else {o: f"ram{i}" for i, o in enumerate(s.ram)}
                for v, w, _ in s.phis[b]: s.vals[v] = s.slotwire(s.slot[b][v])
            else:
                es = [(p, edges[p, b]) for p in s.pred[b]]; s.act[b] = s.any(e for _, e in es); mem = dict(memout[es[-1][0]])
                for p, e in es[:-1]:
                    for o, v in memout[p].items():
                        if v != mem[o]: mem[o] = s.wire(width[o], f"{e} ? {v} : {mem[o]}")
                for v, w, arms in s.phis[b]:
                    good = [(p, e) for p, e in es if arms[p] not in ("undef", "poison")] or es; r = s.val(arms[good[-1][0]], w, good[-1][0])
                    for p, e in good[:-1]: r = s.wire(w, f"{e} ? {s.val(arms[p], w, p)} : {r}")
                    s.vals[v] = r
            s.mem = mem = dict(mem)
            for l in s.blocks[b]:
                if " = phi " not in l: s.step(l, b, mem, edges)
            memout[b] = mem
        # what every register is next
        s.fresh = len(s.lines)
        pc, slot, ram, back = [], {k: [] for k in range(len(slots))}, {o: [] for o in s.ram}, {f: [] for f in s.retw}
        def leave(p, e):
            for o in s.ram: ram[o].append((e, memout[p][o], p))
        def keep(p, h, e):
            ph = {v: a for v, _, a in s.phis[h] if a}
            for v, k in s.slot[h].items(): slot[k].append((e, s.val(ph[v][p] if v in ph else v, slots[k], p), p))
        for p in s.order:
            if p in s.calls_: continue
            for h in s.succ[p]:
                if h in s.ce:
                    e = edges[p, h]
                    if any_(num[c] + 1 != num[h] for c in s.from_cuts(p)): pc.append((e, f"{pcw}'d{num[h]}"))
                    leave(p, e); keep(p, h, e)
        for c, g, e in s.called:
            p = c["pre"]; pc.append((e, f"{pcw}'d{num[s.entry_of[g]]}"))
            for (v, w), x in zip(s.params[g], c["args"]):
                if v in s.slot[s.entry_of[g]]: slot[s.slot[s.entry_of[g]][v]].append((e, s.val(x, w, p), p))
            if g in s.retw: back[g].append((e, f"{s.retw[g]}'d{sites[g].index(c)}"))
        for f, e, v in s.backs: back[f].append((e, v))
        for c in s.calls_.values():
            e = s.act[c["pre"]]; leave(c["pre"], e)
            for v, k in s.slot[c["post"]].items():
                slot[k].append((e, s.val(v, slots[k], c["pre"]), c["pre"]))
        for f, b, e in s.rets_():
            leave(b, e)
            if f == s.top: pc.append((e, f"{pcw}'d{halt}")); continue
            t = f"{pcw}'d{num[sites[f][-1]['post']]}"
            for i, c in list(enumerate(sites[f]))[:-1]: t = s.wire(pcw, f"back_{f} == {s.retw[f]}'d{i} ? {pcw}'d{num[c['post']]} : {t}")
            pc.append((e, t))
        pc.append((halted, f"{pcw}'d{halt}")); jump = s.any(e for e, _ in pc)
        mv = {f"r{k}": l for k, l in slot.items() if slots[k] == 32}; mv.update({f"ram{i}": ram[o] for i, o in enumerate(s.ram) if width[o] == 32}); mv["mem_d"] = [(e, v, b) for e, _, v, _, b in s.wrs]; mv["mem_a"] = s.rd + [(e, a, b) for e, a, _, _, b in s.wrs]; mv["rv"] = [(e, v, b) for _, b, e, v in s.rets if v]
        mv = s.lines_(mv)
        nx = {"pc": s.wire(pcw, f"{jump} ? {s.pick(pcw, pc, None, hold=False)} : pc + {pcw}'d1"), "rv": s.pick(32, mv["rv"], "rv"), "mem_we": s.any(e for e, *_ in s.wrs), "mem_a": s.pick(32, mv["mem_a"], "mem_a"),
              "mem_d": s.pick(32, mv["mem_d"], "mem_d"), "mem_z": s.pick(2, [(e, z) for e, _, _, z, _ in s.wrs], "mem_z")}
        for f in s.retw: nx[f"back_{f}"] = s.pick(s.retw[f], back[f], f"back_{f}")
        for k, w in enumerate(slots): nx[f"r{k}"] = s.pick(w, mv.get(f"r{k}") or [(e, v) for e, v, _ in slot[k]], f"r{k}")
        for i, o in enumerate(s.ram): nx[f"ram{i}"] = s.pick(width[o], mv.get(f"ram{i}") or [(e, v) for e, v, _ in ram[o]], f"ram{i}")
        if s.SHARE: s.close_units()
        s.nx = nx; s.halt = halt; s.slots = slots
        s.info = dict(cuts=len(s.cuts), functions=len(s.fns), bits=sum(w for _, w in s.regs), slots=sum(slots), variables=sum(width.values()), recursive=s.recursive, lines=getattr(s, 'linestat', None), units=[len(s.units[L]) for L in sorted(s.units)])
    def spot(s, p, b):
        x, y, c = s.where(p, b); return s.plus(b, s.plus(b, x, y), c) if c == "32'd0" or y == "32'd0" else s.plus(b, s.plus(b, x, c), y)
    def where(s, p, b):
        """an address in three parts, so that one adder can serve all accesses: a register, an index times 1, 2, 4..., and a number"""
        p = p.strip(); l = s.source.get(p, "") if p.startswith("%") else ""
        if not p.startswith("%"): return "32'd0", "32'd0", s.val(p, PTR, b)
        if " = getelementptr" not in l or s.deff[p] != b: return s.val(p, PTR, b), "32'd0", "32'd0"
        o = re.sub(r"\b(inbounds|nuw|nusw|inrange) ", "", l.split(" = getelementptr ")[1]); q = P(o, s.types); t = q.type(); rest = q.t[q.i:].lstrip(", "); z = split(rest); idx = re.findall(r"i(\d+) ([^,\s]+)", ", ".join(z[1:])); base = z[0][4:].strip()
        c, var = 0, []
        for (k, i, sc), (w, _) in zip(s.gep_terms(t, [x for _, x in idx]), idx):
            c += k
            if i is None: continue
            if re.fullmatch(r"-?\d+", i): c += int(i) * sc
            else: var.append((i, int(w), sc))
        if base.startswith("%"): X = s.val(base, PTR, b)
        else: c += int(s.val(base, PTR, b).split("'d")[1]); X = "32'd0"
        Y = "32'd0"
        for i, w, sc in var:
            e = s.resize(s.val(i, w, b), w, PTR, True)
            if sc != 1: e = s.wire(PTR, f"{e} << {sc.bit_length()-1}" if sc & (sc-1) == 0 else f"{e} * {PTR}'d{sc}")
            if X == "32'd0": X = e
            elif Y == "32'd0": Y = e
            else: Y = s.wire(PTR, f"{Y} + {e}")
        return X, Y, f"32'd{c % (1 << 32)}"
    def from_cuts(s, b):
        """the steps from which block b can be reached within one clock"""
        if b in s.ce: return {b}
        if b not in s.fromc: s.fromc[b] = set().union(*(s.from_cuts(p) for p in s.pred[b]))
        return s.fromc[b]
    def numbering(s):
        s.fromc = {}; nxt = {c: [] for c in s.cuts}
        for b in s.order:
            if b in s.calls_: continue
            for h in s.succ[b]:
                if h in s.ce:
                    for c in s.from_cuts(b): nxt[c].append(h)
        num, free = {}, list(s.cuts)
        for c in free:
            while c is not None and c not in num:
                num[c] = len(num); c = next((h for h in nxt[c] if h not in num), None)
        return num
    def rets_(s): return [(f, b, e) for f, b, e, _ in s.rets]
    def comb(s):
        """only logic: registers in, their next values out"""
        return "module top(input [31:0] mem_q, " + ", ".join(f"input [{w-1}:0] {r}, output [{w-1}:0] {r}_next" for r, w in s.regs) + ");\n" + "\n".join(s.lines) + "\n" + "".join(f"  assign {r}_next = {s.nx[r]};\n" for r, _ in s.regs) + "endmodule\n"
    def clocked(s):
        """the same with registers, for testing"""
        show = ["pc", "mem_we", "mem_rd", "mem_a", "mem_d", "mem_z"] + [f"ram{i}" for i in range(len(s.ram))]
        return "module top(input clk, input load, input [31:0] mem_q, " + "".join(f"input [{8*s.objs[o]['size']-1}:0] set{i}, " for i, o in enumerate(s.ram)) + ", ".join(f"output reg [{w-1}:0] {r}" for r, w in s.regs if r in show) + ");\n" + "".join(f"  reg [{w-1}:0] {r};\n" for r, w in s.regs if r not in show) + \
            "\n".join(s.lines) + "\n  initial begin " + " ".join(f"{r} = 0;" for r, _ in s.regs if r[:3] != "ram") + " end\n  always @(posedge clk) begin\n" + "".join(f"    {r} <= " + (f"load ? set{r[3:]} : " if r[:3] == "ram" else "load ? 0 : ") + f"{s.nx[r]};\n" for r, _ in s.regs) + "  end\nendmodule\n"
    def step(s, l, b, mem, edges):
        A = s.act[b]; W = lambda t: PTR if t == "ptr" else int(t[1:])
        if l.startswith("mem_rd "): return s.rd.append((A, s.spot(l[7:], b), b))
        if m := re.match(rf"({ID}) = mul (?:nuw |nsw )*i64 ({ID}), ({ID})$", l):
            x, y = (s.source.get(z, "") for z in (m[2], m[3])); q = [re.search(rf"sext i32 (\S+) to i64$", z) for z in (x, y)]
            if all(q): s.vals[m[1]] = s.wire(64, f"$signed({s.val(q[0][1], 32, b)}) * $signed({s.val(q[1][1], 32, b)})"); return
        if m := re.match(r"mem_wr (i\d+|ptr) (.*)$", l):
            v, p = split(m[2]); w = W(m[1]); z = {8: 0, 16: 1, 32: 2}[max(8, w)]; return s.wrs.append((A, s.spot(p, b), s.resize(s.val(v, w, b), w, 32), f"2'd{z}", b))
        if m := re.match(rf"({ID}) = call (i\d+|ptr) @mem_q\(\)$", l): s.vals[m[1]] = s.resize(s.aligned, 32, W(m[2])); return
        if m := re.match(rf"({ID}) = rv (i\d+|ptr)$", l): s.vals[m[1]] = s.resize("rv", 32, W(m[2])); return
        if m := re.match(rf"({ID}) = ram (i\d+|ptr) (\S+)$", l): s.vals[m[1]] = s.resize(mem[m[3]], 8*s.objs[m[3]]["size"], W(m[2])); return
        if m := re.match(r"ramset (i\d+|ptr) (.*), (@\S+)$", l): assert max(8, W(m[1])) == 8*s.objs[m[3]]["size"]; mem[m[3]] = s.resize(s.val(m[2], W(m[1]), b), W(m[1]), 8*s.objs[m[3]]["size"]); return
        if m := re.match(r"callf (\d+) ", l):
            c = s.calls[int(m[1])]
            for g in c["to"]: s.called.append((c, g, A if not c["ptr"] else s.wire(1, f"{A} & {s.val(c['ptr'], PTR, b)} == {PTR}'d{s.objs['@' + g]['base']}")))
            return
        if m := re.match(rf"({ID}) = backget (\S+)$", l): s.vals[m[1]] = s.resize(f"back_{m[2]}", s.retw[m[2]], 32); return
        if m := re.match(rf"backset (\S+) ({ID})$", l): s.backs.append((m[1], A, s.resize(s.val(m[2], 32, b), 32, s.retw[m[1]]))); return
        if l == "ret void": return s.rets.append((s.fn_of[b], b, A, None))
        if m := re.match(r"ret (i\d+|ptr) (.*)$", l): return s.rets.append((s.fn_of[b], b, A, s.resize(s.val(m[2], W(m[1]), b), W(m[1]), 32)))
        return s.inst(l, b, mem, edges, [], [])
    def scan_types(s):
        keep = {b: v for b, v in s.blocks.items()}; s.blocks = {}
        for b, v in keep.items():
            w = []
            for l in v:
                if l.startswith(("mem_", "ramset", "callf", "backset")) or " = backget " in l or l.startswith("hw "): continue
                if m := re.match(rf"({ID}) = hw ", l): s.typ[m[1]] = 32; continue
                if m := re.match(rf"({ID}) = (?:rv|ram) (i\d+|ptr)", l): s.typ[m[1]] = PTR if m[2] == "ptr" else int(m[2][1:]); continue
                w.append(l)
            s.blocks[b] = w
        super().scan_types(); s.blocks = keep
