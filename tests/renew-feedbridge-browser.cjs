"use strict";
const fs = require("node:fs"),
  assert = require("node:assert/strict"),
  path = require("node:path"),
  { createHash } = require("node:crypto"),
  { pathToFileURL } = require("node:url"),
  { runInNewContext, Script } = require("node:vm");
const root = path.resolve(__dirname, "..");
const source = path.join(root, "docs/renew-feedbridge.ko.html");
const copy = process.env.OW_FEEDBRIDGE_COPY || source;
const html = fs.readFileSync(copy, "utf8");
assert.equal(html, fs.readFileSync(source, "utf8"));
assert.match(html, /default-src 'none';.*connect-src 'none'/);
assert.match(html, /<section id="follow">/);
const followRaw = fs.readFileSync(
  path.join(root, "results/measured/catch-renew-feedbridge-follow.json"),
);
assert.equal(
  createHash("sha256").update(followRaw).digest("hex"),
  "c454c43510d855a617874da3555fd765308f18c82bdece75b6af5c3ba6e04340",
);
const followRows = JSON.parse(followRaw).records;
for (const k of [
  "direct",
  "reserve",
  "paired",
  "late",
  "lateReserve",
  "latePaired",
]) {
  const hits = followRows.filter((r) => k in r.view.seen).length;
  const reads = followRows.filter((r) => r.tick >= 0 && k in r.chosen).length;
  assert.ok(
    html
      .split('<section id="follow">')[1]
      .split("</section>")[0]
      .includes(hits + "건(" + reads + "회)"),
  );
}
assert.doesNotMatch(
  html,
  /\.innerHTML|document\.write|localStorage|sessionStorage|fetch\(|XMLHttpRequest|WebSocket|sendBeacon|<link\s|<[^>]+ src=/,
);
const { SOURCE, offers, inspect, summary, price, label } = runInNewContext(
  html.match(/<script id="model">([\s\S]*?)<\/script>/)[1] +
    "\n;({SOURCE,offers,inspect,summary,price,label})",
);
new Script(html.match(/<script>([\s\S]*?)<\/script>/)[1]);
const clean = (v) => JSON.parse(JSON.stringify(v));
const raw = fs.readFileSync(
  path.join(root, "results/measured/catch-renew-feedbridge.json"),
);
assert.equal(
  createHash("sha256").update(raw).digest("hex"),
  "d9887f9640a6682d49c009a3cfe0bdd13740f49bc1070a51c2125f0208b6ac7e",
);
const { records, base, cost } = JSON.parse(raw);
// Reconstruct score(data) from the trace. Pin the independent Python result using
// sha256(json.dumps(f.score(data),separators=(",",":")).encode()).hexdigest().
const score = {};
for (const name of Object.keys(records[0].chosen)) {
  const r = (score[name] = {
    reads: 0,
    hits: [],
    wrong: [],
    late: [],
    duplicates: [],
    observed: [],
  });
  for (const { tick, chosen, view, ack } of records) {
    const [a, b] =
      offers.find(([start, stop]) => tick >= start && tick < stop) || [];
    if (name in chosen) {
      if (tick >= 0) r.reads++;
      if (a != null && !r.observed.includes(a)) r.observed.push(a);
    }
    if (name in view.seen) {
      if (a == null || view.seen[name] !== price(tick)) r.wrong.push(tick);
      else if (ack >= base + b * 1000) r.late.push(tick);
      else if (r.hits.includes(a)) r.duplicates.push(tick);
      else r.hits.push(a);
    }
  }
  r.missed = offers.map(([a]) => a).filter((a) => !r.hits.includes(a));
  r.unarmed = r.missed.filter((a) => r.observed.includes(a));
}
assert.equal(
  createHash("sha256").update(JSON.stringify(score)).digest("hex"),
  "ff4f300ec1dee71f1192fd604cd784c02f5fc399f8c14c169e7a1c7bea101e93",
);
assert.equal(offers.length, 13);
assert.deepEqual(Object.keys(SOURCE.arms), Object.keys(score));
const win = (t) => offers.findIndex(([a, b]) => a <= t && t < b);
for (const r of records) {
  const cart =
    r.tick % 2
      ? Number(r.quote.match(/Total (\d+) KRW/)[1])
      : JSON.parse(r.quote).quote.basket_minor;
  assert.equal(cart, price(r.tick));
  assert.equal(win(r.tick) >= 0, cart <= 280000);
  if (Object.keys(r.view.seen).length > 0)
    assert.equal(SOURCE.ack[r.tick], r.ack - base - r.tick * 1000);
}
for (const [k, s] of Object.entries(score)) {
  const a = SOURCE.arms[k];
  assert.deepEqual(
    clean(a.reads),
    records.filter((r) => r.tick >= 0 && k in r.chosen).map((r) => r.tick),
  );
  assert.deepEqual(
    clean(a.shown),
    records.filter((r) => k in r.view.seen).map((r) => r.tick),
  );
  assert.deepEqual(clean(summary(k)), { count: s.hits.length, reads: s.reads });
  for (let j = 0; j < 15; j++)
    assert.ok(a.reads.filter((t) => Math.floor(t / 10) === j).length <= 2);
  for (const key of ["wrong", "duplicates", "late"])
    assert.deepEqual(clean(s[key]), []);
  for (const [i, [start, end]] of offers.entries()) {
    const v = inspect(k, i);
    assert.equal(
      v.status,
      s.hits.includes(start)
        ? "hit"
        : s.unarmed.includes(start)
          ? "seen"
          : "miss",
    );
    if (v.status === "hit") {
      assert.equal(records[v.tick + 1].view.seen[k], price(start));
      assert.equal(v.elapsed, records[v.tick + 1].ack - base - start * 1000);
      assert.ok(v.elapsed < (end - start) * 1000);
    } else if (v.status === "seen")
      assert.ok(price(v.last) <= 280000 && price(start - 1) > 280000);
  }
}
assert.deepEqual(clean(SOURCE.arms.push), clean(SOURCE.arms.text));
assert.deepEqual(cost, {
  initial: [1, 2016, 0],
  periodic: [31, 66108, 0],
  push: [12, 3784, 0],
  text: [12, 1382, 0],
  signal: [12, 3784, 13],
  backup: [12, 3784, 13],
});
const missed = inspect("push", win(103));
assert.equal(missed.last, 92);
assert.equal(missed.status, "seen");
assert.deepEqual(clean(missed.visits), [103, 104]);
assert.deepEqual([92, 97, 103].map(price), [265960, 289000, 275560]);
assert.deepEqual(
  [0, 1, 2, 3, 4].map((n) => summary("fixed" + n).count),
  [5, 6, 7, 7, 8],
);
console.log(
  "11 methods × 13 offers, 151 measured observations and Python score agree.",
);
async function checkBrowser() {
  const browser = await require("playwright").chromium.launch({
    ignoreDefaultArgs: ["--disable-dev-shm-usage"],
    args: [
      "--disable-gpu",
      "--disable-software-rasterizer",
      "--disable-accelerated-2d-canvas",
      "--disable-accelerated-video-decode",
    ],
  });
  try {
    for (const width of [1280, 1024, 920, 768, 561, 390, 320]) {
      const page = await browser.newPage({
        viewport: { width, height: 900 },
        offline: true,
        serviceWorkers: "block",
        locale: "ko-KR",
      });
      const errors = [];
      page.on("console", (m) => {
        if (m.type() === "error") errors.push(m.text());
      });
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("request", (req) => {
        if (req.url() !== pathToFileURL(copy).href) errors.push(req.url());
      });
      await page.goto(pathToFileURL(copy).href);
      const text = (id) => page.locator("#" + id).textContent();
      const checkFit = async () => {
        const issues = await page.evaluate(() =>
          Array.from(
            document.querySelectorAll(
              "body,header,main,section,p,h1,h2,h3,div,button,label,select,summary,details",
            ),
          )
            .filter(
              (e) => e.clientWidth > 0 && e.scrollWidth > e.clientWidth + 1,
            )
            .map((e) => [
              e.id || e.className || e.tagName,
              e.clientWidth,
              e.scrollWidth,
            ]),
        );
        assert.deepEqual(issues, [], width + "px " + JSON.stringify(issues));
      };
      assert.equal(await text("amount"), "275,560원");
      assert.equal(await text("mode"), label("push"));
      assert.match(await text("why"), /97초/);
      assert.match(await text("detail"), /265,960원.*289,000원/);
      assert.match(await text("plot"), /97초/);
      await checkFit();
      if (process.env.OW_PREVIEW && [320, 1280].includes(width)) {
        fs.mkdirSync(process.env.OW_PREVIEW, { recursive: true });
        await page.screenshot({
          path: path.join(
            process.env.OW_PREVIEW,
            "feedbridge-" + width + ".png",
          ),
          fullPage: true,
        });
      }
      await page.locator('[data-key="periodic"] .tile').first().click();
      assert.equal(await text("mode"), label("periodic"));
      if (width <= 900)
        assert.ok(
          await page
            .locator(".focus")
            .evaluate(
              (el) =>
                el.getBoundingClientRect().top >= -1 &&
                el.getBoundingClientRect().top < innerHeight / 2,
            ),
        );
      await page.locator("#case103").click();
      await page.locator("#next").press("Enter");
      assert.equal(await text("amount"), "260,200원");
      await page.locator("#prev").press("Space");
      assert.equal(await text("outcome"), "조회만 함");
      await page.locator("#phase").selectOption("fixed3");
      assert.equal(await text("mode"), label("fixed3"));
      assert.match(await text("detail"), /241ms/);
      await page.locator("#case112").click();
      assert.match(await text("detail"), /111초/);
      await page.locator("#case63").click();
      assert.match(await text("detail"), /54초/);
      await page.locator("#case103").click();
      await page.locator("#event").selectOption("0");
      assert.equal(await text("amount"), "269,800원");
      await page.locator("summary").click();
      await checkFit();
      const report = await page.evaluate(() => {
        const reports = [];
        for (const opt of document.querySelector("#phase").options) {
          const phase = document.querySelector("#phase");
          phase.value = opt.value;
          phase.dispatchEvent(new Event("change"));
          for (const row of document.querySelectorAll("#matrix .row")) {
            const k = row.dataset.key;
            if (opt.index && k !== opt.value) continue;
            const cells = row.querySelectorAll(".tile");
            for (const [i, b] of cells.entries()) {
              b.click();
              const get = (id) => document.getElementById(id);
              reports.push([
                k,
                i,
                get("mode").textContent,
                get("outcome").className,
                get("amount").textContent,
                Number(row.querySelector("b").textContent),
                Number(row.querySelector("small").textContent),
                b.getAttribute("aria-pressed"),
                document.querySelectorAll("#plot path").length,
              ]);
            }
          }
        }
        return reports;
      });
      assert.equal(report.length, 143);
      for (const [k, i, ...rest] of report) {
        const v = inspect(k, i);
        assert.deepEqual(rest, [
          label(k),
          v.status,
          price(v.a).toLocaleString("ko-KR") + "원",
          summary(k).count,
          summary(k).reads,
          "true",
          2,
        ]);
      }
      await checkFit();
      assert.deepEqual(errors, []);
      await page.close();
      console.log(width + "px interactions passed");
    }
  } finally {
    await browser.close();
  }
}
if (!process.argv.includes("--data-only"))
  checkBrowser().catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
