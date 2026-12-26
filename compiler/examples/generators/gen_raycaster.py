"""python3 gen_raycaster.py raycaster 64 E: writes ../raycaster.c. Name, frames in the walk, and which of the MAPS below."""
import math,os,sys
OUT,NF,KIND=sys.argv[1],int(sys.argv[2]),sys.argv[3]
FB,RB=6,3; C=40; U=1<<FB; HT=12; T=.85; V=24                              # view: 24 rows, then 6 rows of status bar
# The world is the same after half a turn round its middle, so half a tour is enough. MAPS: map, then the tour:
# corners with (x, y, frames to turn there, frames to walk to the next one); it ends half a turn away from the start.
MAPS={
 'A':(['########','#......#','#...#..#','#.###..#','#..###.#','#..#...#','#......#','########'],[(5.3,1.8,.40,.60),(1.75,1.75,.40,.60)]),
 'B':(['########','#...#..#','#......#','#.###..#','#..###.#','#......#','#..#...#','########'],[(5.6,2.5,.42,.58),(1.6,2.45,.42,.58)]),
 'D':(['########','#...#..#','#......#','#..#...#','#...#..#','#......#','#..#...#','########'],[(5.6,2.75,.42,.58),(2.65,2.5,.45,.55)]),
 'E':(['########','#...#..#','#......#','##.##..#','#..##.##','#......#','#..#...#','########'],[(5.7,2.6,.42,.58),(2.45,2.35,.42,.58)]),
 'F':(['########','#..#...#','#......#','#..##..#','#..##..#','#......#','#...#..#','########'],[(5.5,2.7,.40,.60),(2.6,2.35,.42,.58)]),
 'C':(['########','#...#..#','#...#..#','#.....##','##.....#','#..#...#','#..#...#','########'],[(2.3,2.2,.45,.55),(4.0,3.75,.45,.55)]),
}
M,TOUR=MAPS[KIND]; assert [r[::-1] for r in M[::-1]]==M
SZ=1
while SZ<NF: SZ*=2
X=[];Y=[];ray=[];nxt=[];ray2=[];nxt2=[]
ease=lambda u:(lambda u:u*u*(3-2*u))(max(0,min(1,u)))
soft=lambda u,e=.18:(lambda u:(u*u/2/e if u<e else u-e/2 if u<1-e else 1-e-(1-u)**2/2/e)/(1-e))(max(0,min(1,u)))       # speed up, walk evenly, slow down
pts=[p[:2] for p in TOUR]+[(8-TOUR[0][0],8-TOUR[0][1])]; ang=[]
for (x0,y0),(x1,y1) in zip(pts,pts[1:]): ang.append(math.atan2(y1-y0,x1-x0))
prev=ang[-1]+math.pi; full=[]                                  # looking the way we came
def near(a,b): return a+2*math.pi*round((b-a)/2/math.pi)
leg=NF/len(ang)
def where(i):
    k=int(i//leg)%len(ang); u=(i%leg)/leg; tn,wk=TOUR[k][2:]; tot=tn+wk
    h0=near(ang[k-1]+(math.pi if k==0 else 0),ang[k]); d=ang[k]-h0
    walk=soft((u-tn*.72)/(1-tn*.72)); x=pts[k][0]+(pts[k+1][0]-pts[k][0])*walk; y=pts[k][1]+(pts[k+1][1]-pts[k][1])*walk
    h=h0+d*(ease((u-.03)/(tn*1.0))+.05*math.sin(math.pi*min(1,max(0,(u-tn)/.22)))) # turn, a touch too far, and back
    return x,y,h
for i in range(SZ):
    x,y,a=where(min(i,NF-1)); X.append(round(U*x)); Y.append(round(U*y)); c,s_=math.cos(a),math.sin(a); k=U/2*(1<<RB)
    p=round(-s_*k*2*T/C); q2=round(c*k*2*T/C); ray.append(round(k*c-19.5*p)); nxt.append(p); ray2.append(round(k*s_-19.5*q2)); nxt2.append(q2)
H=[max(1,min(12,round(HT*16/max(1,d+.5)))) for d in range(128)]
bar=[sum(1<<r for r in range(V) if 12-h<=r<=11+h) for h in range(16)]
H=[h+16*(d>=58) for d,h in enumerate(H)]
# pictures that never move: '.' see through, 0-3 shades. The gun, then the bar.
GUN=['...................00...................',
     '..................0330..................',
     '..................0230..................',
     '..................0230..................',
     '.................022320.................',
     '.................021220.................',
     '................02212220................',
     '...............0222122220...............']
BAR=['0000000000000000000000000000000000000000',
     '0300333033303030011111110000033303330303',
     '3300303030300030113111311000000303000003',
     '0300303030300300111111111000003003330030',
     '0300303030303000113333311000003000030300',
     '3330333033303030011111110000003003330303']
rows=[GUN[r-(V-len(GUN))] if V-len(GUN)<=r<V else BAR[r-V] if r>=V else '.'*C for r in range(30)]
cover=[sum((rows[r][c]!='.')<<r for r in range(30)) for c in range(C)]; plo=[sum((rows[r][c] in '13')<<r for r in range(30)) for c in range(C)]; phi=[sum((rows[r][c] in '23')<<r for r in range(30)) for c in range(C)]
f=lambda l:', '.join(map(str,l)); N=16-(FB+RB+1); tb=SZ-1
open(os.path.join(os.path.dirname(os.path.abspath(__file__)),'..',OUT+'.c'),'w').write(f'''/* A maze raycaster in plain C, drawing on a 40x30 screen with four shades. Written to need little circuit.
   Above: the maze. Walls facing one way are white, the others light grey, one shade darker when far away. The floor
   is dark, the ceiling black, and black lines mark the corners and the foot of the walls. In front of it a gun, and
   below a status bar, as in the old shooters.
   The player stops at a corner, turns, and walks on. The walk repeats after {NF} frames: by then we are on the other side
   of the maze, which looks exactly the same.
   Every frame takes exactly the same number of clocks, so a viewer can show finished pictures only.

   map      {(chr(10)+' '*12).join(M)} */
void screen2(unsigned x, unsigned lo, unsigned hi);   /* shade of each pixel = 2*hi + lo */
void tick(void);                                      /* keeps a loop that only waits */
typedef unsigned short u16; typedef short s16; typedef unsigned char u8;
/* by moment: where we are, and the ray through the leftmost column, half a square long, and the
   change from one column to the next. A square is {U} units; rays have {RB} more bits */
static const u16 POSX[{SZ}] = {{{f(X)}}};
static const u16 POSY[{SZ}] = {{{f(Y)}}};
static const s16 RAYX[{SZ}] = {{{f(ray)}}};
static const s16 RAYY[{SZ}] = {{{f(ray2)}}};
static const signed char NEXTX[{SZ}] = {{{f(nxt)}}};
static const signed char NEXTY[{SZ}] = {{{f(nxt2)}}};
static const u8 MAP[8] = {{{f(sum((c=='#')<<i for i,c in enumerate(r)) for r in M)}}};
static const u8 HALF[128] = {{{f(H)}}};   /* distance in 1/16 squares -> half the height of the wall, plus 16 when far */
static const unsigned BAR[16] = {{{f(bar)}}};
/* gun and status bar, column by column: which pixels they cover, and the two bits of their shade */
static const unsigned COVER[40] = {{{f(cover)}}};
static const unsigned FRONTLO[40] = {{{f(plo)}}};
static const unsigned FRONTHI[40] = {{{f(phi)}}};
#ifndef STEPS
#define STEPS 391          /* 391 + 40 x 3 + 1 = 512 clocks a frame */
#endif
#define FLOOR {sum(1<<r for r in range(13,V))}u
#define WORLD {8*U-1}
#define SMALL(v) ((s16)((v) << {N}) >> {N})   /* rays fit in {16-N} bits: this keeps their registers that small */
static _Bool wall(u16 x, u16 y){{ return (MAP[(y >> {FB}) & 7] >> ((x >> {FB}) & 7)) & 1; }}
void main_(void){{
  u8 t = 0;
  for (;;) {{                                                 /* frames */
    u16 left = STEPS;                                        /* ray steps this frame may use; the rest is waited out below */
    s16 rx = SMALL(RAYX[t]), ry = SMALL(RAYY[t]);
    _Bool before = 0; u8 deep = 0;                           /* the column to the left: which face, how far */
    for (u8 col = 0; col < 40; col++) {{                      /* screen columns */
      u16 x = POSX[t], y = POSY[t]; s16 vx = SMALL(rx), vy = SMALL(ry);
      u8 far = 0, fine = 0;                                  /* half squares walked; then three more bits, behind a 1 */
      do {{                                                   /* walk along the ray, always staying in front of the wall */
        u16 nx = (x + (vx >> {RB})) & WORLD, ny = (y + (vy >> {RB})) & WORLD;
        _Bool hit = wall(nx, ny);
        if (!hit) {{ x = nx; y = ny; }}
        if (fine) fine = (fine << 1 | !hit) & 15;                   /* close to the wall: halve the step every time */
        else if (hit) fine = 1; else far = (far + 1) & 15;
        if (hit || fine) {{ vx = SMALL(vx >> 1); vy = SMALL(vy >> 1); }}
        left = (left - 1) & 511;
      }} while (!(fine & 8));
      _Bool wx = wall(x + (vx >> {RB-2}), y), wy = wall(x, y + (vy >> {RB-2}));
      _Bool side = wx == wy && col ? before : wx;              /* which face of the block? If in doubt, the same as next to it */
      u8 size = HALF[(far << 3 | (fine & 7)) & 127];
      u8 more = far > deep ? far - deep : deep - far;
      _Bool edge = col && (side != before || more >= 3);       /* another wall begins here: a black line */
      before = side; deep = far;
      unsigned b = BAR[size & 15], w = edge ? 0 : b, foot = b << 1;
      _Bool dark = size >> 4;                                  /* shades: 3 and 2 close by, 2 and 1 far away */
      _Bool one = side == dark, two = !(side && dark);
      screen2(col, ((one ? w : 0) | (FLOOR & ~b & ~foot)) & ~COVER[col] | FRONTLO[col], (two ? w : 0) & ~COVER[col] | FRONTHI[col]);
      rx = SMALL(rx + NEXTX[t]); ry = SMALL(ry + NEXTY[t]);
    }}
    while (left) {{ left = (left - 1) & 511; tick(); }}                 /* every frame takes the same time */
    t = t == {NF-1} ? 0 : t + 1;
  }}
}}
''')
