"use strict";
const {test} = require("node:test");
const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const {join} = require("node:path");
const vm = require("node:vm");
const read = (name)=>readFileSync(join(__dirname,"..",name),"utf8");
const html = read("docs/handoff.ko.html");
const model = JSON.parse(read("results/handoff-replay.json"));
const refs = new Map(Array.from(html.matchAll(/ id="([^"]+)"/g),m=>[m[1],{
  value:"",innerHTML:"",textContent:"",options:[],
  add(entry){this.options.push(entry.value);},setAttribute(k,v){this[k]=v;}
}]));
const get = key=>{assert.ok(refs.has(key),key);return refs.get(key);};
get("scene").value="waive";get("cap").value="100";get("delay").value="0";
const context = vm.createContext({document:{getElementById:get},Option:function(name,value){this.value=value;}});
vm.runInContext(html.split("<script>")[1].split("</script>")[0],context);
function compare(group,rows){
  const data = get(group).innerHTML;
  for(const [key,r] of Object.entries(rows)){
    const block = data.split('data-key="'+key+'"')[1].split('</span></div>')[0];
    const v = r.total||r;
    assert.ok(block.includes('class="good">'+v.right+'</b> / <b class="bad">'+v.wrong+'</b></span><span>'+v.calls));
  }
}
test("all forty timing pairs use the correct shared opportunity count and denominators",()=>{
  let count=0;
  for(const ready of get("ready").options)for(const change of get("change").options){
    get("ready").value=ready;get("change").value=change;get("change").onchange();
    const rows=model.timing[ready+"-"+change];
    assert.ok(get("total").textContent.includes("기회는 "+rows.address.opportunity+"건"));
    compare("timing",rows);count++;
  }
  assert.equal(count,40);
  get("normal").onclick();
  assert.match(get("interpret").textContent,/50건을 맞히고 0건/);
  get("counter").onclick();
  assert.match(get("interpret").textContent,/20건을 맞히고 35건/);
});
test("every timing position in the paired markup and cart comparisons",()=>{
  assert.deepEqual(get("method").options,Object.keys(model.main));
  for(const key of get("method").options){
    get("method").value=key;get("method").onchange();compare("media",model.main[key]);
  }
});
test("all observed paths, refusal and the post-confirmation failure remain visible",()=>{
  let n=0;
  for(const [key,report] of [["control","live"],["release","release"]]){
    get(key).onclick();
    for(const [scene,rows] of Object.entries(JSON.parse(read("results/handoff-"+report+".json")).cases)){
      get("scene").value=scene;get("scene").onchange();
      const cards=get("observed").innerHTML;
      const size=Object.keys(rows).length;
      assert.equal(cards.split('class="row"').length-1,size);
      if(scene==="after")assert.equal(cards.split("A · 잘못 표시").length-1,size);
      if(scene==="leave"||scene==="refuse")assert.equal(cards.split("정상 보류").length-1,size);
      n+=size;
    }
  }
  assert.equal(n,42);
  assert.doesNotMatch(html,/Cart-Token|X-OfferWatch-|04524|https?:\/\//);
});
test("the download matches the measured binary and guard cost includes the 150ms cliff",()=>{
  const bytes = Buffer.from(vm.runInContext("packet.kit",context),"base64");
  const raw = JSON.parse(read("results/handoff-release.json"));
  assert.equal(require("node:crypto").createHash("sha256").update(bytes).digest("hex"),raw.launcher);
  for(const cap of [25,50,100,150,200,250])for(const delay of [0,50,100,150]){
    get("cap").value=String(cap);get("delay").value=String(delay);
    get("delay").onchange();
    const remain=16+delay<=cap?8:0;
    const wrong=[148,152].filter(t=>t+delay<=cap).length;
    assert.equal(get("trade").textContent,"정상 8건 중 "+remain+"건을 보내고 "+(8-remain)+"건을 놓칩니다. 잘못된 2건 중 "+wrong+"건도 보냅니다.");
  }
});
