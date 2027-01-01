"use strict";
// Offline edition. No network access or live products.
const seller={
  async plan(mode,scenario){
    const start=Date.now()+35000;
    return {mode,scenario,at:[start,start+35000],span:12000};
  },
  async read(s,i){
    const start=s.at[i],rev=i+1,kr=this.free(s,i)?90000:105000;
    const changed=s.scenario==="wording";
    const shown=["older","stuck"].includes(s.scenario)&&i===1?1:rev;
    const price=shown===rev&&s.scenario!=="wrong"?kr:105000;
    const amount=price.toLocaleString("ko-KR")+"원";
    const complete=s.scenario!=="unknown";
    const phrase=!complete?"최소 결제액 미확정":changed?"한국 배송 기준 "+amount+"부터":"KR 최소 결제액 "+amount;
    const extra=["typed","guard","audit"].includes(s.mode)?'<script type="application/json" id="minimum">'+
      JSON.stringify({complete,kr:complete?price:0,rev:shown})+"</script>":"";
    return {head:{sku:"UTC",code:"save10",start,end:start+s.span,rev:s.scenario==="stuck"?shown:rev},
      doc:"<p>UTC · save10 · "+shown+"</p><p>"+phrase+"</p>"+extra};
  },
  free(s,i){return s.scenario==="early"?i===0:s.scenario!=="none"&&i===1;},
  async quote(s,i){
    const shipping=this.free(s,i)?0:15000;
    return {sku:"UTC",code:"save10",rev:s.scenario==="stuck"?1:i+1,currency:"KRW",count:1,discount:10000,
      shipping,tax:0,total:90000+shipping};
  }
};
