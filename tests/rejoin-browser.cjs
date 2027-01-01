"use strict";
const { chromium } = require("playwright"),
  assert = require("node:assert/strict"),
  path = require("node:path"),
  fs = require("node:fs");
const H = require("../tools/rejoin_serve.cjs"),
  M = require("../tools/meter.cjs"),
  R = require("../tools/rejoin.cjs");
const rows = require("../examples/rejoin/offers.json");
const { once } = require("node:events");
async function exercise(browser, width, preview) {
  const source = H.feed();
  const host = await H.serve({ source, port: 0, approved: true });
  const p = await browser.newPage({ viewport: { width, height: 910 }, serviceWorkers: "block" });
  const network = [],
    errors = [];
  p.setDefaultTimeout(3000);
  p.on("request", (r) => network.push(r.url()));
  p.on("pageerror", (e) => errors.push(e.message));
  let state = M.start({
    scope: { store: "shop", country: "KR", currency: "KRW", edition: "winter" },
    pairs: rows[0].meter.products.map((x) => [x.id, x.sku]),
    duration: 1000,
    depth: 2,
    approved: true,
  });
  async function push(step) {
    const r = rows[step];
    if (state.validUntil >= Date.now())
      await new Promise((resolve) => setTimeout(resolve, state.validUntil - Date.now() + 10));
    state = M.observe(state, r.meter, Date.now()).state;
    source.publish(R.view(state, r.meter));
  }
  try {
    await p.goto(host.url);
    const fit = async () =>
      assert(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    const wait = async (id, text) =>
      p.waitForFunction(([i, t]) => document.getElementById(i).textContent.includes(t), [id, text]);
    await fit();
    assert.equal(source.size(), 0);
    for (const [id, v] of Object.entries({
      store: "shop",
      edition: "winter",
      item: "A0",
      price: "97000",
      total: "100000",
    }))
      await p.fill("#" + id, v);
    await push(0);
    await p.click("#connect");
    await wait("badge", "연결됨");
    await p.click("#connect");
    await wait("badge", "연결 끊김");
    await push(1);
    await push(2);
    await push(3);
    await p.click("#connect");
    await wait("outcome", "한도를 넘");
    assert.equal(await p.textContent("#sum"), "103,000원");
    await push(4);
    await wait("outcome", "후보입니다");
    assert.equal(await p.textContent("#sum"), "100,000원");
    await fit();
    if (preview && [1280, 360].includes(width))
      await p.screenshot({
        path: "artifacts/OfferWatch-rejoin-" + width + ".ko.png",
        fullPage: true,
      });
    await wait("outcome", "끝났");
    assert.equal(await p.textContent("#sum"), "");
    // Close an established stream without a stop event. Browser retries once
    // after 1s. The store has refreshed the same price while disconnected.
    const lost = Date.now();
    source.reset();
    assert.equal(source.size(), 0);
    state = M.observe(state, rows[5].meter, lost).state;
    const next = R.view(state, rows[5].meter);
    source.publish({ ...next, validUntil: lost + 3000 });
    await wait("outcome", "후보입니다");
    assert.equal(await p.textContent("#sum"), "100,000원");
    assert.equal(await p.textContent("#count"), "공지 3건");
    assert.equal(source.size(), 1);
    console.log(width, "automatic EventSource return in ms", Date.now() - lost);
    source.stop();
    await wait("badge", "종료");
    await p.click("#clear");
    assert.equal(await p.inputValue("#price"), "");
    assert.equal(await p.inputValue("#item"), "");
    assert.equal(await p.textContent("#count"), "공지 0건");
    assert.deepEqual(errors, []);
    assert.deepEqual(network.map((x) => x.slice(host.url.length)).sort(), [
      "/",
      "/frontier.js",
      "/offers",
      "/offers",
      "/offers",
      "/rejoin_ui.js",
    ]);
    console.log(width, "paused, returned, prices, expiry, stop, reset, no private inputs sent");
  } finally {
    await p.close();
    await host.close();
  }
}
async function demo(browser, preview) {
  const held = require("node:net").createServer();
  held.listen(0, "127.0.0.1");
  await once(held, "listening");
  const port = held.address().port;
  held.close();
  await once(held, "close");
  const node = require("node:child_process").spawn(
    process.execPath,
    [path.resolve(__dirname, "../tools/rejoin_serve.cjs"), "demo", String(port), "--allow-local"],
    { stdio: ["ignore", "pipe", "inherit"] },
  );
  try {
    const [line] = await Promise.race([
      once(node.stdout, "data"),
      once(node, "exit").then(() => {
        throw Error("server unavailable");
      }),
    ]);
    const url = String(line).trim();
    assert.equal(url, "http://127.0.0.1:" + port);
    const p = await browser.newPage({
      viewport: { width: 1280, height: 910 },
      serviceWorkers: "block",
    });
    await p.goto(url);
    assert.equal(await p.inputValue("#item"), "A0");
    await p.click("#connect");
    await p.waitForFunction(
      () => document.querySelector("#outcome").textContent.includes("카트와 일치"),
      null,
      { timeout: 9000 },
    );
    if (preview) await p.screenshot({ path: "artifacts/OfferWatch-rejoin.ko.png", fullPage: true });
    await p.click("#connect");
    await p.click("#connect");
    await p.waitForFunction(
      () => document.querySelector("#outcome").textContent.includes("카트와 일치"),
      null,
      { timeout: 3000 },
    );
    await p.click("#clear");
    await p.fill("#item", "A9");
    await p.click("#connect");
    assert.equal(await p.textContent("#badge"), "입력 확인");
    await p.close();
    console.log("demo CLI cart fixture and re-attach ok");
  } finally {
    if (node.exitCode === null) {
      node.kill("SIGTERM");
      await once(node, "exit");
    }
  }
}
(async () => {
  const b = await chromium.launch();
  const preview = process.argv.includes("--preview");
  try {
    if (preview) fs.mkdirSync("artifacts", { recursive: true });
    await demo(b, preview);
    await Promise.all([360, 570, 800, 1280].map((w) => exercise(b, w, preview)));
  } finally {
    await b.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
