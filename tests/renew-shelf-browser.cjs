"use strict";
const assert = require("node:assert/strict");
const path = require("node:path");
const fs = require("node:fs");
const vm = require("node:vm");
const { inflateSync } = require("node:zlib");
const { createHash } = require("node:crypto");
const { pathToFileURL } = require("node:url");
const root = path.resolve(__dirname, ".."),
  file = path.join(root, "docs/renew-shelf.ko.html");
const html = fs.readFileSync(file, "utf8");
function embedded(id) {
  const part = html.match(
    new RegExp('<script id="' + id + '"[^>]*>([^]*?)</script>'),
  );
  assert.ok(part, id);
  return part[1];
}
assert.match(html, /connect-src 'none'/);
assert.doesNotMatch(
  html,
  /<(?:a|iframe|link)\s|<script[^>]*\ssrc=|\bfetch\(|navigator\.serviceWorker|showNotification|requestPermission/i,
);
const data = JSON.parse(embedded("records")),
  images = JSON.parse(embedded("images"));
const analyze = vm.runInNewContext(
  embedded("model") + "\nanalyze",
  Object.create(null),
  { timeout: 1000 },
);
// Restore XWD bytes including the unused, nonconstant fourth byte.
function original([image, padding]) {
  const png = Buffer.from(image, "base64"),
    mask = inflateSync(Buffer.from(padding, "base64"));
  assert.equal(png.readUInt32BE(16), 620);
  assert.equal(png.readUInt32BE(20), 170);
  assert.equal(png.readUInt16BE(24), 0x0802);
  assert.equal(png[28], 0);
  assert.equal(mask.length, 620 * 170);
  let parts = [];
  for (let i = 8; i < png.length;) {
    const n = png.readUInt32BE(i);
    if (png.toString("ascii", i + 4, i + 8) === "IDAT")
      parts.push(png.subarray(i + 8, i + 8 + n));
    i += 12 + n;
  }
  const packed = inflateSync(Buffer.concat(parts)),
    rgb = Buffer.alloc(620 * 170 * 3),
    raw = Buffer.alloc(620 * 170 * 4);
  assert.equal(packed.length, 170 * (620 * 3 + 1));
  for (let i = 0, j = 0; j < 170; j++) {
    const filter = packed[i++];
    assert.ok(filter <= 4);
    for (let x = 0; x < 1860; x++) {
      const k = j * 1860 + x,
        left = x < 3 ? 0 : rgb[k - 3],
        up = j ? rgb[k - 1860] : 0,
        diag = x >= 3 && j ? rgb[k - 1863] : 0;
      const p = left + up - diag,
        a = Math.abs(p - left),
        b = Math.abs(p - up),
        c = Math.abs(p - diag);
      const paeth = a <= b && a <= c ? left : b <= c ? up : diag;
      rgb[k] =
        packed[i++] + [0, left, up, Math.floor((left + up) / 2), paeth][filter];
    }
  }
  for (let i = 0; i < mask.length; i++) {
    raw[4 * i] = rgb[3 * i + 2];
    raw[4 * i + 1] = rgb[3 * i + 1];
    raw[4 * i + 2] = rgb[3 * i];
    raw[4 * i + 3] = mask[i];
  }
  return createHash("sha256").update(raw).digest("hex");
}
const all = [];
for (const width of [380, 560]) {
  const d = JSON.parse(
    fs.readFileSync(
      path.join(
        root,
        "results",
        "measured",
        "catch-renew-shelf-" + width + ".json",
      ),
      "utf8",
    ),
  );
  assert.deepEqual(data[width], d);
  for (const [round, c] of d.cases.entries()) {
    const targets = c.observed
      .filter((row) => row[2] === false)
      .map((row) => row[0]);
    assert.equal(targets.length, 5);
    for (const [mode, v] of Object.entries(c.visual)) {
      const k = [width, round, mode].join("-");
      assert.equal(original(images[k]), v.expected, k);
      const e = d.records[mode].filter((x) => x[0] === "checked")[round][2]
        .event;
      const rows = v.frames.flatMap(([hash, times]) =>
          times.map((t) => ({ hash, t })),
        ),
        end = e.items[0][2] - c.due;
      const frames = rows.filter((x) => x.hash === v.expected),
        ticks = frames.filter((x) => x.t >= 0 && x.t < end);
      const span = ticks.at(-1).t - ticks[0].t;
      const gap = Math.max(...rows.slice(1).map((x, i) => x.t - rows[i].t));
      const visible =
        span >= 1000 &&
        gap <= 150 &&
        rows[0].t < 0 &&
        rows.at(-1).t >= end &&
        rows.indexOf(frames.at(-1)) - rows.indexOf(frames[0]) + 1 ===
          frames.length &&
        frames[0].t >= e.shown - c.due &&
        rows.some(
          (x) => x.hash === v.blank && x.t > frames.at(-1).t && x.t < end,
        ) &&
        rows.filter((x) => x.t >= end).every((x) => x.hash === v.blank);
      const chips = e.items.map(([sku, price], i) => [
        sku,
        price,
        targets.includes(sku),
        visible && !v.altered[i].includes(v.expected),
      ]);
      const score = visible ? chips.filter((x) => x[2] && x[3]).length : null;
      const result = analyze(d, round, mode);
      assert.equal(result.score, score, k);
      assert.deepEqual(
        Array.from(result.chips, (x) => [x.sku, x.price, x.ok, x.visible]),
        chips,
      );
      assert.equal(result.fields.text, v.text.join(" · "));
      assert.equal(result.fields.duration, "기준 화면 " + span + " ms");
      assert.equal(result.fields.gap, "최대 간격 " + gap + " ms");
      all.push({ width, round, mode, score, body: v.text.join(" · "), chips });
      const bad = structuredClone(d);
      bad.cases[round].visual[mode].frames[0][1][0] -= 300;
      assert.equal(analyze(bad, round, mode).score, null);
    }
  }
}
assert.equal(all.length, 28);
assert.equal(Object.keys(images).length, 28);
console.log(
  "PASS 28 PNG → XWD hashes, event bodies, timing, single-digit probes and gap controls",
  all.map((x) => x.score),
);
async function main() {
  if (process.argv.includes("--data-only")) return;
  const { chromium } = require("playwright"),
    browser = await chromium.launch();
  try {
    const page = await browser.newPage({ locale: "ko-KR", offline: true }),
      errors = [],
      requests = [],
      url = pathToFileURL(file).href;
    page.setDefaultTimeout(10000);
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("request", (r) => requests.push(r.url()));
    await page.goto(url);
    assert.equal(await page.locator("#before").textContent(), "2개");
    assert.equal(await page.locator("#after").textContent(), "5개");
    for (const width of [320, 390, 768, 1024, 1440]) {
      await page.setViewportSize({ width, height: 920 });
      for (const id of ["history", "preview", "length"]) {
        await page.locator("#" + id).click();
        assert.equal(
          await page.locator("#" + id).getAttribute("aria-pressed"),
          "true",
        );
      }
      const issues = await page.evaluate(async (all) => {
        const el = (id) => document.getElementById(id),
          issues = [],
          pics = JSON.parse(el("images").textContent);
        for (const [i, c] of all.entries()) {
          const other = all[Math.floor(i / 7) * 7 + ((i + 1) % 7)];
          for (const [key, value] of Object.entries({
            width: c.width,
            round: c.round,
            left: c.mode,
            right: other.mode,
          }))
            el(key).value = String(value);
          el("left").dispatchEvent(new Event("change"));
          const cards = document.querySelectorAll("#cards article");
          for (const [j, v] of [c, other].entries()) {
            const card = cards[j],
              img = card.querySelector("img");
            await img.decode();
            if (
              img.naturalWidth !== 620 ||
              img.naturalHeight !== 170 ||
              img.src !==
                "data:image/png;base64," +
                  pics[[v.width, v.round, v.mode].join("-")][0]
            )
              issues.push("image");
            if (
              card.querySelector("[data-key=text]").textContent !== v.body ||
              el(j ? "after" : "before").textContent !== v.score + "개"
            )
              issues.push("text");
            const chips = card.querySelectorAll(".chip");
            if (chips.length !== v.chips.length) issues.push("count");
            v.chips.forEach(([sku, price, ok, visible], k) => {
              if (
                chips[k].querySelector("strong").textContent !== sku ||
                !chips[k].textContent.includes(
                  price.toLocaleString("ko-KR") + "원",
                ) ||
                chips[k].classList.contains("hit") !== (ok && visible) ||
                chips[k].classList.contains("wrong") === ok
              )
                issues.push("chips");
            });
            card.querySelector("details").open = true;
          }
          if (document.documentElement.scrollWidth > window.innerWidth)
            issues.push("overflow " + window.innerWidth);
        }
        return issues;
      }, all);
      assert.deepEqual(issues, []);
      await page.locator(".frame").first().click();
      assert.ok(await page.locator("#zoom").isVisible());
      await page.locator("#close").click();
      assert.ok(await page.locator("#zoom").isHidden());
    }
    assert.deepEqual(errors, []);
    assert.deepEqual(requests, [url]);
    console.log(
      "PASS Chromium",
      browser.version(),
      "28 measured frames × 5 viewports, presets and zoom",
    );
  } finally {
    await browser.close();
  }
}
main().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
