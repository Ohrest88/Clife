"""fuzz.py first count: random C programs through the compiler and the gate simulator, next to the PC"""
import random, sys, os, subprocess, time; sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src")); import front, sim
def program(seed, small=False):
    r = random.Random(seed); V = [f"v{i}" for i in range(r.randint(2, 6))]; F = []; n = [0]
    T = ["int", "unsigned", "short", "unsigned char", "signed char", "unsigned short"] + ([] if small else ["float", "long long", "unsigned long long"]) ; ty = {v: r.choice(T[:6] if r.random() < .8 else T) for v in V}
    if r.random() < .3 and not small: ty[V[0]] = "float"; ty[V[-1]] = "float"
    def num(): return str(r.choice([0, 1, 2, 3, 5, 7, 8, 15, 16, 31, 100, 255, 256, 1000, 65535, 65536, 1 << 30, 123456789, -1, -2, -17, -1000, -123456]))
    def ex(d, fl=False):
        k = r.random()
        if d <= 0 or k < .22: return r.choice(V) if r.random() < .75 else (num() if not fl else f"{r.choice([.5, 1.25, -3.75, 100.5, .01])}f")
        a, b = ex(d-1, fl), ex(d-1, fl)
        if fl: return f"({a} {r.choice('+-*')} {b})" if k < .85 else f"(({a}) < ({b}) ? {a} : {b})"
        if k < .55: return f"((int)({a}) {r.choice(['+', '-', '+', '-', '&', '|', '^', '*'])} (int)({b}))"
        if k < .65: return f"((int)({a}) {r.choice(['<<', '>>'])} {r.randint(0, 31)})"
        if k < .70: return f"((unsigned)(int)({a}) >> {r.randint(0, 31)})"
        if k < .74: return f"((int)({a}) {r.choice(['<<', '>>'])} ((int)({b}) & 31))"
        if k < .78: return f"((unsigned)(int)({a}) {r.choice('/%')} ((unsigned)(int)({b}) | 1))"
        if k < .80: return f"((int)({a}) {r.choice('/%')} (((int)({b}) & 1023) + 1))"
        if k < .92: return f"({a} {r.choice(['<', '>', '<=', '>=', '==', '!='])} {b})"
        if k < .96: return f"tab[(int)({a}) & 15]"
        return f"(({a}) ? ({b}) : ({ex(d-1)}))"
    def assign(d):
        v = r.choice(V)
        if ty[v] == "float": return f"{v} = {ex(d, True)}; if (!({v} > -1e6f && {v} < 1e6f)) {v} = 1.5f;" if r.random() < .8 else f"{v} = (float)((int)({ex(d)}) >> 12);"
        return f"{v} = (int)({ex(d)});"
    def st(d, ind):
        k = r.random(); p = "  " * ind
        if k > .95: v = r.choice([v for v in V if ty[v] != "float"] or V); return p + (f"for (int j = 0; j < {r.randint(2, 5)}; j++) {v} = (int){v} {r.choice(['<<', '<<', '>>', '+', '*'])} {r.randint(1, 5)};\n" if ty[v] != "float" else f"{v} = 0;\n")
        if d <= 0 or k < .5: return p + assign(r.randint(1, 3)) + "\n"
        if k < .62: return p + f"tab[(int)({ex(1)}) & 15] = (int)({ex(2)});\n"
        if k < .8: return p + f"if ({ex(2)}) {{\n" + "".join(st(d-1, ind+1) for _ in range(r.randint(1, 3))) + p + "}" + (" else {\n" + "".join(st(d-1, ind+1) for _ in range(r.randint(1, 2))) + p + "}" if r.random() < .5 else "") + "\n"
        n[0] += 1; i = f"i{n[0]}"; return p + f"for (int {i} = 0; {i} < {r.randint(2, 4)}; {i}++) {{\n" + "".join(st(d-1, ind+1) for _ in range(r.randint(1, 3))) + (p + f"  {r.choice(V)} += {i};\n") + p + "}\n"
    body = "".join(st(2, 1) for _ in range(r.randint(3, 7))); f = ""
    if r.random() < .3: f = f"static __attribute__((noinline)) int g1(int a, int b) {{ if (a == 77) out(a); return a {r.choice('+-^')} b; }}\nstatic __attribute__((noinline)) int fun(int a, int b) {{ return (g1(a, b) << {r.randint(1,31)}) {r.choice('+-^|')} g1(b, {r.randint(1,99)}); }}\n"; body += f"  out(fun((int){r.choice(V)} & 1023, (int){r.choice(V)} & 255));\n"
    elif r.random() < .5: f = f"static __attribute__((noinline)) int fun(int a, int b) {{ if (a > b && a < 1000) return fun(a - 7, b + 3) + 1; return a {r.choice('+-^&|')} b {r.choice(['>> 1', '* 3', '+ 9'])}; }}\n"; body += f"  out(fun({r.choice(V)}, (int){r.choice(V)} & 127));\n"
    return f"static {r.choice(['int', 'short', 'unsigned char'])} tab[16] = {{ {', '.join(str(r.randint(0, 200)) for _ in range(16))} }};\n" + "".join(f"static volatile int s{i} = {num()};\n" for i in range(len(V))) + f + "int main(void) {\n" + "".join(f"  {ty[v]} {v} = " + (f"(float)(s{i} >> 8)" if ty[v] == "float" else f"s{i}") + ";\n" for i, v in enumerate(V)) + body + "".join(f"  out((unsigned)(int)({v}{' * 16' if ty[v] == 'float' else ''}));\n" for v in V) + "  for (int k = 0; k < 16; k++) out(tab[k]);\n  return 0; }\n"
def one(seed, w="/tmp/fz", small=False, text=None, keep=False):
    os.makedirs(w, exist_ok=True); src = f"{w}/f.c"; open(src, "w").write(text or program(seed, small)); want = sim.native(src, w, None, 5000, 0); p = front.compile(src, w, tune=.05); d = sim.synth(p, w); ev, note = sim.simulate(d, w, p.mem, 3000000); n, k, g, h = sim.compare(ev, want); return k is None and len(ev) == len(want), len(ev), len(want), k, g, h, note[-200:], p
if __name__ == "__main__":
    a, n = int(sys.argv[1]), int(sys.argv[2]); bad = []; t = time.time()
    for s in range(a, a + n):
        try: r = one(s, f"/tmp/fz{a}")
        except SystemExit as e: bad.append(s); print(s, "stopped:", str(e)[:200], flush=True); continue
        except Exception as e: bad.append(s); print(s, "error:", repr(e)[:200], flush=True); continue
        if not r[0]: bad.append(s); print(s, "DIFFERENT", r[1:7], flush=True)
    print(f"{n} programs, {len(bad)} bad {bad[:20]}, {time.time()-t:.0f} s")
