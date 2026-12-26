// pnr.cpp - placement (simulated annealing) and routing (negotiated congestion)
// on the 150-cell tile grid. A tile holds one horizontal and one vertical wire
// (they cross freely); a turn, split or gate needs the whole tile.
#include <bits/stdc++.h>
using namespace std;
typedef pair<int,int> pii;
static const int DX[4]={1,0,-1,0}, DY[4]={0,1,0,-1};
struct Pin{int x,y,d;};
struct Var{int w,h; vector<Pin> in,out; string mask;};
struct Type{string name; double dmax; bool st; vector<Var> v;};      // st: starts/ends timing paths
struct Cell{int type,x,y,v,fixed; vector<int> in,out; int sx,sy;};
struct Conn{int cell,pin; double crit,delay;};
struct Net{int sc=-1,sp=0; vector<Conn> s; bool clk=false;};
int W,H,P; unsigned long long rs; double effort;
static inline double rnd(){rs^=rs<<13;rs^=rs>>7;rs^=rs<<17;return (rs>>11)*(1.0/9007199254740992.0);}
vector<Type> T; vector<Cell> C; vector<Net> N; vector<int> topo;
// point just outside an output, or where a wire must arrive for an input
pii opt(const Cell&c,int p){const Pin&q=T[c.type].v[c.v].out[p];return {c.x+q.x+DX[q.d],c.y+q.y+DY[q.d]};}
pii ipt(const Cell&c,int p){const Pin&q=T[c.type].v[c.v].in[p];return {c.x+q.x-DX[q.d],c.y+q.y-DY[q.d]};}
double worst;
void sta(){   // arrival/required over combinational cells; sets conn.crit
  vector<double> arr(C.size(),0),req(C.size(),1e18); worst=0;
  for(int c:topo){double a=0; if(!T[C[c].type].st) for(size_t i=0;i<C[c].in.size();i++){int n=C[c].in[i]; if(n<0)continue; for(auto&k:N[n].s) if(k.cell==c&&k.pin==(int)i) a=max(a,arr[N[n].sc]+k.delay);} arr[c]=a+T[C[c].type].dmax;}
  for(auto&n:N) if(!n.clk) for(auto&k:n.s) if(T[C[k.cell].type].st) worst=max(worst,arr[n.sc]+k.delay);
  for(int i=topo.size()-1;i>=0;i--){int c=topo[i]; double r=worst; for(int n:C[c].out) if(n>=0&&!N[n].clk) for(auto&k:N[n].s) r=min(r,(T[C[k.cell].type].st?worst:req[k.cell]-T[C[k.cell].type].dmax)-k.delay); req[c]=r;}
  for(auto&n:N) for(auto&k:n.s){ if(n.clk){k.crit=.95;continue;} double r=T[C[k.cell].type].st?worst:req[k.cell]-T[C[k.cell].type].dmax; double sl=r-k.delay-arr[n.sc]; k.crit=max(0.,min(1.,1-sl/max(worst,1.)));}
}
int SX,SY; vector<int> site; double tw=1;
void put(int c){auto&q=C[c]; auto&v=T[q.type].v[q.v]; int b=(max(v.w,v.h)>P)?2*P:P; q.x=q.sx*P+(b-v.w)/2; q.y=q.sy*P+(b-v.h)/2;}
double ncost(int n){auto&e=N[n]; if(e.sc<0||e.s.empty()||e.clk)return 0; pii a=opt(C[e.sc],e.sp); int x0=a.first,x1=x0,y0=a.second,y1=y0; double t=0;
  for(auto&k:e.s){pii b=ipt(C[k.cell],k.pin); x0=min(x0,b.first);x1=max(x1,b.first);y0=min(y0,b.second);y1=max(y1,b.second); double d=abs(a.first-b.first)+abs(a.second-b.second); double cr=k.crit; t+=cr*cr*cr*cr*d;}
  double f=e.s.size()>3?1+0.03*(e.s.size()-3):1; return f*(x1-x0+y1-y0)+tw*t;}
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
  estdelay();sta(); double sum=0,sq=0;int k=0; for(size_t i=0;i<mv.size()*2;i++){double d;if(attempt(1e18,d)){sum+=d;sq+=d*d;k++;}} temp=20*sqrt(max(1.,sq/max(1,k)))/4;
  int it=0; while(true){ estdelay();sta(); long acc=0; for(long i=0;i<inner;i++){double d;if(attempt(temp,d))acc++;}
    double cost=0;for(size_t n=0;n<N.size();n++)cost+=ncost(n); double a=(double)acc/inner; R=max(1.,min((double)max(SX,SY),R*(1-.44+a)));
    if(++it%25==0)fprintf(stderr,"  anneal %d temp %.2f cost %.0f accept %.2f est.delay %.0f\n",it,temp,cost,a,worst);
    temp*=a>.96?.5:a>.8?.9:(a>.15?.95:.8); if(temp<0.003*cost/N.size())break;}
  for(int i=0;i<3*inner;i++){double d;attempt(0,d);} estdelay();sta(); fprintf(stderr,"  placed: estimated path %.0f ticks, %ld port clashes\n",worst,Qp);
}
// ---------------- routing ----------------
struct Tr{map<int,int> m; map<int,double> t;};     // node(tile*4+dir) -> exits (1 straight, 2 right, 4 left); arrival delay
vector<array<short,2>> occ; vector<array<float,2>> hist; vector<char> blk; vector<Tr> R_;
double pres=.5;
int XW,XH; const int M=3;
int tid(int x,int y){return (y+M)*XW+x+M;}
void use(int node,int outs,int s){int t=node/4,d=node%4; if(outs==1)occ[t][d&1]+=s; else{occ[t][0]+=s;occ[t][1]+=s;}}
double lc(int t,int l){int o=occ[t][l]; return (1+hist[t][l])*(1+pres*max(0,o));}
double od(int o){return o==1?5:5.5;}
int nxt(int node,int o){int t=node/4,d=node%4; int e=o==1?d:o==2?(d+1)&3:(d+3)&3; int x=t%XW+DX[e],y=t/XW+DY[e]; if(x<0||y<0||x>=XW||y>=XH)return -1; return (y*XW+x)*4+e;}
vector<float> G,DL; vector<int> from,stmp; int cs=0;
int failed=-1; vector<int> prio;
bool route1(int n){auto&e=N[n];auto&tr=R_[n]; tr.m.clear();tr.t.clear(); auto&sc=C[e.sc];auto&q=T[sc.type].v[sc.v].out[e.sp]; int src=tid(sc.x+q.x+DX[q.d],sc.y+q.y+DY[q.d])*4+q.d;
  vector<int> o(e.s.size());iota(o.begin(),o.end(),0); pii a=opt(sc,e.sp); auto dist=[&](int i){pii b=ipt(C[e.s[i].cell],e.s[i].pin);return abs(a.first-b.first)+abs(a.second-b.second);};
  sort(o.begin(),o.end(),[&](int i,int j){return e.s[i].crit!=e.s[j].crit&&fabs(e.s[i].crit-e.s[j].crit)>.1?e.s[i].crit>e.s[j].crit:dist(i)<dist(j);});
  for(int q:prio){auto w=find(o.begin(),o.end(),q);o.erase(w);o.insert(o.begin(),q);}
  bool first=true;
  for(int i:o){auto&k=e.s[i];auto&c=C[k.cell];auto&p=T[c.type].v[c.v].in[k.pin]; int gt=tid(c.x+p.x,c.y+p.y),goal=gt*4+p.d; int gx=gt%XW,gy=gt/XW; double cr=min(.97,k.crit); cs++;
    typedef tuple<float,float,int> Q; priority_queue<Q,vector<Q>,greater<Q>> pq;
    auto h=[&](int nd){int t=nd/4;return (float)(abs(t%XW-gx)+abs(t/XW-gy));};
    auto push=[&](int nd,float g,float d,int fr){if(nd<0)return; if(stmp[nd]==cs&&G[nd]<=g)return; stmp[nd]=cs;G[nd]=g;DL[nd]=d;from[nd]=fr;pq.push({g+h(nd),g,nd});};
    if(first)push(src,0,0,-1);
    else for(auto&z:tr.m){int nd=z.first,m=z.second,t=nd/4; double d0=tr.t[nd];
      if(m==1){double c2=lc(t,!((nd%4)&1))-cr; int ol=!((nd%4)&1); bool selfx=false; for(int z=ol;z<4;z+=2)if(tr.m.count(t*4+z))selfx=true; if(!((blk[t]>>ol)&1)&&!selfx){ // straight wire becomes a splitter
          push(nxt(nd,2),c2+cr*(d0+5.5)/5,d0+5.5,-2-(nd*8+2)); push(nxt(nd,4),c2+cr*(d0+6.5)/5,d0+6.5,-2-(nd*8+4));}}
      else if(m==2||m==4)push(nxt(nd,1),cr*(d0+5)/5,d0+5,-2-(nd*8+1));}
    bool ok=false;
    while(!pq.empty()){auto [f,g,nd]=pq.top();pq.pop(); if(g>G[nd])continue; if(nd==goal){ok=true;break;} int t=nd/4,d=nd%4;
      auto own=[&](int l){ // this net already uses that layer of the tile
        for(int z=0;z<4;z++){auto w=tr.m.find(t*4+z); if(w!=tr.m.end()&&(w->second!=1||(z&1)==l))return true;} return false;};
      bool b0=(blk[t]>>(d&1))&1,b1=(blk[t]>>!(d&1))&1; if(b0||own(d&1))continue;
      double c0=lc(t,d&1); push(nxt(nd,1),g+c0,DL[nd]+5,nd*8+1);
      if(!b1&&!own(!(d&1))){double c1=c0+lc(t,!(d&1)); push(nxt(nd,2),g+c1-cr*.9,DL[nd]+5.5,nd*8+2);push(nxt(nd,4),g+c1-cr*.9,DL[nd]+5.5,nd*8+4);}}
    if(!ok){failed=i;return false;} k.delay=DL[goal]; int nd=goal;
    while(true){int f=from[nd]; if(f==-1)break; bool br=f<-1; if(br)f=-2-f; int pn=f/8,ex=f%8; if(br){use(pn,tr.m[pn],-1);tr.m[pn]|=ex;use(pn,tr.m[pn],1);break;} if(tr.m.count(pn)){failed=i;return false;} tr.m[pn]=ex;tr.t[pn]=DL[pn];use(pn,ex,1);nd=pn;}
    first=false;}
  return true;}
void rip(int n){for(auto&z:R_[n].m)use(z.first,z.second,-1);R_[n].m.clear();}
// a net can wall in its own last sink: if so, start again with that sink first
bool route(int n){prio.clear(); for(int t=0;t<40;t++){if(route1(n))return true; rip(n); auto w=find(prio.begin(),prio.end(),failed); if(w!=prio.end())prio.erase(w); prio.push_back(failed);} return false;}
bool routeall(int maxit){XW=W+2*M;XH=H+2*M;int A=XW*XH;occ.assign(A,{0,0});hist.assign(A,{0,0});blk.assign(A,0);R_.assign(N.size(),Tr());G.assign(A*4,0);DL=G;from.assign(A*4,0);stmp.assign(A*4,0);
  for(auto&c:C){auto&v=T[c.type].v[c.v]; for(int y=0;y<v.h;y++)for(int x=0;x<v.w;x++)blk[tid(c.x+x,c.y+y)]|=v.mask[y*v.w+x]-'0';}
  vector<int> o;for(size_t n=0;n<N.size();n++)if(N[n].sc>=0&&!N[n].s.empty())o.push_back(n); sort(o.begin(),o.end(),[&](int a,int b){return N[a].s.size()>N[b].s.size();});
  int best=1e9; vector<char> hot(A,0); double cap=getenv("CAP")?atof(getenv("CAP")):60,dec=getenv("DEC")?atof(getenv("DEC")):1,hi=getenv("HI")?atof(getenv("HI")):.6; int near=getenv("NEAR")?atoi(getenv("NEAR")):-1; for(int it=0;it<maxit;it++){int k=0; for(int n:o){bool bad=it==0; for(auto&z:R_[n].m){int t=z.first/4,d=z.first%4; if((z.second!=1||!(d&1))&&occ[t][0]>1)bad=true; if((z.second!=1||(d&1))&&occ[t][1]>1)bad=true;} if(!bad&&it>5)for(auto&z:R_[n].m)if(hot[z.first/4]){bad=true;break;} if(!bad&&it>0)continue; rip(n);k++; if(!route(n)){{auto&e=N[n];auto&k=e.s[failed];auto&a=C[e.sc];auto&b=C[k.cell];fprintf(stderr,"net %d unroutable: %s v%d at %d,%d pin %d to %s v%d at %d,%d pin %d of %zu sinks\n",n,T[a.type].name.c_str(),a.v,a.x,a.y,e.sp,T[b.type].name.c_str(),b.v,b.x,b.y,k.pin,e.s.size());for(auto&q:C){pii g=ipt(b,k.pin);auto&v=T[q.type].v[q.v];if(abs(q.x-g.first)<6&&abs(q.y-g.second)<6)fprintf(stderr,"   near: %s v%d %d,%d\n",T[q.type].name.c_str(),q.v,q.x,q.y);(void)v;}}return false;}}
    int over=0;fill(hot.begin(),hot.end(),0);for(int t=0;t<A;t++)for(int l=0;l<2;l++){hist[t][l]*=dec;if(occ[t][l]>1){over++;hist[t][l]+=hi*(occ[t][l]-1); if(near>=0&&it%3==0){int x=t%XW,y=t/XW;for(int a=max(0,x-near);a<=min(XW-1,x+near);a++)for(int b=max(0,y-near);b<=min(XH-1,y+near);b++)hot[b*XW+a]=1;}}} sta(); best=min(best,over);
    if(it%10==0||!over)fprintf(stderr,"  route pass %d: %d rerouted, %d conflicts, path %.0f ticks\n",it,k,over,worst); if(!over)return true; pres=min(pres*1.35,cap);}
  if(getenv("DBG"))for(auto&c:C)fprintf(stderr,"Y %s %d %d %d in%d,%d\n",T[c.type].name.c_str(),c.x,c.y,c.v,c.in.size()?c.in[0]:-1,c.in.size()>1?c.in[1]:-1);
  if(getenv("DBG"))for(int t=0,c=0;t<A&&c<12;t++)for(int l=0;l<2;l++)if(occ[t][l]>1){c++;fprintf(stderr,"X (%d,%d) l%d:",t%XW-M,t/XW-M,l);for(size_t n=0;n<N.size();n++)for(auto&z:R_[n].m)if(z.first/4==t)fprintf(stderr," n%zu(s%zu%s) d%d m%d",n,N[n].s.size(),N[n].clk?"ck":"",z.first%4,z.second);fprintf(stderr,"\n");}
  return false;}
int main(int argc,char**argv){int nt,nc,nn; ios::sync_with_stdio(false); cin>>W>>H>>P>>rs>>effort>>tw>>nt; T.resize(nt);
  for(auto&t:T){int nv;cin>>t.name>>t.dmax>>t.st>>nv;t.v.resize(nv);for(auto&v:t.v){int a,b;cin>>v.w>>v.h>>v.mask>>a;v.in.resize(a);for(auto&p:v.in)cin>>p.x>>p.y>>p.d;cin>>b;v.out.resize(b);for(auto&p:v.out)cin>>p.x>>p.y>>p.d;}}
  cin>>nc>>nn;C.resize(nc);N.resize(nn);for(int i=0;i<nc;i++){auto&c=C[i];int a,b;cin>>c.type>>c.fixed>>c.x>>c.y>>c.v>>a;c.in.resize(a);for(int k=0;k<a;k++){cin>>c.in[k];if(c.in[k]>=0)N[c.in[k]].s.push_back({i,k,0,0});}cin>>b;c.out.resize(b);for(int k=0;k<b;k++){cin>>c.out[k];if(c.out[k]>=0){N[c.out[k]].sc=i;N[c.out[k]].sp=k;}}}
  int ck;while(cin>>ck)if(ck>=0)N[ck].clk=true;
  {vector<int> ind(nc,0);vector<int> q;for(int i=0;i<nc;i++){if(!T[C[i].type].st)for(int n:C[i].in)if(n>=0)ind[i]++;if(!ind[i])q.push_back(i);}while(!q.empty()){int c=q.back();q.pop_back();topo.push_back(c);for(int n:C[c].out)if(n>=0)for(auto&k:N[n].s)if(!T[C[k.cell].type].st&&!--ind[k.cell])q.push_back(k.cell);}if((int)topo.size()!=nc){fprintf(stderr,"loop\n");return 3;}}
  bool mov=false; for(auto&c:C)if(!c.fixed)mov=true; if(mov)anneal(); else{for(auto&n:N)for(auto&k:n.s)k.delay=0; estdelay();sta();}
  if(getenv("PLACE_ONLY")){for(auto&c:C)printf("C %d %d %d\n",c.x,c.y,c.v);return 0;}
  if(!routeall(getenv("PASSES")?atoi(getenv("PASSES")):150)){fprintf(stderr,"routing failed\n");return 1;}
  for(auto&c:C)printf("C %d %d %d\n",c.x,c.y,c.v); for(size_t n=0;n<N.size();n++)for(auto&z:R_[n].m)printf("R %zu %d %d %d %d\n",n,z.first/4%XW-M,z.first/4/XW-M,z.first%4,z.second);}
