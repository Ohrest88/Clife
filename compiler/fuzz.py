import random,sys,os,subprocess,c2life
from concurrent.futures import ProcessPoolExecutor
def ex(r,V,d=0):
    if d>1 or r.random()<.35: return r.choice(V+[str(r.randint(0,99))])
    a,b=ex(r,V,d+1),ex(r,V,d+1); o=r.choice(['+','-','&','|','^','*','<','>','==','!=','<<','>>','?','%','/','s','A','B'])
    return {'<<':f'(({a})<<(({b})&7))','>>':f'(({a})>>(({b})&7))','?':f'(({a})>({b})?({a}):({b}))','%':f'(({a})%((({b})&7)+1))',
      '/':f'(({a})/((({b})&7)+1))','s':f'((signed char)({a})<(signed char)({b}))','A':f'A[({a})&7]','B':f'((*(p+(({a})&3)))+({b}))'}.get(o,f'(({a}){o}({b}))')
def st(r,V,d,L,c):
    t=r.random(); v=r.choice(['a','b','c'])
    if d>2 or t<.28: return f'{v}={ex(r,V)};'
    if t<.36: return f'A[({ex(r,V)})&7]={ex(r,V)};'
    if t<.42: return f'p=&A[({ex(r,V)})&3]; *p+={ex(r,V)};'
    if t<.47: return f's.{r.choice("xy")}[({ex(r,V)})&1]={ex(r,V)}; {v}^=s.x[{r.randint(0,1)}]+s.y[1];'
    if t<.54: return f'out({ex(r,V)});'
    if t<.60: return f'{v}=helper({ex(r,V)},{ex(r,V)});'
    if t<.70: return f'if({ex(r,V)}){{{bl(r,V,d+1,L,c)}}}else{{{bl(r,V,d+1,L,c)}}}'
    if t<.75: return f'switch(({ex(r,V)})&3){{case 0:{st(r,V,d+1,0,c)}break;case 1:{st(r,V,d+1,0,c)}case 2:{st(r,V,d+1,0,c)}break;default:{st(r,V,d+1,0,c)}}}'
    if t<.79 and L: return f'if({ex(r,V)}){r.choice(["break","continue"])};'
    c[0]+=1; f=f'f{c[0]}'
    if t<.89: return f'for(int {f}=0;{f}<{r.randint(2,6)};{f}++){{{bl(r,V+[f],d+1,1,c)}}}'
    if t<.95: return f'{{int {f}=0; while(({ex(r,V)})&&{f}++<7){{{bl(r,V+[f],d+1,1,c)}}}}}'
    return f'{{int {f}=0; do{{{bl(r,V+[f],d+1,0,c)}}}while(({ex(r,V)})&&++{f}<5);}}'
def bl(r,V,d,L,c): return ''.join(st(r,V,d,L,c) for _ in range(r.randint(1,3)))
def one(k):
    r=random.Random(k); V=['a','b','c','g','n']; c=[0]; w=f'fz2/w{k}'; os.makedirs(w,exist_ok=True); src=f'{w}/p.c'
    body=''.join(st(r,V,0,0,c) for _ in range(r.randint(3,6)))
    open(src,'w').write(f'''typedef unsigned char u8; void out(unsigned); unsigned in(void);
static u8 A[8]={{{",".join(str(r.randint(0,255)) for _ in range(8))}}}; static const u8 B[8]={{{",".join(str(r.randint(0,255)) for _ in range(8))}}};
static u8 g={r.randint(0,255)};
static u8 helper(u8 x,u8 y){{ u8 h=0; while(x>y){{ x-=(y&15)+1; h+=B[h&7]+1; }} g^=h; return h; }}
unsigned main_(void){{ u8 a=in(),b={r.randint(0,255)},c=0; u8*p=A; struct{{u8 x[2]; unsigned short y[2];}} s={{{{1,2}},{{3,4}}}}; int n=0;
 for(;;){{ {body} g+=a; out(a^(b<<3)^(c<<5)^g^A[n&7]); if(++n>=4) return n+a; }} }}''')
    inp=r.randint(0,255)
    try: want=c2life.native(src,'main_',[],inp,40,w)
    except subprocess.TimeoutExpired: return 'slow',k,''
    try: d=c2life.build(src,'main_',32,8,w,log=lambda *a:0)
    except SystemExit as e: return 'refused',k,str(e)[:140]
    except Exception as e: return 'CRASH',k,repr(e)[:140]
    got,_=c2life.run(d,c2life.pinvals(d,{},inp),6000,len(want))
    got=[v for _,v in got]
    return ('ok' if got==want else 'MISMATCH'),k,(len(want),len(d['gates']),len(d['regs']),len(d['cuts']))
if __name__=='__main__':
    from collections import Counter; a,b=int(sys.argv[1]),int(sys.argv[2]); R=[]
    with ProcessPoolExecutor(2) as e:
        for x in e.map(one,range(a,b)): R.append(x); (x[0]!='ok') and print(*x,flush=True)
    print(Counter(x[0] for x in R)); o=[x[2] for x in R if x[0]=='ok']; print('largest gates/regs/cuts',[max(q[i] for q in o) for i in (1,2,3)],'outputs compared',sum(q[0] for q in o))
