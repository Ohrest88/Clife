"""pixel.py - one screen pixel: a ring of splitters around a square.

The signal enters at the top left and runs clockwise round the ring. Every
splitter throws a stream of ships across the inside, where a 7-cell eater
absorbs it on the far side. All machinery faces outward, so 'off' is black
apart from the eaters. Gadgets may sit at any multiple of 30 cells: every
stream repeats each 30 cells, so crossings stay in step."""
import celllib as cl, lifetiles as lt
def pixel(lib, n=12, pitch=90, half=None, entry='W'):
    """returns (cells, input lane y, size, inner box); input is an
    eastbound stream at x=0, or (entry N) a southbound one at y=0"""
    half = 30 * round(pitch/60) if half is None else half
    P = []                                    # (gadget, rotation, origin x, origin y)
    c = 150; span = 30*(-(-(n*pitch + 90)//30)); far = c + span          # corner tile origins
    for i in range(n):
        o = i*pitch
        P += [("forkR", 0, c + o, 0), ("forkR", 1, far + 0, c + o),
              ("forkR", 2, far - half - o - 90 + 0, far), ("forkR", 3, 0, far - half - o - 90)]
    P += [("turnR", 0, far, 0), ("turnR", 1, far, far), ("turnR", 2, 0, far)]
    lanes = [(k, x+75, y+75) for g, k, x, y in P if g == "forkR"]
    cells = set()
    def put(g, k, x, y):
        q = {(a+x, b+y) for a, b in lib[g, k][0]}; assert not q & cells, f"{g} {k} overlaps at {(x,y)}"; cells.update(q)
    for q in P: put(*q)
    ey = lambda k: {0: far, 1: 0, 2: 0, 3: far}[k]
    for k, x, y in lanes:                     # each crossing stream ends just before the opposite ring wire
        d = (k+1) % 4; dx, dy = cl.STEP[d]
        # terminator tile whose entry edge is 'gap' cells short of the opposite wire
        gap = 45; X, Y = far+75, far+75
        ox, oy = {1: (x-75, Y-gap), 2: (75+gap-150, y-75), 3: (x-75, 75+gap-150), 0: (X-gap, y-75)}[d]
        put("stop", d, ox, oy)
    put("stop", 3, 0, 0 if entry == "W" else 60)       # end of the ring
    if entry == "N": put("turnL", 1, 0, 0)
    return cells, 75, far+150, (75, far+75)
