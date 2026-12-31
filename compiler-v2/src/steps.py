#!/usr/bin/env python3
"""steps.py - the program becomes steps and logic. Every number travels in 8 pieces of 4 bits, the lowest first.

One step of the program takes 8 clocks. A register is a ring: it turns by 4 bits every clock, so after 8 clocks it is back
where it was. Whoever needs its value watches the lowest 4 bits go by; whoever writes it feeds 4 new bits in at the top.
So a switch is 4 wires wide instead of 32, and one 4-bit adder does all the adding.
Numbers of 8 and 16 bits are kept in 32 with zeros on top. A yes/no (i1) is a single bit; one that comes out of a comparison is
only known at the end of the step, so it can decide where to go next, but not be used in the same step."""
import collections, re, os
ONEHOT = os.environ.get('ONEHOT', '1') == '1'
import ir, functions
from ir import P, split, size, die, PTR
from functions import ID, ATTR
TOK = r"(?:[%@][\w.$-]+)"
M32 = (1 << 32) - 1
HW = {"hw_mula": "mula", "hw_mulb": "mulb", "hw_mulhi": "mulhi", "hw_divn": "divn", "hw_divd": "divd", "hw_run": "run", "hw_divq": "divq"}

class Steps(functions.Whole):
    PER = 0; SHARE = False; LINES = 3; ADDERS = 1; HARD = True
    mode = 'plain'; AB = 14; size = (1, 1); shows = False; stack_room = 1024
    def back_end(s):
        s.expr = {}; s.simple(); s.join(); s.keep_safe(); s.begin(); s.early = set(); s.retry = 0
        keep = {b: list(v) for b, v in s.blocks.items()}, dict(s.phi_from), dict(s.fn_of), [(c["pre"], c["post"]) for c in s.calls], len(s.lines)
        while True:
            s.thread(); s.steps(); s.thread(); s.link(); s.analyse(); s.trouble = []; s.lines = []; s.expr = {}; s.same = {}; s.level = {}; s.n = 0; s.emit()
            if not s.trouble: s.tune(); break
            s.early |= {re.sub(r"\.s\d+$", "", b) for b, *_ in s.trouble}; s.retry += 1
            s.blocks = {b: list(v) for b, v in keep[0].items()}; s.phi_from = dict(keep[1]); s.fn_of = dict(keep[2])
            for c, (p, q) in zip(s.calls, keep[3]): c["pre"], c["post"] = p, q
    # ---------------- 1. every instruction becomes one or more simple ones ----------------
    def simple(s):
        """text in, text out:  %d = op a, b   with a, b = %value, @variable or a number"""
        s.scan_types(); T = s.typ; s.const1 = {}
        def num(x, w=32):
            x = x.strip()
            if x in s.objs: return str(s.objs[x]["base"])
            if x.startswith("%"): return x
            return str(s.const_int(P(x, s.types)) % (1 << w))
        W = lambda t: PTR if t == "ptr" else int(t[1:])
        cnt = [0]
        def tmp(v, w=32): cnt[0] += 1; n = f"%z{cnt[0]}"; T[n] = w; return n
        for b, v in s.blocks.items():
            o = []
            def put(op, *a, d=None, w=32):
                d = d or tmp(None, w); T[d] = w; o.append(f"{d} = {op} " + ", ".join(map(str, a))); return d
            def low(d, x, w): return put("low", x, w, d=d)
            def times(x, c):
                """x * c, c a number"""
                if c == 0: return "0"
                if c & (c-1) == 0: return x if c == 1 else put("shl", x, c.bit_length() - 1)
                if bin(c).count("1") <= 2:
                    r = None
                    for i in range(32):
                        if c >> i & 1: y = x if i == 0 else put("shl", x, i); r = y if r is None else put("add", r, y)
                    return r
                o.append(f"mula {x}"); return put("mulb", c)
            def plus(d, x, y):
                if x.isdigit() and y.isdigit(): return put("mov", (int(x) + int(y)) & M32, d=d)
                if y == "0": return put("mov", x, d=d)
                if x == "0": return put("mov", y, d=d)
                return put("add", *((y, x) if x.isdigit() else (x, y)), d=d)
            def gep(d, l):
                q = P(re.sub(r"\b(inbounds|nuw|nusw|inrange) ", "", l), s.types); t = q.type(); z = split(q.t[q.i:].lstrip(", ")); idx = re.findall(r"i(\d+) ([^,\s]+)", ", ".join(z[1:])); base = num(z[0][4:]); c, var = 0, []
                for (k, i, sc), (w, _) in zip(s.gep_terms(t, [x for _, x in idx]), idx):
                    c += k
                    if i is None: continue
                    if re.fullmatch(r"-?\d+", i): c += int(i) * sc
                    else: assert w == "32"; var.append((i, sc))
                parts = [times(i, sc) for i, sc in var] + ([base] if base.startswith("%") else [])
                if not base.startswith("%"): c += int(base)
                c %= 1 << 32
                if c or not parts: parts.append(str(c))
                r = parts[0]
                for k, x in enumerate(parts[1:]): r = plus(d if k == len(parts) - 2 else None, r, x)
                if len(parts) == 1: put("mov", r, d=d)
            def cmp(d, k, x, y, w):
                if w < 32 and k[0] == "s": x, y = (put("sext", q, w) if not q.isdigit() else str((int(q) ^ 1 << w-1) - (1 << w-1) & M32) for q in (x, y))
                if k in ("eq", "ne"):
                    if x.isdigit(): x, y = y, x
                    if k == "eq": return put("eq", x, y, d=d, w=1)
                    return put("fnot", put("eq", x, y, w=1), d=d, w=1)
                if k[1:] in ("gt", "le"): x, y = y, x; k = k[0] + {"gt": "lt", "le": "ge"}[k[1:]]
                if k[1:] == "lt": return put(k, x, y, d=d, w=1)
                return put("fnot", put(k[0] + "lt", x, y, w=1), d=d, w=1)
            for l in v:
                if " = phi " in l or l.startswith(("br label", "ret void")): o.append(l); continue
                m = re.match(rf"({ID}) = (.*)$", l); d, r = (m[1], m[2]) if m else (None, l)
                r = re.sub(r"\b(nuw|nsw|exact|disjoint|nneg|samesign|noundef|tail|notail) ", "", r); r = re.sub(r"range\([^)]*\) ", "", r); op = r.split(" ")[0]
                if d and T.get(d, 32) not in (1, 64): pass
                if q := re.match(r"(add|sub|and|or|xor|shl|lshr|ashr) i(\d+) (\S+), (\S+)$", r):
                    w = int(q[2]); x, y = num(q[3], w), num(q[4], w); k = q[1]
                    if w == 1: put({"and": "fand", "or": "for", "xor": "fxor"}[k], x, y, d=d, w=1); continue
                    assert w <= 32, l
                    if k in ("shl", "lshr", "ashr"):
                        assert y.isdigit(), l
                        if k == "ashr" and w < 32: x = put("sext", x, w)
                        if y == "0": z = x
                        else: z = put(k, x, y, d=d if w == 32 or k == "lshr" else None)
                        if z != d: low(d, z, w) if w < 32 else put("mov", z, d=d)
                        continue
                    if k == "sub" and y.isdigit(): k = "add"; y = str(-int(y) % (1 << w))
                    if k in ("add", "and", "or", "xor") and x.isdigit(): x, y = y, x
                    if w < 32 and k in ("add", "sub"): low(d, put(k, x, y), w)
                    else: put(k, x, y, d=d)
                    continue
                if q := re.match(r"mul i32 (%\S+), (-?\d+)$", r): put("mov", times(q[1], int(q[2]) % (1 << 32)), d=d); continue
                if op == "icmp": q = re.match(r"icmp (\w+) (i\d+|ptr) (.*)$", r); w = W(q[2]); x, y = (num(z, w) for z in split(q[3])); cmp(d, q[1], x, y, w); continue
                if op == "getelementptr": gep(d, r[13:].strip()); continue
                if q := re.match(r"(zext|sext|trunc|ptrtoint|inttoptr|bitcast) (i\d+|ptr) (.+) to (i\d+|ptr)$", r):
                    a, z, x = W(q[2]), W(q[4]), num(q[3], W(q[2])); assert max(a, z) <= 32, l
                    if a == 1 and q[1] == "sext" and z < 32: low(d, put("bits", x), z)
                    elif a == 1: put("bit" if q[1] == "zext" else "bits", x, d=d)
                    elif q[1] == "sext": y = put("sext", x, a, d=d if z == 32 else None); z < 32 and low(d, y, z)
                    elif q[1] == "trunc": low(d, x, z) if z > 1 else put("fnot", put("eq", put("and", x, 1), 0, w=1), d=d, w=1)
                    else: put("mov", x, d=d)
                    continue
                if q := re.match(r"freeze (i\d+|ptr) (.+)$", r): put("mov" if W(q[1]) > 1 else "fmov", num(q[2], W(q[1])), d=d, w=1 if W(q[1]) == 1 else 32); continue
                if op == "select":
                    c, x, y = split(r[10:]); w = W(x.split(" ")[0]); x, y = (num(z.split(" ", 1)[1], w) for z in (x, y))
                    if w == 1:
                        if x == "1": put("for", c, y, d=d, w=1)
                        elif y == "0": put("fand", c, x, d=d, w=1)
                        else: put("for", put("fand", c, x, w=1), put("fand", put("fnot", c, w=1), y, w=1), d=d, w=1)
                    else: put("sel", c, x, y, d=d)
                    continue
                if q := re.match(r"call i(\d+) @llvm\.([\w.]+)\.i\d+\((.*)\)$", r):
                    w = int(q[1]); a = [num(re.sub(r"^i\d+ ", "", z.strip()), w) for z in q[3].split(",")]; f = q[2]
                    if f in ("umin", "umax", "smin", "smax"): c = cmp(None, f[0] + "lt", a[0], a[1], w); put("sel", c, *(a[:2] if f[1:] == "min" else a[1::-1]), d=d)
                    elif f == "abs": c = cmp(None, "slt", a[0], "0", w); n = put("sub", 0, a[0]); put("sel", c, n, a[0], d=d)
                    elif f == "usub.sat": c = cmp(None, "ult", a[0], a[1], w); q = put("sub", a[0], a[1]); put("sel", c, 0, q, d=d)
                    elif f in ("fshl", "fshr") and a[2].isdigit():
                        k = int(a[2]) % 32; k = k if f == "fshl" else 32 - k; put("or", put("shl", a[0], k), put("lshr", a[1], 32 - k), d=d)
                    else: die(f"unsupported: {l}")
                    continue
                if q := re.match(r"call (i\d+|ptr) @mem_q\(\)$", r): put("q", W(q[1]), d=d); continue
                if q := re.match(r"ram (i\d+|ptr) (\S+)$", r): put("mov", q[2], d=d); continue
                if q := re.match(r"rv (i\d+|ptr)$", r): put("mov", "@rv", d=d); continue
                if q := re.match(r"hw (\w+) ?(.*)$", r):
                    if d: put(q[1], *([num(q[2])] if q[2] else []), d=d)
                    else: o.append(f"{q[1]} {num(q[2]) if q[2] else ''}".strip())
                    continue
                if op == "backget": put("backget", r.split(" ")[1], d=d); continue
                if op == "backset": o.append(l); continue
                if q := re.match(r"mem_rd (.*)$", r): o.append(f"mem_rd {num(q[1])}"); continue
                if q := re.match(r"mem_wr (i\d+|ptr) (.*)$", r): x, p = split(q[2]); w = W(q[1]); o.append(f"mem_wr {({8: 0, 16: 1, 32: 2})[max(8, w)]}, {num(x, w)}, {num(p)}"); continue
                if q := re.match(r"ramset (i\d+|ptr) (.*), (@\S+)$", r): assert W(q[1]) == 32, l; o.append(f"set {q[3]}, {num(q[2])}"); continue
                if q := re.match(r"ret (i\d+|ptr) (.*)$", r): o.append(f"ret {num(q[2], W(q[1]))}"); continue
                if q := re.match(r"br i1 (\S+), label (\S+), label (\S+)$", r): o.append(f"br {q[1]}, label {q[2]}, label {q[3]}"); continue
                if q := re.match(r"switch i(\d+) (\S+), label (\S+) \[(.*)\]$", r):
                    x = q[2]; c = [(put("eq", x, num(k, int(q[1])), w=1), t) for k, t in re.findall(r"i\d+ (\S+), label (\S+)", q[4])]; o.append("switch " + ", ".join(f"{f} label {t}" for f, t in c) + f", else label {q[3]}"); continue
                if q := re.match(r"callf (\d+) \[(.*)\] (.*)$", r):
                    c = s.calls[int(q[1])]; c["args"] = [num(z) for z in c["args"]]; c["when"] = None
                    if c["ptr"]: c["when"] = [put("eq", c["ptr"], s.objs["@" + g]["base"], w=1) for g in c["to"]]
                    o.append(f"callf {q[1]} [{' ; '.join(c['args'])}] {' '.join(c['when'] or [])}"); continue
                if op == "unreachable": o.append("br label " + b); continue
                die(f"unsupported: {l}")
            s.blocks[b] = o
        for b, v in s.blocks.items():                                 # numbers in phis: with zeros on top
            for i, l in enumerate(v):
                if m := re.match(rf"({ID}) = phi (\S+) (.*)$", l):
                    w = W(m[2]); arms = [split(y.strip(" []")) for y in re.split(r"\], \[", m[3])]
                    v[i] = f"{m[1]} = phi i{1 if w == 1 else 32} " + ", ".join(f"[ {x if x.startswith('%') and x not in s.objs or x in ('undef', 'poison') else num(x, w)}, {p} ]" for x, p in arms); T[m[1]] = 1 if w == 1 else 32
        for d in list(T): T[d] = 1 if T[d] == 1 else 32
    def begin(s):
        """the program first fetches its variables from memory: at the start all registers are empty"""
        used = {m for l in s.blocks.values() for x in l for m in re.findall(r"@[\w.$-]+", x if not x.startswith("set ") else x.split(",", 1)[1])}; L = []
        for i, o in enumerate(s.ram):
            if o in used: s.typ[f"%begin{i}"] = 32; L += [f"mem_rd {s.objs[o]['base']}", f"%begin{i} = q 32", f"set {o}, %begin{i}"]
        s.blocks[s.entry][0:0] = L; s.fetched = [o for o in s.ram if o in used]
    def own_stack(s): pass
    def keep_safe(s):
        """functions that call each other in a circle (or themselves): a call that can lead back here first writes all values that are
        still needed after it to a stack in memory, together with the way back, and fetches them afterwards"""
        s.cuts = list(s.blocks); s.link(); s.analyse(); s.saved = set(); s.restack = {}
        circle = [c for c in s.calls_.values() if any(c["by"] == g or c["by"] in s.inside[g] for g in c["to"])]
        if not circle: return
        if s.stack is None: s.stack = s.local + 3 & ~3
        sp = "@stack"; s.objs[sp] = dict(base=s.stack, size=4, init=(s.stack + 64).to_bytes(4, "little"), const=False); s.ram.append(sp); s.start[s.stack] = s.stack + 64; T = s.typ; n = 0
        sites = collections.Counter(g for c in s.calls_.values() for g in c["to"]); live = {id(c): sorted(v for v in s.live[c["post"]] if s.deff[v] != c["post"]) for c in circle}
        def new(tag, w=32):
            nonlocal n
            n += 1; x = f"%{tag}{n}"; T[x] = w; return x
        for c in circle:
            f, a, z = c["by"], c["pre"], c["post"]; items = ([None] if sites[f] > 1 else []) + live[id(c)]; s.saved.add(z); L = []; s.restack[f] = max(s.restack.get(f, 0), len(items))
            if not items: continue
            for i, v in enumerate(items):
                p = "@stack"
                if i: p = new("sa"); L.append(f"{p} = add @stack, {4*i}")
                x = v
                if v is None: x = new("sb"); L.append(f"{x} = backget {f}")
                elif T[v] == 1: x = new("sb"); L.append(f"{x} = bit {v}")
                L.append(f"mem_wr 2, {x}, {p}")
            p = new("sa"); L += [f"{p} = add @stack, {4*len(items)}", f"set @stack, {p}"]; s.blocks[a][-1:-1] = L
            q = new("sa"); L = [f"{q} = sub @stack, {4*len(items)}", f"set @stack, {q}"]
            for i, v in enumerate(items):
                p = q
                if i: p = new("sa"); L.append(f"{p} = add {q}, {4*i}")
                x = new("sq"); L += [f"mem_rd {p}", f"{x} = q 32"]
                if v is None: L.append(f"backset {f} {x}")
                elif T[v] == 1: e = new("se", 1); g = new("sf", 1); L += [f"{e} = eq {x}, 0", f"{g} = fnot {e}", f"reload {v}, {g}"]
                else: L.append(f"reload {v}, {x}")
            y = z + ".on"; s.blocks[y] = s.blocks[z]; s.blocks[z] = L + [f"br label {y}"]; s.fn_of[y] = f; s.phi_from = {k: y if v == z else v for k, v in s.phi_from.items()}
            for d in s.calls:
                if d["pre"] == z: d["pre"] = y
        s.cuts = list(s.blocks)
    # ---------------- 2. pieces of program without a branch in one block again ----------------
    def join(s):
        pred = collections.defaultdict(list); post = {c["post"] for c in s.calls}; pre = {c["pre"] for c in s.calls}
        for b, v in s.blocks.items():
            if b not in pre:
                for x in dict.fromkeys(re.findall(r"label (%[\w.$-]+)", v[-1])): pred[x].append(b)
        into = {}
        for b in list(s.blocks):
            if b not in s.blocks: continue
            while b not in pre and (m := re.match(r"br label (\S+)$", s.blocks[b][-1])):
                x = m[1]
                if x == b or len(pred[x]) != 1 or x in post or any(" = phi " in l for l in s.blocks[x]): break
                s.blocks[b] = s.blocks[b][:-1] + s.blocks.pop(x); into[x] = b
                if x in pre: pre.add(b); next(c for c in s.calls if c["pre"] == x)["pre"] = b
                for y in pred: pred[y] = [b if p == x else p for p in pred[y]]
        def at(x):
            while x in into: x = into[x]
            return x
        s.phi_from = {k: at(v) for k, v in s.phi_from.items()}; s.cuts = []
        # variables are read where they are needed, not copied first
        used = collections.Counter()
        for v in s.blocks.values():
            for l in v: used.update(re.findall(ID, l.partition(" = ")[2] if re.match(rf"{ID} = ", l) else l))
        for b, v in s.blocks.items():
            now, o = {}, []
            for l in v:
                if " = phi " in l: o.append(l); continue
                d, eq, r = l.partition(" = ") if re.match(rf"{ID} = ", l) else ("", "", l)
                r2 = re.sub(ID, lambda m: now.get(m[0], m[0]) if not re.search(r"label $", r[:m.start()]) else m[0], r)
                if m := re.match(r"mov (@\S+)$", r2): now[d] = m[1]
                elif d and (m := re.match(rf"mov ({ID}|\d+)$", r2)): now[d] = m[1]; 
                o.append(d + eq + r2)
                if m := re.match(r"set (@\S+),", r2): now = {k: x for k, x in now.items() if x != m[1]}
                if m := re.match(r"callf (\d+) \[(.*?)\]", r2): s.calls[int(m[1])]["args"] = m[2].split(" ; ") if m[2] else []
            s.blocks[b] = o
        s.unused()
    def unused(s):
        side = re.compile(rf"{ID} = (mulb|mulhi|divq|q|backget)\b"); 
        while True:
            use = collections.Counter(); gone = 0
            for v in s.blocks.values():
                for l in v: use.update(re.findall(ID, l.partition(" = ")[2] if re.match(rf"{ID} = ", l) else l))
            for b, v in s.blocks.items():
                w = [l for l in v if not re.match(rf"{ID} = ", l) or use[l.split(" = ")[0]] or side.match(l)]; gone += len(v) - len(w); s.blocks[b] = w
            if not gone: break
    # ---------------- 3. what happens in which step ----------------
    LATE = {"eq", "slt", "ult"}
    def steps(s):
        last = {}; s.nsteps = 0
        for b in list(s.blocks):
            v = s.blocks[b]; ph = [l for l in v if " = phi " in l]; body = [l for l in v[len(ph):-1]]; end = v[-1]; N = len(body); op, d, use = [], [], []
            for l in body:
                m = re.match(rf"({ID}) = (\w+)", l); op.append(m[2] if m else l.split(" ")[0]); d.append(m[1] if m else None); use.append(re.findall(TOK, l.partition(" = ")[2] if m else l))
            where = {x: i for i, x in enumerate(d) if x}; late = {}; need = [[] for _ in range(N + 1)]
            for i in range(N): late[i] = op[i] in s.LATE or op[i] in ("fnot", "fand", "for", "fxor", "fmov") and any(late.get(where.get(x), False) for x in use[i])
            fl = {"fnot", "fand", "for", "fxor", "fmov"}
            for i in range(N):
                for x in use[i]:
                    if x in where:
                        j = where[x]; need[i].append((j, 1 if late[j] and op[i] not in fl and op[i] != "reload" or op[i] in ("shl", "lshr", "ashr") else 0))
            # order: memory, multiplier, divider, variables
            mem = [i for i in range(N) if op[i] in ("mem_rd", "mem_wr", "q")]
            for i, j in zip(mem, mem[1:]): need[j].append((i, 2 if op[j] == "q" else 0 if op[i] == "q" else 1))
            for i in range(N):                                         # what is fetched back can be used from the next step on
                if op[i] == "reload":
                    for j in range(i+1, N):
                        if use[i][0] in use[j]: need[j].append((i, 1))
                    for j in range(i):
                        if use[i][0] in use[j]: need[i].append((j, 0))
            for grp in (("mula", "mulb", "mulhi"), ("divn", "divd", "run", "divq")):
                g = [i for i in range(N) if op[i] in grp]
                for i, j in zip(g, g[1:]): need[j].append((i, 0 if {op[i], op[j]} == {"divn", "divd"} else 1))
            for var in {x for u in use for x in u if x[0] == "@"}:
                w = [i for i in range(N) if op[i] == "set" and use[i][0] == var]
                for i in range(N):
                    if var in (use[i][1:] if op[i] == "set" else use[i]):
                        for j in w:
                            if j < i: need[i].append((j, 1))
                            elif j > i: need[j].append((i, 1 if op[i] == "shl" else 0))
                for i, j in zip(w, w[1:]): need[j].append((i, 1))
            for f in {body[i].split(" ")[-1 if op[i] == "backget" else 1] for i in range(N) if op[i] in ("backget", "backset")}:
                g = [i for i in range(N) if op[i] in ("backget", "backset")]
                for i, j in zip(g, g[1:]): need[j].append((i, 1))
            # how much still has to come after each
            after = [0]*N; users = [[] for _ in range(N)]
            for i in range(N):
                for j, t in need[i]: users[j].append((i, t))
            for i in reversed(range(N)): after[i] = max([after[k] + t for k, t in users[i]] or [0]) + (.3 if op[i] in ("add", "sub", "slt", "ult", "eq", "mem_rd", "mem_wr") else .01)
            at = {}; out = []; t = 0
            res = lambda i: {"add": "A", "sub": "A", "slt": "A", "ult": "A", "eq": "E", "sext": "S", "ashr": "S", "mem_rd": "M", "mem_wr": "M"}.get(op[i])
            while len(at) < N or not out:
                have = collections.Counter(); now = []
                while True:
                    c = [i for i in range(N) if i not in at and all(j in at and at[j] + k <= t for j, k in need[i]) and not (res(i) and have[res(i)] >= (s.ADDERS if res(i) == "A" else 1))]
                    if not c: break
                    i = max(c, key=lambda i: (after[i], -i)); at[i] = t; now.append(i); have[res(i)] += 1
                out.append(now); t += 1
            if b in s.early: out.append([])
            cur = b; f = s.fn_of[b]
            endlate = [x for x in re.findall(ID, re.sub(r"label \S+", "", end)) if x in where]
            for k, now in enumerate(out):
                L = (ph if k == 0 else []) + ([body[i] for i in now] or (["wait"] if k < len(out) - 1 else []))
                if k == len(out) - 1: L.append(end); s.blocks[cur] = L
                else: x = f"{b}.s{k+1}"; s.blocks[cur] = L + [f"br label {x}"]; s.fn_of[x] = f; cur = x
            last[b] = cur; s.nsteps += len(out)
        s.phi_from = {k: last.get(v, v) for k, v in s.phi_from.items()}
        for c in s.calls: c["pre"] = last[c["pre"]]
        s.cuts = [b for b in s.blocks]
    def thread(s):
        """steps in which nothing happens are left out"""
        post = {c["post"] for c in s.calls}; pre = {c["pre"] for c in s.calls}; ent = set(s.entry_of.values()); n = 0
        while True:
            pred = collections.defaultdict(list); hit = None
            for b, v in s.blocks.items():
                if b not in pre:
                    for x in dict.fromkeys(re.findall(r"label (%[\w.$-]+)", v[-1])): pred[x].append(b)
            for b, v in s.blocks.items():
                if len(v) != 1 or b in post or b in ent or b in pre: continue
                m = re.match(r"br label (\S+)$", v[0])
                if not m or m[1] == b: continue
                x = m[1]; ph = [l for l in s.blocks[x] if " = phi " in l]
                if ph and not (len(pred[b]) == 1 and pred[b][0] not in pred[x]): continue
                hit = b, x, pred[b]; break
            if not hit: break
            b, x, ps = hit
            for p in ps: s.blocks[p][-1] = re.sub(re.escape(b) + r"(?![\w.$-])", x, s.blocks[p][-1])
            for k, v in list(s.phi_from.items()):
                if v == b: s.phi_from[k] = ps[0] if ps else v
            if ps: s.phi_from[b] = ps[0]
            del s.blocks[b]; n += 1
        s.cuts = list(s.blocks); return n
    # ---------------- 4. hardware ----------------
    def digit(s, n):
        """the pieces of a number, one after the other"""
        n &= M32; k = f"#{n}"
        if k not in s.digits: s.digits[k] = s.wire(4, "{" + ", ".join(s.any(f"p{j}" for j in range(8) if n >> 4*j + i & 1) for i in (3, 2, 1, 0)) + "}")
        return s.digits[k]
    def pick4(s, arms, own=None):
        """like pick, 4 bits wide; '#number' stands for a number"""
        c = [(e, int(v[1:])) for e, v in arms if v[0] == "#"]; r = [(e, v) for e, v in arms if v[0] != "#"]; g = {}
        for e, v in r:
            if v != own: g.setdefault(v, []).append(e)
        parts = []
        for v, es in g.items(): q = s.any(es); s.looks(v, q); parts.append(f"({{4{{{q}}}}} & {v})")
        if c:
            h = {}
            for e, n in c:
                for k in range(32):
                    if n >> k & 1: h.setdefault(k, []).append(e)
            for j in range(8):
                if any(4*j + i in h for i in range(4)): parts.append(f"({{4{{p{j}}}}} & {{" + ", ".join(s.any(h[4*j+i]) if 4*j+i in h else "1'd0" for i in (3, 2, 1, 0)) + "})")
        if own: parts.append(f"({{4{{~{s.any([e for e, v in arms if v != own])}}}}} & {own})")
        while len(parts) > 12: parts = [s.wire(4, " | ".join(parts[i:i+12])) for i in range(0, len(parts), 12)]
        return s.wire(4, " | ".join(parts) or "4'd0")
    def looks(s, v, e):
        """register v is read when e: then it has to turn"""
        if m := re.match(r"(r\d+|ram\d+|rv|mq|q8|q16)\b", v): s.seen_.setdefault({"q8": "mq", "q16": "mq"}.get(m[1], m[1]), []).append(e)
    def split_(s, e, v): return [(e, v)]
    def together(s, a, b): return a == b
    def emit(s):
        bit = {c: 1 << i for i, c in enumerate(s.cuts)}; of = {f: 0 for f in s.fns}
        for c in s.cuts: of[s.fn_of[c]] |= bit[c]
        at, held = {}, {}
        for c in s.cuts:
            for v in [v for v, _, _ in s.phis[c]] + sorted(s.live[c]): at[v] = at.get(v, 0) | bit[c]
        for c in s.calls_.values():
            during = 0
            for g in c["to"]:
                for h in {g} | s.inside[g]: during |= of[h]
            for v in s.live[c["post"]]:
                if c["post"] in s.saved: break                        # those are on the stack during the call
                if s.deff[v] != c["post"]: held[v] = held.get(v, 0) | during
        for b in s.cuts:                                               # shifted to the left: must not be written over in the same step
            for l in s.blocks[b]:
                if m := re.match(rf"{ID} = shl ({ID}),", l):
                    for x in ([s.calls_[b]["post"]] + [s.entry_of[g] for g in s.calls_[b]["to"]] if b in s.calls_ else s.succ[b]): at[m[1]] = at.get(m[1], 0) | bit[x]
        up, mem_, far, W_ = {}, {}, {}, {}; clash = lambda a, b: mem_[a] & (mem_[b] | far[b]) or mem_[b] & far[a]
        def find(v):
            while up.setdefault(v, v) != v: v = up[v]
            return v
        def info(v):
            r = find(v)
            if r not in mem_: mem_[r] = at.get(v, 0); far[r] = held.get(v, 0); W_[r] = s.typ[v]
            return r
        def marry(p, x):
            if x not in s.typ or x[0] != "%": return
            a, b = info(p), info(x)
            if a != b and W_[a] == W_[b] and not clash(a, b): up[b] = a; mem_[a] |= mem_[b]; far[a] |= far[b]
        for b in s.cuts:
            for v, w, arms in s.phis[b]:
                for x in (arms or {}).values(): marry(v, x)
        for c in s.calls_.values():
            for g in c["to"]:
                for (p, w), x in zip(s.params[g], c["args"]): marry(p, x)
        feeds = {}
        for v in at:
            r = info(v); f = feeds.setdefault(r, set()); l = s.source.get(v, ""); o = l.partition(" = ")[2].split(" ")[0]
            f.add("sum" if o in ("add", "sub") else "q" if o == "q" else v if o not in ("phi", "") else "phi")
        slots, busy, away, home, fed = [], [], [], {}, []
        for r in sorted({info(v) for v in at}, key=lambda r: (-bin(mem_[r] | far[r]).count("1"), r)):
            if s.mode != "plain":                                      # every value its own register, or as tune() has chosen
                k = len(slots) if s.mode == "alone" else s.choice[r]
                while len(slots) <= k: slots.append(32); busy.append(0); away.append(0); fed.append(set())
                slots[k] = W_[r]; assert not (busy[k] & (mem_[r] | far[r]) or mem_[r] & away[k]); busy[k] |= mem_[r]; away[k] |= far[r]; home[r] = k; continue
            mine = feeds.get(r, set()); can = [k for k, w in enumerate(slots) if w == W_[r] and not (busy[k] & (mem_[r] | far[r]) or mem_[r] & away[k])]
            k = min(can, key=lambda k: (sum(1 for x in mine if x not in fed[k]), k)) if can else None
            if k is None: slots.append(W_[r]); busy.append(0); away.append(0); fed.append(set()); k = len(slots) - 1
            busy[k] |= mem_[r]; away[k] |= far[r]; home[r] = k; fed[k] |= mine
        s.slot = {c: {v: home[find(v)] for v in [v for v, _, _ in s.phis[c]] + sorted(s.live[c])} for c in s.cuts}; s.slots = slots
        num = s.num = s.numbering(); halt = s.halt = len(s.cuts); pcw = max(7, halt.bit_length()); sites = {f: [c for c in s.calls_.values() if f in c["to"]] for f in s.fns}
        s.root = {v: find(v) for v in at}
        s.classes = {r: (W_[r], mem_[r], far[r], k) for r, k in home.items()}
        s.retw = {f: max(1, (len(sites[f]) - 1).bit_length()) for f in s.fns if len(sites[f]) > 1}
        s.regs = [("pc", pcw), ("ph", 3), ("rv", 32), ("mem_we", 1), ("mem_rd", 1), ("mem_a", 32), ("mem_d", 32), ("mem_z", 2), ("mq", 32), ("mlo", 2), ("carry", 1), ("same", 1), ("sg", 1), ("ma", 32), ("mp", 34), ("dn", 32), ("dd", 32), ("dr", 32)] + \
                 [(f"back_{f}", w) for f, w in s.retw.items()] + [(f"r{k}", w) for k, w in enumerate(slots)] + [(f"ram{i}", 32) for i, o in enumerate(s.ram)]
        s.regs += [("boot", 1), ("ah", s.AB), ("dh", 32), ("lw", 4)]
        s.seen_ = {}; s.on = {}; s.digits = {}; s.at = {}; s.act = s.at; L = s.lines
        for j in range(8): L.append(f"  wire p{j} = ph == 3'd{j};")
        s.slow = set()                                                 # registers that only change at the end of a step
        lo = [] if ONEHOT else [s.wire(1, f"pc[4:0] == 5'd{i}") for i in range(32)]; hi = [] if ONEHOT else [s.wire(1, f"pc[{pcw-1}:5] == {pcw-5}'d{i}") for i in range((halt >> 5) + 1)]
        if ONEHOT: s.regs += [(f"t{i}", 1) for i in range(halt + 1)]
        for c in s.cuts: s.at[c] = f"t{num[c]}" if ONEHOT else s.wire(1, f"{lo[num[c] & 31]} & {hi[num[c] >> 5]}")
        halted = f"t{halt}" if ONEHOT else s.wire(1, f"{lo[halt & 31]} & {hi[halt >> 5]}"); ramno = {o: f"ram{i}" for i, o in enumerate(s.ram)}; ramno["@rv"] = "rv"
        X, Y, sub, EX, EY, sgn, qs = [], [], [], [], [], [], {}
        mv = collections.defaultdict(list); fl = collections.defaultdict(list); pc = []; unit = collections.defaultdict(list); back = {f: [] for f in s.retw}; rds, wrs = [], []
        since = {}                                                      # phase >= j
        def ge(j): return "1'd0" if j > 7 else "1'd1" if j <= 0 else since.setdefault(j, None) or since.__setitem__(j, s.any(f"p{i}" for i in range(j, 8))) or since[j]
        for b in s.cuts:
            A = s.at[b]; val = {}; left = set()
            def reg(x): return ramno[x] if x[0] == "@" else f"r{s.slot[b][x]}"
            def dig(x):
                if x.isdigit(): return f"#{int(x)}"
                return val[x] if x in val else f"{reg(x)}[3:0]"
            def hard(x): z = dig(x); s.looks(z, A); return s.digit(int(z[1:])) if z[0] == "#" else z
            def flag(x):
                if x in ("0", "false", "undef", "poison"): return "1'd0"
                if x in ("1", "true"): return "1'd1"
                return val[x] if x in val else reg(x)
            for l in s.blocks[b][:-1]:
                if " = phi " in l or l == "wait": continue
                m = re.match(rf"({ID}) = (\w+) ?(.*)$", l); d, op, a = (m[1], m[2], m[3]) if m else (None, *(l.split(" ", 1) + [""])[:2]); a = [z.strip() for z in a.split(",")] if a else []
                if op in ("add", "sub", "slt", "ult"):
                    X.append((A, dig(a[0]))); Y.append((A, dig(a[1]))); op != "add" and sub.append(A); val[d] = {"add": "a_s", "sub": "a_s", "slt": "a_lt", "ult": "a_b"}[op]
                elif op == "eq": EX.append((A, dig(a[0]))); EY.append((A, dig(a[1]))); val[d] = "e_eq"
                elif op in ("and", "or", "xor"): val[d] = s.wire(4, f"{hard(a[0])} {dict(zip(('and', 'or', 'xor'), '&|^'))[op]} {hard(a[1])}")
                elif op == "mov": val[d] = dig(a[0])
                elif op == "low": n = int(a[1]) // 4; z = hard(a[0]); val[d] = s.wire(4, f"{{4{{~{ge(n)}}}}} & {z}")
                elif op == "sext":
                    n = int(a[1]) // 4; z = hard(a[0]); sgn.append((s.wire(1, f"{A} & p{n-1}"), s.wire(1, f"{z}[3]") if not z.endswith("]") else z[:-5] + "[3]")); val[d] = s.wire(4, f"({{4{{~{ge(n)}}}}} & {z}) | ({{4{{{ge(n)} & sg}}}})")
                elif op in ("lshr", "ashr"):
                    k = int(a[1]); r = reg(a[0]); s.looks(r, A); n, js = k % 4, 7 - k // 4; raw = [f"{r}[{(k+i) % 32}]" for i in range(4)]; g, g1 = ge(js), ge(js + 1)
                    if op == "ashr":
                        top = raw[3-n]; sgn.append((s.wire(1, f"{A} & p{js}"), top)); f1 = "sg"; bits = []
                        for i in range(4): bits.append(s.wire(1, f"{g1} ? sg : p{js} ? {top if i > 3-n else raw[i]} : {raw[i]}" if i > 3-n else f"{g1} ? sg : {raw[i]}"))
                    else: bits = [s.wire(1, f"{raw[i]} & ~{g if i > 3-n else g1}") for i in range(4)]
                    val[d] = s.wire(4, "{" + ", ".join(reversed(bits)) + "}")
                elif op == "shl":
                    k = int(a[1]); r = reg(a[0]); s.looks(r, A); left.add(r); n, js = k % 4, k // 4; val[d] = s.wire(4, "{" + ", ".join(s.wire(1, f"{r}[{(i-k) % 32}] & {ge(js + 1 if i < n else js)}") for i in (3, 2, 1, 0)) + "}")
                elif op == "sel": c = flag(a[0]); val[d] = s.wire(4, f"({{4{{{c}}}}} & {hard(a[1])}) | ({{4{{~{c}}}}} & {hard(a[2])})")
                elif op == "bit": val[d] = s.wire(4, f"{{3'd0, {flag(a[0])} & p0}}")
                elif op == "bits": val[d] = s.wire(4, f"{{4{{{flag(a[0])}}}}}")
                elif op == "fnot": val[d] = s.wire(1, f"~{flag(a[0])}")
                elif op in ("fand", "for", "fxor"): val[d] = s.wire(1, f"{flag(a[0])} {dict(zip(('fand', 'for', 'fxor'), '&|^'))[op]} {flag(a[1])}")
                elif op == "fmov": val[d] = flag(a[0])
                elif op == "q": val[d] = {32: "mq[3:0]", 16: "q16", 8: "q8"}[int(a[0])]
                elif op == "mem_rd": mv["mem_a"].append((A, dig(a[0]), b)); rds.append(A)
                elif op == "mem_wr": mv["mem_a"].append((A, dig(a[2]), b)); mv["mem_d"].append((A, dig(a[1]), b)); wrs.append((A, a[0]))
                elif op == "reload":
                    k = s.slot[b][a[0]]
                    if slots[k] == 1: val[a[0]] = flag(a[1]); fl[f"r{k}"].append((A, val[a[0]]))      # whoever takes it along to the next step takes the new value
                    else: val[a[0]] = dig(a[1]); mv[f"r{k}"].append((A, val[a[0]], b))
                elif op == "set": mv[ramno[a[0]]].append((A, dig(a[1]), b))
                elif op == "backget": val[d] = f"bk_{a[0]}"; qs[a[0]] = 1
                elif op == "backset": f, x = " ".join(a).split(" "); back[f].append((A, dig(x)))
                elif op in ("mula", "divn", "divd"): unit[op].append((A, dig(a[0])))
                elif op == "mulb": unit[op].append((A, dig(a[0]))); val[d] = "m_s[3:0]"
                elif op == "mulhi": unit[op].append((A, "#0")); val[d] = "m_s[3:0]"
                elif op == "run": unit[op].append((A, "#0"))
                elif op == "divq": unit[op].append((A, "#0")); val[d] = "dn[3:0]"
                else: die(f"no hardware for: {l}")
            # where to next, and what goes along
            l = s.blocks[b][-1]; go = []
            def along(e, h, src):
                ph = {v: a for v, _, a in s.phis[h] if a}
                for v, k in s.slot[h].items():
                    x = ph[v][src] if v in ph else v
                    if v in {p for p, _ in s.params.get(s.fn_of[h], [])} and h == s.entry_of[s.fn_of[h]] and h != s.entry: continue
                    if x in ("undef", "poison"): continue
                    if slots[k] == 1: fl[f"r{k}"].append((e, flag(x)))
                    elif dig(x) != f"r{k}[3:0]": mv[f"r{k}"].append((e, dig(x), b))
            jump = lambda e, h: pc.append((e, h, b))
            if b in s.calls_:
                c = s.calls_[b]; along(A, c["post"], b)
                for i, g in enumerate(c["to"]):
                    e = A if not c["when"] else s.wire(1, f"{A} & {flag(re.match(r'callf \d+ \[.*?\] (.*)$', l)[1].split(' ')[i])}"); h = s.entry_of[g]; jump(e, h)
                    for (p, w), x in zip(s.params[g], c["args"]):
                        if p in s.slot[h]: mv[f"r{s.slot[h][p]}"].append((A, dig(x), b)) if i == 0 or len(c["to"]) == 1 else mv[f"r{s.slot[h][p]}"].append((A, dig(x), b))
                    if g in s.retw: back[g].append((e, ("site", sites[g].index(c))))
            elif l.startswith("ret"):
                f = s.fn_of[b]
                if l != "ret void": mv["rv"].append((A, dig(l[4:]), b))
                if f == s.top: pc.append((A, None, b))
                else: pc.append((A, ("ret", f), b))
            elif m := re.match(r"br label (\S+)$", l): jump(A, m[1]); along(A, m[1], b)
            elif m := re.match(r"br (\S+), label (\S+), label (\S+)$", l):
                c = flag(m[1]); e1, e2 = s.wire(1, f"{A} & {c}"), s.wire(1, f"{A} & ~{c}")
                if m[2] == m[3]: jump(A, m[2]); along(A, m[2], b)
                else:
                    jump(e1, m[2]); jump(e2, m[3]); go = [(m[2], e1), (m[3], e2)]
                    # what both ways need the same goes along without asking which way
                    def what(h): ph = {v: a for v, _, a in s.phis[h] if a}; return {k: ph[v][b] if v in ph else v for v, k in s.slot[h].items()}
                    va = [what(h) for h, _ in go]
                    if s.mode == "alone" and s.islate(c):                  # values that must not get the same register
                        r0 = {k: r for r, (_, _, _, k) in s.classes.items()}
                        s.apart |= {frozenset((r0[k], r0[j])) for k, x in va[0].items() if slots[k] == 32 for j, y in va[1].items() if slots[j] == 32 and j != k and x != y and not {x, y} & {"undef", "poison"}}
                    for (h, e), mine, other in ((go[0], va[0], va[1]), (go[1], va[1], va[0])):
                        for k, x in mine.items():
                            if x in ("undef", "poison"): continue
                            free = k not in other or other[k] == x or other[k] in ("undef", "poison"); ee = A if free else e
                            if slots[k] == 1: fl[f"r{k}"].append((ee, flag(x)))
                            else:
                                z = dig(x)
                                if z != f"r{k}[3:0]":
                                    if not free and s.islate(c): s.trouble.append((b, h, k, x, other[k]))
                                    mv[f"r{k}"].append((ee, z, b))
            elif l.startswith("switch"):
                cs = re.findall(r"(\S+) label (%[\w.$-]+)", l[7:]); no = []
                for f, t in cs[:-1]: e = s.wire(1, f"{A} & {flag(f)}"); no.append(flag(f)); jump(e, t); go.append((t, e))
                e = s.wire(1, f"{A} & ~({' | '.join(no)})"); jump(e, cs[-1][1]); go.append((cs[-1][1], e))
                def what(h): ph = {v: a for v, _, a in s.phis[h] if a}; return {k: ph[v][b] if v in ph else v for v, k in s.slot[h].items()}
                way = {}                                                   # several numbers can lead to the same place
                for t, e in go: way.setdefault(t, []).append(e)
                va = {t: what(t) for t in way}
                for t, es in way.items():
                    e = s.any(es) if len(es) > 1 else es[0]
                    for k, x in va[t].items():
                        if x in ("undef", "poison"): continue
                        ee = A if all(k not in o or o[k] == x or o[k] in ("undef", "poison") for u, o in va.items() if u != t) else e
                        if slots[k] == 1: fl[f"r{k}"].append((ee, flag(x)))
                        elif dig(x) != f"r{k}[3:0]": mv[f"r{k}"].append((ee, dig(x), b))
            else: die(f"no hardware for: {l}")
            # a left shift reads its register until the end of the step: nobody may write into that register meanwhile
            if hit := [r for r in left if any(q == b and z != f"{r}[3:0]" for _, z, q in mv[r])]:
                if s.mode != "plain": die(f"{b}: {hit[0]} is written while it is shifted")
                s.trouble.append((b, None, None, None, None))
        s.finish(X, Y, sub, EX, EY, sgn, qs, mv, fl, pc, unit, back, rds, wrs, halted, pcw, num, sites)
    def islate(s, w):
        """does this wire depend on a comparison made in the same step?"""
        d = {m[1]: m[2] for m in (re.match(r"\s+wire \[0:0\] (\w+) = (.*);$", l) for l in s.lines[-4000:]) if m} if False else None
        return any(t in ("a_lt", "a_b", "e_eq") for t in s.leaf(w))
    def leaf(s, w, seen=None):
        seen = seen if seen is not None else set()
        if w in seen: return set()
        seen.add(w); e = s.expr.get(w)
        return {w} if e is None else set().union(*(s.leaf(t, seen) for t in re.findall(r"[a-z]\w*", e))) if e else set()
    def wire(s, w, e):
        n = super().wire(w, e)
        if w == 1: s.expr[n] = e
        return n
    def fresh(s): s.trouble = []; s.lines = []; s.expr = {}; s.same = {}; s.level = {}; s.n = 0
    def tune(s, rounds=float(os.environ.get("TUNE", "1"))):
        """choose the register for every value so that every switch has as few different inputs as possible"""
        if not rounds: return
        import random, math; rnd = random.Random(1); first = {r: k for r, (_, _, _, k) in s.classes.items()}
        s.mode = "alone"; s.fresh(); s.emit(); s.mode = "plain"; C = s.classes; X, Y, sub, EX, EY, mv, unit, back = s.raw; byslot = {k: r for r, (_, _, _, k) in C.items()}; what = {v: k for k, v in s.same.items()}
        cls = lambda v: (byslot[int(m[1])],) if (m := re.fullmatch(r"r(\d+)\[3:0\]", v)) else v
        G = []                                                          # (target, source, price): the same pair twice costs only once
        def tmpl(v, seen=set()):
            if v in seen or not re.fullmatch(r"n\d+", v) or v not in what: return
            seen.add(v); e = str(what[v])
            for m in re.finditer(r"\br(\d+)\b", e): G.append((re.sub(r"\br\d+", "r", e), (byslot[int(m[1])],), 5))
            for t in re.findall(r"\bn\d+\b", e): tmpl(t)
        def arm(dst, v):
            if v[0] == "#": G.append((dst, v, .6*bin(int(v[1:])).count("1")))
            else: G.append((dst, cls(v), 8)); tmpl(v)
        pairs = [[("X", "Y"), x[1], y[1]] for x, y in zip(X, Y) if x[0] not in sub] + [[("EX", "EY"), x[1], y[1]] for x, y in zip(EX, EY)]
        for x, y in zip(X, Y):
            if x[0] in sub: arm("X", x[1]); arm("Y", y[1])
        for t, l in mv.items():
            d = (byslot[int(t[1:])],) if re.fullmatch(r"r\d+", t) else t
            for e, v, *_ in l: arm(d, v)
        for k, l in unit.items():
            for e, v in l: arm(k, v)
        for f, l in back.items():
            for e, v in l:
                if isinstance(v, str): arm("back" + f, v)
        cost = {}
        G = [(d, x, p) for (d, x), p in {(d, x): p for d, x, p in G}.items()]
        P = []
        for ds, x, y in pairs:
            for v in (x, y): v[0] != "#" and tmpl(v)
            P.append([ds, [cls(v) if v[0] != "#" else v for v in (x, y)], [.6*bin(int(v[1:])).count("1") if v[0] == "#" else 8 for v in (x, y)], 0])
        touch = {r: [] for r in C}; ptouch = {r: [] for r in C}
        for i, (d, x, p) in enumerate(G):
            for r in {q[0] for q in (d, x) if isinstance(q, tuple)}: touch[r].append(i)
        for i, q in enumerate(P):
            for r in {v[0] for v in q[1] if isinstance(v, tuple)}: ptouch[r].append(i)
        at = dict(first); n1 = [k for k in range(max(at.values()) + 1 + int(os.environ.get('MORE', '0')))]; wd = {**{k: 32 for k in n1}, **{at[r]: C[r][0] for r in C}}; cnt = {}; total = [0.]
        nm = lambda q: at[q[0]] if isinstance(q, tuple) else q
        def put(d, x, p, by):
            if isinstance(d, int) and d == x: return
            k = (d, x); c = cnt.get(k, 0); cnt[k] = c + by
            if by > 0 and c == 0: total[0] += p
            elif by < 0 and c == 1: total[0] -= p
        def gput(i, by): d, x, p = G[i]; put(nm(d), nm(x), p, by)
        def pput(i, by): ds, v, p, f = P[i]; put(ds[f], nm(v[0]), p[0], by); put(ds[1-f], nm(v[1]), p[1], by)
        for i in range(len(G)): gput(i, 1)
        for i in range(len(P)): pput(i, 1)
        start = total[0]; ins = {k: {r for r in C if at[r] == k} for k in wd}; R = list(C); clash = lambda a, b: C[a][1] & (C[b][1] | C[b][2]) or C[b][1] & C[a][2]
        bad = s.apart; N = int(400000*rounds); best = (start + 1e9, None)
        for it in range(N):
            T = 12.0*(1 - it/N)**2 + .05; was = total[0]
            if P and rnd.random() < .4:
                i = rnd.randrange(len(P)); pput(i, -1); P[i][3] ^= 1; pput(i, 1)
                if total[0] > was and rnd.random() >= math.exp((was - total[0])/T): pput(i, -1); P[i][3] ^= 1; pput(i, 1)
                continue
            r = rnd.choice(R); k = rnd.choice(n1); old = at[r]
            if k == old or wd[k] != C[r][0]: continue
            inway = [q for q in ins[k] if clash(r, q) or frozenset((r, q)) in bad]
            if len(inway) > 3 or any(clash(q, z) or frozenset((q, z)) in bad for q in inway for z in ins[old] if z != r): continue
            mvs = [(r, k)] + [(q, old) for q in inway]; gs = {i for q, _ in mvs for i in touch[q]}; ps = {i for q, _ in mvs for i in ptouch[q]}
            def go(l):
                for i in gs: gput(i, -1)
                for i in ps: pput(i, -1)
                for q, t in l: ins[at[q]].discard(q); at[q] = t; ins[t].add(q)
                for i in gs: gput(i, 1)
                for i in ps: pput(i, 1)
            go(mvs)
            if total[0] > was and rnd.random() >= math.exp((was - total[0])/T): go([(r, old)] + [(q, k) for q in inway])
        if os.environ.get("SHOWCOST"):
            Q = collections.Counter(); price = {(nm(d), nm(x)): p for d, x, p in G}; price.update({(ds[f ^ j], nm(v[j])): p[j] for ds, v, p, f in P for j in (0, 1)})
            for (d, x), c in cnt.items():
                if c > 0: Q[("reg" if isinstance(d, int) else d if len(str(d)) < 12 else "shift/logic") + (" #" if str(x)[0] == "#" else "")] += price[d, x]
            print(len(C), "values", Q.most_common(30))
        s.choice = dict(at); s.tuned = (int(start), int(total[0])); s.flip = {(p[0][0], i) for i, p in enumerate(P) if p[3]}; s.mode = "chosen"; s.fresh(); s.emit()
        if s.trouble:
            for b, h, k, x, y in s.trouble:                            # these two must not share a register: try again
                here = [{s.root[v] for v, j in s.slot[z].items() if j == k} for z in s.succ[b]]; s.apart |= {frozenset((p, q)) for p in here[0] for q in here[1] if p != q}
            s.tries_ = getattr(s, "tries_", 0) + 1; os.environ.get("SHOWCOST") and print("try", s.tries_, [(b, h, x, y) for b, h, k, x, y in s.trouble]); s.tries_ > 60 and die("register choice makes trouble"); s.tune(rounds)
    apart = set(); tuned = None
    def finish(s, X, Y, sub, EX, EY, sgn, qs, mv, fl, pc, unit, back, rds, wrs, halted, pcw, num, sites):
        if s.mode == "alone": s.raw = X, Y, sub, EX, EY, mv, unit, back; return
        if s.mode == "chosen":                                         # a + b is b + a
            i = 0
            for n, (p, q) in {"X": (X, Y), "EX": (EX, EY)}.items():
                i0 = i
                for j in range(len(p)):
                    if n == "X" and p[j][0] in sub: continue
                    if (n, i) in s.flip: p[j], q[j] = q[j], p[j]
                    i += 1
        L = s.lines; nx = s.nx = {}; w = s.wire; any1 = s.any
        nx["ph"] = w(3, "ph + 3'd1")
        # adder
        x, y, m = s.pick4(X), s.pick4(Y), any1(sub); s.lines += [f"  wire [4:0] a_t = {{1'd0, {x}}} + {{1'd0, {y} ^ {{4{{{m}}}}}}} + {{4'd0, p0 ? {m} : carry}};", "  assign a_s = a_t[3:0];", f"  assign a_b = ~a_t[4];", f"  assign a_lt = a_t[3] ^ (({x}[3] ^ {y}[3]) & ({x}[3] ^ a_t[3]));"]; nx["carry"] = "a_t[4]"
        ex, ey = s.pick4(EX), s.pick4(EY); s.lines.append(f"  assign e_eq = (p0 | same) & {ex} == {ey};"); nx["same"] = "e_eq"
        nx["sg"] = w(1, " | ".join(f"({e} & {b})" for e, b in sgn) + f" | (~{any1(e for e, _ in sgn)} & sg)") if sgn else "sg"
        # memory
        nx["mem_rd"] = any1(rds); nx["mem_we"] = any1(e for e, _ in wrs); s.slow |= {"mem_rd", "mem_we"}
        for i in range(2): L.append(f"  wire mz{i} = p7 ? {any1(e for e, z in wrs if int(z) >> i & 1)} : mem_z[{i}];")
        if ONEHOT: nx["mem_z"] = w(2, "{" + ", ".join(any1(e for e, z in wrs if int(z) >> i & 1) for i in (1, 0)) + "}"); s.slow.add("mem_z")
        else: nx["mem_z"] = "{mz1, mz0}"
                # one clock into the next step the address goes into ah, and one clock later the memory gets a single pulse (go). It has 6 clocks to answer
        load = w(1, "p7 & mem_rd"); nx["mq"] = w(32, f"{load} ? mem_q : {{mq[3:0], mq[31:4]}}"); nx["mlo"] = "ah[1:0]"; s.on["mlo"] = load; nx["ah"] = f"mem_a[{s.AB-1}:0]"; act = s.on["ah"] = s.on["lw"] = w(1, "p0 & (mem_rd | mem_we)"); s.on["dh"] = w(1, "p0 & mem_we")
        nx["dh"] = w(32, "{mem_z[1] ? mem_d[31:24] : mem_z[0] ? mem_d[15:8] : mem_d[7:0], mem_z[1] ? mem_d[23:16] : mem_d[7:0], (mem_z[1] | mem_z[0]) ? mem_d[15:8] : mem_d[7:0], mem_d[7:0]}")
        nx["lw"] = w(4, "{4{mem_we}} & {mem_z[1] | (mem_a[1] & (mem_z[0] | mem_a[0])), mem_z[1] | (mem_a[1] & (mem_z[0] | ~mem_a[0])), mem_z[1] | (~mem_a[1] & (mem_z[0] | mem_a[0])), mem_z[1] | (~mem_a[1] & (mem_z[0] | ~mem_a[0]))}")
        s.go = w(1, "p1 & (mem_rd | mem_we)")
        L += ["  assign q16 = {4{~(p4 | p5 | p6 | p7)}} & (mlo[1] ? mq[19:16] : mq[3:0]);", "  assign q8 = {4{p0 | p1}} & (mlo[1] ? (mlo[0] ? mq[27:24] : mq[19:16]) : (mlo[0] ? mq[11:8] : mq[3:0]));"]
        # multiplier and divider
        for k in ("mula", "mulb", "mulhi", "divn", "divd", "run", "divq"): L.append(f"  wire g_{k} = {any1(e for e, _ in unit[k])};")
        md = s.pick4(unit["mulb"]); s.lines += [f"  wire [3:0] m_b = {md};", "  wire signed [33:0] m_p = (g_mulb & p0) ? 34'd0 : mp;", "  wire signed [37:0] m_a = $signed(ma);",
              "  wire signed [37:0] m_0 = {{4{m_p[33]}}, m_p} + (m_a & {38{m_b[0]}});", "  wire signed [37:0] m_1 = m_0 + ({m_a[36:0], 1'd0} & {38{m_b[1]}});", "  wire signed [37:0] m_2 = m_1 + ({m_a[35:0], 2'd0} & {38{m_b[2]}});",
              "  wire [37:0] m_t = {m_a[34:0], 3'd0} & {38{m_b[3]}};", "  assign m_s = m_2 + (m_t ^ {38{p7}}) + {37'd0, p7};"]
        nx["ma"] = w(32, f"{{{s.pick4(unit['mula'])}, ma[31:4]}}"); nx["mp"] = w(34, "m_s[37:4]"); s.on["ma"] = "g_mula"; s.on["mp"] = w(1, "g_mulb | g_mulhi")
        s.lines += ["  wire [32:0] d_r = {dr, dn[31]};", "  wire [33:0] d_t = {1'd0, d_r} + {1'd0, ~{1'd0, dd}} + 34'd1;", "  wire d_ge = d_t[33];"]
        nx["dn"] = w(32, f"g_run ? {{dn[30:0], d_ge}} : {{{s.pick4(unit['divn'])}, dn[31:4]}}"); nx["dd"] = w(32, f"{{{s.pick4(unit['divd'])}, dd[31:4]}}"); nx["dr"] = w(32, "{32{~g_divn}} & (d_ge ? d_t[31:0] : d_r[31:0])")
        s.on["dn"] = w(1, "g_divn | g_divq | g_run"); s.on["dd"] = "g_divd"; s.on["dr"] = w(1, "g_divn | g_run")
        # registers
        tgt = {t: l for t, l in mv.items()}; own = {t: f"{t}[3:0]" for t in tgt}
        cs = {t: [(e, v) for e, v, _ in l if v[0] == "#"] for t, l in tgt.items()}; rest = s.lines4({t: [q for q in l if q[1][0] != "#"] for t, l in tgt.items()})
        for r, wd in s.regs:
            if r in nx: continue
            if r in ("mem_a", "mem_d"): nx[r] = w(32, f"{{{s.pick4(cs[r] + rest[r])}, {r}[31:4]}}"); s.on[r] = any1(e for e, *_ in tgt[r])
            elif r in tgt: nx[r] = w(32, f"{{{s.pick4(cs[r] + rest[r], own[r])}, {r}[31:4]}}"); s.looks(r, any1(e for e, v, *_ in tgt[r] if v != own[r]))
            elif r in fl and ONEHOT: a = {}; [a.setdefault(v, []).append(e) for e, v in fl[r]]; s.slow.add(r); nx[r] = w(1, (" | ".join(f"({any1(es)} & {v})" for v, es in a.items() if v != "1'd0") or "1'd0") + f" | (~{any1(e for e, _ in fl[r])} & {r})")
            elif r in fl: a = {}; [a.setdefault(v, []).append(e) for e, v in fl[r]]; nx[r] = w(1, f"p7 ? (" + (" | ".join(f"({any1(es)} & {v})" for v, es in a.items() if v != "1'd0") or "1'd0") + f" | (~{any1(e for e, _ in fl[r])} & {r})) : {r}")
            elif r.startswith("back_"):
                f = r[5:]; sl = ONEHOT and all(isinstance(v, tuple) for e, v in back[f]); sl and s.slow.add(r); pp = "1'd1" if sl else "p7"; st = [(e, v[1]) for e, v in back[f] if isinstance(v, tuple)]; ds = [(e, v) for e, v in back[f] if not isinstance(v, tuple)]; bits = []
                for i in range(wd):
                    set_ = any1(e for e, _ in st); q = f"({pp} & {any1(e for e, n in st if n >> i & 1)}) | (~({pp} & {set_}) & {r}[{i}])"
                    if ds: j, k = divmod(i, 4); z = s.pick4(ds); g = any1(e for e, _ in ds); q = f"({g} & p{j}) ? {z}[{k}] : ({q})"
                    bits.append(w(1, q))
                nx[r] = "{" + ", ".join(reversed(bits)) + "}"
            elif wd == 32: nx[r] = w(32, f"{{{r}[3:0], {r}[31:4]}}")
            else: nx[r] = r
        for f in qs: wd = s.retw[f]; L.append(f"  assign bk_{f} = " + " | ".join(f"({{4{{p{j}}}}} & {{{max(0, 4*j+4-wd)}'d0, back_{f}[{min(wd, 4*j+4)-1}:{4*j}]}})" if 4*j+4 > wd else f"({{4{{p{j}}}}} & back_{f}[{4*j+3}:{4*j}])" for j in range(-(-wd // 4))) + ";")
        # a register that nobody reads or writes in this step gets no clock
        s.seen_.setdefault("mq", []).append(load)
        for r, es in s.seen_.items(): s.on[r] = any1(es)
        # the next step
        arms = [(halted, f"{pcw}'d{s.halt}")]
        if ONEHOT:
            come = {s.halt: [halted]}; rets = {}
            for e, h, b in pc:
                if h is None: come[s.halt].append(e)
                elif isinstance(h, tuple): rets.setdefault(h[1], []).append(e)
                else: come.setdefault(num[h], []).append(e)
            for f, es in rets.items():
                a = any1(es)
                for i, c in enumerate(sites[f]): come.setdefault(num[c["post"]], []).append(a if len(sites[f]) == 1 else w(1, f"{a} & back_{f} == {s.retw[f]}'d{i}"))
            for i in range(s.halt + 1): nx[f"t{i}"] = any1(come.get(i, [])); s.slow.add(f"t{i}")
            s.first = f"t{num[s.first_()]}"; nx["pc"] = "pc"; s.slow.add("boot"); nx["boot"] = "1'd1"; nx[s.first] = w(1, f"~boot | {nx[s.first]}")    # the first step begins one step late: the memory has to be full
            arms = []; pc = []
        for e, h, b in pc:
            if h is None: arms.append((e, f"{pcw}'d{s.halt}"))
            elif isinstance(h, tuple):
                f = h[1]; t = f"{pcw}'d{num[sites[f][-1]['post']]}"
                for i, c in list(enumerate(sites[f]))[:-1]: t = w(pcw, f"back_{f} == {s.retw[f]}'d{i} ? {pcw}'d{num[c['post']]} : {t}")
                arms.append((e, t))
            elif num[h] != num[b] + 1: arms.append((e, f"{pcw}'d{num[h]}"))
        if not ONEHOT: j = any1(e for e, _ in arms); nx["pc"] = w(pcw, f"~p7 ? pc : {j} ? {s.pick(pcw, arms, None, hold=False)} : pc + {pcw}'d1")
        for r in s.slow: s.on[r] = "p7"
        for r, wd in s.regs:
            if re.fullmatch(r"r\d+|ram\d+|rv", r) and r not in s.on: s.on[r] = "1'd0"     # never used
        s.lines = ["  wire [3:0] a_s, q16, q8; wire a_b, a_lt, e_eq; wire [37:0] m_s;"] + [f"  wire [3:0] bk_{f};" for f in qs] + s.lines
        s.info = dict(steps=len(s.cuts), functions=len(s.fns), bits=sum(q for _, q in s.regs), slots=collections.Counter(s.slots), variables=len(s.ram), recursive=s.recursive, moves=sum(map(len, mv.values())), trouble=len(s.trouble), tuned=s.tuned)
    def lines4(s, moves): return {t: [(e, v) for e, v, _ in l] for t, l in moves.items()}

    def first_(s): return next(c for c in s.cuts if s.num[c] == 0)
    def comb(s):
        """only logic: registers in, their next values out, and for every group of registers when its clock is on"""
        R = [(r, w) for r, w in s.regs if r != "pc"]; G = {}; s.group = {}
        for r, _ in R:
            if r in s.on: s.group[r] = G.setdefault(s.on[r], len(G))
        c, r = s.size; a = s.AB - 1; scr = [f"  assign goany = {s.go};", f"  assign go = {s.go} & ~ah[{a}];", f"  wire sw = p1 & mem_we & ah[{a}];"]
        if s.shows:                                                    # a dot: the wires to the screen are only on while something is written
            scr += [f"  wire sx{i} = ah[3:0] == 4'd{i};" for i in range(16)] + [f"  wire sX{i} = sw & ah[6:4] == 3'd{i};" for i in range(8)] + [f"  assign scol[{i}] = sx{i%16} & sX{i//16};" for i in range(c)]
            scr += [f"  wire sy{i} = ah[9:7] == 3'd{i};" for i in range(8)] + [f"  wire sY{i} = ah[{a}] & ah[12:10] == 3'd{i};" for i in range(8)] + [f"  assign srow[{i}] = sy{i%8} & sY{i//8};" for i in range(r)]
            scr += [f"  assign sdh = {{3{{ah[{a}]}}}} & {{dh[1] & dh[0], dh[1], dh[1] | dh[0]}};"]
        else: scr += ["  assign scol = 1'd0;", "  assign srow = 1'd0;", "  assign sdh = 3'd0;"]; c = r = 1
        return f"module top(input [31:0] mem_q, output goany, output go, output [{c-1}:0] scol, output [{r-1}:0] srow, output [2:0] sdh, " + "".join(f"output on{g}, " for g in G.values()) + ", ".join(f"input [{w-1}:0] {r}, output [{w-1}:0] {r}_next" for r, w in R) + ");\n" + "\n".join(s.lines + scr) + "\n" + "".join(f"  assign on{g} = {e};\n" for e, g in G.items()) + "".join(f"  assign {r}_next = {s.nx[r]};\n" for r, _ in R) + "endmodule\n"
    def clocked(s):
        """the same with registers, for testing. pc only tells when it is finished"""
        first = f"t{s.num[s.first_()]}"; out = [f"    pc <= load ? 0 : (p7 & ({s.nx[f't{s.halt}']})) ? {s.halt} : pc;"]
        for r, w in s.regs:
            if r == "pc": continue
            v = "0"; out.append(f"    if (load) {r} <= {v}; else " + (f"if ({s.on[r]}) " if r in s.on else "") + f"{r} <= {s.nx[r]};")
        show = ["pc", "ah", "dh", "lw"] + [f"ram{i}" for i in range(len(s.ram))]
        return "module top(input clk, input load, input [31:0] mem_q, output go, " + "".join(f"input [31:0] set{i}, " for i, o in enumerate(s.ram)) + ", ".join(f"output reg [{w-1}:0] {r}" for r, w in s.regs if r in show) + ");\n" + "".join(f"  reg [{w-1}:0] {r};\n" for r, w in s.regs if r not in show) + \
            "\n".join(s.lines) + f"\n  assign go = {s.go};\n  always @(posedge clk) begin\n" + "\n".join(out) + "\n  end\nendmodule\n"
