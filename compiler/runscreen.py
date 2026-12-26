import c2life,pack,pixel,screen,celllib as cl,tileplace as tp,pickle,numpy as np,subprocess,sys,os,time,tempfile
B='bgolly'        # set by the caller
def writes(d,pins,clocks):
    """screen() calls made by the gate list"""
    om=d['outmap']; _,tr=c2life.run(d,pins,clocks); g=lambda st,n: st.get(om.get(n,'0'),0)
    return [sum(g(st,f'scr_x[{i}]')<<i for i in range(8))<<16|sum(g(st,f'scr_bits[{i}]')<<i for i in range(16)) for st in tr if g(st,'scr_new')]
def refs(lib,scr):
    """a pixel alone, on and off, for cell-by-cell comparison"""
    R=[]; tmp=tempfile.mkdtemp()
    for on in (0,1):
        c=set(scr.px)|({(x,y-150) for x,y in lib['not',1][0]} if on else set()); tp.write_rle({(x+300,y+300) for x,y in c},tmp+'/r.rle')
        subprocess.run([B,'-a','HashLife','-M','2000','-q','-q','-i','60','-m','60000','-o',tmp+'/r.mc',tmp+'/r.rle'],capture_output=True)
        R.append({(int(x)-300,int(y)-300) for x,y in tp.all_cells(tp.Macrocell(tmp+'/r.mc')) if y>=300 and 300<=x<300+scr.size and y<300+scr.size})
    return R
def build(d,pins,cols,rows,n=24,r0=None,seed=1):
    r0=r0 or cols+6; lib=cl.library(os.environ.get('GATES','')); mk=lambda P: pack.layout(d,pins,multiple=1024,at_least=P,screen=(cols,rows,r0),seed=seed)
    L=mk(0)
    def attach(L):
        data={(y-r0)//2:y for n_,y,_ in L.outs if n_[0]!='@'}; pulse={int(n_[1:]):y for n_,y,_ in L.outs if n_[0]=='@'}
        return screen.Screen(lib,cols,rows,data,pulse,n=n,x0=L.W+pack.M+1,y0=min(list(data.values())+list(pulse.values()))-cols-1)
    scr=attach(L); wr=[L.wr[c] for c in L.wr]; out=max(L.conn[c,0][1] for _,_,c in L.outs)
    fill=5*scr.size/30+100
    need=max(max(L.ckarr.values())+34+24+out+scr.tdata-(min(wr)+scr.tpulse[0]), max(wr)+out+scr.tpulse[1]+60+fill)
    L.ring(1024,need+30); print('Life:',L.summary()); print(f'screen: {cols}x{rows}, pixel {scr.size} cells, pitch {150*scr.pitch}, wires in: {len(L.outs)}; write takes up to {max(wr)+out+scr.tpulse[1]:.0f} ticks, period {L.period}')
    return d,pins,L,scr,lib
def tp_pic(cells,size):
    A=np.zeros((size,size),bool); c=np.array(sorted(cells)); A[c[:,1],c[:,0]]=True; return A
def go(d,pins,L,scr,lib,clocks,work='w_s',keep=None,name='scr',show=False,every=16):
    npix=[0]
    ox,oy=-L.org[0],-L.org[1]; sh=max(0,-(oy+min(y for _,y in scr.t))); assert sh==0 or True
    extra=scr.cells(ox,oy); R=refs(lib,scr); fb=[[0]*scr.rows for _ in range(scr.cols)]; hist=[]; bad=[0,0]; om=d['outmap']; g=lambda st,n: st.get(om.get(n,'0'),0)
    pend=[]; R=[tp_pic(q,scr.size) for q in R]; seen=[[None]*scr.rows for _ in range(scr.cols)]; todo=[]
    def look(mc,q,r):
        X,Y=scr.at[q,r]; a,b=150*(X+ox),150*(Y+oy); z=tp.raster(mc,a,b,a+scr.size,b+scr.size); return 1 if (z==R[1]).all() else 0 if (z==R[0]).all() else '?'
    def watch(f,mc,st):
        if pend:
            x,b=pend.pop(); todo.append(x)
            if x<scr.cols: fb[x]=[b>>y&1 for y in range(scr.rows)]
        # every pixel at the start and once per full sweep, otherwise the columns just written and their neighbours
        full=f==0 or f%every==0; cols=range(scr.cols) if full else range(scr.cols)
        for q in cols:
            for r in range(scr.rows): seen[q][r]=look(mc,q,r); npix[0]+=1
        c=None
        bad[1]+=1; bad[0]+= seen!=fb
        if seen!=fb: print('clock',f,'WRONG pixels',[(q,r,seen[q][r],fb[q][r]) for q in range(scr.cols) for r in range(scr.rows) if seen[q][r]!=fb[q][r]][:10],flush=True)
        hist.append((f,[list(q) for q in seen]))
        if keep: keep(f,c,seen,mc)
        if show and (len(hist)==1 or hist[-1][1]!=hist[-2][1]): print(f'clock {f}, generation {mc.gen:,}'); print('\n'.join('   '+''.join({1:'##',0:'. '}.get(seen[x][y],'??') for x in range(scr.cols)) for y in range(scr.rows)),flush=True)
        if g(st,'scr_new'): pend.append((sum(g(st,f'scr_x[{i}]')<<i for i in range(8)),sum(g(st,f'scr_bits[{i}]')<<i for i in range(32))))
    r=pack.run(L,pins,clocks,B,work,quiet=True,extra=extra,watch=watch,name=name)
    print(f'screen right on {bad[1]-bad[0]}/{bad[1]} clocks ({npix[0]:,} pixel checks, cell for cell)'); return hist,r
