"use strict";
// Optional offline test. See research/bindings.md for the pinned browser setup.
const assert = require("node:assert/strict");
const path = require("node:path");
const {pathToFileURL} = require("node:url");
const {chromium} = require("playwright");
const demo = pathToFileURL(path.resolve(__dirname,"../docs/bindings.html")).href;
const allowed = new Set([demo, new URL("bindings.js",demo).href]);

async function load(browser, width, locale) {
  const page = await browser.newPage({viewport:{width,height:800},locale,offline:true});
  page.setDefaultTimeout(6000);
  const errors = [];
  page.on("pageerror",e=>errors.push(e.message));
  page.on("request",r=>{if(!allowed.has(r.url())) errors.push("Unexpected request");});
  page.on("console",m=>{if(m.type()==="error") errors.push(m.text());});
  await page.goto(demo);
  await page.waitForFunction(()=>document.querySelector("#decision").textContent.length > 0);
  return {page, errors};
}

async function runMatrix(browser, width, locale) {
  const {page,errors}=await load(browser,width,locale);
  const ko = locale==="ko-KR";
  for(const heading of await page.locator("summary").all()) await heading.click();
  for(const mode of ["proposal","active","revoked"]){
    await page.locator("#permission").selectOption(mode);
    for(const scenario of ["valid","shipping","empty","expired","superseded"]){
      await page.locator("#scenario").selectOption(scenario);
      await page.locator("#run").click();
      const expected = mode==="active" && scenario==="valid";
      const value = await page.locator("#decision").textContent();
      assert.equal(value,ko ? (expected?"한 번 알릴 수 있음":"알림 보류") :
        (expected?"Eligible for one alert":"Stay silent"));
      assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth),width);
      const verified = JSON.parse(await page.locator("#verified").textContent());
      assert.equal(verified === null,mode !== "active");
    }
  }
  const trace=page.locator(".trace button");
  assert.equal(await trace.count(),4);
  for(const [i,words] of (ko?["90만","3번","68만","멈췄"]:["900,000","revision 3","680,000","no further"]).entries()){
    await trace.nth(i).click();
    assert.ok((await page.locator("#explain").textContent()).includes(words));
    assert.equal(await page.locator(".trace button[aria-pressed=true]").count(),1);
  }
  await page.locator("#language").click();
  assert.match(await page.locator("#explain").textContent(),ko?/no further/:/멈췄/);
  assert.equal(await page.locator("header a").getAttribute("href"),"index.html?lang="+(ko?"en":"ko"));
  assert.equal(await page.locator("#decision").textContent(),ko?"Stay silent":"알림 보류");
  assert.deepEqual(errors,[]);
  await page.close();
  console.log("PASS",locale,width,"15 independent UI scenarios");
}

async function runNative(browser) {
  const {page,errors}=await load(browser,1280,"en-US");
  await page.waitForFunction(()=>!document.querySelector("#status").textContent.startsWith("Checking"));
  assert.match(await page.locator("#status").textContent(),/registered through document\.modelContext$/);
  // The browser's experimental test API invokes the registered handlers.
  const native = await page.evaluate(async()=>{
    const api = navigator.modelContextTesting;
    const names = api.listTools().map(t=>t.name).sort();
    const quote = JSON.parse(await api.executeTool("read_current_offer","{}"));
    const proposal = JSON.parse(await api.executeTool("propose_offer_watch","{}"));
    window.dispatchEvent(new Event("pagehide"));
    return {names,quote,proposal,remaining:api.listTools().length};
  });
  assert.deepEqual(native.names,["propose_offer_watch","read_current_offer"]);
  const current={merchant:"demo",sku:"Q",currency:"KRW",version:1};
  assert.deepEqual(native.quote,{...current,total:1000000,stock:true,valid_until:1798200900});
  assert.deepEqual(native.proposal,{...current,state:"proposal"});
  assert.equal(native.remaining,0);
  assert.deepEqual(errors,[]);
  await page.close();
  console.log("PASS document.modelContext registration, native execution and cleanup");
}

(async()=>{
  const stable=await chromium.launch({headless:true});
  try {
    console.log("Chromium",stable.version());
    await runMatrix(stable,1280,"en-US");
    await runMatrix(stable,360,"ko-KR");
  } finally { await stable.close(); }
  const experimental=await chromium.launch({headless:true,args:[
    "--enable-experimental-web-platform-features","--enable-features=WebMCP,WebMCPTesting"
  ]});
  try { await runNative(experimental); }
  finally { await experimental.close(); }
})().catch(error=>{console.error(error);process.exitCode=1;});
