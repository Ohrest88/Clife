import pickle,sys,re
def hint(scr,L,ref_white,off=200,size=None):
    size=size or scr.inner//50*50-400
    ox,oy=-L.org[0],-L.org[1]; X,Y=scr.at[0,0]
    full=sum(off<=x<off+size and off<=y<off+size for x,y in ref_white)
    py=getattr(scr,'pitchy',scr.pitch); return f"#C screen {150*(X+ox)+off} {150*(Y+oy)+off} {150*scr.pitch} {150*py} {scr.cols} {scr.rows} {size} {full}\n"
def add(src,dst,line):
    a=open(src).read(); i=a.index('\n',a.index('#R'))+1
    if a[i:i+2]=='#G': i=a.index('\n',i)+1
    open(dst,'w').write(a[:i]+line+a[i:])
