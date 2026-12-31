// mcwrite.cpp - shapes and where they stand -> macrocell file, block by block, so that big patterns need little memory
// input: number of shapes; per shape: n, then n pairs x y; number of placements; per placement: shape x y (all in cells, >= 0)
#include <bits/stdc++.h>
using namespace std; typedef unsigned long long u; typedef array<int,4> N4;
const int BL=12; // blocks of 4096 x 4096
struct H{size_t operator()(const N4&a)const{u h=1469598103934665603ull;for(int x:a){h^=x;h*=1099511628211ull;h^=h>>29;}return h;}};
int cnt=0; FILE*o; unordered_map<u,int> leaf; vector<unordered_map<N4,int,H>> nd(40);
int node(int lv,N4 a){if(!(a[0]|a[1]|a[2]|a[3]))return 0;auto r=nd[lv].try_emplace(a,cnt+1);if(r.second){cnt++;fprintf(o,"%d %d %d %d %d\n",lv,a[0],a[1],a[2],a[3]);}return r.first->second;}
int lf(u v){auto r=leaf.try_emplace(v,cnt+1);if(r.second){cnt++;string s;int last=0;for(int y=0;y<8;y++)if(v>>8*y&255)last=y;for(int y=0;y<=last;y++){int b=v>>8*y&255;for(int x=0;x<8&&b>>x;x++)s+=b>>x&1?'*':'.';s+='$';}fprintf(o,"%s\n",s.c_str());}return r.first->second;}
u mort(u x,u y){u r=0;for(int i=0;i<24;i++)r|=(x>>i&1)<<2*i|(y>>i&1)<<(2*i+1);return r;}
int up(vector<pair<u,int>>&v,int lv,int to){for(;lv<=to;lv++){vector<pair<u,int>> w;for(size_t i=0;i<v.size();){u k=v[i].first>>2;N4 a={0,0,0,0};for(;i<v.size()&&v[i].first>>2==k;i++)a[v[i].first&3]=v[i].second;w.push_back({k,node(lv,a)});}v.swap(w);}return 0;}
int main(int c,char**v){int ns;scanf("%d",&ns);struct S{vector<pair<int,int>> p;int x0,y0,x1,y1;};vector<S> s(ns);for(auto&q:s){int n;scanf("%d",&n);q.p.resize(n);q.x0=q.y0=1<<30;q.x1=q.y1=-(1<<30);for(auto&p:q.p){scanf("%d%d",&p.first,&p.second);q.x0=min(q.x0,p.first);q.x1=max(q.x1,p.first);q.y0=min(q.y0,p.second);q.y1=max(q.y1,p.second);}}
  int np;scanf("%d",&np);vector<array<int,3>> P(np);map<u,vector<int>> B;int big=0;for(int i=0;i<np;i++){auto&p=P[i];scanf("%d%d%d",&p[0],&p[1],&p[2]);auto&q=s[p[0]];if(q.p.empty())continue;int a=p[1]+q.x0,b=p[2]+q.y0;if(a<0||b<0){fprintf(stderr,"cell left of 0\n");return 1;}int e=p[1]+q.x1,f=p[2]+q.y1;big=max({big,e,f});for(int y=b>>BL;y<=f>>BL;y++)for(int x=a>>BL;x<=e>>BL;x++)B[mort(x,y)].push_back(i);}
  int top=BL;while((big>>top)>0)top++; o=fopen(v[1],"w");fprintf(o,"[M2] (clife)\n#R B3/S23\n"); vector<u> g(1<<2*(BL-3),0);vector<int> t;vector<pair<u,int>> R;long live=0;
  for(auto&b:B){u X=0,Y=0;for(int i=0;i<24;i++){X|=(b.first>>2*i&1)<<i;Y|=(b.first>>(2*i+1)&1)<<i;}int x0=X<<BL,y0=Y<<BL,M=(1<<BL)-1;t.clear();
    for(int i:b.second){auto&p=P[i];for(auto&q:s[p[0]].p){int x=p[1]+q.first-x0,y=p[2]+q.second-y0;if((x|y)&~M)continue;int k=(y>>3)<<(BL-3)|x>>3;u m=1ull<<((y&7)*8+(x&7));if(!g[k])t.push_back(k);if(g[k]&m){fprintf(stderr,"two gadgets overlap at %d,%d\n",x+x0,y+y0);return 1;}g[k]|=m;live++;}}
    vector<pair<u,int>> L;for(int k:t){L.push_back({mort(k&((1<<(BL-3))-1),k>>(BL-3)),lf(g[k])});g[k]=0;}sort(L.begin(),L.end());if(L.empty())continue;up(L,4,BL);R.push_back({b.first,L[0].second});}
  up(R,BL+1,top);node(top+1,{0,0,0,R[0].second});fclose(o);printf("%ld live cells, %d nodes, 2^%d square\n",live,cnt,top);}
