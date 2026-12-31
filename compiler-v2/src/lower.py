"""lower.py - LLVM text in, LLVM text out: float, double and 64-bit numbers become 32-bit numbers and calls to lib/rt.c;
structs passed by value become ordinary copies; functions that can call themselves get their arrays from a stack."""
import re, struct, sys
ID = r'%"?[\w.$-]+"?'
def die(m): sys.exit("clife: " + m)
FP = re.compile(r'\b(float|double)\b|(?<![\w.$%@])(0x[0-9A-F]{16}|-?\d+\.\d+e[+-]\d+)(?![\w.])')
def numbers(l):
    """float 1.5e0 -> float 1069547520, by the type that stands before it"""
    t = [None]
    def f(m):
        if m[1]: t[0] = m[1]; return m[1]
        v = struct.unpack("<d", int(m[2], 16).to_bytes(8, "little"))[0] if m[2][:2] == "0x" else float(m[2])
        if t[0] == "float":
            try: return str(struct.unpack("<i", struct.pack("<f", v))[0])
            except OverflowError: return str(struct.unpack("<i", struct.pack("<f", float("inf") if v > 0 else float("-inf")))[0])
        return str(struct.unpack("<q", struct.pack("<d", v))[0])
    return FP.sub(f, l)
def part(v):
    """a name for a piece of %v; numbers alone are not allowed to have a tail"""
    v = v.replace('"', ""); return "%n" + v[1:] if v[1:2].isdigit() else v
def split(t):
    out, d, cur, q = [], 0, "", False
    for ch in t:
        if ch == '"': q = not q
        if not q: d += (ch in "([{<") - (ch in ")]}>")
        if ch == "," and d == 0: out.append(cur.strip()); cur = ""
        else: cur += ch
    return out + ([cur.strip()] if cur.strip() else [])
FLAGS = r"(?:fast|nnan|ninf|nsz|arcp|contract|afn|reassoc) "
MATH = {"sqrt": "sqrt", "floor": "floor", "ceil": "ceil", "sin": "sin", "cos": "cos"}

def floats(ll):
    """every float is an i32 with the same bits, every double an i64"""
    out = []; n = 0; T = {"float": "i32", "double": "i64"}; L = {"float": "f", "double": "d"}
    ll = re.sub(r"\bx86_fp80\b", lambda m: die("long double is not supported"), ll)
    for l in ll.split("\n"):
        if "float" not in l and "double" not in l: out.append(l); continue
        l = numbers(l); m = re.match(rf"(\s+)({ID}) = (.*)$", l)
        if not m: out.append(re.sub(r"\b(float|double)\b", lambda q: T[q[1]], l)); continue
        s, d, r = m.groups(); r = re.sub(r"^((?:tail |notail |musttail )?call |\w+ )" + f"((?:{FLAGS})+)", r"\1", r); n += 1; t = f"%lf{n}"; r = re.sub(r"( #\d+)?(, !.*)?\s*$", "", r)
        if q := re.match(r"(fadd|fsub|fmul|fdiv) (float|double) (\S+), (\S+)$", r): out.append(f"{s}{d} = call {T[q[2]]} @__{L[q[2]]}{q[1][1:]}({T[q[2]]} {q[3]}, {T[q[2]]} {q[4]})"); continue
        if q := re.match(r"frem ", r): die("the remainder % of floats (fmod) is not supported")
        if q := re.match(r"fneg (float|double) (\S+)$", r): out.append(f"{s}{d} = xor {T[q[1]]} {q[2]}, {-2147483648 if q[1] == 'float' else -(1 << 63)}"); continue
        if q := re.match(r"fcmp (\w+) (float|double) (\S+), (\S+)$", r):
            k = q[1]; c = {"oeq": ("eq", 0), "ogt": ("eq", 1), "olt": ("eq", -1), "ole": ("slt", 1), "uno": ("eq", 2), "ord": ("ne", 2), "ugt": ("sgt", 0), "uge": ("sgt", -1), "ule": ("ne", 1), "une": ("ne", 0)}
            if k in ("true", "false"): out.append(f"{s}{d} = xor i1 {int(k == 'true')}, 0"); continue
            out.append(f"{s}{t} = call i32 @__{L[q[2]]}cmp({T[q[2]]} {q[3]}, {T[q[2]]} {q[4]})")
            if k in c: out.append(f"{s}{d} = icmp {c[k][0]} i32 {t}, {c[k][1]}")
            elif k == "oge": out.append(f"{s}{t}a = or i32 {t}, 1"); out.append(f"{s}{d} = icmp eq i32 {t}a, 1")
            elif k == "one": out.append(f"{s}{t}a = and i32 {t}, 1"); out.append(f"{s}{d} = icmp ne i32 {t}a, 0")
            elif k == "ueq": out.append(f"{s}{t}a = and i32 {t}, 1"); out.append(f"{s}{d} = icmp eq i32 {t}a, 0")
            elif k == "ult": out.append(f"{s}{t}a = icmp eq i32 {t}, 2"); out.append(f"{s}{t}b = icmp eq i32 {t}, -1"); out.append(f"{s}{d} = or i1 {t}a, {t}b")
            else: die("comparison " + k)
            continue
        if q := re.match(r"(sitofp|uitofp) (?:nneg )?i(\d+) (\S+) to (float|double)$", r):
            sg, w = "s" if q[1][0] == "s" else "u", int(q[2]); x = q[3]; W = 32 if w <= 32 else 64
            if w not in (32, 64): out.append(f"{s}{t} = {sg if sg == 's' else 'z'}ext i{w} {x} to i{W}"); x = t
            out.append(f"{s}{d} = call {T[q[4]]} @__{sg}{'i' if W == 32 else 'l'}2{L[q[4]]}(i{W} {x})"); continue
        if q := re.match(r"(fptosi|fptoui) (float|double) (\S+) to i(\d+)$", r):
            sg, w = q[1][4], int(q[4]); W = 32 if w <= 32 else 64
            if w < 32: sg = "s"
            if w in (32, 64): out.append(f"{s}{d} = call i{W} @__{L[q[2]]}2{sg}{'i' if W == 32 else 'l'}({T[q[2]]} {q[3]})")
            else: out += [f"{s}{t} = call i{W} @__{L[q[2]]}2{sg}{'i' if W == 32 else 'l'}({T[q[2]]} {q[3]})", f"{s}{d} = trunc i{W} {t} to i{w}"]
            continue
        if q := re.match(r"fpext float (\S+) to double$", r): out.append(f"{s}{d} = call i64 @__f2d(i32 {q[1]})"); continue
        if q := re.match(r"fptrunc double (\S+) to float$", r): out.append(f"{s}{d} = call i32 @__d2f(i64 {q[1]})"); continue
        if q := re.match(r"bitcast (\S+) (\S+) to (\S+)$", r): t0 = T.get(q[1], q[1]); out.append(f"{s}{d} = or {t0} {q[2]}, 0"); continue
        if q := re.match(r"(?:tail |notail )?call (float|double) @llvm\.(\w+)\.f(?:32|64)\((.*)\)$", r):
            y, z = T[q[1]], L[q[1]]; a = [re.sub(r"\b(float|double|noundef)\b ?", "", x).strip() for x in split(q[3])]; f = "f" if z == "f" else ""
            if q[2] in ("fmuladd", "fma"): out += [f"{s}{t} = call {y} @__{z}mul({y} {a[0]}, {y} {a[1]})", f"{s}{d} = call {y} @__{z}add({y} {t}, {y} {a[2]})"]
            elif q[2] == "fabs": out.append(f"{s}{d} = and {y} {a[0]}, {2147483647 if z == 'f' else (1 << 63) - 1}")
            elif q[2] in MATH: out.append(f"{s}{d} = call {y} @{q[2]}{f}({y} {a[0]})")
            elif q[2] in ("minnum", "maxnum"): out += [f"{s}{t} = call i32 @__{z}cmp({y} {a[0]}, {y} {a[1]})", f"{s}{t}a = icmp eq i32 {t}, {-1 if q[2] == 'minnum' else 1}", f"{s}{d} = select i1 {t}a, {y} {a[0]}, {y} {a[1]}"]
            else: die(f"{q[2]}() is not in the library")
            continue
        out.append(f"{s}{d} = " + re.sub(r"\b(float|double)\b", lambda q: T[q[1]], r))
    return re.sub(r"^declare [^\n]*@llvm\.\w+\.(?:f32|f64|i32)\b[^\n]*(?:i64|i32)[^\n]*$", lambda m: m[0] if not re.search(r"\.f(32|64)\b", m[0]) else "", "\n".join(out), flags=re.M)

def by_value(ll):
    """a struct as an argument: the caller makes a copy and hands over its address"""
    n = 0; res = []; body = -1
    for l in ll.split("\n"):
        if l.startswith("define"): body = len(res) + 1
        elif len(res) == body and re.match(r'"?[\w.$-]+"?:', l): body += 1              # after the label of the first block
        if "byval(" in l and not l.startswith(("define", "declare")):
            m = re.match(rf"(\s+)(?:({ID}) = )?(.*?call .*?[@%]\"?[\w.$-]+\"?)\((.*)\)(.*)$", l); a = []
            for x in split(m[4]):
                if q := re.search(r"byval\((.*?)\)", x):
                    n += 1; t = q[1]; v = x.split(" ")[-1]; z = f"%bv{n}"; res.insert(body, f"  {z} = alloca {t}, align 4"); res.append(f"{m[1]}call void @llvm.memcpy.p0.p0.i32(ptr {z}, ptr {v}, i32 ptrtoint (ptr getelementptr ({t}, ptr null, i32 1) to i32), i1 false)"); x = "ptr " + z
                a.append(x)
            res.append(f"{m[1]}{m[2] + ' = ' if m[2] else ''}{m[3].replace('tail call', 'call')}({', '.join(a)}){m[5]}"); continue
        res.append(re.sub(r" byval\((?:[^()]|\([^()]*\))*\)", "", l) if "byval(" in l else l)
    r = "\n".join(res)
    if n and "@llvm.memcpy.p0.p0.i32(" not in re.sub(r"call [^\n]*", "", r): r += "\ndeclare void @llvm.memcpy.p0.p0.i32(ptr, ptr, i32, i1 immarg)\n"
    return r

ODD = r"(?<![%@.$\w-])i(?:3[3-9]|[45]\d|6[0-3])\b"
def odd(ll):
    """numbers of 33 to 63 bits live in 64; what is above their highest bit is only cleared where somebody looks"""
    if not re.search(rf"^  .*{ODD}", ll, re.M): return ll
    n = 0; out = []
    def low(x, w, sg=False):
        nonlocal n
        if re.fullmatch(r"-?\d+", x): v = int(x) % (1 << w); return str(v - (1 << w) if sg and v >> w-1 else v)
        n += 1; t = f"%od{n}"
        if sg: out.extend([f"  {t}.s = shl i64 {x}, {64-w}", f"  {t} = ashr i64 {t}.s, {64-w}"])
        else: out.append(f"  {t} = and i64 {x}, {(1 << w) - 1}")
        return t
    for l in ll.split("\n"):
        if not re.match(r"  ", l) or not re.search(ODD, l): out.append(l); continue
        m = re.match(rf"\s+({ID}) = (.*?)( #\d+)?(, !.*)?$", l)
        if not m: die("cannot widen: " + l.strip())
        d, r = m[1], re.sub(r"\b(nuw|nsw|exact|disjoint|nneg|samesign) ", "", m[2])
        if q := re.match(r"(lshr|ashr) i(\d+) (\S+), (\S+)$", r): x = low(q[3], int(q[2]), q[1] == "ashr"); out.append(f"  {d} = {q[1]} i64 {x}, {q[4]}")
        elif q := re.match(r"(udiv|urem|sdiv|srem) i(\d+) (\S+), (\S+)$", r): x, y = (low(z, int(q[2]), q[1][0] == "s") for z in (q[3], q[4])); out.append(f"  {d} = {q[1]} i64 {x}, {y}")
        elif q := re.match(r"icmp (\w+) i(\d+) (\S+), (\S+)$", r): x, y = (low(z, int(q[2]), q[1][0] == "s") for z in (q[3], q[4])); out.append(f"  {d} = icmp {q[1]} i64 {x}, {y}")
        elif q := re.match(r"(zext|sext) i(\d+) (\S+) to i(\d+)$", r):
            if int(q[2]) > 32: x = low(q[3], int(q[2]), q[1] == "sext"); out.append(f"  {d} = or i64 {x}, 0")
            else: out.append(f"  {d} = {q[1]} i{q[2]} {q[3]} to i64")
        elif q := re.match(r"trunc i(\d+) (\S+) to i(\d+)$", r): out.append(f"  {d} = or i64 {q[2]}, 0" if int(q[3]) > 32 else f"  {d} = trunc i64 {q[2]} to i{q[3]}")
        elif re.match(r"(add|sub|mul|and|or|xor|shl|phi|freeze|select)\b", r): out.append(f"  {d} = " + re.sub(ODD, "i64", r))
        else: die("cannot widen: " + l.strip())
    return "\n".join(out)
def halves(ll):
    """every i64 becomes two i32. A function gives the upper half back in the variable @__hi"""
    if not re.search(r"(?<![%@.$\w-])i(3[3-9]|[45]\d|6[0-4])\b", re.sub(r"^declare .*$", "", ll, flags=re.M)): return ll
    ll = odd(ll)
    out = []; n = 0
    def two(v):
        """the two halves of a value"""
        if re.fullmatch(r"-?\d+", v): x = int(v) % (1 << 64); return str(x & 0xffffffff), str(x >> 32)
        if v in ("undef", "poison", "zeroinitializer"): return v, v
        v = part(v); return v + ".l", v + ".h"
    def new(): nonlocal n; n += 1; return f"%lh{n}"
    def args(t):
        a = []
        for x in split(t):
            if re.match(r"i64\b", x): l, h = two(x.split(" ")[-1]); a += [f"i32 {l}", f"i32 {h}"]
            else: a.append(x)
        return ", ".join(a)
    lab = None; ren = {}; F = []
    def text(ls):
        """one function: labels that were split have to be known to the phis"""
        nonlocal lab
        o = []; put = o.append
        for l in ls:
            if not re.search(r"(?<![%@.$\w-])i64\b", l): put(l); continue
            l = re.sub(r"( #\d+)?(, !.*)?\s*$", "", l)
            if l.startswith("define"):
                m = re.match(r'(.*?@"?[\w.$-]+"?)\((.*)\)(.*)$', l); a = []
                for x in split(m[2]):
                    if re.match(r"i64\b", x): v = x.split(" ")[-1]; v = part(v); a += [f"i32 {v}.l", f"i32 {v}.h"]
                    else: a.append(x)
                put(re.sub(r"\b(noundef |signext |zeroext )?i64$", "i32", m[1].rsplit(" @", 1)[0]) + " @" + m[1].rsplit(" @", 1)[1] + "(" + ", ".join(a) + ")" + m[3]); continue
            m = re.match(rf"\s+({ID}) = (.*)$", l); d, r = (m[1], m[2]) if m else (None, l.strip()); r = re.sub(r"\b(nuw|nsw|exact|disjoint|nneg|samesign) ", "", r)
            if d: L, H = two(d)
            P = lambda x: put("  " + x)
            if q := re.match(r"(add|sub|and|or|xor|mul|udiv|sdiv|urem|srem|shl|lshr|ashr) i64 (\S+), (\S+)$", r):
                k = q[1]; (a, b), (x, y) = two(q[2]), two(q[3])
                if k in ("and", "or", "xor"): P(f"{L} = {k} i32 {a}, {x}"); P(f"{H} = {k} i32 {b}, {y}")
                elif k == "add": c, z, w = new(), new(), new(); P(f"{L} = add i32 {a}, {x}"); P(f"{c} = icmp ult i32 {L}, {x}"); P(f"{z} = zext i1 {c} to i32"); P(f"{w} = add i32 {b}, {y}"); P(f"{H} = add i32 {w}, {z}")
                elif k == "sub": c, z, w = new(), new(), new(); P(f"{L} = sub i32 {a}, {x}"); P(f"{c} = icmp ult i32 {a}, {x}"); P(f"{z} = zext i1 {c} to i32"); P(f"{w} = sub i32 {b}, {y}"); P(f"{H} = sub i32 {w}, {z}")
                elif k in ("shl", "lshr", "ashr") and x.isdigit():
                    s = int(x)
                    if s == 0: P(f"{L} = or i32 {a}, 0"); P(f"{H} = or i32 {b}, 0")
                    elif k == "shl" and s < 32: u, v = new(), new(); P(f"{L} = shl i32 {a}, {s}"); P(f"{u} = shl i32 {b}, {s}"); P(f"{v} = lshr i32 {a}, {32-s}"); P(f"{H} = or i32 {u}, {v}")
                    elif k == "shl": P(f"{L} = or i32 0, 0"); P(f"{H} = shl i32 {a}, {s-32}")
                    elif s < 32: u, v = new(), new(); P(f"{H} = {k} i32 {b}, {s}"); P(f"{u} = lshr i32 {a}, {s}"); P(f"{v} = shl i32 {b}, {32-s}"); P(f"{L} = or i32 {u}, {v}")
                    else: P(f"{L} = {k} i32 {b}, {s-32}"); P(f"{H} = " + ("or i32 0, 0" if k == "lshr" else f"ashr i32 {b}, 31"))
                else:
                    f = {"shl": "shl", "lshr": "lshr", "ashr": "ashr", "mul": "mul"}.get(k, k); P(f"{L} = call i32 @__{f}64(i32 {a}, i32 {b}, i32 {x}" + ("" if k in ("shl", "lshr", "ashr") else f", i32 {y}") + ")"); P(f"{H} = load i32, ptr @__hi, align 4")
                continue
            if q := re.match(r"icmp (\w+) i64 (\S+), (\S+)$", r):
                k = q[1]; (a, b), (x, y) = two(q[2]), two(q[3]); u, v, w = new(), new(), new()
                if k in ("eq", "ne"): P(f"{u} = xor i32 {a}, {x}"); P(f"{v} = xor i32 {b}, {y}"); P(f"{w} = or i32 {u}, {v}"); P(f"{d} = icmp {k} i32 {w}, 0")
                else: z = new(); P(f"{u} = icmp {k[:2]}t i32 {b}, {y}"); P(f"{v} = icmp eq i32 {b}, {y}"); P(f"{w} = icmp u{k[1:]} i32 {a}, {x}"); P(f"{z} = and i1 {v}, {w}"); P(f"{d} = or i1 {u}, {z}")
                continue
            if q := re.match(r"(zext|sext) i(\d+) (\S+) to i64$", r):
                P(f"{L} = {q[1]} i{q[2]} {q[3]} to i32" if q[2] != "32" else f"{L} = or i32 {q[3]}, 0"); P(f"{H} = " + ("or i32 0, 0" if q[1] == "zext" else f"ashr i32 {L}, 31")); continue
            if q := re.match(r"trunc i64 (\S+) to i(\d+)$", r): a, _ = two(q[1]); P(f"{d} = or i32 {a}, 0" if q[2] == "32" else f"{d} = trunc i32 {a} to i{q[2]}"); continue
            if q := re.match(r"freeze i64 (\S+)$", r): a, b = two(q[1]); P(f"{L} = freeze i32 {a}"); P(f"{H} = freeze i32 {b}"); continue
            if q := re.match(r"phi i64 (.*)$", r):
                z = [split(x.strip()[1:-1]) for x in split(q[1])]
                for h, D in enumerate((L, H)): P(f"{D} = phi i32 " + ", ".join(f"[ {two(v)[h]}, {p} ]" for v, p in z))
                continue
            if q := re.match(r"select i1 (\S+), i64 (\S+), i64 (\S+)$", r): (a, b), (x, y) = two(q[2]), two(q[3]); P(f"{L} = select i1 {q[1]}, i32 {a}, i32 {x}"); P(f"{H} = select i1 {q[1]}, i32 {b}, i32 {y}"); continue
            if q := re.match(r"load (volatile )?i64, (ptr .+?)(, align \d+)?$", r): u = new(); w = q[1] or ""; P(f"{L} = load {w}i32, {q[2]}, align 4"); P(f"{u} = getelementptr i8, {q[2]}, i32 4"); P(f"{H} = load {w}i32, ptr {u}, align 4"); continue
            if q := re.match(r"store (volatile )?i64 (\S+), (ptr .+?)(, align \d+)?$", r): a, b = two(q[2]); u = new(); w = q[1] or ""; P(f"store {w}i32 {a}, {q[3]}, align 4"); P(f"{u} = getelementptr i8, {q[3]}, i32 4"); P(f"store {w}i32 {b}, ptr {u}, align 4"); continue
            if q := re.match(r"ret i64 (\S+)$", r): a, b = two(q[1]); P(f"store i32 {b}, ptr @__hi, align 4"); P(f"ret i32 {a}"); continue
            if q := re.match(r"switch i64 (\S+), label (\S+) \[(.*)\]$", r): die("switch on a 64-bit number is not supported")
            if q := re.match(r"call i64 @llvm\.(umin|umax|smin|smax)\.i64\(i64 (\S+), i64 (\S+)\)$", re.sub(r"^(tail|notail) ", "", r)):
                (a, b), (x, y) = two(q[2]), two(q[3]); u, v, w, z, c = (new() for _ in range(5)); k = q[1][0] + ("lt" if q[1][1:] == "min" else "gt")
                P(f"{u} = icmp {k} i32 {b}, {y}"); P(f"{v} = icmp eq i32 {b}, {y}"); P(f"{w} = icmp u{k[1:]} i32 {a}, {x}"); P(f"{z} = and i1 {v}, {w}"); P(f"{c} = or i1 {u}, {z}"); P(f"{L} = select i1 {c}, i32 {a}, i32 {x}"); P(f"{H} = select i1 {c}, i32 {b}, i32 {y}"); continue
            if q := re.match(r"call i64 @llvm\.abs\.i64\(i64 (\S+), i1 \S+\)$", re.sub(r"^(tail|notail) ", "", r)):
                a, b = two(q[1]); s, x, y, c, z, e = (new() for _ in range(6)); P(f"{s} = ashr i32 {b}, 31"); P(f"{x} = xor i32 {a}, {s}"); P(f"{y} = xor i32 {b}, {s}"); P(f"{L} = sub i32 {x}, {s}"); P(f"{c} = icmp ult i32 {x}, {s}"); P(f"{z} = zext i1 {c} to i32"); P(f"{e} = sub i32 {y}, {s}"); P(f"{H} = sub i32 {e}, {z}"); continue
            if q := re.match(r"call i64 @llvm\.fsh([lr])\.i64\(i64 (\S+), i64 (\S+), i64 (\d+)\)$", re.sub(r"^(tail|notail) ", "", r)):
                k = int(q[4]) % 64; k = k if q[1] == "l" else 64 - k; e = f"%lhs{n}"; n_ = n; o += text([f"  {e}a = shl i64 {q[2]}, {k}", f"  {e}b = lshr i64 {q[3]}, {64-k}", f"  {d} = or i64 {e}a, {e}b"]); continue
            if q := re.match(r'((?:tail |notail |musttail )?call (?:fastcc )?(?:\w+ )*?)(\S+) ([@%]"?[\w.$-]+"?)\((.*)\)$', r):
                if q[3].startswith(("@llvm.lifetime", "@llvm.assume")): put(l); continue
                if q[3].startswith("@llvm."): die(f"{q[3]} is not supported")
                t = q[2]; a = args(q[4])
                if t == "i64" and d: P(f"{L} = {q[1].replace('tail ', '')}i32 {q[3]}({a})"); P(f"{H} = load i32, ptr @__hi, align 4")
                else: P((f"{d} = " if d else "") + f"{q[1]}{'i32' if t == 'i64' else t} {q[3]}({a})")
                continue
            if re.match(r"call void @llvm\.(lifetime|assume|experimental)", re.sub(r"^(tail|notail) ", "", r)): put(l); continue
            if re.match(r"(getelementptr|alloca) ", r) and not re.search(r", i64 ", r): put(l); continue          # only a type
            if re.match(r"(load|store) ", r): put(l); continue
            die("cannot take this apart: " + l.strip())
        return o
    cur = None
    for l in ll.split("\n"):
        if l.startswith("define"): cur = [l]; continue
        if cur is not None:
            cur.append(l)
            if l == "}": out += text(cur); cur = None
            continue
        if l.startswith("declare") and "i64" in l and "@llvm." not in l: l = ""
        out.append(l)
    s = "\n".join(out)
    if not re.search(r"^@__hi = ", s, re.M): s = re.sub(r"^(define )", "@__hi = internal global i32 0, align 4\n\\1", s, count=1, flags=re.M)
    return s

def frames(ll, size):
    """arrays inside a function that can call itself: every call needs its own. They come from a second stack, @__frames"""
    F = {m[1]: m for m in re.finditer(r'^define [^\n]*?@"?([\w.$-]+)"?\([^\n]*\{\n(.*?)^\}', ll, re.S | re.M)}; txt = re.sub(r"call [^@\n]*@[\w.$-]+\(", "call (", "\n".join(m[2] for m in F.values()) + "\n".join(l for l in ll.split("\n") if l[:1] == "@"))
    taken = {f for f in F if re.search("@" + re.escape(f) + r"(?![\w.$-])", txt)}; to = {f: {g for g in re.findall(r'call [^@\n]*@"?([\w.$-]+)"?\(', m[2]) if g in F} | (taken if re.search(rf"call [^@\n]*? {ID}\(", m[2]) else set()) for f, m in F.items()}
    def reach(f):
        s, st = set(), list(to[f])
        while st:
            g = st.pop()
            if g not in s: s.add(g); st += to[g]
        return s
    hit = [f for f, m in F.items() if " = alloca " in m[2] and f in reach(f)]
    for f in hit:
        m = F[f]; b = m[2]; al = re.findall(rf"^\s+({ID}) = alloca (.*?)(?:, align \d+)?$", b, re.M); b = re.sub(rf"^\s+{ID} = alloca [^\n]*\n", "", b, flags=re.M); L = ["  %fp.0 = load ptr, ptr @__frames, align 4"]; cur = "%fp.0"
        for i, (v, t) in enumerate(al): L += [f"  {v} = getelementptr i8, ptr {cur}, i32 0", f"  %fp.z{i} = getelementptr {t}, ptr {cur}, i32 1", f"  %fp.a{i} = ptrtoint ptr %fp.z{i} to i32", f"  %fp.b{i} = add i32 %fp.a{i}, 3", f"  %fp.c{i} = and i32 %fp.b{i}, -4", f"  %fp.{i+1} = inttoptr i32 %fp.c{i} to ptr"]; cur = f"%fp.{i+1}"
        L.append(f"  store ptr {cur}, ptr @__frames, align 4"); b = re.sub(r"^(  ret )", "  store ptr %fp.0, ptr @__frames, align 4\n\\1", b, flags=re.M)
        k = re.match(r'(?:"?[\w.$-]+"?:[^\n]*\n)?', b).end(); ll = ll.replace(m[2], b[:k] + "\n".join(L) + "\n" + b[k:])
    if hit and "@__frames = " not in ll: ll = re.sub(r"^(define )", "@__frames = global ptr null, align 4\n\\1", ll, count=1, flags=re.M)
    return ll, hit
SMALL = {"ctlz": "__clz", "cttz": "__ctz", "ctpop": "__pop", "bswap": "__bswap"}
def bits(ll):
    """instructions that count bits: functions of the library"""
    def f(m):
        a = re.sub(r"\bnoundef ", "", split(m[4])[0]).split(" ")[-1]; w = int(m[3]); d = m[1]
        if w == 32: return f"  {d} = call i32 @{SMALL[m[2]]}(i32 {a})"
        if w > 32: die(m[2] + " of a 64-bit number is not supported")
        D = d; d = part(d); L = [f"  {d}.cb = zext i{w} {a} to i32"]
        if m[2] == "cttz": L += [f"  {d}.cd = or i32 {d}.cb, {1 << w}", f"  {d}.cc = call i32 @__ctz(i32 {d}.cd)"]
        else: L.append(f"  {d}.cc = call i32 @{SMALL[m[2]]}(i32 {d}.cb)")
        if m[2] == "ctlz": L.append(f"  {d}.ce = sub i32 {d}.cc, {32-w}"); return "\n".join(L + [f"  {D} = trunc i32 {d}.ce to i{w}"])
        if m[2] == "bswap": L.append(f"  {d}.ce = lshr i32 {d}.cc, {32-w}"); return "\n".join(L + [f"  {D} = trunc i32 {d}.ce to i{w}"])
        return "\n".join(L + [f"  {D} = trunc i32 {d}.cc to i{w}"])
    return re.sub(rf"^  ({ID}) = (?:tail |notail )?call i\d+ @llvm\.(ctlz|cttz|ctpop|bswap)\.i(\d+)\((.*?)\)[^\n]*$", f, re.sub(r"\brange\(i\d+ -?\d+, -?\d+\) ", "", ll), flags=re.M)
