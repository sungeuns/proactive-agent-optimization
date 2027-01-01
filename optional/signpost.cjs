"use strict";
// Parse the theme's exact output offline. Never execute a script supplied by the store.
const assert = require("node:assert/strict");
const { createInterface } = require("node:readline");
const { chromium } = require("playwright");
const send = v => process.stdout.write(JSON.stringify(v) + "\n");
async function main() {
  assert.deepEqual(process.argv.slice(2), ["--lab"]);
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ offline: true, serviceWorkers: "block" });
    const unexpected = [];
    page.on("request", () => unexpected.push("network"));
    page.on("pageerror", () => unexpected.push("script"));
    await page.addScriptTag({ path: require.resolve("../tools/signpost.cjs") });
    send({ready: browser.version()});
    for await (const line of createInterface({input:process.stdin})) {
      const row = JSON.parse(line);
      if (row === null) break;
      const response = await page.evaluate(({html, watch, doc, snapshot, watches}) => {
        const dom = new DOMParser().parseFromString(html,"text/html");
        const links = [...dom.head.querySelectorAll("link")].map(el =>
          Object.fromEntries([...el.attributes].map(a => [a.name,a.value])));
        const hints = links.filter(l => Object.hasOwn(l, "data-offerwatch"));
        const now = snapshot?.observed || 0;
        const plan = Signpost.discover(watch, links, now);
        const selected = Signpost.pick(plan, snapshot, now);
        const verified = Signpost.verify(plan, doc, now);
        const reused = (watches || []).map(w =>
          Signpost.pick(w.id === watch.id ? plan : Signpost.reuse(plan, w, now), snapshot, now));
        return {hints, coverage:plan?.coverage || null, selected, verified, reused,
          title: dom.title, h1: dom.querySelector("h1")?.textContent,
          price: dom.querySelector(".price, .wc-block-components-product-price")?.textContent,
          expired: Signpost.pick(plan,snapshot,snapshot?.until) === null,
          conflict: Signpost.discover(watch, links.concat(hints), now) === null};
      }, row);
      assert.deepEqual(unexpected, []);
      send(response);
    }
  } finally { await browser.close(); }
}
main().catch(e => {console.error(e); process.exitCode=1;});
