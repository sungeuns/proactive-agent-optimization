"use strict";
const fs = require("node:fs"),
  assert = require("node:assert/strict");
const readline = require("node:readline");
(async () => {
  const browser = await require("playwright").chromium.launch();
  try {
    const observer = fs.readFileSync(
      "tools/offerwatch_renew_show_browser.js",
      "utf8",
    );
    const input = readline.createInterface({ input: process.stdin });
    console.log(browser.version());
    for await (const raw of input) {
      const h = JSON.parse(raw);
      const page = await browser.newPage({
        offline: true,
        viewport: { width: 390, height: 820 },
      });
      const requests = [];
      page.on("request", (r) => requests.push(r.url()));
      await page.setContent(
        '<html lang="ko"><body><p id="notice" style="font:18px system-ui;background:#142f39;color:white;padding:20px"></p></body></html>',
      );
      await page.addScriptTag({ content: observer });
      const data = await page.evaluate(async (handle) => {
        const card = document.getElementById("notice");
        card.textContent = OfferDisplay.text(handle);
        const points = await OfferDisplay.observe(card, handle);
        return [card.innerText, points, Date.now()];
      }, h);
      assert.equal(requests.length, 0);
      await page.close();
      console.log(JSON.stringify(data));
    }
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
