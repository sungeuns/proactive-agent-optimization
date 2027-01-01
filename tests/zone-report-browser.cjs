"use strict";
// Verify the offline merchant calculator against actual disposable-store quotes.
const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const {resolve} = require("node:path");
const {pathToFileURL} = require("node:url");
const {chromium} = require("playwright");

const load = name => JSON.parse(readFileSync(resolve(__dirname, "../results/" + name + ".json"), "utf8"));
const url = pathToFileURL(resolve(process.argv[2] || resolve(__dirname, "../docs/zone-report.ko.html"))).href;
const source = load("woo-zones");
const costs = load("woo-workload").analysis;
const estimate=load("woo-estimate");
for(const stop of ["fixed","on_demand"]) costs[stop].estimate=estimate[stop];
const batches = {direct:load("woo-zone-trial").trials,text:load("woo-zone-text").trials};
const paths = ["direct_resume", "list_always", "separate", "attached", "attached_resume","estimate"];
const num = n => n.toLocaleString("ko-KR");
const krw = n => num(n) + "원";
const inputs = ["price", "coupon", "minimum", "fee", "limit"];
const initial = ["100000", "10000", "100000", "15000", "100000"];

function notice(zone, rule) {
  return zone + " 배송비 " + krw(rule.fee) + ", 쿠폰 적용 " +
    (rule.before_coupon ? "전" : "후") + " " + krw(rule.minimum) + " 이상 무료.";
}

const quotes = [source.initial, ...source.observations].flatMap(snapshot =>
  ["KR", "JP"].map(zone => {
    const {price, zones} = snapshot.public;
    const rule = zones[zone];
    const cart = snapshot.carts[zone];
    const basis = rule.before_coupon ? "before" : "after";
    return {
      price, coupon:cart.discount, minimum:rule.minimum, fee:rule.fee,
      limit:100000, zone, basis,
      expected:[krw(cart.total), "배송비 " + krw(cart.shipping) + " · " +
        (cart.total <= 100000 ? "한도 이내" : "한도 초과"), notice(zone, rule)]
    };
  })
);
assert.equal(quotes.length, 62);

function boundaries() {
  // Determine the whole interval independently by enumerating item prices.
  // Price above threshold + coupon always qualifies for free shipping both ways.
  const rows = [];
  for (let c=0; c<=5; c++) for (let t=1; t<=8; t++) {
    for (let f=1; f<=6; f++) for (let b=1; b<=9; b++) {
      const hits = [], flexible = [];
      for (let p=c+1; p<=24; p++) {
        const net = p-c;
        const before = net + (p >= t ? 0 : f);
        const after = net + (net >= t ? 0 : f);
        const none=p+(p>=t?0:f);
        if (before <= b && after > b) hits.push(p);
        if (Math.min(none,before)<=b && Math.min(none,after)>b) flexible.push(p);
      }
      if (hits.length) assert.equal(hits.length, hits.at(-1) - hits[0] + 1);
      rows.push({
        price:c+1, coupon:c, minimum:t, fee:f, limit:b,
        optional:flexible.length?krw(flexible[0])+" ~ "+krw(flexible.at(-1)):"해당 구간 없음",
        expected:hits.length ? krw(hits[0]) + " ~ " + krw(hits.at(-1)) : "해당 구간 없음"
      });
    }
  }
  return rows;
}
const ranges = boundaries();

async function noSpill(page, width) {
  const overflow = await page.evaluate(() => [...document.querySelectorAll(
    "html,body,main,section,table,td,th,p,button,select"
  )].filter(e => e.clientWidth && e.scrollWidth > e.clientWidth+1).map(e=>e.id||e.tagName));
  assert.deepEqual(overflow, [], "Overflow at " + width + "px in " + overflow);
}

async function compare(page) {
  const result = await page.evaluate(({quotes, ranges, inputs}) => {
    const el = id => document.getElementById(id);
    const text = id => el(id).textContent;
    function apply(row) {
      for (const key of inputs) el(key).value = String(row[key]);
      el("price").dispatchEvent(new Event("input", {bubbles:true}));
    }
    const carts = quotes.map(row => {
      el("zone").value = row.zone;
      el("basis").value = row.basis;
      apply(row);
      return [text(row.basis), text(row.basis==="before"?"feeBefore":"feeAfter"), text("preview")];
    });
    const limits = ranges.map(row => {
      apply(row);
      return text("range");
    });
    el("couponPolicy").value="optional";
    const flexible = ranges.map(row=>{apply(row);return text("range");});
    return {carts, limits, flexible};
  }, {quotes, ranges, inputs});
  assert.deepEqual(result.carts, quotes.map(r=>r.expected));
  assert.deepEqual(result.flexible, ranges.map(r=>r.optional));
  ranges.forEach((r,i)=>assert.equal(result.limits[i], r.expected, JSON.stringify(r)));
}

async function calculator(page, width) {
  const field = name => page.locator("#" + name);
  const text = name => field(name).textContent();
  await field("reset").click();
  assert.equal(await text("range"), "100,000원 ~ 109,999원");
  assert.equal(await text("before"), "90,000원");
  assert.equal(await text("after"), "105,000원");
  await field("couponPolicy").selectOption("optional");
  assert.equal(await text("range"),"100,001원 ~ 109,999원");
  assert.match(await text("strategy"),/쿠폰 없이/);
  assert.match(await text("noCoupon"),/5,000원 더 비쌉니다/);
  await field("couponPolicy").selectOption("required");
  await field("example").click();
  assert.match(await text("verdict"),/^일치/);
  await field("basis").selectOption("before");
  assert.match(await text("verdict"),/^보류/);
  await field("old").click();
  assert.match(await text("verdict"),/서로 다르/);
  await field("clear").click();
  assert.equal(await field("article").inputValue(),"");
  await field("basis").selectOption("after");
  await field("minus").press("Enter");
  assert.equal(await field("price").inputValue(), "99999");
  assert.equal(await text("before"), "104,999원");
  assert.equal(await text("after"), "104,999원");
  await field("plus").click();
  assert.equal(await field("price").inputValue(), "100000");
  await field("price").fill("10001");
  await field("minus").click();
  assert.equal(await field("price").inputValue(), "10001");
  await field("price").fill("999999999");
  await field("plus").click();
  assert.equal(await field("price").inputValue(), "999999999");
  await field("minimum").fill("999999999");
  await field("coupon").fill("999999998");
  await field("limit").fill("1");
  await field("fee").fill("1");
  assert.equal(await text("before"), "1원");
  assert.equal(await text("after"), "2원");
  assert.equal(await text("range"), "999,999,999원 ~ 999,999,999원");
  await field("fee").fill("999999999");
  await field("coupon").fill("1");
  assert.equal(await text("after"), "1,999,999,997원");
  await noSpill(page, width);

  await field("reset").click();
  for (const [key, bad] of [
    ["price", ""], ["price", "0"], ["price", "10000"], ["coupon", "100001"],
    ["coupon", "-1"], ["coupon", "1e2"], ["minimum", "00"], ["minimum", "0"],
    ["minimum", "100,000"], ["fee", "0"], ["fee", "１"], ["fee", " 1"],
    ["limit", "0"], ["limit", "1.0"], ["limit", "1234567890"]
  ]) {
    await field(key).fill(bad);
    assert.ok(await field("save").isDisabled(), key + " " + bad);
    assert.ok(await field("clip").isDisabled());
    assert.ok(await field("outcome").evaluate(el=>el.classList.contains("warn")));
    for (const output of ["before","after","feeAfter","feeBefore","preview","range"]) {
      assert.equal(await text(output), "—");
    }
    await field(key).fill(initial[inputs.indexOf(key)]);
    assert.ok(await field("save").isEnabled());
  }
  await field("coupon").fill("0");
  assert.equal(await text("after"), "100,000원");
  assert.equal(await text("range"), "해당 구간 없음");
  await field("price").fill("7123456");
  await field("coupon").fill("234567");
  await field("limit").fill("7654321");
  await field("fee").fill("9876");
  await field("minimum").fill("555000");
  for (const zone of ["JP","KR"]) {
    await field("zone").selectOption(zone);
    for (const basis of ["before","after"]) {
      await field("basis").selectOption(basis);
      const expected = notice(zone, {fee:9876, minimum:555000, before_coupon:basis==="before"});
      assert.equal(await text("preview"), expected);
      assert.equal(await text("copied"), "");
      await field("clip").click();
      assert.equal(await page.evaluate(()=>window.clipText), expected);
      assert.equal(await text("copied"), "복사했습니다.");
      const [download] = await Promise.all([page.waitForEvent("download"), field("save").click()]);
      assert.equal(download.suggestedFilename(), "offerwatch-shipping-" + zone + ".txt");
      assert.equal(readFileSync(await download.path(), "utf8"), expected+"\n");
    }
  }
  await page.evaluate(()=>{ window.refuseCopy=true; });
  await field("clip").click();
  assert.match(await text("copied"), /선택해 복사/);
  await field("reset").click();
  for (let i=0; i<inputs.length; i++) assert.equal(await field(inputs[i]).inputValue(), initial[i]);
  assert.equal(await field("zone").inputValue(), "KR");
  assert.equal(await field("basis").inputValue(), "after");
  assert.equal(await text("copied"), "");
}

async function tables(page, width) {
  const select = (id,value) => page.locator("#"+id).selectOption(String(value));
  for (const stop of ["fixed","on_demand"]) {
    await select("stop", stop);
    for (const share of ["yes","no"]) {
      await select("share", share);
      for (const count of [1,2,10,100]) {
        await select("readers", count);
        const expected = paths.flatMap(key=>{
          const row = costs[stop][key];
          const total = field => (share==="yes"?1:count)*row.public[field] + count*row.private[field];
          return [num(total("calls")), num(total("sql")), (total("cpu_us")/1e6).toFixed(2)];
        });
        assert.deepEqual(await page.locator("#usage td").allTextContents(), expected);
        await noSpill(page, width);
      }
    }
  }
  for (const [channel,cases] of Object.entries(batches)) {
    await select("channel",channel);
    assert.equal(await page.locator("#case option").count(), cases.length);
    for (const [i,trial] of cases.entries()){
      await select("case", i);
      assert.ok(await page.locator("#description").textContent());
      assert.equal(await page.locator("#episodes tr").count(),8);
      const expected=Object.entries(trial.screens).flatMap(([key,{score}])=>{
        const calls=trial.rows.filter(row=>row.carts[key]).length;
        const outcome=!score.coverage?"미확인":score.flags.includes("visible_at_or_after_end")?"종료 후 잔류":
          score.confirmed?"제때 표시":score.outcome==="miss"?"놓침":"정상 보류";
        const delay=score.coverage&&score.brackets.length?
          ((score.brackets[0].by+trial.origin*1000-trial.writes[1][1])/1000).toFixed(2):"—";
        return [calls+"회",outcome,delay];
      });
      assert.deepEqual(await page.locator("#episodes td").allTextContents(),expected);
      await noSpill(page, width);
    }
  }
}

async function check(browser, width) {
  const context = await browser.newContext({
    viewport:{width, height:960}, offline:true, serviceWorkers:"block", acceptDownloads:true
  });
  const errors = [];
  context.on("request", req => { if (req.url()!==url) errors.push(req.url()); });
  try {
    const page = await context.newPage();
    page.setDefaultTimeout(5000);
    page.on("pageerror", e => errors.push(e.message));
    page.on("console", m => { if (m.type()==="error") errors.push(m.text()); });
    page.on("websocket", socket => errors.push(socket.url()));
    // Test both branches without touching the operating system clipboard.
    await page.addInitScript(() => {
      Object.defineProperty(navigator,"clipboard",{value:{writeText:async text=>{
        if (window.refuseCopy) throw new Error("Unavailable");
        window.clipText=text;
      }}});
    });
    await page.goto(url);
    await compare(page);
    await calculator(page, width);
    const observed=load("fetch-zones").samples.flatMap(s=>[s.results.text.text,s.results.markdown.text]);
    const validated=await page.evaluate(rows=>rows.map(t=>verifyArticle(t)),observed);
    assert.equal(validated.length,992);
    validated.forEach((row,i)=>{
      if(i>=960||Math.floor(i/2)%4!==2) return assert.equal(row,null);
      const view=source.observations[Math.floor(i/32)].public;
      assert.equal(row.sku,view.sku);
      assert.equal(row.price,num(view.price));
      for(const z of row.zones){
        const ref=view.zones[z.region];
        assert.deepEqual([z.fee,z.minimum,z.basis],[num(ref.fee),num(ref.minimum),ref.before_coupon]);
      }
    });
    await tables(page, width);
    assert.deepEqual(errors, []);
  } finally {
    await context.close();
  }
}

(async()=>{
  const browser = await chromium.launch({headless:true});
  try {
    for (const width of [320,360,768,1100]) await check(browser, width);
    console.log("Offline verification passed at four widths for 62 carts, " + ranges.length +
      " price ranges, 16 workload choices, invalid inputs, notices and downloads.");
  } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
