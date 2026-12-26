// Runs the Rust engine beside the page, so that the buttons keep working while it calculates.
let x;
const at=p=>p>>>0,bytes=(p,n)=>new Uint8Array(x.memory.buffer,at(p),n);
onmessage=({data:{id,mod,mem,path,body}})=>{
 let why='';
 try{
  if(mod){x=new WebAssembly.Instance(mod,{env:{now:()=>performance.now(),random:(p,n)=>{crypto.getRandomValues(bytes(p,n));},report:(p,n)=>{why=new TextDecoder().decode(bytes(p,n));}}}).exports;x.start(mem);return;}
  const p=new TextEncoder().encode(path),b=body?new Uint8Array(body):new Uint8Array(0),n=p.length+b.length,to=at(x.room(n)),m=new Uint8Array(x.memory.buffer);
  m.set(p,to);m.set(b,to+p.length);
  const ok=x.call(p.length),out=bytes(x.out(),x.out_len()).slice();
  postMessage({id,ok,out},[out.buffer]);
 }catch(e){postMessage({id,dead:/memory|unreachable/i.test(why+e)?'There was not enough memory. ':'The engine stopped on this pattern. ',why:why||String(e)});}
};
