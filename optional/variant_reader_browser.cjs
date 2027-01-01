"use strict";
const { fixture } = require("./variant_reader.cjs");
const { chromium } = require("playwright");
const { createHash } = require("node:crypto");
async function main() {
  const pages = fixture();
  const browser = await chromium.launch({ headless: true });
  try {
    const page = await browser.newPage({
      javaScriptEnabled: false,
      offline: true,
      serviceWorkers: "block",
    });
    const requests = [];
    page.on("request", (r) => requests.push(r.url()));
    await page.route("**/*", (r) => r.abort());
    const samples = [];
    for (const body of pages) {
      await page.setContent(body);
      const select = page.locator("select");
      const options = await select.locator("option").allTextContents();
      const before = await select.evaluate((s) => [
        s.selectedIndex,
        s.options[1].disabled,
      ]);
      const table = page.locator("table");
      const visible = await table.isVisible();
      const closed = page.locator("details:not([open]) summary");
      if (await closed.count()) await closed.click();
      const expanded = await table.isVisible();
      await select.selectOption({ index: options.length - 1 });
      const after = await select.evaluate(
        (s) => s.selectedOptions[0].textContent,
      );
      samples.push({
        sha256: createHash("sha256").update(body).digest("hex"),
        options,
        before,
        visible,
        expanded,
        after,
      });
    }
    if (requests.length) throw new Error("Unexpected external request");
    process.stdout.write(
      JSON.stringify({
        chromium: browser.version(),
        requests: requests.length,
        samples,
      }) + "\n",
    );
  } finally {
    await browser.close();
  }
}
main().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
