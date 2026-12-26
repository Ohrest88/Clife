"""python3 gen_tetris.py: finds a 30-piece game without holes that ends on an empty board, writes ../tetris.c (about a minute)"""
import os,random,sys; HERE=os.path.dirname(os.path.abspath(__file__))
N=30; H=18; NAMES='IOTSZJL'
B={'I':[(0,0),(1,0),(2,0),(3,0)],'O':[(0,0),(1,0),(0,1),(1,1)],'T':[(0,0),(1,0),(2,0),(1,1)],'S':[(0,0),(1,0),(1,1),(2,1)],'Z':[(0,1),(1,1),(1,0),(2,0)],'J':[(0,0),(1,0),(2,0),(0,1)],'L':[(0,0),(1,0),(2,0),(2,1)]}
def shape(t,r):
    c=B[t]
    for _ in range(r): c=[(y,-x) for x,y in c]; a=min(x for x,_ in c); b=min(y for _,y in c); c=[(x-a,y-b) for x,y in c]
    o=[]
    for x in range(max(x for x,_ in c)+1): ys=[y for q,y in c if q==x]; assert max(ys)-min(ys)+1==len(ys); o.append((min(ys),len(ys)))
    return o
SH={(t,r):shape(t,r) for t in NAMES for r in range(4)}
def path(h,t,tr,tx):
    """The same rules as in the C program. Frames for this piece, or None if it would touch something on its way."""
    x,y,r=4,16,0; f=0
    while True:
        s=SH[t,r]; f+=1
        if x+len(s)>10: return None
        gap=min(y+b-h[x+i] for i,(b,_) in enumerate(s))
        if gap<0 or f>40: return None
        al=x==tx and r==tr; st=min(gap,2 if al else 1); y-=st
        if al and gap==st: return f,y
        if not al:
            r+=r<tr; x+=(x<tx)-(x>tx)
def moves(h):
    for t in NAMES:
        seen=set()
        for r in range(4):
            s=SH[t,r]
            if tuple(s) in seen: continue
            seen.add(tuple(s))
            for x in range(11-len(s)):
                y=h[x]-s[0][0]
                if y>=0 and all(h[x+i]-b==y for i,(b,_) in enumerate(s)): yield t,r,x,y
def find(seed):
    R=random.Random(seed); dead=set(); budget=[300000]
    def go(n,h,used,game,four):
        if n==N: return game if not any(h) and four else None
        budget[0]-=1
        if budget[0]<0 or (n,h) in dead and n>18: return None
        left=N-n; c=[]
        for t,r,x,y in moves(h):
            if used[t]>=5 or len(game)>0 and game[-1][0]==t: continue
            g=list(h)
            for i,(b,k) in enumerate(SH[t,r]): g[x+i]=y+b+k
            m=min(g); 
            if m and m<4 and n<16 and R.random()<.75: continue          # build up first, for a big clear
            top=max(g)-m
            if max(g)>11: continue
            need=sum(top-(v-m) for v in g)
            if top*10>sum(v-m for v in g)+4*(left-1): continue            # cannot be filled any more
            bump=sum(abs(a-b) for a,b in zip(g,g[1:]))
            c.append((bump*.5+max(g)*(.0 if n<14 else .6)-6*(m==4)+R.random()*4,t,r,x,tuple(v-m for v in g),m))
        c.sort()
        for _,t,r,x,g,m in c[:7]:
            if path(h,t,r,x) is None: continue
            u=dict(used); u[t]+=1
            q=go(n+1,g,u,game+[(t,r,x,m)],four or m==4)
            if q: return q
        dead.add((n,h)); return None
    return go(0,(0,)*10,dict.fromkeys(NAMES,0),[],False)
best=None
for seed in range(int(sys.argv[1]) if len(sys.argv)>1 else 1,400):
    g=find(seed)
    if g and len(set(t for t,*_ in g))==7:
        clears=[m for *_,m in g if m]; 
        if clears.count(4)>=1 and len(clears)>=4: print('seed',seed,'clears',clears,''.join(t for t,*_ in g)); best=g; break
assert best
shapes=[0]*128
for i,t in enumerate(NAMES):
    for r in range(4):
        for j,(b,k) in enumerate(SH[t,r]): shapes[i<<4|r<<2|j]=b|k<<2
game=[NAMES.index(t)|r<<3|(x+1)<<5 for t,r,x,_ in best]+[0,0]
src=open(HERE+'/tetris.tpl').read().replace('@SHAPE@',', '.join(map(str,shapes))).replace('@GAME@',', '.join(map(str,game)))
open(HERE+'/../tetris.c','w').write(src)
