"use strict";
// Optional offline Playwright check for the Product inspector and its Replay handoff.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const {pathToFileURL} = require("node:url");
const {chromium} = require("playwright");
const reader = require("../docs/offer.js");
const {replay} = require("../docs/replay-core.js");
const merchant = process.argv.includes("--merchant");
const packed = merchant || process.argv.includes("--packed");
const base = pathToFileURL(path.resolve(__dirname,
  merchant ? "../artifacts/OfferWatch-Check.ko.html" :
    packed ? "../artifacts/OfferWatch-Replay.html" : "../docs/replay.html"));
const allowed = new Set([base.href]);
if (!packed) {
  for (const f of ["site.css","replay.css","audit-core.js","replay-core.js","replay-data.js",
    "offer.js","offer-ui.js","replay-ui.js"]) allowed.add(new URL(f, base).href);
}

async function download(page, selector, name) {
  const [file] = await Promise.all([page.waitForEvent("download"), page.click(selector)]);
  assert.equal(file.suggestedFilename(), name);
  const text = fs.readFileSync(await file.path(), "utf8");
  await file.delete();
  assert.doesNotMatch(text, /private-marker|example\.invalid|<script/i);
  return JSON.parse(text);
}

async function layouts(page) {
  for (const width of [320,360,390,540,541,795,796,950,951,1024,1440]) {
    await page.setViewportSize({width,height:800});
    const overflow = await page.evaluate(() => {
      const elements = document.querySelectorAll("html,#offer,.offer-grid,.offer-grid section,#offer .buttons,#o-result,#o-score,#o-note");
      return [...elements].filter(n => n.scrollWidth > n.clientWidth+1).map(n => n.id || n.className || n.tagName);
    });
    assert.deepEqual(overflow, [], "Overflow at " + width + " px in " + overflow);
  }
}

async function check(browser, lang) {
  const context = await browser.newContext({offline:true, serviceWorkers:"block",
    locale:lang === "en" ? "ko-KR" : "en-US"});
  const errors = [];
  context.on("request", req => {
    const url = new URL(req.url());
    url.search = url.hash = "";
    if (!allowed.has(url.href) && url.protocol !== "blob:") errors.push(req.url());
  });
  const page = await context.newPage();
  page.setDefaultTimeout(6000);
  page.on("pageerror", e => errors.push(e.message));
  page.on("console", m => { if (m.type() === "error") errors.push(m.text()); });
  await page.goto(merchant && lang === "ko" ? base.href : base.href + "?lang=" + lang + "#offer");
  const t = (en, ko) => lang === "en" ? en : ko;
  const select = (name, value) => page.selectOption("#o-" + name, value);
  const fill = (name, value) => page.fill("#o-" + name, value);
  const run = () => page.click("#o-run");
  const value = name => page.inputValue("#o-" + name);
  const score = async expected => {
    assert.equal(await page.textContent("#o-error"), "");
    assert.ok(await page.isVisible("#o-result"));
    assert.equal(await page.textContent("#o-score"), expected);
  };
  const stale = async () => {
    assert.ok(await page.isHidden("#o-result"));
    assert.ok(await page.isDisabled("#o-save"));
    assert.ok(await page.isDisabled("#o-transfer"));
    assert.equal(await page.textContent("#o-score"), "");
  };
  const cleared = async () => {
    assert.equal(await value("proof"), "unknown");
    assert.deepEqual(await Promise.all(["total","until"].map(value)), ["",""]);
    assert.ok(await page.isHidden("#o-record"));
  };
  assert.equal(await page.getAttribute("html","lang"), lang);
  assert.equal(await page.isVisible("#o-mode"), true);
  assert.equal(await value("mode"), "1");
  await score(t("Incorrect alert → Correct silence", "오알림 → 정상 미표시"));
  assert.match(await page.textContent("#o-note"), /₩10,000/);
  await layouts(page);
  await select("mode","usd");
  await score(t("Incorrect alert → Correct silence", "오알림 → 정상 미표시"));
  assert.match(await page.textContent("#o-note"), /\$42\.98 → \$42\.99/);
  assert.match(await page.textContent("#o-note"), /\$0\.01/);
  await layouts(page);
  await page.uncheck("#o-tax");
  await run();
  await stale();
  assert.match(await page.textContent("#o-error"), t(/taxes/, /세금/));
  await select("mode","expiry");
  await score(t("Missed → Valid alert","누락 → 유효 알림"));
  await page.click("#o-transfer");
  const usRow = JSON.parse(await page.inputValue("#raw"))[0];
  assert.deepEqual([usRow.currency,usRow.ceiling,usRow.checks[0].after.total],["USD",4298,4298]);
  await select("scope","KRW");
  await cleared();
  assert.equal(await value("price"),"");
  assert.equal(await value("cap"),"");
  await select("mode","0");
  await score(t("Missed → Valid alert","누락 → 유효 알림"));
  assert.match(await page.textContent("#o-info"), t(/Missing shipping/,/배송비 누락/));
  await page.click("#lang");
  assert.equal(await page.textContent("#o-score"), t("누락 → 유효 알림","Missed → Valid alert"));
  await page.click("#lang");
  const initial = await page.inputValue("#raw");
  await fill("sku","SKU-PUBLIC");
  await stale();
  await cleared();
  assert.equal(await value("mode"), "own");
  assert.equal(await value("html"), "");
  await page.click("#o-new");
  assert.equal(await value("sku"), "");

  const at = "2030-01-01T09:00+09:00", until = "2030-01-01T09:02+09:00";
  const sku = "SKU-PUBLIC", proposed = {price:8100, shipping:1700, stock:true, until};
  const original = reader.product(sku, {...proposed, shipping:0});
  original.name = "private-marker";
  original.url = "https://example.invalid/private-marker";
  const script = '<script type="application/ld+json">' + JSON.stringify(original) + '</script>';
  const html = '<html><head><script>window.ranImportedScript = true</script>' +
    '<script src="https://example.invalid/code"></script>' + script + '</head>' +
    '<body><img id="imported-image" src="https://example.invalid/photo" onerror="window.ranImportedScript = true">' +
    '<iframe src="https://example.invalid/frame"></iframe></body></html>';
  await fill("html",html);
  await fill("sku",sku);
  await fill("at",at);
  await page.click("#o-read");
  assert.match(await page.textContent("#o-info"), /₩8,100/);
  await page.click("#o-fill");
  assert.deepEqual(await Promise.all(["price","fee","stock","end","cap"].map(value)),
    ["8100","0","yes","2030-01-01T00:02:00Z",""]);
  await stale();
  await cleared();
  for (const [field, text] of Object.entries({price:"8100",fee:"1700",cap:"10123",end:until,delay:"17"})) {
    await fill(field,text);
  }
  await select("stock","yes");
  await run();
  await score(t("Unknown → Unknown","판정 불가 → 판정 불가"));
  assert.match(await page.textContent("#o-note"), t(/independent evidence/, /별도 결제 근거/));
  await select("proof","no");
  await stale();
  await run();
  await score(t("Incorrect alert → Incorrect alert","오알림 → 오알림"));
  await select("proof","yes");
  await fill("total","9800");
  await fill("until",until);
  await run();
  await score(t("Incorrect alert → Valid alert","오알림 → 유효 알림"));
  await layouts(page);
  assert.equal(await page.inputValue("#raw"), initial);
  const expected = reader.compare({sku, at, ceiling:10123, proposed,
    current:[original], checkout:{total:9800,until}});
  const proposal = await download(page, "#o-save", "offerwatch-proposal.json");
  assert.deepEqual(proposal, expected.item);
  assert.doesNotMatch(JSON.stringify(proposal), /10123|9800|checkout|ceiling/);
  await page.click("#o-transfer");
  assert.equal(await page.inputValue("#preset"), "local");
  assert.equal(await page.inputValue("#delay"), "17");
  assert.deepEqual(JSON.parse(await page.inputValue("#raw")), [expected.row]);
  assert.equal(await page.locator("#pick option").count(), 1);
  assert.equal(await page.isVisible("#gate.pass"), false);
  const report = await download(page, "#export", "offerwatch-replay.json");
  assert.deepEqual(report, replay([expected.row],17));
  assert.doesNotMatch(JSON.stringify(report), /SKU-PUBLIC|10123|9800/);

  await fill("fee","0");
  await stale();
  await run();
  await score(t("Incorrect alert → Incorrect alert","오알림 → 오알림"));
  assert.deepEqual(JSON.parse(await page.inputValue("#raw")), [expected.row]);
  await fill("delay","86401");
  await run();
  await stale();
  assert.match(await page.textContent("#o-error"), /86,400/);
  await fill("delay","86400");
  await run();
  await score(t("Missed → Missed","누락 → 누락"));
  await fill("html",JSON.stringify(original));
  await cleared();
  await stale();
  await run();
  await score(t("Unknown → Unknown","판정 불가 → 판정 불가"));
  const linked = reader.product(sku, proposed);
  const domestic = {...linked.offers.shippingDetails, "@id":"#domestic"};
  linked.offers.shippingDetails = {"@id":"#domestic"};
  const graph = {"@context":"https://schema.org", "@graph":[linked, domestic]};
  await fill("html",JSON.stringify(graph));
  await page.click("#o-read");
  assert.match(await page.textContent("#o-info"), /₩9,800/);
  linked.offers.shippingDetails["@id"] = "https://example.invalid/private-marker";
  for (const bad of ['{"name":"private-marker",', script+script, script.repeat(33),
    JSON.stringify(graph),
    '<script type="application/ld+json" src="https://example.invalid/deferred"></script>']) {
    await fill("html",bad);
    await stale();
    await run();
    await stale();
    const error = await page.textContent("#o-error");
    assert.match(error, t(/[a-z]/i, /[가-힣]/));
    assert.doesNotMatch(error, /private-marker|example\.invalid/);
    assert.equal(await page.textContent("#o-info"), "");
  }
  assert.equal(await page.evaluate(() => window.ranImportedScript), undefined);
  assert.equal(await page.locator("#imported-image, iframe").count(), 0);
  assert.equal(page.frames().length, 1);
  assert.doesNotMatch(await page.locator("body").innerText(), /private-marker|example\.invalid/);
  assert.doesNotMatch(await page.evaluate(() => JSON.stringify([localStorage,sessionStorage,history.state,location.href])),
    /private-marker|SKU-PUBLIC|example\.invalid|10123/);
  assert.deepEqual(errors, []);
  await context.close();
  console.log("PASS", lang, "samples, inert HTML, checkout, downloads, replay, edits, privacy and layout");
}

(async () => {
  const browser = await chromium.launch();
  try {
    console.log("Offline Chromium", browser.version(), packed ? "packed" : "normal");
    for (const lang of ["en","ko"]) await check(browser,lang);
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
