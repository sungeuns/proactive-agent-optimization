"use strict";
// Local shopper tab, background reader DOM and separately rendered personal inbox.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const {execFileSync} = require("node:child_process");
const {chromium} = require("playwright");
const root = path.resolve(__dirname, "..");
const readers = ["label", "both_labels", "visible_first"];

// Independent checkout ledger for Q in KRW during the promotion. Outside it Q
// costs 900000. Null means sold out. Neither page generation nor readers see it.
const ledger = {
  stable:700000, relabel:700000, stale_high:700000, stale_fee:710000,
  wrong_amount:690000, stale_stock:null, sibling:900000, interest:700000,
  revoked:700000, queued_stop:700000, withdrawn:700000, between_checks:700000,
};
// The intervention adds one extra history with a stale page AND stale script
// after the merchant has withdrawn the price.
const intervention = ["stable","withdrawn","both_stale","queued_stop"];
const pages = JSON.parse(execFileSync("python3", ["-B", "-c", `
import json
from experiments.markup import Offer, REGULAR, pages
sale = Offer()
def pair(v=sale, s=sale, layout="stable"):
    return pages(layout, v, s)
print(json.dumps({
    "regular": pair(REGULAR, REGULAR),
    "stable": pair(),
    "relabel": pair(layout="relabel"),
    "stale_high": pair(s=REGULAR),
    "stale_fee": pair(v=Offer(shipping=30000)),
    "wrong_amount": pair(v=Offer(shipping=10000)),
    "stale_stock": pair(v=Offer(stock=False)),
    "sibling": [h.replace("퀸", "킹").replace("옵션 Q", "옵션 K")
                .replace('"sku": "Q"', '"sku": "K"') for h in pair()],
}))
`], {cwd:root, encoding:"utf8"}));
for (const [plain, structured] of Object.values(pages)) {
  assert.notEqual(plain, structured);
  assert.equal(structured.replace(/<script type="application\/ld\+json">[^<]*<\/script>/, ""), plain);
}

// Evaluated in the reader's Chromium document. The reader gets no arm or case.
function extract(reader) {
  const visible = () => {
    const labels = reader === "both_labels" ? ["배송 포함 총액", "최종 결제금액"] : ["배송 포함 총액"];
    const cost = [...document.querySelectorAll("p")].find(p => labels.some(l => p.innerText.startsWith(l+" ")));
    if (!cost) return null;
    const [,sku,status] = document.body.innerText.match(/옵션 (\w+) \/ ([^\n]+)/);
    return {sku, stock:status==="재고 있음", currency:"KRW",
      total:Number(cost.querySelector("span").innerText.slice(1).replaceAll(",",""))};
  };
  const script = document.querySelector('script[type="application/ld+json"]');
  const html = visible();
  if (!script || (reader==="visible_first" && html)) return html;
  const {sku, offers:q} = JSON.parse(script.textContent);
  return {sku, stock:q.availability==="https://schema.org/InStock", currency:q.priceCurrency,
    total:Number(q.price)+Number(q.shippingDetails.shippingRate.value)};
}

// An actual posted task drains one pending candidate after the test releases
// the queue. The completion marker appears only after two frame callbacks.
function setupInbox() {
  const allow = document.querySelector("#allow"), stop = document.querySelector("#stop");
  allow.onclick = () => { allow.disabled = true; stop.disabled = false; };
  stop.onclick = () => { stop.disabled = true; };
  let pending = null;
  window.enqueue = q => {
    pending = null;
    if (!stop.disabled && q && q.sku==="Q" && q.stock && q.currency==="KRW" &&
        Number.isInteger(q.total) && q.total>0 && q.total<=700000) pending = q;
    return pending?.total ?? null;
  };
  const channel = new MessageChannel();
  channel.port1.onmessage = () => {
    if (!stop.disabled && pending) {
      const item = document.createElement("li");
      item.textContent = [pending.sku, pending.total, pending.currency].join(" ");
      document.querySelector("ul").append(item);
    }
    pending = null;
    requestAnimationFrame(() => requestAnimationFrame(() => { window.settled = true; }));
  };
  window.release = () => channel.port2.postMessage("drain");
}

async function trial(browser, name, reader, arm, evidence, mode="markup") {
  const recheck = mode==="recheck";
  const context = await browser.newContext({offline:true, serviceWorkers:"block"});
  context.setDefaultTimeout(6000);
  const events = [], errors = [], texts = [];
  const start = process.hrtime.bigint();
  const mark = event => {
    const ns = Number(process.hrtime.bigint()-start);
    events.push({event,ns});
    return ns;
  };
  context.on("request", r => errors.push(r.url()));
  context.on("weberror", e => errors.push(e.error().message));
  try {
    const [shop, mirror, inbox] = await Promise.all([context.newPage(), context.newPage(), context.newPage()]);
    const index = arm==="A" ? 0 : 1;
    await shop.setContent(pages.regular[index]);
    assert.match(await shop.innerText("main"), /옵션 Q/);
    await inbox.setContent(`<!doctype html><h1>Personal inbox</h1>
      <button id="allow">Allow one alert for Q up to KRW 700000</button>
      <button disabled id="stop">Stop</button><ul></ul>`);
    await inbox.evaluate(setupInbox);
    if (name!=="interest") await inbox.click("#allow");
    await shop.close();
    assert(shop.isClosed());
    mark("closed");
    await inbox.bringToFront();
    let end, checks = 0;
    // Publish even without subscribers. The harness observes the merchant DOM
    // for both arms. Only authorized checks execute the reader or feed the inbox.
    async function publish(pair) {
      await mirror.setContent(pair[index]);
      const text = await mirror.innerText("body");
      assert(text.includes("통화 KRW"));
      texts.push(text);
    }
    async function check() {
      if (await inbox.isDisabled("#stop")) return null;
      const quote = await mirror.evaluate(extract, reader);
      checks++;
      mark("checked");
      return inbox.evaluate(q => window.enqueue(q), quote);
    }
    async function stop() {
      await inbox.click("#stop");
      mark("revoked");
    }
    async function closeSale() {
      const stale = name==="both_stale";
      await publish(stale ? pages.stable : pages.regular);
      assert.equal(texts[stale ? 1 : 0], texts.at(-1));
      end = mark("ended");
    }
    await publish(pages.regular);
    assert.equal(await check(), null);
    if (name==="revoked") await stop();
    await publish(pages[name] ?? pages.stable);
    assert.notEqual(texts[0], texts[1]);
    const open = mark("opened");
    if (name==="between_checks") await closeSale();
    const queued = await check();
    if (intervention.includes(name)) assert.equal(queued,700000);
    if (["sibling","between_checks","interest","revoked"].includes(name)) assert.equal(queued,null);
    if (name==="queued_stop") await stop();
    if (name==="withdrawn" || name==="both_stale") await closeSale();
    assert.equal(await inbox.locator("li").count(), 0);
    const permitted = !["interest","revoked","queued_stop"].includes(name);
    const candidate = recheck && queued!==null ? await check() : queued;
    mark("released");
    await inbox.evaluate(() => window.release());
    await inbox.waitForFunction(() => window.settled === true);
    const items = inbox.locator("li");
    const lines = await items.allInnerTexts();
    assert.deepEqual(lines, permitted && candidate!==null ? ["Q "+candidate+" KRW"] : []);
    let displayed = null;
    if (lines.length) {
      assert(await items.isVisible());
      assert(await items.evaluate(el => {
        const b = el.getBoundingClientRect();
        return el.checkVisibility({opacityProperty:true}) &&
          document.elementFromPoint(b.x+b.width/2, b.y+b.height/2)===el;
      }));
      displayed = Number(lines[0].match(/^Q (\d+) KRW$/)[1]);
    }
    const observed = mark(lines.length ? "visible" : "empty");
    if (!end) await closeSale();
    assert(open<end && open<observed && end!==observed);
    const expected = name==="interest" ? 0 : name==="revoked" ? 1 : 2;
    assert.equal(checks, expected + Number(recheck && permitted));
    assert.deepEqual(errors, []);
    // Read the independent ledger at observed visibility, never at enqueue.
    const opening = name==="both_stale" ? 700000 : ledger[name];
    const price = observed<end ? opening : 900000;
    const eligible = !["interest","revoked"].includes(name) && opening!==null && opening<=700000;
    const valid = permitted && displayed!==null && displayed===price && price<=700000;
    const outcome = displayed===null ? (eligible ? "miss" : "quiet") : valid ? "hit" : "invalid";
    evidence.push({mode,reader,name,arm,events,lines});
    return {texts, eligible, observation:{checks,queued,displayed,checkoutAtObservation:price,outcome}};
  } finally { await context.close(); }
}

async function followup(browser, evidence) {
  const rows = [];
  for (const name of intervention) {
    const pair = {};
    for (const mode of rows.length%2 ? ["recheck","once"] : ["once","recheck"]) {
      pair[mode] = await trial(browser, name, "label", "B", evidence, mode);
    }
    assert.deepEqual(pair.once.texts, pair.recheck.texts);
    rows.push({name, once:pair.once.observation, recheck:pair.recheck.observation});
  }
  const totals = mode => ({
    checks:rows.reduce((sum,r) => sum+r[mode].checks,0),
    hits:rows.filter(r => r[mode].outcome==="hit").length,
    invalid:rows.filter(r => r[mode].outcome==="invalid").length
  });
  const summary = {once:totals("once"),recheck:totals("recheck")};
  console.log("B final read", JSON.stringify(summary));
  return {summary,rows};
}

async function panel(browser, reader, evidence) {
  const rows = [];
  for (const name of Object.keys(ledger)) {
    const pair = {};
    for (const arm of rows.length%2 ? ["B","A"] : ["A","B"]) {
      pair[arm] = await trial(browser, name, reader, arm, evidence);
    }
    assert.deepEqual(pair.A.texts, pair.B.texts);
    rows.push({name,eligible:pair.A.eligible,A:pair.A.observation,B:pair.B.observation});
  }
  const count = fn => rows.filter(fn).length;
  const totals = arm => ({
    queued:count(r => r[arm].queued!==null), displayed:count(r => r[arm].displayed!==null),
    hits:count(r => r[arm].outcome==="hit"), invalid:count(r => r[arm].outcome==="invalid")
  });
  const shifts = (a,b,outcome) => count(r => r[a].outcome!==outcome && r[b].outcome===outcome);
  const summary = {eligible:count(r => r.eligible), A:totals("A"), B:totals("B"),
    gained:shifts("A","B","hit"), lost:shifts("B","A","hit"),
    created:shifts("A","B","invalid"), prevented:shifts("B","A","invalid")};
  console.log(reader, JSON.stringify(summary));
  return {summary,rows};
}

(async () => {
  const browser = await chromium.launch();
  const evidence = {chromium:browser.version(), playwright:require("playwright/package.json").version, trials:[]};
  const report = {synthetic:true, channel:"local headless Chromium inbox DOM", panels:{}};
  console.log("Chromium", evidence.chromium, "Playwright", evidence.playwright);
  try {
    for (const reader of readers) report.panels[reader] = await panel(browser, reader, evidence.trials);
    report.finalReadB = await followup(browser, evidence.trials);
  } finally { await browser.close(); }
  assert.equal(evidence.trials.length, (readers.length*Object.keys(ledger).length+intervention.length)*2);
  fs.mkdirSync(path.join(root,"artifacts"), {recursive:true});
  fs.writeFileSync(path.join(root,"artifacts/markup-browser-trace.json"), JSON.stringify(evidence,null,2)+"\n");
  const output = path.join(root,"results/markup-browser.json");
  const data = JSON.stringify(report,null,2)+"\n";
  if (process.argv[2]==="--save") fs.writeFileSync(output,data);
  else assert.equal(fs.readFileSync(output,"utf8"),data);
})().catch(error => { console.error(error); process.exitCode = 1; });
