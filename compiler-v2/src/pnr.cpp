// pnr.cpp - placement (simulated annealing) and routing (negotiated congestion)
// on the 150-cell tile grid. A tile holds one horizontal and one vertical wire
// (they cross freely); a turn, split or gate needs the whole tile.
#include <bits/stdc++.h>
#include <thread>
#include <sys/mman.h>
#include <atomic>
using namespace std;
typedef pair<int,int> pii;
static const int DX[4]={1,0,-1,0}, DY[4]={0,1,0,-1};
struct Pin{int x,y,d;};
struct Var{int w,h; vector<Pin> in,out; string mask;};
struct Type{string name; double dmax; bool st; vector<Var> v;};      // st: starts/ends timing paths
struct Cell{int type,x,y,v,fixed; vector<int> in,out; int sx,sy;};
struct Conn{int cell,pin; double crit,delay; double wt=0;};
struct Net{double w=1; int sc=-1,sp=0; vector<Conn> s; bool clk=false;};
int W,H,P; unsigned long long rs; double effort;
static inline double rnd(){rs^=rs<<13;rs^=rs>>7;rs^=rs<<17;return (rs>>11)*(1.0/9007199254740992.0);}
vector<Type> T; vector<Cell> C; vector<Net> N; vector<int> topo;
// point just outside an output, or where a wire must arrive for an input
pii opt(const Cell&c,int p){const Pin&q=T[c.type].v[c.v].out[p];return {c.x+q.x+DX[q.d],c.y+q.y+DY[q.d]};}
pii ipt(const Cell&c,int p){const Pin&q=T[c.type].v[c.v].in[p];return {c.x+q.x-DX[q.d],c.y+q.y-DY[q.d]};}
double worst;
int tMin=-1,tMout=-1; double memT=0; int cexp_=4;     // the loop memory: its answer (min) comes memT ticks after the last address or data wire (mout)
void sta(){   // arrival/required over combinational cells; sets conn.crit
  vector<double> arr(C.size(),0),req(C.size(),1e18); double at=0,rq=1e18; worst=0; bool mem=memT>0&&tMin>=0;
  for(int pass=0;pass<(mem?2:1);pass++){
    for(int c:topo){double a=0; if(!T[C[c].type].st) for(size_t i=0;i<C[c].in.size();i++){int n=C[c].in[i]; if(n<0)continue; for(auto&k:N[n].s) if(k.cell==c&&k.pin==(int)i) a=max(a,arr[N[n].sc]+k.delay);} arr[c]=mem&&C[c].type==tMin?at+memT:a+T[C[c].type].dmax;}
    if(mem&&!pass) for(auto&n:N) if(!n.clk) for(auto&k:n.s) if(C[k.cell].type==tMout) at=max(at,arr[n.sc]+k.delay);}
  for(auto&n:N) if(!n.clk) for(auto&k:n.s) if(T[C[k.cell].type].st&&!(mem&&C[k.cell].type==tMout)) worst=max(worst,arr[n.sc]+k.delay);
  auto end=[&](int c){return mem&&C[c].type==tMout?rq:worst;};
  for(int pass=0;pass<(mem?2:1);pass++){
    for(int i=topo.size()-1;i>=0;i--){int c=topo[i]; double r=worst; for(int n:C[c].out) if(n>=0&&!N[n].clk) for(auto&k:N[n].s) r=min(r,(T[C[k.cell].type].st?end(k.cell):req[k.cell]-T[C[k.cell].type].dmax)-k.delay); req[c]=r;}
    if(mem&&!pass) for(size_t c=0;c<C.size();c++) if(C[c].type==tMin) rq=min(rq,req[c]-memT);}
  for(auto&n:N) for(auto&k:n.s){ if(n.clk){k.crit=.95;continue;} double r=T[C[k.cell].type].st?end(k.cell):req[k.cell]-T[C[k.cell].type].dmax; double sl=r-k.delay-arr[n.sc]; k.crit=max(0.,min(1.,1-sl/max(worst,1.)));}
}
int SX,SY; vector<int> site; double tw=1;
void put(int c){auto&q=C[c]; auto&v=T[q.type].v[q.v]; int b=(max(v.w,v.h)>P)?2*P:P; q.x=q.sx*P+(b-v.w)/2; q.y=q.sy*P+(b-v.h)/2;}
double ncost(int n){auto&e=N[n]; if(e.sc<0||e.s.empty()||e.clk)return 0; pii a=opt(C[e.sc],e.sp); int x0=a.first,x1=x0,y0=a.second,y1=y0; double t=0;
  for(auto&k:e.s){pii b=ipt(C[k.cell],k.pin); x0=min(x0,b.first);x1=max(x1,b.first);y0=min(y0,b.second);y1=max(y1,b.second); double d=abs(a.first-b.first)+abs(a.second-b.second); double cr=k.crit; double w=cr*cr; for(int e_=4;e_<=cexp_;e_*=2)w*=w; t+=(w+k.wt)*d;}
  double f=e.s.size()>3?1+0.03*(e.s.size()-3):1; return e.w*f*(x1-x0+y1-y0)+tw*t;}
// ports need the tile in front of them: count tiles claimed twice or built over
vector<short> claim,socc; long Qp=0; const int B=8;
int qi(int x,int y){return (y+B)*(W+2*B)+x+B;}
void addc(int c,int s){auto&q=C[c];auto&v=T[q.type].v[q.v]; auto cl=[&](pii a){int i=qi(a.first,a.second); if(s>0){Qp+=claim[i]+socc[i];claim[i]++;}else{claim[i]--;Qp-=claim[i]+socc[i];}};
  for(size_t i=0;i<v.in.size();i++)if(q.in[i]>=0)cl(ipt(q,i)); for(size_t i=0;i<v.out.size();i++)cl(opt(q,i));
  for(int y=0;y<v.h;y++)for(int x=0;x<v.w;x++)if(v.mask[y*v.w+x]!='0'){int i=qi(q.x+x,q.y+y);if(s>0){Qp+=claim[i];socc[i]++;}else{socc[i]--;Qp-=claim[i];}}}
const double PWT=12;
void estdelay(){for(auto&n:N)if(n.sc>=0)for(auto&k:n.s){pii a=opt(C[n.sc],n.sp),b=ipt(C[k.cell],k.pin);k.delay=5*(abs(a.first-b.first)+abs(a.second-b.second)+1);}}
void anneal(){
  SX=W/P;SY=H/P; site.assign(SX*SY,-1); vector<int> big,small;
  for(size_t i=0;i<C.size();i++) if(!C[i].fixed){auto&v=T[C[i].type].v[0]; (max(v.w,v.h)>P?big:small).push_back(i);}
  vector<pii> bs; for(int y=0;y+1<SY;y+=2)for(int x=0;x+1<SX;x+=2)bs.push_back({x,y});
  for(size_t i=bs.size()-1;i>0;i--)swap(bs[i],bs[(int)(rnd()*(i+1))]);
  if(big.size()>bs.size()){fprintf(stderr,"grid too small\n");exit(2);}
  for(size_t i=0;i<big.size();i++){auto&c=C[big[i]];c.sx=bs[i].first;c.sy=bs[i].second;for(int a=0;a<4;a++)site[(c.sy+a/2)*SX+c.sx+a%2]=big[i];put(big[i]);}
  vector<int> fr; for(int i=0;i<SX*SY;i++)if(site[i]<0)fr.push_back(i);
  for(size_t i=fr.size()-1;i>0;i--)swap(fr[i],fr[(int)(rnd()*(i+1))]);
  if(small.size()>fr.size()){fprintf(stderr,"grid too small\n");exit(2);}
  for(size_t i=0;i<small.size();i++){auto&c=C[small[i]];c.sx=fr[i]%SX;c.sy=fr[i]/SX;site[fr[i]]=small[i];put(small[i]);}
  bool warm=false; if(getenv("WARM")){                              // go on from a finished placement: a line x y variant for every cell
    FILE*f=fopen(getenv("WARM"),"r"); if(f&&big.empty()){warm=true; site.assign(SX*SY,-1); for(size_t i=0;i<C.size();i++){int x,y,v; if(fscanf(f,"%d %d %d",&x,&y,&v)!=3){fprintf(stderr,"bad placement\n");exit(2);} auto&c=C[i]; if(c.fixed)continue; c.v=v;c.sx=x/P;c.sy=y/P;site[c.sy*SX+c.sx]=i;put(i);}} if(f)fclose(f);}
  vector<int> mv(small);mv.insert(mv.end(),big.begin(),big.end()); set<int> bigs(big.begin(),big.end());
  vector<char> isb(C.size(),0);for(int b:big)isb[b]=1;
  vector<int> st(N.size(),0);int stamp=0; double temp=0,R=max(SX,SY); long inner=(long)(effort*pow(mv.size(),1.333)); 
  auto nets=[&](vector<int>&cs,vector<int>&o){stamp++;o.clear();for(int c:cs){for(int n:C[c].in)if(n>=0&&st[n]!=stamp){st[n]=stamp;o.push_back(n);}for(int n:C[c].out)if(n>=0&&st[n]!=stamp){st[n]=stamp;o.push_back(n);}}};
  auto attempt=[&](double tp,double&dl)->bool{
    int c=mv[(int)(rnd()*mv.size())]; vector<int> cs{c},ns; struct S{int c,sx,sy,v;}; vector<S> old;
    auto save=[&](int q){old.push_back({q,C[q].sx,C[q].sy,C[q].v});}; save(c); vector<pair<int,int>> os;
    auto setsite=[&](int i,int v){os.push_back({i,site[i]});site[i]=v;};
    bool vary=rnd()<.25; int nv=T[C[c].type].v.size();
    double before=0,after=0;
    int nx=C[c].sx,ny=C[c].sy;
    if(!vary){int r=max(1,(int)R);nx+=(int)(rnd()*(2*r+1))-r;ny+=(int)(rnd()*(2*r+1))-r; if(isb[c]){nx&=~1;ny&=~1;} int m=isb[c]?1:0; if(nx<0||ny<0||nx+m>=SX||ny+m>=SY)return false; if(nx==C[c].sx&&ny==C[c].sy)return false;}
    if(!vary){ if(!isb[c]){int o=site[ny*SX+nx]; if(o>=0&&isb[o])return false; if(o>=0){cs.push_back(o);save(o);} }
      else for(int a=0;a<4;a++){int o=site[(ny+a/2)*SX+nx+a%2]; if(o>=0&&find(cs.begin(),cs.end(),o)==cs.end()){cs.push_back(o);save(o);} } }
    nets(cs,ns); for(int n:ns)before+=ncost(n); long q0=Qp; for(int q:cs)addc(q,-1);
    if(vary||rnd()<.5)C[c].v=(int)(rnd()*nv);
    if(!vary){int ox=C[c].sx,oy=C[c].sy; int k=isb[c]?4:1; int ids[4],idn[4]; for(int a=0;a<k;a++){ids[a]=site[(oy+a/2)*SX+ox+a%2];idn[a]=site[(ny+a/2)*SX+nx+a%2];}
      for(int a=0;a<k;a++){setsite((oy+a/2)*SX+ox+a%2,idn[a]);} for(int a=0;a<k;a++)setsite((ny+a/2)*SX+nx+a%2,ids[a]);
      for(int a=0;a<k;a++)if(idn[a]>=0){int o=idn[a]; if(isb[o]){C[o].sx=ox;C[o].sy=oy;}else{C[o].sx=ox+a%2;C[o].sy=oy+a/2;}}
      C[c].sx=nx;C[c].sy=ny;}
    for(int q:cs)put(q); for(int q:cs)addc(q,1); for(int n:ns)after+=ncost(n); dl=after-before+PWT*(Qp-q0);
    if(dl<=0||(tp>0&&rnd()<exp(-dl/tp)))return true;
    for(int q:cs)addc(q,-1);
    for(int i=os.size()-1;i>=0;i--)site[os[i].first]=os[i].second; for(auto&o:old){C[o.c].sx=o.sx;C[o.c].sy=o.sy;C[o.c].v=o.v;put(o.c);} for(int q:cs)addc(q,1); return false;};
  claim.assign((W+2*B)*(H+2*B),0);socc=claim;for(size_t i=0;i<C.size();i++)addc(i,1);
  estdelay();sta(); double sum=0,sq=0;int k=0; if(!warm)for(size_t i=0;i<mv.size()*2;i++){double d;if(attempt(1e18,d)){sum+=d;sq+=d*d;k++;}} temp=20*sqrt(max(1.,sq/max(1,k)))/4;
  int it=0; while(!warm){ estdelay();sta(); long acc=0; for(long i=0;i<inner;i++){double d;if(attempt(temp,d))acc++;}
    double cost=0;for(size_t n=0;n<N.size();n++)cost+=ncost(n); double a=(double)acc/inner; R=max(1.,min((double)max(SX,SY),R*(1-.44+a)));
    if(++it%25==0)fprintf(stderr,"  anneal %d temp %.2f cost %.0f accept %.2f est.delay %.0f\n",it,temp,cost,a,worst);
    temp*=a>.96?.5:a>.8?.9:(a>.15?.95:.8); if(temp<0.003*cost/N.size())break;}
  for(int i=0;!warm&&i<3*inner;i++){double d;attempt(0,d);} estdelay();sta();
  // second phase: connections that stay slow get heavier every round, so that they cannot take turns; the best placement is kept
  int rounds=getenv("REFINE")?atoi(getenv("REFINE")):0; if(rounds){ cexp_=max(cexp_,8); double first=worst; vector<Cell> best=C; vector<int> bsite=site; double bw=1e18; double T0=getenv("RTEMP")?atof(getenv("RTEMP")):4; double gain=getenv("GAIN")?atof(getenv("GAIN")):.3;
    for(int q=0;q<rounds;q++){ estdelay();sta(); if(worst<bw&&Qp==0){bw=worst;best=C;bsite=site;} if(q%20==0)fprintf(stderr,"    refine %d: %.0f, best %.0f\n",q,worst,bw);
      for(auto&n:N)if(!n.clk)for(auto&k:n.s){double c=max(0.,(k.crit-.80)/.20); k.wt=k.wt*.97+gain*c*c*c;}
      R=max(2.,24.*(1-(double)q/rounds)); double tp=T0*(1-(double)q/rounds); for(long i=0;i<inner/3;i++){double d;attempt(tp,d);} }
    estdelay();sta(); if(!(worst<bw&&Qp==0)){for(size_t i=0;i<C.size();i++)addc(i,-1); C=best;site=bsite; for(size_t i=0;i<C.size();i++)addc(i,1); estdelay();sta();} fprintf(stderr,"  refined: %.0f -> %.0f\n",first,worst);}
 fprintf(stderr,"  placed: estimated path %.0f ticks, %ld port clashes\n",worst,Qp);
}
// ---------------- routing ----------------
struct Tr{vector<pair<int,int>> m;};     // node(tile*4+dir) -> exits (1 straight, 2 right, 4 left)
struct Mk{int net;float t;int m;}; struct MT{int t;Mk m[4];}; thread_local vector<MT> SM; thread_local int sn=0; thread_local vector<int> mi; thread_local int cn=0; const Mk mk0{0,0,0};
const Mk&mk(int nd){int t=nd>>2,i=mi[t]; return i<sn&&SM[i].t==t?SM[i].m[nd&3]:mk0;}
Mk&mw(int nd){int t=nd>>2,i=mi[t]; if(!(i<sn&&SM[i].t==t)){i=mi[t]=sn++; if((int)SM.size()<sn)SM.resize(max(1024,2*sn)); SM[i].t=t; for(auto&q:SM[i].m)q=mk0;} return SM[i].m[nd&3];}     // the net being wired now: its exits, and how late the signal is there
vector<array<signed char,2>> occ; vector<array<float,2>> hist; vector<char> blk; vector<Tr> R_;
double pres=.5;
int XW,XH; const int M=3;
int tid(int x,int y){return (y+M)*XW+x+M;}
void use(int node,int outs,int s){int t=node/4,d=node%4; if(outs==1)occ[t][d&1]+=s; else{occ[t][0]+=s;occ[t][1]+=s;}}
double lc(int t,int l){int o=occ[t][l]; return (1+hist[t][l])*(1+pres*max(0,o));}
double od(int o){return o==1?5:5.5;}
int nxt(int node,int o){int t=node/4,d=node%4; int e=o==1?d:o==2?(d+1)&3:(d+3)&3; int x=t%XW+DX[e],y=t/XW+DY[e]; if(x<0||y<0||x>=XW||y>=XH)return -1; return (y*XW+x)*4+e;}
struct Nd{float g,d;unsigned char from;unsigned short st;}; thread_local Nd*ND=0; thread_local size_t NDn=0; thread_local unsigned short cs=0; thread_local int WX,WY,WW; // the search looks at a window only
extern int XW; inline size_t li(int nd){int t=nd>>2; return ((size_t)(t/XW-WY)*WW+t%XW-WX)*4+(nd&3);}
void window(int x0,int x1,int y0,int y1){WX=x0;WY=y0;WW=x1-x0+1; size_t n=(size_t)WW*(y1-y0+1)*4; if(NDn<n){if(ND)munmap(ND,NDn*sizeof(Nd));NDn=n+n/8;ND=(Nd*)mmap(0,NDn*sizeof(Nd),PROT_READ|PROT_WRITE,MAP_PRIVATE|MAP_ANONYMOUS|MAP_NORESERVE,-1,0);cs=0;} if(++cs==0){madvise(ND,NDn*sizeof(Nd),MADV_DONTNEED);cs=1;}} double WF=1; int BOX=1<<29; int PART=getenv("PART")?atoi(getenv("PART")):1; thread_local long pops=0;
thread_local int failed=-1; thread_local vector<int> prio;
int round_=0;
thread_local int box=1<<29; double NEARF=1.35;
struct QE{float f,g;int nd;}; struct Heap{vector<QE> v; void clear(){v.clear();} bool empty(){return v.empty();}
  void push(QE e){size_t i=v.size();v.push_back(e);while(i){size_t p=(i-1)/4;if(v[p].f<=e.f)break;v[i]=v[p];i=p;}v[i]=e;}
  QE pop(){QE r=v[0],e=v.back();v.pop_back();size_t n=v.size();if(n){size_t i=0;while(1){size_t c=4*i+1;if(c>=n)break;size_t b=c;for(size_t k=c+1;k<min(n,c+4);k++)if(v[k].f<v[b].f)b=k;if(v[b].f>=e.f)break;v[i]=v[b];i=b;}v[i]=e;}return r;}};
thread_local Heap pq;
// takes only the branches with a conflict out of net n. Returns which ends are still connected
vector<char> prune(int n,int src,vector<int>&tn){auto&e=N[n];auto&tr=R_[n]; cn++; vector<char> kept(e.s.size(),0); for(auto&z:tr.m)mw(z.first)={cn,0,z.second};
  map<int,vector<int>> goals; for(size_t i=0;i<e.s.size();i++){auto&c=C[e.s[i].cell];auto&p=T[c.type].v[c.v].in[e.s[i].pin];goals[tid(c.x+p.x,c.y+p.y)*4+p.d].push_back(i);}
  struct V{int nd,par,ex;bool ok,need;int m;}; vector<V> q; auto conf=[&](int nd){int t=nd/4,m=mk(nd).m; return m==1?(occ[t][nd%4&1]>1||(blk[t]>>(nd%4&1)&1)):(occ[t][0]>1||occ[t][1]>1||blk[t]);};
  if(mk(src).net!=cn){return kept;} q.push_back({src,-1,0,!conf(src),false,0}); vector<array<int,2>> end; // tree index -> end
  for(size_t i=0;i<q.size();i++){int nd=q[i].nd; for(int ex:{1,2,4})if(mk(nd).m&ex){int t=nxt(nd,ex); auto g=goals.find(t); if(g!=goals.end()&&!(mk(t).net==cn)){if(q[i].ok)for(int s:g->second){kept[s]=1;q[i].need=true;q[i].m|=ex;end.push_back({(int)i,s*8+ex});}} else q.push_back({t,(int)i,ex,q[i].ok&&!conf(t),false,0});}}
  for(size_t i=q.size();i-->1;)if(q[i].need){q[q[i].par].need=true;q[q[i].par].m|=q[i].ex;}
  for(auto&z:tr.m)use(z.first,z.second,-1); tr.m.clear(); cn++; tn.clear(); vector<double> at(q.size(),0);
  auto add=[&](int m,int ex){return ex==1?5.:ex==2?5.5:(m&1)?6.5:5.5;};
  for(size_t i=0;i<q.size();i++)if(q[i].need){if(q[i].par>=0)at[i]=at[q[i].par]+add(q[q[i].par].m,q[i].ex); mw(q[i].nd)={cn,(float)at[i],q[i].m}; tn.push_back(q[i].nd); use(q[i].nd,q[i].m,1);}
  for(auto&z:end)e.s[z[1]/8].delay=at[z[0]]+add(q[z[0]].m,z[1]%8);
  return kept;}
bool force=false; thread_local bool part=false; atomic<long> pA{0},pB{0},nB{0};
bool route1(int n){auto&e=N[n];auto&tr=R_[n]; vector<int> tn; vector<char> kept; sn=0; auto&sc=C[e.sc];auto&q=T[sc.type].v[sc.v].out[e.sp]; int src=tid(sc.x+q.x+DX[q.d],sc.y+q.y+DY[q.d])*4+q.d; if(part)kept=prune(n,src,tn); else{tr.m.clear();cn++;}
  auto has=[&](int nd){return mk(nd).net==cn;}; auto keep=[&]{tr.m.clear();for(int nd:tn)tr.m.push_back({nd,mk(nd).m});};
  vector<int> o(e.s.size());iota(o.begin(),o.end(),0); pii a=opt(sc,e.sp); auto dist=[&](int i){pii b=ipt(C[e.s[i].cell],e.s[i].pin);return abs(a.first-b.first)+abs(a.second-b.second);};
  sort(o.begin(),o.end(),[&](int i,int j){return e.s[i].crit!=e.s[j].crit&&fabs(e.s[i].crit-e.s[j].crit)>.1?e.s[i].crit>e.s[j].crit:dist(i)<dist(j);});
  if(round_>40&&rnd()<.6)for(size_t i=o.size()-1;i>0;i--)swap(o[i],o[(int)(rnd()*(i+1))]);
  for(int q:prio){auto w=find(o.begin(),o.end(),q);o.erase(w);o.insert(o.begin(),q);}
  bool first=tn.empty();
  for(int i:o){if(!kept.empty()&&kept[i])continue; auto&k=e.s[i];auto&c=C[k.cell];auto&p=T[c.type].v[c.v].in[k.pin]; int gt=tid(c.x+p.x,c.y+p.y),goal=gt*4+p.d; int gx=gt%XW,gy=gt/XW; double cr=min(.97,k.crit); pq.clear();
    int X0,X1,Y0,Y1,lim=1<<30; {int bd=1<<30,bt=src/4; if(!first)for(int nd:tn){int t=nd/4,d=abs(t%XW-gx)+abs(t/XW-gy);if(d<bd){bd=d;bt=t;}} else bd=abs(bt%XW-gx)+abs(bt/XW-gy);
      X0=min(gx,bt%XW)-box;X1=max(gx,bt%XW)+box;Y0=min(gy,bt/XW)-box;Y1=max(gy,bt/XW)+box; if(box<XW)lim=(int)(bd*(1+(NEARF-1)*(1+3*cr)))+40;} X0=max(X0,0);X1=min(X1,XW-1);Y0=max(Y0,0);Y1=min(Y1,XH-1); window(X0,X1,Y0,Y1);
    const float wf=WF;
    auto push=[&](int nd,float g,float d,int fr){if(nd<0)return; int t=nd/4,x=t%XW,y=t/XW; if(x<X0||x>X1||y<Y0||y>Y1)return; Nd&q=ND[((size_t)(y-Y0)*WW+x-X0)*4+(nd&3)]; if(q.st==cs&&q.g<=g)return; q={g,d,(unsigned char)fr,cs}; pq.push({g+wf*(abs(x-gx)+abs(y-gy)),g,nd});};
    if(first)push(src,0,0,255);
    else for(int nd:tn){int m=mk(nd).m,t=nd/4; if(abs(t%XW-gx)+abs(t/XW-gy)>lim)continue; double d0=mk(nd).t;
      if(m==1){int ol=!((nd%4)&1); if((blk[t]>>ol)&1)continue; if(has(t*4+ol)||has(t*4+ol+2))continue; double c2=lc(t,ol)-cr;      // straight wire becomes a splitter
          push(nxt(nd,2),c2+cr*(d0+5.5)/5,d0+5.5,8+2); push(nxt(nd,4),c2+cr*(d0+6.5)/5,d0+6.5,8+4);}
      else if(m==2||m==4)push(nxt(nd,1),cr*(d0+5)/5,d0+5,8+1);}
    bool ok=false;
    while(!pq.empty()){QE z=pq.pop(); int nd=z.nd; float g=z.g; auto&Q=ND[li(nd)]; if(g>Q.g)continue; pops++; float DLn=Q.d; if(nd==goal){ok=true;break;} int t=nd/4,d=nd%4;
      auto own=[&](int l){for(int z=0;z<4;z++){auto&w=mk(t*4+z); if(w.net==cn&&(w.m!=1||(z&1)==l))return true;} return false;};
      bool b0=(blk[t]>>(d&1))&1,b1=(blk[t]>>!(d&1))&1; if(b0||own(d&1))continue;
      double c0=lc(t,d&1); push(nxt(nd,1),g+c0,DLn+5,1);
      if(!b1&&!own(!(d&1))){double c1=c0+lc(t,!(d&1)); push(nxt(nd,2),g+c1-cr*.9,DLn+5.5,2);push(nxt(nd,4),g+c1-cr*.9,DLn+5.5,4);}}
    if(!ok){failed=i;keep();return false;} k.delay=ND[li(goal)].d; int nd=goal;
    while(true){int f=ND[li(nd)].from; if(f==255)break; bool br=f&8; int ex=f&7,D=nd&3,pt=(nd>>2)-DX[D]-DY[D]*XW,pn=pt*4+(ex==1?D:ex==2?(D+3)&3:(D+1)&3); if(br){use(pn,mk(pn).m,-1);mw(pn).m|=ex;use(pn,mk(pn).m,1);break;} if(has(pn)){failed=i;keep();return false;} mw(pn)={cn,ND[li(pn)].d,ex};tn.push_back(pn);use(pn,ex,1);nd=pn;}
    first=false;}
  keep(); return true;}
void rip(int n){for(auto&z:R_[n].m)use(z.first,z.second,-1);R_[n].m.clear();}
// a net can wall in its own last sink: if so, start again with that sink first
bool route(int n){prio.clear(); box=BOX; for(int t=0;t<48;t++){if(route1(n))return true; rip(n); if(t%3==2&&box<XW)box=box*3; auto w=find(prio.begin(),prio.end(),failed); if(w!=prio.end())prio.erase(w); prio.push_back(failed);} return false;}
void store(int it){const char*f=getenv("SAVE");if(!f)return;string g=string(f)+".new";FILE*o=fopen(g.c_str(),"wb");fwrite(&it,4,1,o);fwrite(&pres,8,1,o);if(getenv("SAVEN")){int q=N.size();fwrite(&q,4,1,o);}fwrite(hist.data(),8,hist.size(),o);for(size_t n=0;n<N.size();n++){int k=R_[n].m.size();fwrite(&k,4,1,o);fwrite(R_[n].m.data(),8,k,o);if(getenv("SAVEN")){int q=N[n].s.size();fwrite(&q,4,1,o);}for(auto&s:N[n].s)fwrite(&s.delay,sizeof s.delay,1,o);}fclose(o);rename(g.c_str(),f);}
int load(){const char*f=getenv("LOAD");if(!f)return 0;FILE*o=fopen(f,"rb");if(!o)return 0;int it;size_t r=fread(&it,4,1,o);r+=fread(&pres,8,1,o); int nn=N.size(); bool again=getenv("RESUME"); if(getenv("LOADN"))r+=fread(&nn,4,1,o);r+=fread(hist.data(),8,hist.size(),o);for(int n=0;n<nn;n++){int k;r+=fread(&k,4,1,o);R_[n].m.resize(k);r+=fread(R_[n].m.data(),8,k,o);for(auto&z:R_[n].m)use(z.first,z.second,1);if(again&&getenv("LOADN")){int q;r+=fread(&q,4,1,o);fseek(o,8L*q,SEEK_CUR);}else for(auto&s:N[n].s)r+=fread(&s.delay,sizeof s.delay,1,o);}fclose(o); if(again)force=true;if(getenv("PRES"))pres=atof(getenv("PRES"));sta();return it+1;}
bool routeall(int maxit){XW=W+2*M;XH=H+2*M;int A=XW*XH;occ.assign(A,{0,0});hist.assign(A,{0,0});blk.assign(A,0);R_.assign(N.size(),Tr()); WF=getenv("WF")?atof(getenv("WF")):1.2; BOX=getenv("BOX")?atoi(getenv("BOX")):60;
  for(auto&c:C){auto&v=T[c.type].v[c.v]; for(int y=0;y<v.h;y++)for(int x=0;x<v.w;x++)blk[tid(c.x+x,c.y+y)]|=v.mask[y*v.w+x]-'0';}
  vector<int> o;for(size_t n=0;n<N.size();n++)if(N[n].sc>=0&&!N[n].s.empty())o.push_back(n); sort(o.begin(),o.end(),[&](int a,int b){return N[a].s.size()>N[b].s.size();});
  int best=1e9; vector<char> hot(A,0); double cap=getenv("CAP")?atof(getenv("CAP")):60,dec=getenv("DEC")?atof(getenv("DEC")):1,hi=getenv("HI")?atof(getenv("HI")):.6; int near=getenv("NEAR")?atoi(getenv("NEAR")):-1; for(int it=load();it<maxit;it++){round_=it; atomic<int> k{0},at{0}; atomic<bool> dead{false}; auto one=[&](int n)->bool{bool bad=it==0||force; for(auto&z:R_[n].m){int t=z.first/4,d=z.first%4; if((z.second!=1||!(d&1))&&occ[t][0]>1)bad=true; if((z.second!=1||(d&1))&&occ[t][1]>1)bad=true;} if(!bad&&it>5)for(auto&z:R_[n].m)if(hot[z.first/4]){bad=true;break;} if(!bad&&it>0)return true; k++; long p0=pops; part=it>0&&PART&&(force||it<18||it%2); box=BOX; bool good=part&&(prio.clear(),route1(n)); part=false; long p1=pops; if(!good)rip(n); bool fine=good||route(n); pA+=p1-p0; pB+=pops-p1; nB+=!good; if(!fine){{auto&e=N[n];auto&k=e.s[failed];auto&a=C[e.sc];auto&b=C[k.cell];fprintf(stderr,"net %d unroutable: %s v%d at %d,%d pin %d to %s v%d at %d,%d pin %d of %zu sinks\n",n,T[a.type].name.c_str(),a.v,a.x,a.y,e.sp,T[b.type].name.c_str(),b.v,b.x,b.y,k.pin,e.s.size());for(auto&q:C){pii g=ipt(b,k.pin);auto&v=T[q.type].v[q.v];if(abs(q.x-g.first)<6&&abs(q.y-g.second)<6)fprintf(stderr,"   near: %s v%d %d,%d\n",T[q.type].name.c_str(),q.v,q.x,q.y);(void)v;}}return false;} return true;};
    int NT=getenv("THREADS")?atoi(getenv("THREADS")):2; auto t0=chrono::steady_clock::now(); vector<thread> th; for(int q=0;q<NT;q++)th.emplace_back([&,q]{mi.assign(A,0); for(;;){int i=at++; if(i>=(int)o.size()||dead)break; if(!one(o[i]))dead=true; if(getenv("SHOWP")&&i%10000==0)fprintf(stderr,"    %d of %zu, %.0f s, %ld M\n",i,o.size(),chrono::duration<double>(chrono::steady_clock::now()-t0).count(),pops/1000000);} if(ND)munmap(ND,NDn*sizeof(Nd));ND=0;NDn=0;});
    for(auto&t:th)t.join(); if(dead)return false;
    if(k){memset(occ.data(),0,occ.size()*sizeof(occ[0])); for(auto&r:R_)for(auto&z:r.m)use(z.first,z.second,1);}
    int over=0;fill(hot.begin(),hot.end(),0);for(int t=0;t<A;t++)for(int l=0;l<2;l++){hist[t][l]*=dec;if(occ[t][l]>1){over++;hist[t][l]+=hi*(occ[t][l]-1)*(it>40?6:1); if(near>=0&&it%3==0){int x=t%XW,y=t/XW;for(int a=max(0,x-near);a<=min(XW-1,x+near);a++)for(int b=max(0,y-near);b<=min(XH-1,y+near);b++)hot[b*XW+a]=1;}}} sta(); best=min(best,over); force=false;
    if(getenv("HEAT")&&it==0){int B=XW/18+1;for(int l=0;l<2;l++){fprintf(stderr,"layer %d: %% of tiles used (blocked by gates counted), then %% overused\n",l);for(int by=0;by<18;by++){for(int s=0;s<2;s++){for(int bx=0;bx<18;bx++){long u=0,o=0,c=0;for(int y=by*B;y<min(XH,(by+1)*B);y++)for(int x=bx*B;x<min(XW,(bx+1)*B);x++){int t=y*XW+x;c++;u+=s?occ[t][l]>1:((blk[t]>>l&1)||occ[t][l]>0);}fprintf(stderr,"%4ld",c?100*u/c:0);}fprintf(stderr,"   |");}fprintf(stderr,"\n");}}}
    fprintf(stderr,"  route pass %d: %d rerouted, %d conflicts, path %.0f ticks, %ld M places looked at (%ld M branch, %ld M whole for %ld wires)\n",it,(int)k,over,worst,(pA+pB)/1000000,pA/1000000,pB/1000000,(long)nB); pA=pB=nB=0; if(!over){store(it);return true;} pres=min(pres*1.35,cap); store(it);}
  if(getenv("DBG"))for(auto&c:C)fprintf(stderr,"Y %s %d %d %d in%d,%d\n",T[c.type].name.c_str(),c.x,c.y,c.v,c.in.size()?c.in[0]:-1,c.in.size()>1?c.in[1]:-1);
  if(getenv("DBG"))for(int t=0,c=0;t<A&&c<12;t++)for(int l=0;l<2;l++)if(occ[t][l]>1){c++;fprintf(stderr,"X (%d,%d) l%d:",t%XW-M,t/XW-M,l);for(size_t n=0;n<N.size();n++)for(auto&z:R_[n].m)if(z.first/4==t)fprintf(stderr," n%zu(s%zu%s) d%d m%d",n,N[n].s.size(),N[n].clk?"ck":"",z.first%4,z.second);fprintf(stderr,"\n");}
  return false;}
int main(int argc,char**argv){int nt,nc,nn; ios::sync_with_stdio(false); cin>>W>>H>>P>>rs>>effort>>tw>>nt; T.resize(nt);
  for(auto&t:T){int nv;cin>>t.name>>t.dmax>>t.st>>nv;t.v.resize(nv);for(auto&v:t.v){int a,b;cin>>v.w>>v.h>>v.mask>>a;v.in.resize(a);for(auto&p:v.in)cin>>p.x>>p.y>>p.d;cin>>b;v.out.resize(b);for(auto&p:v.out)cin>>p.x>>p.y>>p.d;}}
  cin>>nc>>nn;C.resize(nc);N.resize(nn);for(int i=0;i<nc;i++){auto&c=C[i];int a,b;cin>>c.type>>c.fixed>>c.x>>c.y>>c.v>>a;c.in.resize(a);for(int k=0;k<a;k++){cin>>c.in[k];if(c.in[k]>=0)N[c.in[k]].s.push_back({i,k,0,0});}cin>>b;c.out.resize(b);for(int k=0;k<b;k++){cin>>c.out[k];if(c.out[k]>=0){N[c.out[k]].sc=i;N[c.out[k]].sp=k;}}}
  for(size_t t=0;t<T.size();t++){if(T[t].name=="min")tMin=t;if(T[t].name=="mout")tMout=t;} if(getenv("MEMT"))memT=atof(getenv("MEMT")); if(getenv("CEXP"))cexp_=atoi(getenv("CEXP"));
  if(getenv("NETW")){FILE*f=fopen(getenv("NETW"),"r");int n;double w;while(f&&fscanf(f,"%d %lf",&n,&w)==2)if(n>=0&&n<nn)N[n].w=w;if(f)fclose(f);}   // busy nets count more
  int ck;while(cin>>ck)if(ck>=0)N[ck].clk=true;
  {vector<int> ind(nc,0);vector<int> q;for(int i=0;i<nc;i++){if(!T[C[i].type].st)for(int n:C[i].in)if(n>=0)ind[i]++;if(!ind[i])q.push_back(i);}while(!q.empty()){int c=q.back();q.pop_back();topo.push_back(c);for(int n:C[c].out)if(n>=0)for(auto&k:N[n].s)if(!T[C[k.cell].type].st&&!--ind[k.cell])q.push_back(k.cell);}if((int)topo.size()!=nc){fprintf(stderr,"loop\n");return 3;}}
  bool mov=false; for(auto&c:C)if(!c.fixed)mov=true; if(mov)anneal(); else{for(auto&n:N)for(auto&k:n.s)k.delay=0; estdelay();sta();}
  if(getenv("PLACE_ONLY")){estdelay();sta();
    if(getenv("SHOWPATH")){ // follow the connections without slack, from the start
      vector<char> seen(C.size(),0); int c=-1; for(size_t n=0;n<N.size()&&c<0;n++)if(!N[n].clk&&N[n].sc>=0&&T[C[N[n].sc].type].st&&C[N[n].sc].type!=tMin)for(auto&k:N[n].s)if(k.crit>.99999)c=N[n].sc;
      while(c>=0&&!seen[c]){seen[c]=1;fprintf(stderr,"  %s (%d,%d) out %zu",T[C[c].type].name.c_str(),C[c].x,C[c].y,C[c].out.size()?N[C[c].out[0]].s.size():0); int nx=-1; for(int n:C[c].out)if(n>=0&&!N[n].clk)for(auto&k:N[n].s)if(k.crit>.99999&&nx<0){nx=k.cell;fprintf(stderr," --%.0f-->\n",k.delay);} if(nx<0&&C[c].type==tMout){fprintf(stderr," ==memory==\n");for(size_t q=0;q<C.size()&&nx<0;q++)if(C[q].type==tMin)for(int n:C[q].out)for(auto&k:N[n].s)if(k.crit>.99999)nx=q;} c=nx;} fprintf(stderr,"\n");}double hp=0;for(size_t n=0;n<N.size();n++)hp+=0*n;double wl=0;double t_=tw;tw=0;for(size_t n=0;n<N.size();n++)wl+=ncost(n);tw=t_;fprintf(stderr,"placed: slowest path %.0f ticks if every wire is straight, wire %.0f\n",worst,wl);for(auto&c:C)printf("C %d %d %d\n",c.x,c.y,c.v);return 0;}
  if(!routeall(getenv("PASSES")?atoi(getenv("PASSES")):150)){fprintf(stderr,"routing failed\n");return 1;}
  for(auto&c:C)printf("C %d %d %d\n",c.x,c.y,c.v); for(size_t n=0;n<N.size();n++)for(auto&z:R_[n].m)printf("R %zu %d %d %d %d\n",n,z.first/4%XW-M,z.first/4/XW-M,z.first%4,z.second);}
