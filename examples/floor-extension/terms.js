"use strict";
// A private, synthetic one-item exercise. All inputs are from the same test seller.
const terms = (() => {
  const int=n=>Number.isSafeInteger(n)&&n>=0;
  const fields=(v,keys)=>v&&Object.getPrototypeOf(v)===Object.prototype&&
    Object.keys(v).sort().join(" ")===keys;
  const sale=(v,now)=>fields(v,"code end rev sku start")&&v.sku==="UTC"&&v.code==="save10"&&
    int(v.rev)&&v.rev>0&&int(v.start)&&int(v.end)&&int(now)&&v.start<=now&&now<v.end;
  const table=(v,h)=>fields(v,"complete kr rev")&&v.complete===true&&v.rev===h.rev&&
    int(v.kr)&&v.kr<=105000;
  const tag='<script type="application/json" id="minimum">';
  const end="</script>";
  function parse(doc,h,flexible){
    if(typeof doc!=="string"||doc.length>2048)return null;
    const parts=doc.split(tag);
    if(parts.length>2)return null;
    const text=parts[0];
    const regular=/^<p>UTC · save10 · (\d+)<\/p><p>KR 최소 결제액 ([\d,]+)원<\/p>$/u;
    const alternate=/^<p>UTC · save10 · (\d+)<\/p><p>한국 배송 기준 ([\d,]+)원부터<\/p>$/u;
    const read=r=>{const m=r.exec(text);if(!m)return null;
      const kr=Number(m[2].replaceAll(",",""));
      return String(h.rev)===m[1]&&int(kr)&&kr<=105000&&kr.toLocaleString("ko-KR")===m[2]?kr:null;};
    const visible=read(regular)??(flexible?read(alternate):null);
    if(parts.length===1)return visible;
    if(!parts[1].endsWith(end))return null;
    const raw=parts[1].slice(0,-end.length);
    let v;
    try{v=JSON.parse(raw)}catch{return null}
    if(!table(v,h)||JSON.stringify(v)!==raw)return null;
    // Both supported seller templates must agree with the structured floor.
    // The flexible HTML-only control is allowed the same grammar.
    const duplicate=read(regular)??read(alternate);
    if(duplicate!==v.kr)return null;
    return v.kr;
  }
  function choose(mode,index,h,html,now,previous=null){
    if(!sale(h,now))return "hold";
    if(mode==="last"&&index===0)return "wait";
    if(["html","typed","flex","guard","audit"].includes(mode)){
      if(index===1&&(mode==="audit"||(mode==="guard"&&(!int(previous)||h.rev<=previous))))return "check";
      const lo=parse(html,h,mode==="flex");
      if(lo!==null&&lo>100000)return "skip";
    }else if(!["first","last","twice"].includes(mode))return "hold";
    return "check";
  }
  function confirmed(q,h,now){
    return sale(h,now)&&fields(q,"code count currency discount rev shipping sku tax total")&&
      q.sku===h.sku&&q.code===h.code&&q.rev===h.rev&&q.currency==="KRW"&&q.count===1&&
      q.discount===10000&&q.tax===0&&q.shipping===0&&q.total===90000;
  }
  return {choose,confirmed,parse,sale};
})();
if(typeof module!=="undefined")module.exports=terms;
