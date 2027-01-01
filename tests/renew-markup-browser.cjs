"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { createHash } = require("node:crypto");
const file = path.resolve(__dirname, "../docs/renew-markup.ko.html");
const html = fs.readFileSync(file, "utf8");
const raw = fs.readFileSync(
  path.resolve(__dirname, "../results/measured/catch-renew-markup.json"),
);
assert.equal(
  createHash("sha256").update(raw).digest("hex"),
  "b4e55d24786dedd6f902e802576ab3260dd97e18cda21585607a4c890e81d03c",
);
assert.match(html, /connect-src 'none'/);
assert.doesNotMatch(
  html,
  /<(?:a|iframe|link|img)\s|<script[^>]*\ssrc=|\bfetch\(|localStorage|serviceWorker|Notification/i,
);
const records = JSON.parse(
  html.match(/<script id="records"[^>]*>([^]*?)<\/script>/)[1],
);
const data = JSON.parse(raw);
assert.equal(records.clocks.length, 3);
for (const [i, shop] of data.shops.entries()) {
  const rows = shop.steps[4][2].body.slice(2, 4);
  for (const [j, [sku, state, [hi, oi]]] of rows.entries()) {
    assert.equal(sku, "WX-" + (103 + j));
    const rec = records.clocks[i][j],
      offer = JSON.parse(data.fragments[oi]);
    assert.equal(rec.html, data.fragments[hi]);
    for (const key of [
      "price",
      "priceCurrency",
      "availability",
      "validFrom",
      "validThrough",
      "priceValidUntil",
      "priceSpecification",
    ])
      assert.deepEqual(rec.offer[key], offer[key]);
    assert.equal(Date.parse(rec.offer.validThrough), state[6] * 1000);
    assert.equal(Date.parse(rec.offer.validFrom), state[5] * 1000);
    assert.equal(
      rec.error,
      (Date.parse(
        offer.priceValidUntil + "T23:59:59" + offer.validThrough.slice(-6),
      ) -
        Date.parse(offer.validThrough)) /
        1000,
    );
  }
}
const seoul = data.summary.by_zone["Asia/Seoul"];
for (const [k, entry] of Object.entries({
  primary: seoul.rounds[1],
  same_dates: seoul.rounds[2],
  controls: seoul.controls,
})) {
  assert.deepEqual(records.scenarios[k], {
    ...data.summary[k],
    target: entry.target,
    selected: entry.selected,
  });
}
console.log("PASS 6 raw time and price pairs, 21 replay outcomes");
async function run() {
  if (process.argv.includes("--data-only")) return;
  let chromium;
  try {
    chromium = require("playwright").chromium;
  } catch (e) {
    if (e.code !== "MODULE_NOT_FOUND") throw e;
    chromium = require("playwright-core").chromium;
  }
  const browser = await chromium.launch({
    executablePath: process.env.OW_CHROMIUM || undefined,
  });
  try {
    const page = await browser.newPage({ offline: true, locale: "ko-KR" }),
      url = pathToFileURL(file).href;
    const errors = [],
      requests = [];
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("request", (r) => requests.push(r.url()));
    page.setDefaultTimeout(5000);
    await page.goto(url);
    assert.deepEqual(errors, []);
    for (const width of [320, 390, 768, 1024, 1440]) {
      await page.setViewportSize({ width, height: 910 });
      await page.locator("#field").selectOption("html");
      await page.locator("#sku").selectOption("1");
      await page.locator("#phase").selectOption("controls");
      await page.locator("#method").selectOption("marked_html");
      const problems = await page.evaluate((data) => {
        const by = (id) => document.getElementById(id),
          bad = [];
        function select(id, k) {
          by(id).value = k;
          by(id).dispatchEvent(new Event("change"));
        }
        function check(ok, why) {
          if (!ok) bad.push(why);
        }
        function layout(k) {
          check(
            document.documentElement.scrollWidth <= innerWidth,
            k + " document overflow",
          );
          for (const node of document.querySelectorAll(
            "select,pre,.card,.tile",
          ))
            check(
              node.scrollWidth <= node.clientWidth + 1,
              k + " " + node.tagName + " overflow",
            );
        }
        for (const node of document.querySelectorAll("details"))
          node.open = true;
        for (let j = 0; j < 2; j++) {
          select("sku", String(j));
          for (const field of [
            "validThrough",
            "priceValidUntil",
            "spec",
            "list",
            "validFrom",
            "html",
          ]) {
            select("field", field);
            const cards = by("zones").children;
            check(cards.length === 3, "cards");
            for (let i = 0; i < 3; i++) {
              const rec = data.clocks[i][j],
                o = rec.offer,
                v =
                  {
                    html: "마감 정보 없음",
                    spec: o.priceSpecification[0].validThrough,
                    list: o.priceSpecification[1].validThrough,
                  }[field] || o[field];
              check(
                cards[i].querySelector(".value").textContent === v,
                field + " value",
              );
              if (field === "validThrough")
                check(
                  cards[i].textContent.includes(
                    new Date(o.validThrough)
                      .toISOString()
                      .slice(0, 19)
                      .replace("T", " "),
                  ),
                  field + " UTC",
                );
              if (field === "spec" || field === "priceValidUntil")
                check(
                  cards[i].textContent.includes(
                    new Date(rec.error * 1000).toISOString().slice(11, 19),
                  ),
                  field + " end error",
                );
            }
            check(
              by("interpret").classList.contains("warm") ===
                (field !== "validThrough"),
              field + " call",
            );
            const row = data.clocks[0][j];
            check(
              by("example").textContent ===
                (field === "html"
                  ? row.html
                  : JSON.stringify(row.offer, null, 2)),
              field + " raw",
            );
            layout(field);
          }
        }
        for (const [phase, group] of Object.entries(data.scenarios)) {
          select("phase", phase);
          for (const [mode, [a, b, c]] of Object.entries(group.scores)) {
            select("method", mode);
            const n = phase === "primary" ? 48 : 24;
            check(
              by("hit").textContent ===
                (a + c ? a + " / " + (a + c) : "해당 없음"),
              phase + mode + " hit",
            );
            check(
              by("wrong").textContent === b + " / " + (n - a - c),
              mode + " outside",
            );
            check(by("miss").textContent === c + "건", mode + " miss");
            check(by("tiles").children.length === 8, mode + " sku count");
            for (let k = 101; k <= 108; k++) {
              const tile = by("tiles").children[k - 101],
                id = "WX-" + k,
                t = group.target.includes(id),
                p = group.selected[mode].includes(id);
              check(
                tile.classList.contains(
                  t ? (p ? "yes" : "miss") : p ? "false" : "skip",
                ),
                mode + " class",
              );
            }
            const bytes = group.bytes;
            const amount = {
              all: bytes.html,
              lower: bytes.html,
              changed_start: bytes.offer,
              intermediate: bytes.html + bytes.intermediate_html,
              posthoc_intermediate_offer:
                bytes.offer + bytes.intermediate_offer,
              marked_html: bytes.marked_html,
              marked_offer: bytes.marked_offer,
            }[mode];
            check(
              by("size").textContent.includes(
                amount.toLocaleString("ko-KR") + " B",
              ),
              mode + " bytes",
            );
            layout(mode);
          }
        }
        return [...new Set(bad)];
      }, records);
      assert.deepEqual(
        problems,
        [],
        "width " + width + " " + problems.join(", "),
      );
    }
    assert.deepEqual(errors, []);
    assert.deepEqual(requests, [url]);
    console.log(
      "PASS Chromium",
      browser.version(),
      "12 clock choices + 21 replay states × 5 widths",
    );
  } finally {
    await browser.close();
  }
}
run().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
