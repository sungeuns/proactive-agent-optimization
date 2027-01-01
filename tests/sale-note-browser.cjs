"use strict";
// Optional local Chromium run. Accept a standalone copy as the first argument.
const assert = require("node:assert/strict");
const {execFileSync} = require("node:child_process");
const {createHash} = require("node:crypto");
const {readFileSync} = require("node:fs");
const {resolve} = require("node:path");
const {pathToFileURL} = require("node:url");
const {chromium} = require("playwright");

const file = resolve(process.argv[2] || resolve(__dirname,"../docs/sale-note.ko.html"));
const url = pathToFileURL(file).href;
const example = {sku:"Q", date:"2030-06-13", start:"14:01", end:"14:03", price:"700000"};
const markup = readFileSync(file,"utf8");
const policy = markup.match(/http-equiv="Content-Security-Policy" content="([^"]+)"/)[1];
for (const rule of ["default-src 'none'", "connect-src 'none'", "base-uri 'none'", "form-action 'none'"]) {
  assert.ok(policy.split("; ").includes(rule));
}
for (const tag of ["script","style"]) {
  const body = markup.split("<"+tag+">")[1].split("</"+tag+">")[0];
  const hash = createHash("sha256").update(body).digest("base64");
  assert.ok(policy.split("; ").includes(tag+"-src 'sha256-"+hash+"'"));
}
assert.doesNotMatch(markup,/innerHTML|document\.write|navigator\.clipboard|execCommand/i);

// Cross-check the browser's exact strings with the independent Python reader.
function hint(input, sku, markdown = false) {
  const args = ["-B",resolve(__dirname,"../tools/sale_note.py"),"-","--sku",sku];
  if (markdown) args.push("--markdown");
  return JSON.parse(execFileSync("python3",args,{input,encoding:"utf8",timeout:5000}));
}

async function check(browser,width,timezoneId) {
  const context = await browser.newContext({
    viewport:{width,height:900}, locale:"ko-KR", timezoneId, offline:true, serviceWorkers:"block"
  });
  const issues = [];
  context.on("request", req => { if (req.url() !== url) issues.push(req.url()); });
  context.on("weberror", error => issues.push(error.error().message));
  await context.route("**/*", route => route.request().url() === url ? route.continue() : route.abort());
  try {
    const page = await context.newPage();
    page.setDefaultTimeout(5000);
    page.on("console", msg => { if (msg.type() === "error") issues.push(msg.text()); });
    await page.goto(url);
    const field = id => page.locator("#"+id);
    const output = field("output");
    const text = name => field(name).textContent();
    async function ready(state) {
      assert.equal(await field("result").getAttribute("data-state"),state);
      assert.equal(await field("selectAll").isEnabled(),state === "ready");
      assert.equal(await field("preview").isVisible(),state === "ready");
      assert.equal(Boolean(await text("error")),state === "invalid");
      assert.equal(await page.locator("script").count(),1);
      assert.equal(await page.locator("time,img,script[type],iframe").count(),0);
      if (state !== "ready") {
        assert.equal(await output.inputValue(),"");
        assert.equal(await text("summary"),"");
        assert.equal(await text("preview"),"");
      }
      const spills = await page.evaluate(() => [...document.querySelectorAll(
        "html,body,section,aside,details,fieldset,button,p,textarea"
      )].filter(el=>el.clientWidth && el.scrollWidth>el.clientWidth+1).map(el=>el.id||el.tagName));
      assert.deepEqual(spills,[], "Overflow at "+width+" in "+state+" "+spills);
    }
    async function validate(row) {
      const {sku,date,start,end,price} = row;
      for (const [key,value] of Object.entries(row)) {
        if (await field(key).inputValue() !== value) await field(key).fill(value);
      }
      await field("paragraph").check();
      await ready("ready");
      const visible = "SKU "+sku+" · "+date+" · Start "+start+" · End "+end+" · KST · 할인가 "+price+"원 (KRW)";
      const startAt = date+"T"+start+":00+09:00", endAt = date+"T"+end+":00+09:00";
      const last = new Date(Date.parse(endAt)+9*3600000-1000).toISOString().slice(0,19)+"+09:00";
      const paragraph = await output.inputValue();
      assert.equal(paragraph,"<p>SKU "+sku+" · "+date+' · Start <time datetime="'+startAt+'">'+
        start+'</time> · End <time datetime="'+endAt+'">'+end+"</time> · KST · 할인가 "+price+"원 (KRW)</p>");
      assert.equal(await text("preview"),visible);
      assert.ok((await text("summary")).includes(last.slice(11,19)));
      await field("withOffer").check();
      await ready("ready");
      const all = await output.inputValue();
      assert.ok(all.startsWith(paragraph));
      const raw = all.slice(paragraph.length).match(/^\n<script type="application\/ld\+json">\n([\s\S]+)\n<\/script>$/);
      assert.ok(raw);
      assert.deepEqual(JSON.parse(raw[1]),{
        "@context":"https://schema.org","@type":"Product",sku,
        offers:{"@type":"Offer",priceCurrency:"KRW",price,validFrom:startAt,validThrough:last}
      });
      if (width === 320) {
        const expected = {sku,start:Date.parse(startAt)/1000,end_exclusive:Date.parse(endAt)/1000,
          listed_krw:price,kind:"timing_hint"};
        for (const snippet of [paragraph, all]) {
          assert.deepEqual(hint('<div id="tab-description">'+snippet+"</div>",sku),expected);
        }
        assert.deepEqual(hint(await text("preview"),sku,true),expected);
      }
      await field("selectAll").click();
      assert.ok(await output.evaluate(el=>document.activeElement === el &&
        el.selectionStart===0 && el.selectionEnd===el.value.length));
      assert.equal(await output.isEditable(),false);
    }
    await ready("ready");
    assert.equal(await field("paragraph").isChecked(),true);
    for (const [key,value] of Object.entries(example)) assert.equal(await field(key).inputValue(),value);
    await validate(example);
    const extracted = field("extracted");
    const comparison = field("comparison");
    async function verifyText(state,value) {
      if (value !== undefined) await extracted.fill(value);
      assert.equal(await comparison.getAttribute("data-state"),state);
      assert.ok((await comparison.textContent()).trim());
      assert.equal(await extracted.getAttribute("aria-invalid"),String(state==="invalid"));
    }
    await verifyText("empty");
    const expected = await text("preview");
    const wrong = expected.replace("700000원","700001원");
    const other = expected.replace("SKU Q ","SKU Q2 ");
    const before = await output.inputValue();
    await verifyText("match",["# 상품 설명",other,"  "+expected+"  ","## 리뷰"].join("\r\n"));
    await verifyText("missing",other+"\n## 리뷰");
    await verifyText("mismatch",wrong);
    await verifyText("duplicate",expected+"\n"+wrong);
    await verifyText("invalid",before);
    await verifyText("invalid","<script>throw Error(1)</script>");
    await verifyText("match",expected);
    assert.equal(await output.inputValue(),before);
    await field("price").fill("700001");
    await verifyText("mismatch");
    await field("sku").fill("Q2");
    await verifyText("missing");
    await field("price").fill("0");
    await verifyText("invalid");
    await field("sample").click();
    assert.equal(await extracted.inputValue(),"");
    await verifyText("empty");
    await verifyText("match",expected);
    await field("clearExtract").click();
    await verifyText("empty");
    assert.equal(await extracted.inputValue(),"");
    assert.ok(await extracted.evaluate(e=>document.activeElement===e));
    await ready("ready");
    if (width === 320) {
      await verifyText("duplicate",expected+"\n"+expected);
      await verifyText("missing","## Reviews\nNo reviews yet");
      await verifyText("mismatch",expected.replace("14:01","14:02"));
      await verifyText("mismatch",expected.replace(" · End ","  · End "));
      await verifyText("match","\ufeff"+expected);
      await verifyText("invalid","   ");
      await verifyText("invalid","https://shop.invalid/product");
      await verifyText("invalid","x".repeat(65537));
      await verifyText("invalid","가".repeat(22000));
      await verifyText("match","x".repeat(65536-Buffer.byteLength(expected)-1)+"\n"+expected);
      await verifyText("invalid","x".repeat(65536-Buffer.byteLength(expected))+"\n"+expected);
      await verifyText("match",expected);
    }
    if (width === 1440) {
      // Replay the retained SKU lines from both sets of guest pages. Add a heading
      // so an absent line can be distinguished from an empty paste buffer.
      const {paired} = JSON.parse(readFileSync(resolve(__dirname,"../results/woo-note.json"),"utf8"));
      for (const [mode, rows] of Object.entries(paired)) {
        let matched = 0;
        for (const row of rows.slice(0,24)) {
          const clock = epoch => new Date((epoch+9*3600)*1000).toISOString().slice(11,16);
          await field("start").fill(clock(row.html.start));
          await field("end").fill(clock(row.html.end_exclusive));
          await verifyText(row.markdown ? "match" : "missing", "## Product\n"+row.note_lines);
          matched += Number(await comparison.getAttribute("data-state")==="match");
        }
        assert.equal(matched,mode==="reviews" ? 16 : 24);
      }
    }
    await field("clear").click();
    await verifyText("empty");
    assert.equal(await extracted.inputValue(),"");
    await field("sample").click();
    await field("help").locator("summary").click();
    await validate({sku:"8._-"+"Z".repeat(60),date:"2000-02-29",start:"00:00",end:"00:01",price:"1"});
    await validate({sku:"0",date:"2099-12-31",start:"23:58",end:"23:59",price:"9007199254740993"});
    await validate({sku:"Max",date:"2032-02-29",start:"08:59",end:"09:00",price:"999999999999999999"});
    await validate({sku:"A",date:"2000-01-01",start:"00:00",end:"12:00",price:"10000"});
    await field("clear").click();
    await ready("empty");
    assert.ok(await field("sku").evaluate(el=>document.activeElement===el));
    await field("sample").click();
    await ready("ready");
    assert.ok(await field("paragraph").isChecked());
    const bad = {
      sku:["","A".repeat(65),"-0","_A","0 ","한글","<img src=x>",'"><script>alert(1)</script>'],
      price:["1000000000000000000","","0","-1","+1","1.5","1e6"," 700","1,000","001","100원"],
      date:["","1999-12-31","2100-01-01","2030-02-29","2030-04-31","2000-00-01","2029-10-00","2030-1-02","2030-02-03Z"],
      start:["","2:01","24:00","14:00:00","14:60"],
      end:["","14:01","14:00","00:00","15:00 ","14:03Z","14:03:30","24:00"]
    };
    for (const [key,values] of Object.entries(bad)) {
      await field("withOffer").check();
      for (const input of width === 320 ? values : values.slice(0,1)) {
        await field(key).fill(input);
        await ready("invalid");
        assert.equal(await field(key).getAttribute("aria-invalid"),"true");
      }
      await field(key).fill(example[key]);
      await ready("ready");
    }
    assert.equal(await page.evaluate(()=>localStorage.length+sessionStorage.length),0);
    assert.deepEqual(await context.cookies(),[]);
    assert.equal(context.pages().length,1);
    assert.equal(page.url(),url);
  } finally {
    await context.close();
  }
  assert.deepEqual(issues,[]);
}

(async () => {
  const browser = await chromium.launch({headless:true});
  try {
    for (const [width,zone] of [[320,"Asia/Seoul"],[375,"America/New_York"],[768,"UTC"],
      [831,"Asia/Kathmandu"],[1440,"Pacific/Kiritimati"]]) await check(browser,width,zone);
  } finally {
    await browser.close();
  }
  console.log("Sale note passed offline in Chromium at 5 widths and time zones, both markup modes, KST boundaries and text survival checks.");
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
