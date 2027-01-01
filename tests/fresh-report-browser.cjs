"use strict";
// Test the checked-in offline viewer or a standalone HTML copy passed on argv.
const assert = require("node:assert/strict");
const {createHash} = require("node:crypto");
const {readFileSync} = require("node:fs");
const {resolve} = require("node:path");
const {pathToFileURL} = require("node:url");
const {chromium} = require("playwright");
const file = resolve(process.argv[2] || resolve(__dirname,"../docs/fresh-report.ko.html"));
const url = pathToFileURL(file).href;
const source = readFileSync(file,"utf8");
const csp = source.match(/http-equiv="Content-Security-Policy" content="([^"]+)"/)[1].split("; ");
for (const rule of ["default-src 'none'", "connect-src 'none'", "base-uri 'none'", "form-action 'none'"]) {
  assert.ok(csp.includes(rule));
}
for (const tag of ["script","style"]) {
  const parts = source.split("<"+tag+">");
  assert.equal(parts.length,2);
  const hash = createHash("sha256").update(parts[1].split("</"+tag+">")[0]).digest("base64");
  assert.ok(csp.includes(tag+"-src 'sha256-"+hash+"'"));
}
const data = JSON.parse(source.match(/\bconst DATA = (\{[^\r\n]*\});/)[1]);
const outcomes = {hit:"제때 표시",miss:"표시 놓침",quiet:"정상 · 알림 없음",wrong:"잘못된 알림",unknown:"판정 보류"};
const secs = n => (n/1000).toFixed(3)+"초";
const num = n => n.toLocaleString("ko-KR");
const price = n => num(n)+"원";
const stores = ["prompt","delayed","shipping"];
assert.deepEqual(Object.keys(data.stores).sort(), [...stores].sort());
for (const s of Object.values(data.stores)) {
  assert.deepEqual(Object.keys(s.lanes).sort(),Array.from("abcdefgh"));
  for (const v of Object.values(s.lanes)) {
    assert.ok(Object.hasOwn(outcomes,v.outcome));
    assert.equal(v.rows.length,37);
    assert.equal(v.bytes,v.rows.reduce((sum,r)=>sum+r.bytes,0));
    assert.equal(v.requests,v.rows.filter(r=>r.status!==null).length);
    assert.ok(v.rows.every(r=>[null,200,304].includes(r.status)));
  }
}

async function inspect(browser,width) {
  const ctx = await browser.newContext({viewport:{width,height:950},locale:"ko-KR",
    offline:true,serviceWorkers:"block"});
  const faults = [];
  ctx.on("request",r=>{if (r.url()!==url) faults.push(r.url());});
  ctx.on("weberror",e=>faults.push(e.error().message));
  try {
    const page = await ctx.newPage();
    page.on("console",m=>{if(m.type()==="error")faults.push(m.text());});
    page.setDefaultTimeout(5000);
    await page.goto(url);
    await page.locator("#strip .selected").waitFor();
    await page.evaluate(()=>document.fonts.ready);
    assert.equal(await page.locator("html").getAttribute("lang"),"ko");
    assert.equal(await page.locator("button[data-store][aria-pressed=true]").getAttribute("data-store"),"prompt");
    assert.equal(await page.locator("#format").inputValue(),"0");
    assert.deepEqual(await page.locator("#tools b").allTextContents(),
      ["default","noStore","off","revision"].map(k=>data.openclaw[k].join(" / ")+"회"));
    if (width===1440 && process.env.OW_FRESH_PREVIEW) {
      await page.screenshot({path:process.env.OW_FRESH_PREVIEW,fullPage:true,caret:"initial"});
    }
    for(const id of stores){
      const store = data.stores[id];
      await page.locator('[data-store="'+id+'"]').click();
      const scope = await page.locator("#scope").textContent();
      assert.ok(scope.includes(secs(store.start)) && scope.includes(secs(store.end)));
      assert.ok(scope.includes(store.eligible ? "알림이 필요" : "알림이 없어야"));
      for(const format of ["0","1"]){
        await page.selectOption("#format",format);
        const keys = Array.from(format==="0" ? "aceg" : "bdfh");
        const summary = await page.locator(".entry").evaluateAll(rows=>rows.map(row=>{
          const val=cls=>row.querySelector("."+cls).textContent;
          return {key:row.dataset.lane,requests:val("requests"),bytes:val("bytes"),outcome:val("outcome"),
            cells:[...row.querySelectorAll(".tick")].map(e=>["stale","in","active"].map(k=>e.classList.contains(k)))};
        }));
        assert.deepEqual(summary.map(r=>r.key),keys);
        for(const record of summary) {
          const lane = store.lanes[record.key];
          assert.equal(record.requests,"서버 요청 "+lane.requests+"회");
          assert.equal(record.bytes,"전송 "+num(lane.bytes)+" B");
          assert.equal(record.outcome,outcomes[lane.outcome]+(lane.first===null ? "첫 표시 미관측" : "첫 표시 "+secs(lane.first)));
          assert.deepEqual(record.cells,lane.rows.map(r=>[r.price!==r.source,
            r.source<150000 && r.price===r.source,r.ms>=store.start && r.ms<store.end]));
          if (store.eligible && "cdef".includes(record.key)) {
            const stop=lane.rows.findIndex(r=>r.cart===90000);
            const through=lane.rows.slice(0,stop+1).reduce((v,r)=>v+r.bytes,0);
            assert.ok((await page.locator("#cue").textContent()).includes(num(through)+" B"));
          }
          const i = keys.indexOf(record.key);
          if (i%2===0) await page.locator('button[data-key="'+record.key+'"]').click();
          else await page.selectOption("#lane",String(i));
          assert.equal(await page.locator("#lane").inputValue(),String(i));
          assert.equal(await page.locator("button[data-key][aria-pressed=true]").getAttribute("data-key"),record.key);
          const detail = await page.evaluate(()=>{
            const byId = k=>document.getElementById(k);
            const slider=byId("index");
            return Array.from({length:37},(_,i)=>{
              slider.value=String(i);
              slider.dispatchEvent(new Event("input"));
              return {time:slider.getAttribute("aria-valuetext"),source:byId("source").textContent,
                price:byId("price").textContent,status:byId("status").textContent,
                cart:byId("cart").textContent,active:[...document.querySelectorAll(".line:not(.empty)")].map(
                  line=>[...line.children].findIndex(e=>e.classList.contains("selected"))),
                overflow:document.documentElement.scrollWidth>innerWidth};
            });
          });
          detail.forEach((d,n)=>{
            const r=lane.rows[n];
            assert.ok(d.time.includes(secs(r.ms)));
            assert.ok(d.source.startsWith(price(r.source)) && d.price.startsWith(price(r.price)));
            assert.equal(d.price.endsWith("다름"),r.price!==r.source);
            assert.equal(d.status,(r.status===null?"캐시 사용":"HTTP "+r.status)+num(r.bytes)+" B 전송");
            assert.ok(d.cart.startsWith(r.cart===null?"조회 없음":price(r.cart)));
            assert.deepEqual(d.active,[n,n,n,n,n]);
            assert.equal(d.overflow,false,width+"px overflow in "+id+" "+record.key+" "+n);
          });
        }
      }
    }
    assert.ok(await page.locator("#next").isDisabled());
    await page.locator("#prev").click();
    assert.equal(await page.locator("#index").inputValue(),"35");
    await page.locator("#index").press("Home");
    assert.ok(await page.locator("#prev").isDisabled());
    await page.locator("#next").click();
    assert.equal(await page.locator("#index").inputValue(),"1");
    assert.equal(await page.locator("[style],iframe,img,script[src]").count(),0);
    assert.equal(ctx.pages().length,1);
    assert.equal(page.url(),url);
  } finally {
    await ctx.close();
  }
  assert.deepEqual(faults,[]);
}

(async()=>{
  const browser=await chromium.launch({headless:true});
  try {
    for (const width of [1440,901,760,375,320]) await inspect(browser,width);
  } finally {
    await browser.close();
  }
  console.log("Offline freshness viewer verified at 5 widths for 3 stores × 8 paths × 37 reads.");
})().catch(error=>{console.error(error);process.exitCode=1;});
