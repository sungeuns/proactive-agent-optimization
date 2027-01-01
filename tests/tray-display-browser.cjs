"use strict";
const { chromium } = require("playwright");
const path = require("node:path"),
  assert = require("node:assert/strict");
const { pathToFileURL } = require("node:url");
const url = pathToFileURL(path.resolve(__dirname, "../docs/tray-display.ko.html")).href;
const { stores } = require("../results/measured/tray-display.json");
async function exercise(b, width) {
  const p = await b.newPage({
    viewport: { width, height: 910 },
    offline: true,
    serviceWorkers: "block",
  });
  const errors = [],
    network = [];
  p.on("request", (r) => network.push(r.url()));
  p.on("pageerror", (e) => errors.push(e.message));
  p.setDefaultTimeout(5000);
  try {
    await p.goto(url);
    assert.equal(await p.textContent("#clock"), "1,000 ms");
    assert.equal(await p.locator("#cells .ok").count(), 25);
    if (process.argv.includes("--preview") && width === 1280)
      await p.screenshot({
        path: path.resolve(__dirname, "../artifacts/OfferWatch-tray-display.ko.png"),
        fullPage: true,
      });
    for (let i = 0; i < 2; i++) {
      await p.selectOption("#shop", String(i));
      const count = await p.evaluate((shop) => {
        const el = (id) => document.getElementById(id);
        function set(id, value) {
          el(id).value = value;
          el(id).dispatchEvent(new Event(id === "time" ? "input" : "change"));
        }
        let checks = 0;
        const ok = (state, msg) => {
          if (!state) throw Error(msg + " " + innerWidth + "px " + el("time").value + " ms");
        };
        for (const [key, record] of Object.entries(shop.cases)) {
          set("pick", key);
          const stamps = record.screen.stamps;
          const points = new Set([
            0,
            1,
            350,
            1000,
            3000,
            6000,
            ...Object.values(stamps).flatMap(([, a, b]) => [a, b, b + 1]),
          ]);
          for (const ms of points) {
            set("time", ms);
            ok(
              !document.documentElement.scrollWidth ||
                document.documentElement.scrollWidth <= innerWidth,
              "overflow",
            );
            ok(el("cost").textContent.includes(record.total.toLocaleString("ko-KR") + " B"), "cost");
            for (const s of document.querySelectorAll(".stripe")) {
              const raw = shop.cases[s.dataset.id].screen.stamps;
              const n = Object.values(raw).filter((x) => x[2] < ms).length;
              ok(
                Number(s.querySelector("b").textContent) === n &&
                  s.querySelectorAll(".filled").length === n,
                "count",
              );
            }
            const cells = Array.from(document.querySelectorAll(".cell"));
            ok(cells.length === 25, "count");
            for (const [j, cell] of cells.entries()) {
              const id = record.screen.entries[j][0];
              const stamp = stamps[id],
                shown = !!stamp && stamp[2] < ms;
              ok(
                cell.firstChild.textContent === id && cell.classList.contains("ok") === shown,
                "display",
              );
              ok(
                cell.querySelector("strong").textContent ===
                  (shown ? stamp[0] : key === "changed" ? "표시 보류" : "—"),
                "total",
              );
              if (shown)
                ok(cell.lastChild.textContent === stamp[2].toLocaleString("ko-KR") + " ms", "stamp");
            }
            checks++;
          }
        }
        return checks;
      }, stores[i]);
      console.log(width, i, count, "replays");
    }
    await p.click('[data-at="350"]');
    assert.equal(await p.locator('[data-id="lead"] .filled').count(), 5);
    await p.click("#play");
    await p.waitForFunction(() => Number(document.getElementById("time").value) > 160);
    await p.click("#play");
    const mark = await p.inputValue("#time");
    await p.waitForTimeout(80);
    assert.equal(await p.inputValue("#time"), mark);
    await p.click("#play");
    await p.waitForFunction((v) => Number(document.getElementById("time").value) > Number(v), mark);
    await p.click('[data-at="6000"]');
    await p.waitForTimeout(40);
    assert.equal(await p.inputValue("#time"), "6000");
    assert.deepEqual(errors, []);
    assert.deepEqual(network, [url]);
  } finally {
    await p.close();
  }
}
(async () => {
  const b = await chromium.launch();
  try {
    await Promise.all([360, 570, 800, 1280].map((w) => exercise(b, w)));
  } finally {
    await b.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
