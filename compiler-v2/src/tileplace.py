#!/usr/bin/env python3
"""tileplace.py - zero-search, zero-calibration placer for Life circuits.

  Verilog --yosys--> JSON netlist --this file--> .rle --bgolly--> truth table

Prototype. Uses the 150x150 tiles in the `gates/` directory of
https://github.com/CakeML/game-of-life (Myreen & Carneiro, ITP 2025). Clone
that repo yourself: it had no licence file when checked, so its patterns are
not included here.

THE LAYOUT RULE (this is the entire place-and-route algorithm)
  * every net owns one horizontal row and flows east
  * every gate owns the next free columns and the next free row(s)
  * a gate taps an input net by forking it south, straight down its column
  * a tap crossing other nets' rows needs no gadget: E and S trains share an
    empty tile without touching (they are 30 generations out of phase)

WHY THERE IS NO PHASE SCHEDULING
  Every tile takes and emits LWSS at the midpoints of its edges, E/W ports at
  t = 0 mod 60 and N/S ports at t = 30 mod 60. Any two abutting tiles are
  therefore in phase. Delay only affects how long the circuit takes to settle.

usage: tileplace.py netlist.json --gates DIR --bgolly BIN [--out DIR]
                    [--max-vectors N] [--jobs N]
"""
import argparse, itertools, json, os, random, re, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor

T = 150  # tile side in cells

# name: (file, quarter turns clockwise, worst-case delay in ticks of 60 gens)
# Delays are the ones declared in the CakeML repo's gol_simLib.sml.
LIB = {
    "wire":   (None, 0, 5),                  # also the crossover
    "turn_es": ("fast-turn-e-s.rle", 0, 6),  # E -> S
    "turn_se": ("turn-e-n.rle", 1, 6),       # S -> E
    "fork_es": ("fork-e-es.rle", 0, 6),      # E -> E + S
    "and":    ("and-es-e.rle", 0, 5),        # E, S -> E
    "or_s":   ("or-en-e.rle", 1, 7),         # S, E -> S
    "not":    ("not-e-e.rle", 0, 8),         # E -> E; with no input: constant 1
    "ha":     ("half-adder-ee-ee.rle", 0, 19),  # 2x2; E,E -> sum E, carry E
    "stop":   ("terminator-e.rle", 0, 1),
}
LWSS_E = {(0, 0), (3, 0), (4, 1), (0, 2), (4, 2), (1, 3), (2, 3), (3, 3), (4, 3)}


# ---------- Life helpers ----------
def parse_rle(text):
    cells, x, y, n = set(), 0, 0, ""
    for line in text.splitlines():
        if line.startswith(("#", "x")):
            continue
        for ch in line:
            if ch.isdigit():
                n += ch
            elif ch in "bo$!":
                k = int(n or 1); n = ""
                if ch == "o":
                    cells.update((x + i, y) for i in range(k))
                if ch in "bo":
                    x += k
                elif ch == "$":
                    y += k; x = 0
                else:
                    return cells
    return cells


def step(cells):
    count = {}
    for x, y in cells:
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                if dx or dy:
                    p = (x + dx, y + dy)
                    count[p] = count.get(p, 0) + 1
    return {p for p, c in count.items() if c == 3 or (c == 2 and p in cells)}


def load_lib(gates_dir):
    lib = {}
    for name, (fn, turns, _) in LIB.items():
        if fn is None:
            continue
        with open(os.path.join(gates_dir, fn)) as f:
            cells = parse_rle(f.read())
        size = 2 * T if name == "ha" else T
        cells.discard((0, 0))  # lone corner marker in the source files
        for _ in range(turns):
            cells = {(size - 1 - y, x) for x, y in cells}
            # E/W and N/S ports are half a period apart: re-phase by 30 gens
            for _ in range(30):
                cells = step(cells)
        if name == "turn_se":  # drop the ship that straddles the output port
            cells = {(x, y) for x, y in cells if not (144 <= x < 156 and 69 <= y < 81)}
        lib[name] = {(x, y) for x, y in cells if 0 <= x < size and 0 <= y < size}
    return lib


def write_rle(cells, path):
    rows = {}
    for x, y in cells:
        rows.setdefault(y, []).append(x)
    w = max(x for x, _ in cells) + 1
    h = max(rows) + 1
    out, py = [], 0
    for y in sorted(rows):
        if y > py:
            out.append(f"{y - py}$"); py = y
        px, xs = 0, sorted(rows[y])
        i = 0
        while i < len(xs):
            j = i
            while j + 1 < len(xs) and xs[j + 1] == xs[j] + 1:
                j += 1
            if xs[i] > px:
                out.append(f"{xs[i] - px}b")
            out.append(f"{j - i + 1}o")
            px = xs[j] + 1; i = j + 1
    with open(path, "w") as f:
        f.write(f"#CXRLE Pos=0,0\nx = {w}, y = {h}, rule = B3/S23\n")
        line = ""
        for tok in out + ["!"]:
            if len(line) + len(tok) > 70:
                f.write(line + "\n"); line = ""
            line += tok
        f.write(line + "\n")


class Macrocell:
    """Point queries on a Golly .mc file. Coordinates are absolute."""
    def __init__(self, path):
        self.n = [None]; self.gen = 0
        with open(path) as f:
            for line in f:
                if line.startswith("#G"):
                    self.gen = int(line.split()[1])
                if line[0] in "[#":
                    continue
                if line[0] in ".*$":
                    leaf, x, y = set(), 0, 0
                    for ch in line.strip():
                        if ch == "$":
                            y += 1; x = 0
                        else:
                            if ch == "*":
                                leaf.add((x, y))
                            x += 1
                    self.n.append((3, leaf))
                else:
                    self.n.append(tuple(map(int, line.split())))
        self.level = self.n[-1][0]

    def get(self, x, y):
        half = 1 << (self.level - 1)
        x += half; y += half - 1  # Golly stores y upwards: rows are off by one
        if not (0 <= x < 2 * half and 0 <= y < 2 * half):
            return False
        node = self.n[-1]
        while node[0] > 3:
            h = 1 << (node[0] - 1)
            k = node[1 + (x >= h) + 2 * (y >= h)]
            if k == 0:
                return False
            x %= h; y %= h
            node = self.n[k]
        return (x, y) in node[1]


def all_cells(mc, box=None):
    """live cells of a Macrocell as an (n, 2) numpy array of x, y; box = (x0, y0, x1, y1) limits the search"""
    import numpy as np
    half = 1 << (mc.level - 1); out = []; st = [(len(mc.n) - 1, -half, 1 - half)]
    while st:
        k, x, y = st.pop(); n = mc.n[k]
        if n[0] == 3:
            out += [(x + a, y + b) for a, b in n[1]]; continue
        h = 1 << (n[0] - 1)
        for i in range(4):
            a, b = x + h*(i & 1), y + h*(i >> 1)
            if n[1+i] and (box is None or (a < box[2] and a + h > box[0] and b < box[3] and b + h > box[1])): st.append((n[1+i], a, b))
    out = np.array(out, dtype=np.int64).reshape(-1, 2)
    if box is not None: out = out[(out[:, 0] >= box[0]) & (out[:, 0] < box[2]) & (out[:, 1] >= box[1]) & (out[:, 1] < box[3])]
    return out


def raster(mc, x0, y0, x1, y1, lv=0):
    """boolean picture of a region; each picture element covers 2^lv cells and is set if any is alive"""
    import numpy as np
    memo = mc.__dict__.setdefault("memo", {}); u = 1 << lv; A = np.zeros(((y1-y0) >> lv, (x1-x0) >> lv), bool); half = 1 << (mc.level - 1)
    def img(k):
        if (k, lv) in memo: return memo[k, lv]
        n = mc.n[k]; s = max(1, (1 << n[0]) >> lv); r = np.zeros((s, s), bool)
        if n[0] == 3 and lv < 3:
            for a, b in n[1]: r[b >> lv, a >> lv] = True
        elif s == 1: r[0, 0] = True
        else:
            h = s // 2
            for i in range(4):
                if n[1+i]: r[(i >> 1)*h:(i >> 1)*h+h, (i & 1)*h:(i & 1)*h+h] = img(n[1+i])
        memo[k, lv] = r; return r
    st = [(len(mc.n) - 1, -half, 1 - half)]
    while st:
        k, x, y = st.pop(); n = mc.n[k]; s = 1 << n[0]
        if x >= x1 or y >= y1 or x + s <= x0 or y + s <= y0: continue
        if n[0] <= max(8, lv + 5):
            r = img(k); X, Y = (x - x0) >> lv, (y - y0) >> lv
            a, b = max(0, -X), max(0, -Y); r = r[b:, a:]; X, Y = max(X, 0), max(Y, 0); q = A[Y:Y+r.shape[0], X:X+r.shape[1]]; q |= r[:q.shape[0], :q.shape[1]]; continue
        h = s // 2
        st += [(n[1+i], x + h*(i & 1), y + h*(i >> 1)) for i in range(4) if n[1+i]]
    return A


# ---------- netlist ----------
OPS = {"$_AND_": "and", "$_OR_": "or", "$_NOT_": "not", "$_XOR_": "xor",
       "$and": "and", "$or": "or", "$not": "not", "$xor": "xor",
       "$logic_not": "not", "$logic_and": "and", "$logic_or": "or"}


def read_yosys(path):
    mods = json.load(open(path))["modules"]
    m = next((v for v in mods.values() if int(v.get("attributes", {}).get("top", "0"), 2)),
             next(iter(mods.values())))
    ins, outs, gates = [], [], []
    for name, p in m["ports"].items():
        for i, b in enumerate(p["bits"]):
            label = name if len(p["bits"]) == 1 else f"{name}[{i}]"
            (ins if p["direction"] == "input" else outs).append((label, b))
    for name, c in m["cells"].items():
        if c["type"] not in OPS:
            sys.exit(f"unsupported cell {c['type']} ({name}); map with "
                     "`abc -g AND,OR,XOR` and flatten first")
        k = c["connections"]
        if any(len(v) != 1 for v in k.values()):
            sys.exit(f"wide cell {name}: run `simplemap` first")
        gates.append((OPS[c["type"]], [k[p][0] for p in "AB" if p in k], k["Y"][0]))
    done, order = {b for _, b in ins} | {"0", "1", "x"}, []
    while gates:
        ready = [g for g in gates if all(i in done for i in g[1])]
        if not ready:
            sys.exit("combinational loop or undriven net")
        for g in ready:
            done.add(g[2]); order.append(g); gates.remove(g)
    return ins, outs, order


def share_half_adders(gates):
    """An XOR and an AND on the same two nets are one half adder."""
    ands = {frozenset(i): o for op, i, o in gates if op == "and" and len(set(i)) == 2}
    merged = {ands[frozenset(i)] for op, i, _ in gates if op == "xor" and frozenset(i) in ands}
    out = []
    used = set()
    for op, i, o in gates:
        if op == "and" and o in merged:
            continue
        if op == "xor":
            c = ands.get(frozenset(i))
            if c in used:
                c = None
            used.add(c)
            out.append(("ha", i, [o, c]))
        else:
            out.append((op, i, [o]))
    # dropping an AND can only move its result earlier, so re-toposort
    known = {n for _, i, _ in out for n in i} - {n for _, _, o in out for n in o}
    order = []
    while out:
        g = next(g for g in out if all(n in known for n in g[1]))
        out.remove(g); order.append(g); known.update(g[2])
    return order


# ---------- place and route ----------
def place(ins, outs, gates):
    """Returns tiles {(col,row): name}, input rows, output rows, width, settle ticks."""
    gates = share_half_adders(gates)
    uses = {}
    for _, i, _ in gates:
        for n in i:
            uses[n] = uses.get(n, 0) + 1
    out_nets = {b for _, b in outs}
    tiles, row, start, arrive = {}, {}, {}, {}
    nrows, col = 0, 1  # column 0 holds the input sources

    def new_net(net, c, t):
        nonlocal nrows
        row[net], start[net], arrive[net] = nrows, c, t
        nrows += 1

    def put(c, r, name):
        assert tiles.get((c, r), "wire") == "wire", f"tile clash at {(c, r)}"
        tiles[c, r] = name

    def tap(net, c, to_row):
        """Bring `net` down column c to to_row. Returns arrival tick there."""
        r = row[net]
        for x in range(start[net], c):
            tiles.setdefault((x, r), "wire")
        uses[net] -= 1
        last = uses[net] == 0 and net not in out_nets
        put(c, r, "turn_es" if last else "fork_es")
        for y in range(r + 1, to_row):
            tiles.setdefault((c, y), "wire")
        # every tile on the way costs at most 6 ticks
        t = arrive[net] + 6 * (c - start[net] + 1) + 5 * (to_row - r - 1)
        return t

    for _, b in ins:
        new_net(b, 1, 8)
    for const in ("0", "1", "x"):
        if const in uses or const in out_nets:
            new_net(const, 1, 8)

    for op, i, o in gates:
        r = nrows
        if op == "not":
            t = tap(i[0], col, r) + 6
            put(col, r, "turn_se"); put(col + 1, r, "not")
            new_net(o[0], col + 2, t + 8); col += 2
        elif op in ("and", "or"):
            ta = tap(i[0], col, r) + 6
            put(col, r, "turn_se")
            tb = tap(i[1], col + 1, r)
            if op == "and":
                put(col + 1, r, "and")
                new_net(o[0], col + 2, max(ta, tb) + 5)
            else:
                put(col + 1, r, "or_s"); put(col + 1, r + 1, "turn_se")
                nrows += 1
                new_net(o[0], col + 2, max(ta, tb) + 13)
            col += 2
        else:  # half adder
            tb = tap(i[1], col, r + 1) + 11
            put(col, r + 1, "turn_se")
            ta = tap(i[0], col + 1, r) + 6
            put(col + 1, r, "turn_se"); tiles.setdefault((col + 1, r + 1), "wire")
            put(col + 2, r, "ha")
            for p in ((3, 0), (2, 1), (3, 1)):
                put(col + p[0], r + p[1], "ha.")
            new_net(o[0], col + 4, max(ta, tb) + 19)
            new_net(o[1] or ("nc", r), col + 4, max(ta, tb) + 19)
            col += 4

    settle = 0
    for net, r in row.items():
        if net in out_nets:
            for x in range(start[net], col):
                tiles.setdefault((x, r), "wire")
            settle = max(settle, arrive[net] + 6 * (col - start[net]))
        elif net not in uses:
            put(start[net], r, "stop")
            col = max(col, start[net] + 1)
    for net, r in row.items():  # `stop` may have widened the grid
        if net in out_nets:
            for x in range(start[net], col):
                tiles.setdefault((x, r), "wire")
    return tiles, row, col, nrows, settle


def bake(tiles, lib, on_rows):
    cells = set()
    for (c, r), name in list(tiles.items()) + [((0, r), "not") for r in on_rows]:
        for x, y in lib.get(name, ()):
            cells.add((x + T * c, y + T * r))
    return cells


def read_port(mc, col, r):
    """Exact read of the 12x12 window on the east edge at t = 0 mod 60."""
    ox, oy = T * col, T * r + 75
    box = {(x, y) for x in range(12) for y in range(12)
           if mc.get(ox - 6 + x, oy - 6 + y)}
    if not box:
        return 0
    return 1 if box == {(x + 6, y + 2) for x, y in LWSS_E} else "?"


def evaluate(ins, outs, gates, vec):
    v = {"0": 0, "1": 1, "x": 0, **{b: x for (_, b), x in zip(ins, vec)}}
    f = {"and": lambda a, b: a & b, "or": lambda a, b: a | b,
         "xor": lambda a, b: a ^ b, "not": lambda a: 1 - a}
    for op, i, o in gates:
        v[o] = f[op](*(v[n] for n in i))
    return [v[b] for _, b in outs]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("netlist"); ap.add_argument("--gates", required=True)
    ap.add_argument("--bgolly", required=True); ap.add_argument("--out")
    ap.add_argument("--max-vectors", type=int, default=256)
    ap.add_argument("--jobs", type=int, default=2)
    a = ap.parse_args()
    ins, outs, gates = read_yosys(a.netlist)
    lib = load_lib(a.gates)
    tiles, row, w, h, settle = place(ins, outs, gates)
    ticks = settle + 20  # margin for the start-up transient
    vecs = list(itertools.product((0, 1), repeat=len(ins)))
    total = len(vecs)
    if total > a.max_vectors:
        vecs = random.Random(0).sample(vecs, a.max_vectors)
    work = a.out or tempfile.mkdtemp()
    os.makedirs(work, exist_ok=True)
    stem = os.path.join(work, os.path.splitext(os.path.basename(a.netlist))[0])

    def run(vec):
        tag = "".join(map(str, vec))
        on = [row[b] for (_, b), x in zip(ins, vec) if x]
        on += [row["1"]] if "1" in row else []
        src = f"{stem}_{tag}.rle"
        cells = bake(tiles, lib, on)
        if not cells:
            cells = {(0, 0)}
        write_rle(cells, src)
        reads = []
        for k in (0, 37):  # two samples, 37 periods apart: the output must hold
            dst = f"{stem}_{tag}_{k}.mc"
            subprocess.run([a.bgolly, "-a", "HashLife", "-q", "-q", "-m", str(60 * (ticks + k)),
                            "-o", dst, src], check=True, capture_output=True)
            mc = Macrocell(dst); os.remove(dst)
            reads.append([read_port(mc, w, row[b]) for _, b in outs])
        if not a.out:
            os.remove(src)
        want = evaluate(ins, outs, gates, vec)
        return vec, want, reads

    bad = 0
    with ThreadPoolExecutor(a.jobs) as ex:
        for vec, want, reads in ex.map(run, vecs):
            if any(r != want for r in reads):
                bad += 1
                if bad <= 5:
                    print("  FAIL", vec, "want", want, "got", reads)
    print(f"{os.path.basename(a.netlist):22s} {len(gates):3d} gates  {w}x{h} tiles  "
          f"settle<={settle} ticks  {len(vecs) - bad}/{len(vecs)} vectors"
          + ("" if len(vecs) == total else f" (sampled from {total})"))
    sys.exit(bad > 0)


if __name__ == "__main__":
    main()
