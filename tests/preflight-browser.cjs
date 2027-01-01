"use strict";
// Optional Chromium smoke test. Pipe {get, ko, en, invalid} as JSON from the
// disposable WooCommerce lab. Each value is the plugin's rendered HTML fragment.
const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const {chromium} = require("playwright");

// Approximate the admin page's base styles without loading WordPress assets.
// Keep the form and table sizing rules from the actual plugin.
function shell(fragment, lang) {
  return `<!doctype html><html lang="${lang}"><head>
    <meta charset="utf-8">
    <meta http-equiv="Content-Security-Policy"
          content="default-src 'none'; style-src 'unsafe-inline'; form-action 'none'; base-uri 'none'">
    <style>
      body{background:#f0f0f1;color:#1d2327;margin:16px;font:14px/1.5 system-ui,sans-serif}
      h1{font-size:24px;font-weight:500}
      .button{padding:6px 12px;border:1px solid #2271b1;border-radius:3px}
      .button-primary{background:#2271b1;color:white}
      .widefat{background:white;border-collapse:collapse;width:100%}
      .widefat th,.widefat td{text-align:left;padding:8px 10px;border-bottom:1px solid #ddd}
      .striped tbody tr:nth-child(odd){background:#f6f7f7}
      textarea{padding:6px;box-sizing:border-box}
    </style>
    </head><body>${fragment}</body></html>`;
}

async function check(page, key, fragment, width) {
  assert.equal(typeof fragment, "string", "Missing lab response for "+key);
  await page.setContent(shell(fragment, key === "ko" ? "ko" : "en"));
  const form = page.locator("form");
  const plan = form.locator("textarea#ow_plan[name=ow_plan][required]");
  const submit = form.getByRole("button", {name:/\S/});
  assert.equal(await form.count(), 1);
  assert.equal(await form.evaluate(node=>node.method), "post");
  assert.equal(await plan.isVisible(), true);
  assert.equal(await form.getByRole("textbox", {name:/\S/}).count(), 1);
  assert.ok(await form.locator("input[type=hidden][name=ow_token]").inputValue());
  assert.equal(await submit.evaluate(node=>node.type), "submit");
  assert.equal(await submit.isEnabled(), true);

  // No active markup should be introduced by a rejected plan. A captured
  // fragment can't initiate navigation or submit to the original admin URL.
  assert.equal(await page.locator("script,iframe,img,object,embed,meta[http-equiv=refresh i]").count(), 0);
  assert.equal(await page.evaluate(()=>Array.from(document.querySelectorAll("body *")).some(
    node=>node.getAttributeNames().some(name=>name.startsWith("on")))), false);
  const valid = key === "ko" || key === "en";
  assert.equal(await page.locator("#ow-results").count(), valid ? 1 : 0);
  const value = await plan.inputValue();
  if (valid) {
    const heading = key === "ko" ? /행사 일정 확인/ : /Check sale schedules/;
    assert.equal(await page.getByRole("heading", {name:heading}).isVisible(), true);
    const [header, ...rows] = value.trim().split(/\r?\n/);
    assert.equal(header, "SKU,Date sale price starts,Date sale price ends");
    const results = page.locator("#ow-results table tbody tr[data-state]");
    const rendered = await results.evaluateAll(nodes=>nodes.map(node=>({
      state:node.dataset.state, text:node.innerText
    })));
    assert.ok(rows.length >= 2);
    assert.equal(rendered.length, rows.length);
    for (const state of ["match", "different"]) {
      assert.ok(rendered.some(row=>row.state === state), "Missing schedule state "+state);
    }
    rows.forEach((row, i)=>{
      const [sku] = row.split(",");
      assert.match(sku, /^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/);
      assert.ok(rendered[i].text.split(/\s+/).includes(sku), "Missing SKU in row "+(i+1));
    });
  } else {
    assert.equal(value.length, 0, key+" must open an empty form");
  }
  assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth <= innerWidth+1),
    key+" overflows the viewport at "+width);
  if (key === "ko" && width === 1200 && process.env.OW_SHOT) {
    await page.screenshot({path:process.env.OW_SHOT, fullPage:true});
  }
  // Follow native keyboard focus order without submitting a request.
  await plan.focus();
  for (let i=0; i<6; i++) {
    await page.keyboard.press("Tab");
    if (await submit.evaluate(node=>document.activeElement === node)) return;
  }
  assert.fail("Submit button unreachable by keyboard");
}

(async ()=>{
  const fragments = JSON.parse(readFileSync(0, "utf8"));
  const browser = await chromium.launch({headless:true});
  try {
    for (const width of [390, 1200]) {
      const context = await browser.newContext({
        viewport:{width,height:900}, offline:true, serviceWorkers:"block", javaScriptEnabled:false
      });
      let requests = 0;
      context.on("request", ()=>requests++);
      await context.route("**/*", route=>route.abort());
      const page = await context.newPage();
      page.setDefaultTimeout(4000);
      for (const key of ["get", "ko", "en", "invalid"]) await check(page, key, fragments[key], width);
      assert.equal(page.url(), "about:blank");
      assert.equal(context.pages().length, 1);
      assert.equal(requests, 0);
      await context.close();
    }
  } finally {
    await browser.close();
  }
  console.log("OfferWatch admin fragments passed offline in Chromium at 390 and 1200 px.");
})().catch(error=>{
  console.error(error);
  process.exitCode = 1;
});
