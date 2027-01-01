"""start.py - a memory that was filled on the PC. A program can prepare things there first (read files, build tables); the circuit
starts from its memory as it was right after that. Needed: the memory from address 0 on, and the addresses of the variables and functions."""
import bisect, re, struct
from ir import P, size
from lower import die, split
class Image:
    def __init__(s, mem, names):
        """mem: file with the memory. names: file with lines 'address size kind name', as `nm -S` writes them"""
        s.mem = open(mem, "rb").read(); s.bits = max(12, (len(s.mem) - 1).bit_length()); s.addr, s.size, twice = {}, {}, set()
        for l in open(names):
            q = l.split()
            if len(q) != 4: continue
            a, z, k, n = int(q[0], 16), int(q[1], 16), q[2], q[3]
            if n in s.addr:
                if k.isupper() == s.big[n] and s.addr[n] != a: twice.add(n)
                if not k.isupper(): continue
                twice.discard(n)
            else: s.__dict__.setdefault("big", {})
            s.addr[n], s.size[n], s.big[n] = a, z, k.isupper()
        s.twice = twice; s.hit = set(); s.kind = {}; s.all = s.mem
        if len(s.mem) & 3: die("the length of the start memory has to be a multiple of 4")
        s.words = set(struct.unpack(f"<{len(s.mem)//4}I", s.mem)); s.low = min((a for n, a in s.addr.items() if a >= 256), default=0)
    def pointed(s, ll):
        """functions whose address is somewhere in the memory, and that a call through a pointer could reach"""
        n = {len(split(m[1])) if m[1].strip() else 0 for m in re.finditer(r"call [^@\n]*? %[\w.$-]+\(([^\n]*)\)([^\n]*)", ll) if "!callees" not in m[2]}
        h = [m[1] for m in re.finditer(r'^define [^\n]*?@"?([\w.$-]+)"?\((.*?)\)[^()]*\{', ll, re.M) if s.addr.get(m[1]) in s.words and (len(split(m[2])) if m[2].strip() else 0) in n]; s.hit |= set(h); return h
    def place(s, n, z):
        if n in s.twice: die(f"there are two variables with the name {n}")
        a = s.addr[n]
        if a + z > len(s.mem): die(f"the variable {n} lies outside the start memory ({a:#x})")
        return a
    def compare(s, ll):
        """comparisons of two fixed addresses"""
        A = r"ptr (?:inttoptr \(i32 (-?\d+) to ptr\)|@([\w.$-]+)|(null))"
        def f(m):
            v = [int(n) % (1 << 32) if n else 0 if z else s.addr.get(g) for n, g, z in (m.groups()[1:4], m.groups()[4:7])]
            if None in v: return m[0]
            a, b = v; return str({"ugt": a > b, "ult": a < b, "uge": a >= b, "ule": a <= b, "eq": a == b, "ne": a != b}[m[1]]).lower()
        return re.sub(rf"icmp (\w+) \({A}, {A}\)", f, ll)
    def variables(s, ll):
        """all variables of the program: small ones get the value that they have in the memory, so that the ones that never change
        become fixed numbers. The others are marked: their value at the start is not known here"""
        types = {m[1]: m[2] for m in re.finditer(r'^%"?([\w.$-]+)"? = type (.*)$', ll, re.M)}; at = {a: n for n, a in s.addr.items() if n not in s.twice and s.size[n]}; have = set(re.findall(r'^(?:@|define [^\n]*?@)"?([\w.$-]+)"?(?= =|\()', ll, re.M)); out = []
        def lit(t, x):
            if t != "ptr": w = int(t[1:]); return str(x - (1 << w) if x >> w-1 else x)
            return "null" if x == 0 else "@" + at[x] if at.get(x) in have else f"inttoptr (i32 {x} to ptr)"
        for l in ll.split("\n"):
            m = re.match(r'@"?([\w.$-]+)"? = (.*?)\b(global|constant) (.*)$', l); n = m and m[1]
            if not m or m[3] == "constant" or n.startswith("__") or n not in s.addr: out.append(l); continue
            q = P(re.sub(r"\b(external|common|dso_local|local_unnamed_addr|internal|extern_weak)\b ?", "", m[4]), types); t0 = q.i; T = q.type(); t = q.t[t0:q.i].strip(); z = size(T); a = s.addr[n]; k = re.fullmatch(r"(?:\[(\d+) x )?(i8|i16|i32|ptr)\]?", t); v = None; L = "internal " if "internal" in m[2] else ""
            if k and int(k[1] or 1) <= 64 and a + z <= len(s.all) and n not in s.twice:
                w = {"i8": 1, "i16": 2, "i32": 4, "ptr": 4}[k[2]]; e = [lit(k[2], int.from_bytes(s.all[a+w*i:a+w*i+w], "little")) for i in range(int(k[1] or 1))]; v = e[0] if not k[1] else "[" + ", ".join(f"{k[2]} {x}" for x in e) + "]"
            s.kind[n] = t if k and not k[1] else "big"; out.append(f"@{n} = {L}global {t} {v}, align 4" if v else f"@{n} = {L}externally_initialized global {t} zeroinitializer, align 4")
        return "\n".join(out)
