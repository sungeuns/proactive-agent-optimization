"use strict";
const assert = require("node:assert/strict");
const {pathToFileURL} = require("node:url");
const {resolve} = require("node:path");
const {chromium} = require("playwright");

const source = resolve(process.argv[2] || "docs/closed.ko.html");
const widths = [320, 360, 375, 490, 491, 600, 660, 661, 850, 851, 1024, 1280];
const order = ["product", "plain", "second", "terms", "flex", "json"];
const shown = v=>v.flags.includes("outside")?"기한 밖 표시":v.flags.length?"판정 보류":v.hit?"한 번 표시":"표시 없음";
const badge = (cell,v,last)=>{
  assert.deepEqual(cell.tail,last<3500?[last,3500]:[]);
  assert.equal(cell.spans.length,v.spans.length);
  assert.deepEqual(cell.spans,v.spans);
  assert.deepEqual(cell.queue,v.queue);
  assert.equal(cell.accepted,v.accepted??null);
  if(v.quote!==null) assert(cell.facts.includes("견적 시작 "+v.quote+"ms"));
  else assert(cell.facts.includes("견적 없음"));
  if (v.accepted!=null) assert(cell.facts.includes("접수 "+v.accepted+"ms"));
  for(const [a,b] of v.spans)assert(cell.facts.includes("표시 "+a+"~"+b+"ms"));
  if(v.accepted!=null&&!v.spans.length)assert(cell.facts.includes("접수 후 미표시"));
  if(v.flags.includes("gap"))assert(cell.facts.includes("마지막 관찰"));
};
async function visible(page,selector){
  return page.locator(selector).evaluateAll(nodes=>nodes.map(row=>{
    const list = css => [...row.querySelectorAll(css)];
    const range = el=>[Number(el.getAttribute("x")),Number(el.getAttribute("x"))+Number(el.getAttribute("width"))];
    return {
      accepted:row.querySelector("rect[fill='#6653a6']")? Number(row.querySelector("rect[fill='#6653a6']").getAttribute("x")):null,
      queue:list("rect[fill='#b37524']").map(range).flat(),
      tail:list("rect[fill='#ccd3d1']").map(range).flat(),
      spans:list("rect[fill='#177c59'],rect[fill='#bd4528']").map(range),
      facts:row.querySelector(".facts").innerText,
      state:row.querySelector(".state")?.innerText
    };
  }));
}
(async()=>{
  const browser = await chromium.launch({headless:true});
  try {
    const page = await browser.newPage({locale:"ko-KR", reducedMotion:"reduce"});
    const problems=[];
    page.on("pageerror",e=>problems.push(e.message));
    page.on("console",m=>{if(m.type()==="error")problems.push(m.text())});
    await page.route(/https?:/,req=>{problems.push("network");return req.abort()});
    page.setDefaultTimeout(4500);
    await page.goto(pathToFileURL(source).href);
    const data = JSON.parse(await page.textContent("#data"));
    const ends = JSON.parse(await page.textContent("#endpoints"));
    assert.equal(data.clock.length,2);
    assert.equal(data.signal.length,2);
    assert.equal(await page.locator("a:not([href^='#'])").count(),0);
    const layout = async width=>{
      assert.deepEqual(await page.evaluate(()=>{
        const bad = [...document.querySelectorAll("header,aside,section,.score,.method,.phase,button,.lane,select")].filter(e=>e.offsetWidth>0&&(e.scrollWidth>e.clientWidth+1||e.getBoundingClientRect().right>innerWidth+1));
        if(document.documentElement.scrollWidth>innerWidth)bad.push(document.documentElement);
        return bad.map(x=>x.className || x.tagName);
      }),[],"overflow at "+width);
    };
    let screened=0,signals=0;
    for(const width of widths){
      await page.setViewportSize({width,height:980});
      if(process.argv.includes("--preview") && [375,1024].includes(width)){
        await page.locator("#runs button").first().click();
        await page.selectOption("#scenario","closed");
        await page.selectOption("#signalCase","late");
        await page.evaluate(()=>scrollTo(0,0));
        await page.screenshot({path:"/tmp/offerwatch-closed-preview-"+width+".png"});
      }
      await page.locator("details").evaluate(e=>e.open=true);
      for(let run=0;run<2;run++){
        await page.locator("#runs button").nth(run).evaluate(e=>e.click());
        const a=data.clock[run],b=data.signal[run];
        assert.equal(a.events.length,13);
        assert.equal(b.cases.length,4);
        assert.deepEqual(await page.locator("#allClock tr").evaluateAll(rows=>rows.map(el=>[...el.children].slice(1).map(td=>td.innerText))),a.events.map(e=>[shown(e.out.first),shown(e.out.agent)]));
        assert.deepEqual(await page.locator("#score .ticks").evaluateAll(rows=>rows.map(x=>x.querySelectorAll(".on").length)),[a.summary.first.hits,a.summary.agent.hits]);
        for(const event of a.events){
          await page.selectOption("#scenario",event.case);
          const cells=await visible(page,"#clockRows .lane");
          for(const [i,k] of ["first","agent"].entries()){
            const v=event.out[k];
            assert.equal(cells[i].state,shown(v));
            badge(cells[i],v,ends[run].clock[event.case][k]);
            screened++;
          }
          await layout(width);
        }
        const comparison=await visible(page,"#compare .lane");
        ["blocked","timeout_only"].forEach((name,i)=>{
          const record=a.events.find(e=>e.case===name).out.agent;
          assert.equal(comparison[i].state,shown(record));
          badge(comparison[i],record,ends[run].clock[name].agent);
        });
        for(const row of b.cases){
          await page.selectOption("#signalCase",row.case);
          const cells=await visible(page,"#methods .phase");
          const metas=await page.locator(".method").evaluateAll(els=>els.map(el=>[el.dataset.mode,el.querySelector(".state").innerText,el.querySelector(".small").innerText]));
          assert.equal(cells.length,12);
          assert.deepEqual(metas.map(x=>x[0]),order);
          for(const [i,k] of order.entries()){
            const items=row.events.map(w=>w.out[k]),s=b.summary[k];
            assert.equal(metas[i][1],items.some(v=>v.flags.length)?"판정 보류":items.some(v=>v.hit)?"한 번 표시":"표시 없음");
            assert(metas[i][2].includes(s.hits+" / 4건 · 견적 "+s.checks+"회"));
            assert(metas[i][2].includes(s.bytes.toLocaleString("ko-KR")+"바이트"));
            for(const [j,v] of items.entries()){
              badge(cells[i*2+j],v,ends[run].signal[row.case][j][k]);
              signals++;
            }
          }
          await layout(width);
        }
      }
    }
    await page.locator("#allClock [data-select=resume]").click();
    assert.equal(await page.inputValue("#scenario"),"resume");
    await page.locator("#shortcuts [value=blocked]").click();
    assert.equal(await page.inputValue("#scenario"),"blocked");
    await page.locator("#signalShortcuts [value=late]").click();
    assert.equal(await page.inputValue("#signalCase"),"late");
    assert((await page.textContent("[data-mode=json] .phase")).includes("3ms 부족"));
    if(process.argv.includes("--preview")){
      await page.locator("#signal").scrollIntoViewIfNeeded();
      await page.evaluate(()=>window.scrollTo(0,document.querySelector("#methods").getBoundingClientRect().top+window.scrollY-160));
      await page.screenshot({path:"/tmp/offerwatch-closed-methods.png"});
    }
    assert.deepEqual(problems,[]);
    console.log(widths.length+" widths, "+screened+" scheduled and "+signals+" signal windows verified offline");
  }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
