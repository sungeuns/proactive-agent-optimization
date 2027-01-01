"use strict";

// Read synthetic merchant pages from stdin. Scripts and network access stay off.
const assert = require("node:assert/strict");
const {createHash} = require("node:crypto");
const {readFileSync, writeFileSync} = require("node:fs");
const {chromium} = require("playwright");
const {PNG} = require("pngjs");

function opening(start, end, inclusive) {
  for (const stamp of [start, end]) {
    assert.match(stamp, /^2030-06-13T(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d\+09:00$/);
  }
  assert.equal(start.slice(17, 19), "00");
  assert.equal(Date.parse(end) - Date.parse(start) + (inclusive ? 1000 : 0), 120000);
  return start.slice(11, 16);
}

function readTime(articles) {
  assert.equal(articles.length, 1, "Expected a single Q article");
  assert.equal(articles[0].length, 2, "Expected two Q timestamps");
  return opening(articles[0][0], articles[0][1], false);
}

function readOffer(scripts) {
  assert.equal(scripts.length, 1, "Expected a single JSON-LD block");
  const graph = JSON.parse(scripts[0]);
  assert.equal(graph["@context"], "https://schema.org");
  const targets = graph["@graph"].filter(p => p["@type"] === "Product" && p.sku === "Q");
  assert.equal(targets.length, 1);
  const sale = targets[0].offers;
  assert.equal(sale["@type"], "Offer");
  return opening(sale.validFrom, sale.validThrough, true);
}

async function render(page, html, preview) {
  assert.equal(typeof html, "string");
  assert.ok(html.length > 0 && html.length <= 16384);
  await page.setContent(html);
  const data = await page.evaluate(async () => {
    await document.fonts.ready;
    return {
      visible: document.body.innerText,
      overflow: document.documentElement.scrollWidth > innerWidth,
      times: Array.from(document.querySelectorAll('article[data-sku="Q"]'), product =>
        Array.from(product.querySelectorAll("time"), tag => tag.getAttribute("datetime"))),
      offers: Array.from(document.querySelectorAll('script[type="application/ld+json"]'),
        script => script.textContent),
    };
  });
  assert.ok(data.visible.trim());
  assert.equal(data.overflow, false, "Page exceeds viewport width");
  const png = await page.screenshot({fullPage:true, animations:"disabled"});
  if (preview) writeFileSync(preview, png);
  // Compare decoded pixels, independent of compression or PNG metadata.
  const image = PNG.sync.read(png);
  data.pixels = createHash("sha256").update(image.data).digest("hex");
  return data;
}

async function main() {
  const input = JSON.parse(readFileSync(0, "utf8"));
  assert.ok(Array.isArray(input) && input.length === 32);
  assert.equal(new Set(input.map(row => row.id)).size, input.length);
  const browser = await chromium.launch({headless:true});
  try {
    const context = await browser.newContext({
      viewport:{width:1200, height:900}, deviceScaleFactor:1, locale:"ko-KR",
      timezoneId:"Asia/Seoul", offline:true, serviceWorkers:"block", javaScriptEnabled:false,
    });
    let requests = 0;
    context.on("request", () => requests++);
    await context.route("**/*", route => route.abort());
    const page = await context.newPage();
    page.setDefaultTimeout(5000);
    const pages = [];
    for (const row of input) {
      const {id} = row;
      assert.match(id, /^S\d{2}$/);
      const plain = await render(page, row.plain);
      const timed = await render(page, row.time);
      const marked = await render(page, row.offer);
      for (const [arm, variant] of [["time", timed], ["offer", marked]]) {
        assert.equal(variant.visible, plain.visible, id + " " + arm + " visible text differs");
        assert.equal(variant.pixels, plain.pixels, id + " " + arm + " visible pixels differ");
      }
      const time = readTime(timed.times);
      const offer = readOffer(marked.offers);
      assert.equal(time, offer, id + " opening times disagree");
      const extra = await render(page, row.line, pages.length ? null : process.env.OW_SLOT_PREVIEW);
      const aside = await render(page, row.aside);
      assert.ok(extra.visible.trim().length > plain.visible.trim().length, id + " missing extra line");
      assert.notEqual(extra.pixels, plain.pixels, id + " extra line invisible");
      // Paragraph boundaries can add newlines to innerText without changing pixels.
      const collapse = text => text.replace(/\s+/gu, " ").trim();
      assert.equal(collapse(aside.visible), collapse(extra.visible), id + " summary text differs");
      assert.equal(aside.pixels, extra.pixels, id + " summary pixels differ");
      pages.push({id, visible:plain.visible, line:extra.visible, pixels_sha256:plain.pixels,
        line_pixels_sha256:extra.pixels, time, offer});
    }
    assert.equal(requests, 0);
    assert.equal(page.url(), "about:blank");
    assert.equal(context.pages().length, 1);
    await context.close();
    return {chromium:browser.version(), pages};
  } finally {
    await browser.close();
  }
}

main().then(result => process.stdout.write(JSON.stringify(result) + "\n")).catch(error => {
  console.error(error);
  process.exitCode = 1;
});
