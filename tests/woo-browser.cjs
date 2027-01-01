"use strict";
// Optional offline Playwright test. Pass a file path to verify a standalone copy.
const assert = require("node:assert/strict");
const path = require("node:path");
const {pathToFileURL} = require("node:url");
const {chromium} = require("playwright");
const report = pathToFileURL(path.resolve(process.argv[2] ||
  path.join(__dirname, "../docs/woo.ko.html")));
const header = "SKU,Date sale price starts,Date sale price ends";
const start = "2030-01-02T01:00:00Z", end = "2030-01-02T03:00:00Z";
const record = (sku, a=start, b=end) => [sku,a,b].join(",");

// Use the corrected WooCommerce import records as the oracle. Keep repeated
// rows across stores so that a store-specific regression cannot be hidden.
function repairPanel() {
  const stores = Object.values(require("../results/woo-repair.json"));
  const raw = [], expected = [];
  stores.forEach(({pairs,conversion},index)=>{
    const before = raw.length;
    for (const [name,pair] of Object.entries(pairs)) {
      if (name.startsWith("fixed_")) continue;
      // Date-only, local, Unix and open-ended windows are CLI-only.
      if (![pair.from,pair.to].every(t=>/T.*(Z|[+-]\d\d:?\d\d)$/.test(t))) continue;
      const sku = "store-"+index+"-"+name;
      const fixed = pairs["fixed_"+name];
      assert.equal(fixed.matches,true,sku);
      assert.deepEqual([fixed.from,fixed.to],[fixed.stored_from,fixed.stored_to],sku);
      raw.push(record(sku,pair.from,pair.to));
      expected.push(record(sku,fixed.from,fixed.to));
    }
    assert.equal(2*(raw.length-before),conversion.inputs.absolute,conversion.store_zone);
  });
  assert.ok(raw.length >= 90,"Incomplete WooCommerce repair panel");
  return {raw,expected};
}
const panel = repairPanel();

async function check(browser, width, timezoneId) {
  const context = await browser.newContext({
    viewport:{width,height:900}, locale:"ko-KR", timezoneId, offline:true, serviceWorkers:"block"
  });
  const issues = [];
  context.on("request", req => {
    if (req.url() !== report.href && !req.url().startsWith("blob:")) issues.push(req.url());
  });
  context.on("weberror", e => issues.push(e.error().message));
  try {
    const page = await context.newPage();
    page.setDefaultTimeout(4500);
    page.on("console", msg => {
      if (msg.type() === "error") issues.push(msg.text());
    });
    await page.goto(report.href);
    const field = id => page.locator("#"+id);
    const text = id => field(id).textContent();
    const fill = value => field("source").fill(value);
    async function downloadCSV() {
      const [download] = await Promise.all([page.waitForEvent("download"),field("download").click()]);
      assert.equal(download.suggestedFilename(),"offerwatch-woo-utc.csv");
      let csv = "";
      for await (const data of await download.createReadStream()) csv += data;
      await download.delete();
      return csv;
    }
    async function expect(state) {
      assert.equal(await field("result").getAttribute("data-state"),state);
      assert.equal(await field("download").isEnabled(),state === "ready");
      assert.equal(await field("preview").isVisible(),state === "ready");
      assert.equal(await field("preflight").isVisible(),state === "ready");
      assert.equal(Boolean(await text("error")),state === "invalid");
      if (state !== "ready") {
        assert.equal(await text("start"),"");
        assert.equal(await field("batch").inputValue(),"");
        assert.equal(await field("batchPick").locator("option").count(),0);
      }
      const overflow = await page.evaluate(() => [...document.querySelectorAll(
        "html,body,button,h2,dd,section,aside,details,.timeline p"
      )].filter(e=>e.clientWidth && e.scrollWidth > e.clientWidth+1).map(e=>e.id || e.tagName));
      assert.deepEqual(overflow, [], "Overflow at "+width+" in "+state+" "+overflow);
    }
    await page.locator("#help summary").click();
    await expect("ready");
    assert.equal(await text("start"),start);
    assert.equal(await text("end"),end);
    assert.equal(await text("duration"),"2시간 0분 0초");
    assert.match(await text("change"),/상품 1개/);
    await field("pick").selectOption("M-UTC");
    assert.equal(await text("duration"),"3시간 0분 0초");
    const csv = await downloadCSV();
    assert.equal(csv,[header,record("Q-Seoul"),
      "M-UTC,2030-01-02T01:30:00Z,2030-01-02T04:30:00Z",""].join("\r\n"));
    assert.equal(await field("batch").inputValue(),csv.replaceAll("\r\n","\n"));
    assert.equal(await field("batch").isEditable(),false);
    // Check the plugin's 100-row limit, longest SKUs and manual selection.
    // The last SKU is the only row of the third batch. Every batch needs a header.
    const skus = Array.from({length:201},(_,i)=>"Item-"+String(i+1).padStart(59,"0"));
    const raw = skus.map(sku=>record(sku,"2030-01-02T10:00+09:00","2030-01-02T12:00+09:00"));
    const expected = skus.map(sku=>record(sku));
    await fill([header,...raw].join("\n"));
    await expect("ready");
    assert.deepEqual(await field("batchPick").locator("option").allTextContents(),
      ["1–100번 · 100개","101–200번 · 100개","201번 · 1개"]);
    for (const offset of [0,100,200,100]) {
      await field("batchPick").selectOption(String(offset));
      const content = [header,...expected.slice(offset,offset+100),""].join("\n");
      assert.equal(await field("batch").inputValue(),content);
      assert.ok(Buffer.byteLength(content.replaceAll("\n","\r\n")) <= 16384);
      await field("selectBatch").click();
      assert.ok(await field("batch").evaluate(b=>document.activeElement === b &&
        b.selectionStart === 0 && b.selectionEnd === b.value.length));
    }
    assert.equal(await downloadCSV(),[header,...expected,""].join("\r\n"));
    await fill([header,...raw.slice(0,200)].join("\n"));
    assert.equal(await field("batchPick").inputValue(),"0");
    assert.equal(await field("batchPick").locator("option").count(),2);
    await field("batchPick").selectOption("100");
    await fill([header,...raw,raw[0]].join("\n"));
    await expect("invalid");
    await fill(csv);
    assert.match(await text("change"),/상품 0개/);
    // An offset may bring a local date outside the allowed years back into range.
    const edges = record("Edges","1999-12-31T10:00-1400","2100-01-01T13:59:59+14:00");
    const fixedEdges = record("Edges","2000-01-01T00:00:00Z","2099-12-31T23:59:59Z");
    await fill([header,...panel.raw,edges].join("\n"));
    await expect("ready");
    assert.deepEqual((await downloadCSV()).split("\r\n"),[header,...panel.expected,fixedEdges,""]);
    await field("clear").click();
    await expect("empty");
    const quoted = text => text.split(",").map(value=>'"'+value+'"').join(",");
    await fill("\uFEFF"+quoted(header)+"\r\n"+quoted(record("A._9"+"x".repeat(60),
      "2028-02-29T07:30:02+0530","2028-02-28T23:01:04-03:00"))+"\r\n");
    await expect("ready");
    assert.equal(await text("start"),"2028-02-29T02:00:02Z");
    assert.equal(await text("end"),"2028-02-29T02:01:04Z");
    assert.equal(await text("duration"),"0시간 1분 2초");
    await fill(header+"\n"+record("1","2000-01-01T14:00+14:00","2099-12-31T09:59:59-1400"));
    await expect("ready");
    assert.equal(await text("start"),"2000-01-01T00:00:00Z");
    assert.equal(await text("end"),"2099-12-31T23:59:59Z");
    await fill(header+"\n"+record("ok")+"\n"+record("OK"));
    await expect("invalid");
    assert.match(await text("error"),/3행/);
    if (width === 320) {
      const invalidDates = ["","2029-01-02","2029-01-02T10:00","2029-02-29T01:00Z",
        "2029-04-31T00:00Z","2029-00-01T00:00Z","2030-01-00T01:00Z","2000-01-01T01:00+02:00",
        "2029-01-02T24:00Z","2029-01-02T01:60Z","2029-01-02T01:00:60Z","2029-01-02T01:00:00.1Z",
        ...["-00:00","-0000","+14:01","-1401","+1500","+0560","+09"].map(z=>"2029-01-02T01:00"+z)];
      const invalidRows = [
        ...invalidDates.map(a=>record("A",a)),
        ...[""," ","ABC ","=3+4","@run","+1","-1",".a","<img src=x>","x".repeat(65),'"A'].map(s=>record(s)),
        record("A",start,""),record("A",start,"2099-12-31T23:59-03:00"),
        record("A","2000-01-01T13:59:59+14:00"),record("A",start,"2099-12-31T10:00-1400"),
        record("A","1893546000","1893553200"),
        record("A",start,"2030-01-02T10:00+0900"),record("A",end,start),
        record("A")+",",record("A")+"\n\n"+record("B")
      ];
      for (const value of [header, "ID\n"+record("A"), ...invalidRows.map(r=>header+"\n"+r)]) {
        await fill(value);
        await expect("invalid");
        assert.equal(await page.locator("img").count(),0);
      }
    } else if (width === 1440) {
      // Generate the large CSV inside the browser to keep it out of Playwright logs.
      const batch = count => field("source").evaluate((area,[n,head,a,b])=>{
        area.value = [head,...Array.from({length:n},(_,i)=>["SKU-"+i,a,b].join(","))].join("\n");
        area.dispatchEvent(new Event("input"));
      },[count,header,start,end]);
      await batch(10000);
      await expect("ready");
      assert.equal(await field("pick").locator("option").count(),10000);
      assert.equal(await field("batchPick").locator("option").count(),100);
      await field("batchPick").selectOption("9900");
      assert.ok((await field("batch").inputValue()).endsWith(record("SKU-9999")+"\n"));
      await batch(10001);
      await expect("invalid");
      assert.equal(await field("pick").locator("option").count(),0);
    }
    await field("sample").click();
    await expect("ready");
    assert.equal(await page.evaluate(()=>localStorage.length+sessionStorage.length),0);
    assert.deepEqual(await context.cookies(),[]);
    assert.equal(page.url(),report.href);
    assert.equal(context.pages().length,1);
  } finally {
    await context.close();
  }
  assert.deepEqual(issues,[]);
}

(async () => {
  const browser = await chromium.launch({headless:true});
  try {
    for (const [width,zone] of [[320,"Asia/Seoul"],[360,"America/New_York"],[768,"Asia/Kathmandu"],
      [831,"Pacific/Kiritimati"],[1440,"UTC"]]) await check(browser,width,zone);
  } finally {
    await browser.close();
  }
  console.log("WooCommerce UTC CSV check passed offline in Chromium at 5 widths and time zones, "+
    "including "+panel.raw.length+" recorded repair pairs and 201 products in three paste batches at each width.");
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
