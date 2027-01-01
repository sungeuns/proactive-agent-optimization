// NODE_PATH=<playwright node_modules> node optional/catch_renew_margin_browser.cjs
"use strict";
const assert = require("node:assert/strict");
const path = require("node:path");
const fs = require("node:fs");
const { pathToFileURL } = require("node:url");
const { chromium } = require("playwright");
const docs = path.resolve(__dirname, "../docs");
const file = "renew-margin.ko.html";
const checker = "downloads/offerwatch_margin.py";
const assets = [
  file,
  "renew-margin.js",
  "renew-margin.css",
  "renew-sift.css",
  "pulse.svg",
  "headset.svg",
  checker,
];
const local = pathToFileURL(docs + "/").href;
const prefix = "/proactive-agent-optimization/";

async function compare(page) {
  const observations = await page.evaluate(() => {
    const cases = [];
    const $ = (id) => document.getElementById(id);
    for (const send of [0, 100, 1000, 1200])
      for (const queue of [0, 340, 350, 440, 450, 900, 1200])
        for (const check of [0, 100, 800])
          for (const screen of [0, 260, 900])
            for (const cutoff of [0, 550, 2000, 4000])
              for (const second of [true, false]) {
                const input = { send, queue, check, screen, cutoff, second };
                for (const [id, v] of Object.entries(input)) {
                  if (id === "second") $(id).checked = v;
                  else $(id).value = v;
                }
                $("check").dispatchEvent(new Event("input", { bubbles: true }));
                const observed = [...document.querySelectorAll(".rule")].map(
                  (row) => [
                    row.dataset.hint,
                    row.dataset.confirmed,
                    row.dataset.state,
                  ],
                );
                cases.push([input, observed]);
              }
    return cases;
  });
  // Solve the two possible sale intervals independently from the page.
  for (const [input, observed] of observations) {
    const { send, queue, check, screen, cutoff, second } = input;
    const first = send + queue;
    const device = (margin) =>
      first + margin < 1000 ? "A" : second && first + margin < 4000 ? "B" : "";
    const triggers = [
      "A",
      send < 1000 ? "A" : second ? "B" : "",
      device(550),
      device(cutoff),
    ];
    const expected = triggers.map((hint) => {
      if (!hint) return ["", "", "skip"];
      const quote = (hint === "A" ? 0 : 2000) + first + check;
      const sale =
        quote < 1000 ? "A" : second && quote >= 2000 && quote < 6000 ? "B" : "";
      if (!sale) return [hint, "", "expired"];
      const gap = (sale === "A" ? 1000 : 6000) - quote;
      if (gap <= 550) return [hint, "", "short"];
      if (gap < screen + 300) return [hint, "", "late"];
      return [hint, sale, "alert"];
    });
    assert.deepEqual(observed, expected, JSON.stringify(input));
  }
  return observations.length;
}
async function run() {
  const browser = await chromium.launch();
  const server = require("node:http").createServer((req, res) => {
    const asset = assets.find((a) => req.url.split("?")[0] === prefix + a);
    if (req.method !== "GET" || !asset) return res.writeHead(404).end();
    const type = {
      ".html": "text/html; charset=utf-8",
      ".css": "text/css",
      ".js": "text/javascript",
      ".svg": "image/svg+xml",
      ".py": "text/plain",
    };
    res.setHeader("Content-Type", type[path.extname(asset)]);
    res.end(fs.readFileSync(path.join(docs, asset)));
  });
  try {
    server.listen(0, "127.0.0.1");
    await require("node:events").once(server, "listening");
    const base = "http://127.0.0.1:" + server.address().port + prefix;
    const page = await browser.newPage({ acceptDownloads: true });
    const errors = [];
    page.on("pageerror", (e) => errors.push(String(e)));
    page.on("console", (m) => {
      if (m.type() === "error") errors.push(m.text());
    });
    page.on("request", (request) => {
      if (![local, base].some((origin) => request.url().startsWith(origin)))
        errors.push(request.url());
    });
    let layouts = 0;
    for (const origin of [local, base]) {
      await page.goto(origin + file + (origin === base ? "?lang=en" : ""));
      await page.waitForSelector(".rule");
      assert.equal(
        await page.getAttribute("html", "lang"),
        origin === base ? "en" : "ko",
      );
      for (const lang of ["en", "ko"]) {
        if ((await page.getAttribute("html", "lang")) !== lang)
          await page.click("#language");
        assert.equal(
          await page.getAttribute("#lab", "href"),
          origin +
            "index.html" +
            (lang === "en" ? "?lang=en" : "") +
            "#evidence",
        );
        for (const width of [
          320, 360, 390, 595, 596, 768, 795, 796, 970, 971, 1280, 1440,
        ]) {
          await page.setViewportSize({ width, height: 820 });
          const ok = await page.evaluate(
            () =>
              document.documentElement.scrollWidth <= innerWidth &&
              [...document.images].every(
                (i) => i.complete && i.naturalWidth > 0,
              ) &&
              [...document.querySelectorAll(".rule svg")].every(
                (s) => s.clientWidth > 250,
              ) &&
              [...document.querySelectorAll(".range")].every(
                (e) => !!e.labels[0].textContent.trim(),
              ),
          );
          assert(ok, lang + " at " + width);
          layouts++;
        }
      }
      assert.equal(
        await page.getAttribute("#download", "href"),
        "./" + checker,
      );
      if (origin === local) {
        // A plain-text Python file can open as source in a local browser.
        const response = await page.goto(local + checker);
        assert.deepEqual(
          await response.body(),
          fs.readFileSync(path.join(docs, checker)),
        );
        continue;
      }
      const [download] = await Promise.all([
        page.waitForEvent("download"),
        page.click("#download"),
      ]);
      try {
        assert.equal(await download.failure(), null);
        assert.deepEqual(
          fs.readFileSync(await download.path()),
          fs.readFileSync(path.join(docs, checker)),
        );
      } finally {
        await download.delete();
      }
      for (const [preset, expected] of Object.entries({
        queue: "--BB",
        store: "-BBB",
        slow: "---B",
        single: "AAA-",
      })) {
        await page.click('[data-case="' + preset + '"]');
        const outcomes = await page
          .locator(".rule")
          .evaluateAll((rows) =>
            rows.map((r) => r.dataset.confirmed || "-").join(""),
          );
        assert.equal(outcomes, expected, preset);
        const ms = { queue: 660, store: 1200, slow: 300, single: 200 }[preset];
        const at = new Date(Date.UTC(2027, 0, 1, 3) + ms).toISOString();
        assert.equal(
          await page.textContent("#checkPage"),
          `python3 -I -B -S offerwatch_margin.py --sku CL-01 --at ${at} --margin-ms ${preset === "single" ? 2000 : 800} < product.html`,
        );
      }
      await page.click("summary");
      for (const flag of ["sold", "withdraw", "over"]) {
        await page.check("#" + flag);
        assert.equal(
          await page.locator('[data-state="' + flag + '"]').count(),
          3,
        );
        assert.equal(await page.locator('[data-state="alert"]').count(), 0);
        await page.uncheck("#" + flag);
      }
      await page.click("#reset");
      await page.focus("#queue");
      await page.keyboard.press("ArrowRight");
      assert.equal(await page.inputValue("#queue"), "570");
      assert.equal(await page.locator('[aria-pressed="true"]').count(), 0);
    }
    const count = await compare(page);
    assert.deepEqual(errors, []);
    console.log(
      "Offer margins verified",
      count,
      "timing cases,",
      layouts,
      "layouts, consent, stock, price and checker bytes on local and project URLs.",
    );
  } finally {
    server.close();
    await browser.close();
  }
}
run().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
