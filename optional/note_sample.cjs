"use strict";

// Capture the actual copyable HTML from the offline seller tool, not a reimplementation.
const {resolve} = require("node:path");
const {pathToFileURL} = require("node:url");
const {chromium} = require("playwright");
const assert = require("node:assert/strict");

(async () => {
  const browser = await chromium.launch({headless: true});
  try {
    const context = await browser.newContext({offline:true,serviceWorkers:"block",
      locale:"ko-KR",timezoneId:"Asia/Seoul",viewport:{width:1280,height:1024}});
    const page = await context.newPage();
    const url = pathToFileURL(resolve(__dirname, "../docs/sale-note.ko.html")).href;
    const unexpected = [];
    page.on("request", req => { if (req.url() !== url) unexpected.push(req.url()); });
    await page.goto(url);
    const paragraph = await page.locator("#output").inputValue();
    assert.ok(paragraph.startsWith("<p>SKU Q "));
    if (process.env.OW_NOTE_PREVIEW) {
      await page.screenshot({path:process.env.OW_NOTE_PREVIEW,fullPage:true});
    }
    await page.locator("#withOffer").check();
    const full = await page.locator("#output").inputValue();
    assert.ok(full.startsWith(paragraph + "\n<script"));
    assert.deepEqual(unexpected,[]);
    await page.locator("#paragraph").check();
    const schedules = [];
    for(let minute=1;minute<=6;minute++){
      await page.locator("#start").fill("14:0"+minute);
      await page.locator("#end").fill("14:0"+(minute+2));
      const snippet = await page.locator("#output").inputValue();
      assert.ok(snippet.startsWith("<p>SKU Q "));
      schedules.push(snippet);
    }
    assert.equal(schedules[0], paragraph);
    assert.deepEqual(unexpected,[]);
    process.stdout.write(JSON.stringify({paragraph,full,schedules}));
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode=1; });
