"use strict";
// Disposable headless browser. Each cell represents a separate synthetic permission.
const {chromium}=require("playwright");
const {PNG}=require("pngjs"),{createHash}=require("node:crypto");
const assert=require("node:assert/strict"),fs=require("node:fs");
const hash=b=>createHash("sha256").update(b).digest("hex");
const packet=JSON.parse(fs.readFileSync(0,"utf8"));
const W=108,H=32,N=26;
const values=[0,98000,99000,99001];
const base=packet.amounts.length;
const rows=Math.ceil((base+values.length)/N);
const field=(im,k)=>{
 const x=(k%N)*W,y=Math.floor(k/N)*H;
 return hash(Buffer.concat(Array.from({length:H},(_,j)=>{
  const i=4*((y+j)*im.width+x);
  return im.data.subarray(i,i+4*W);
 })));
};
(async()=>{
 const b=await chromium.launch({headless:true});
 try{
 const page=await b.newPage({viewport:{width:N*W,height:rows*H},offline:true,serviceWorkers:"block",deviceScaleFactor:1});
 const errors=[];
 page.on("request",r=>errors.push(r.url()));
 page.on("pageerror",e=>errors.push(e.message));
 await page.setContent('<meta http-equiv="Content-Security-Policy" content="default-src \'none\';style-src \'unsafe-inline\';connect-src \'none\';base-uri \'none\'"><style>body{margin:0;display:grid;grid-template-columns:repeat(26,108px)}div{height:32px;font:700 16px/32px monospace;color:white;text-align:center}.hit{background:#0a4d3b}</style>');
 const from=Date.now();
 await page.evaluate(arr=>{
   for(const value of arr){
    const d=document.createElement("div");
    if(value){d.className="hit";d.textContent="₩"+String(value).replace(/(\d{3})$/,",$1")}
    document.body.append(d)
   }
   return document.fonts.ready.then(()=>new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(()=>done(true)))));
 },packet.amounts.concat(values));
 const raw=await page.screenshot({animations:"disabled"}),to=Date.now();
 const im=PNG.sync.read(raw);
 assert.equal(im.width,N*W);assert.equal(im.height,rows*H);
 const refs=Object.fromEntries(values.map((value,i)=>[value,field(im,base+i)]));
 assert.equal(new Set(Object.values(refs)).size,4);
 const seen=Array.from({length:base},(_,i)=>{const digest=field(im,i);const amount=values.find(n=>refs[n]===digest);assert.notEqual(amount,undefined);return amount;});
 const out={id:packet.id,browser:b.version(),from,to,refs,seen,frame:hash(raw)};
 if(packet.pages){
   const view=await page.evaluate(pages=>{
     document.body.replaceChildren();
     document.body.style.display="block";
     return pages.map(body=>{
       const el=document.createElement("article");
       el.innerHTML=body;document.body.append(el);
       return el.innerText.trim().replace(/\s+/g," ");
     });
   },packet.pages);
   out.visible_match=view.filter((s,i)=>s===packet.expected[i]).length;
   // Identical visible text and pixels inside each set of five public posts.
   await page.setViewportSize({width:1140,height:120*38});
   await page.addStyleTag({content:"article{height:38px;overflow:hidden;color:black;font:14px/38px system-ui}article p{margin:0}"});
   const pages=PNG.sync.read(await page.screenshot());
   const step=1140*38*4;
   out.postPixels=view.map((_,i)=>hash(pages.data.subarray(i*step,(i+1)*step)));
 }
 assert.deepEqual(errors,[]);
 process.stdout.write(JSON.stringify(out));
 }finally{await b.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
