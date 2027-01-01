"use strict";
const { createInterface } = require("node:readline");
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const adapter = require("../tools/bookmark.cjs");
const send = (v) => process.stdout.write(JSON.stringify(v) + "\n");
async function main() {
  assert.deepEqual(process.argv.slice(2), ["--lab"]);
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({
      offline: true,
      serviceWorkers: "block",
    });
    await page.route("**/*", (route) => route.abort());
    await page.addScriptTag({ path: require.resolve("../tools/bookmark.cjs") });
    send({ ready: browser.version() });
    for await (const line of createInterface({ input: process.stdin })) {
      const x = JSON.parse(line);
      if (x === null) break;
      if (x.items) {
        const url = adapter.plan(x.items);
        assert.ok(url);
        send(x.reply ? adapter.review(x.items, x.reply) : url);
        continue;
      }
      send(
        await page.evaluate(({ html, url, price }) => {
          const doc = new DOMParser().parseFromString(html, "text/html");
          const item = globalThis.OfferWatchBookmark.capture(doc, url);
          const related = [...doc.querySelectorAll("[data-product_id]")]
            .map((node) => Number(node.getAttribute("data-product_id")))
            .filter(Number.isSafeInteger);
          const observation = { item, related: [...new Set(related)] };
          if (price) {
            const products = [
              ...doc.querySelectorAll('script[type="application/ld+json"]'),
            ]
              .flatMap((tag) => {
                const j = JSON.parse(tag.textContent);
                return j["@graph"] || [j];
              })
              .filter((p) => p["@type"] === "Product");
            if (products.length !== 1) throw Error("expected a Product");
            const spec = products[0].offers[0].priceSpecification;
            if (spec.length !== 1 || spec[0].priceCurrency !== "KRW")
              throw Error("expected one price");
            observation.unit = Number(spec[0].price);
          }
          return observation;
        }, x),
      );
    }
  } finally {
    await browser.close();
  }
}
main().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
