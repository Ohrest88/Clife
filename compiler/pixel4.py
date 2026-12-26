"""pixel4.py - a pixel with four shades: black, dark, light, white.

Three rings of splitters, one inside the other; each throws its own set of
streams across the pixel. Rings 2 and 1 throw theirs through gaps left in the
rings further in.  ring 2 (outermost) = 'lo', ring 1 = lo AND hi, ring 0 = 'hi'
    black: none   dark: ring 2   light: ring 0   white: all three
Golly, zoomed out, lights a screen dot when any cell under it is alive, so the
greys rely on gaps much wider than one dot, not on thinner streams."""
import celllib as cl
C = 150
def slots(n, dark=8, light=4):
    """side -> {slot: ring}. Sides: 0 top (streams run down), 1 right, 2 bottom, 3 left"""
    S = {0: {i: 1 for i in range(n)}, 1: {}, 2: {i: 1 for i in range(n)}, 3: {}}   # white: beams from above and below, half a beam apart
    for i in range(n):
        if i % dark == dark//2: S[2][i] = 2                     # dark: a few upright stripes, from below
        if i % light == light//2: S[0][i] = 0; S[1][i] = 0      # light: a coarse grid, from above and the right
    return S
BEAM = 480          # cells between neighbouring beams, a multiple of 30. The machinery round a pixel does not grow with it, so wide
                    # beams give a large lit part (74% of the pixel; 33% at 90) for the same number of parts. 480 = 32 * 15 suits
                    # HashLife, which reuses work at power-of-two distances: it is as fast as 90, while 390 takes nearly twice as long.
def pixel(lib, n=24, pitch=BEAM, half=30, S=None):
    """(cells, size, inputs, inner box). Coordinates start at ring 0's corner; rings 1, 2
    reach 150 and 300 cells further out. inputs: ring -> x of its southbound wire at the ring's top edge"""
    S = S or slots(n); span = 30*(-(-(n*pitch + 90)//30)); far = C + span; cells = set()
    def put(g, k, x, y):
        q = {(a+x, b+y) for a, b in lib[g, k][0]}; assert not q & cells, f"{g} {k} overlaps at {(x, y)}"; cells.update(q)
    for k in range(4):
        for i, r in S[k].items():
            o = i*pitch; m = C*r                                # rings further out sit r tiles outward
            x, y = {0: (C+o, -m), 1: (far+m, C+o), 2: (far-half-o-90, far+m), 3: (-m, far-half-o-90)}[k]
            put("forkR", k, x, y); lx, ly = x+75, y+75; d = (k+1) % 4; gap = 45; X = far+75
            put("stop", d, *{1: (lx-75, X-gap), 2: (75+gap-150, ly-75), 3: (lx-75, 75+gap-150), 0: (X-gap, ly-75)}[d])
    for r in range(3):                                      # corners; a ring ends after its last splitter
        m = C*r; last = max(k for k in range(4) if r in S[k].values()); put("turnL", 1, -m, -m); put("turnR", 0, far+m, -m)
        put("turnR" if last > 1 else "stop", 1, far+m, far+m)
        if last > 1: put("turnR" if last > 2 else "stop", 2, -m, far+m)
        if last > 2: put("stop", 3, -m, 60-m)
    return cells, far+C, {r: 75-C*r for r in range(3)}, (75, far+75)
