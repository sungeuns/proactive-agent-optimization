// Node + Playwright. Read a fresh, isolated WooCommerce capture from the pipe.
"use strict";

const assert = require("node:assert/strict");
const { createHash, randomUUID } = require("node:crypto");
const { readFileSync } = require("node:fs");
const { createServer } = require("node:http");
const { once } = require("node:events");
const path = require("node:path");
const root = path.resolve(__dirname, "..");
const plan = path.join(root, "research/markup-shipping-plan.ko.md");
const digest = (value) => createHash("sha256").update(value).digest("hex");
const modes = ["A", "B", "C", "D", "retry"];
const phases = [
  "before",
  "sale",
  "shipping",
  "fee",
  "before_again",
  "sale_again",
  "shipping_again",
  "close",
  "reprice",
];
const keys = ["10", "11", "12", "13"];
const skuFor = (key) => "LEAD-" + String.fromCharCode(65 + keys.indexOf(key));
const arm = (mode) => (mode === "retry" ? "A" : mode);
const screen =
  '<!doctype html><html lang="ko"><meta charset="utf-8"><title>OfferWatch</title><style>main{display:grid;gap:10px}output{padding:16px;font:20px sans-serif;color:#223049;background:#e6edf5}</style><main></main></html>';

// Each leg gets its own HTTP response, even on the second read of the same page.
// Only an actual cart call can expose a quote to the reader.
function host() {
  const prefix = "/" + randomUUID() + "/";
  let item;
  let counts;
  const server = createServer((req, res) => {
    const route = req.url;
    const reply = (mime, text) => {
      res.setHeader("Content-Type", mime + "; charset=utf-8");
      res.setHeader(
        "Content-Security-Policy",
        "default-src 'none'; connect-src 'self'; frame-src 'self' about:; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'",
      );
      res.setHeader("Cache-Control", "no-store");
      res.end(text);
    };
    if (req.method === "GET" && route === prefix)
      return reply("text/html", screen);
    const [kind, mode] = route.slice(prefix.length).split("/");
    if (route === prefix + kind + "/" + mode && modes.includes(mode) && item) {
      if (req.method === "GET" && kind === "page") {
        counts[mode].page++;
        return reply("text/plain", item.pages[arm(mode)]);
      }
      if (req.method === "GET" && kind === "quote") {
        counts[mode].quote++;
        return reply(
          "application/json",
          JSON.stringify({ sku: item.sku, total: item.total }),
        );
      }
      if (req.method === "POST" && kind === "deliver") {
        counts[mode].deliver++;
        // The inbox echoes the sent message only. It never reconstructs the price.
        let raw = "";
        req.on("data", (s) => {
          if (raw.length <= 100) raw += s;
        });
        req.on("end", () => {
          if (raw.length <= 100) reply("application/json", raw);
          else res.writeHead(400).end();
        });
        return;
      }
    }
    res.writeHead(404).end();
  });
  return {
    server,
    prefix,
    activate(record) {
      item = record;
      counts = Object.fromEntries(
        modes.map((k) => [k, { page: 0, quote: 0, deliver: 0 }]),
      );
    },
    validate(lanes) {
      for (const k of modes) {
        const lane = lanes[k];
        assert.deepEqual(counts[k], {
          page: Number(!!lane),
          quote: Number(!!lane && lane.quote !== null),
          deliver: Number(!!lane && lane.sent !== null),
        });
        if (lane) {
          assert.equal(lane.unit, item.unit);
          assert.equal(
            lane.shipping,
            ["C", "D"].includes(k) ? item.shipping : null,
          );
          if (lane.received !== null) {
            assert.equal(lane.sku, item.sku);
            assert.equal(lane.total, item.total);
          }
        }
      }
    },
  };
}

// Compare rendered text in script-disabled same-origin frames before any timed trial.
async function parity({ pages, sentence }) {
  const texts = await Promise.all(
    Object.entries(pages).map(async ([k, body]) => {
      const frame = document.createElement("iframe");
      frame.setAttribute("sandbox", "allow-same-origin");
      frame.width = "1024";
      frame.height = "720";
      const loaded = new Promise((resolve) => (frame.onload = resolve));
      frame.srcdoc = body;
      document.body.append(frame);
      await loaded;
      const doc = frame.contentDocument;
      if (sentence) {
        const matches = Array.from(doc.querySelectorAll("main p")).filter(
          (p) => p.textContent === sentence,
        );
        if (
          matches.length !== 1 ||
          !doc.body.innerText.includes(sentence) ||
          !matches[0].getClientRects().length
        )
          throw Error("Missing visible quote");
      }
      if (k === "D") {
        const line = doc.querySelector("main p[data-shipping]");
        if (!line || !doc.body.innerText.includes(line.textContent))
          throw Error("hidden shipping price");
        line.remove();
      }
      const text = doc.body.innerText;
      frame.remove();
      return text;
    }),
  );
  return Boolean(texts[0] && texts.every((t) => t === texts[0]));
}

// The reader sees its requested SKU and the listing, never its trial label or the cart.
function installReader() {
  const one = (root, sel) => {
    const matches = root.querySelectorAll(sel);
    if (matches.length !== 1) throw Error("Unexpected product element " + sel);
    return matches[0];
  };
  const krw = (s) => {
    if (!/^(?:0|[1-9]\d{0,2}(?:,\d{3}){0,3})$/.test(s))
      throw Error("Unexpected amount");
    return Number(s.replaceAll(",", ""));
  };
  window.readListing = (html, sku) => {
    const doc = new DOMParser().parseFromString(html, "text/html");
    const name = one(doc, "main .wp-block-woocommerce-product-sku > span.sku");
    if (name.textContent.trim() !== sku) throw Error("Different SKU");
    const box = name.closest(".wp-block-column");
    const price = one(
      box,
      ":scope > .wp-block-woocommerce-product-price > .wc-block-components-product-price",
    );
    const current = one(
      price,
      ":scope > ins > .woocommerce-Price-amount > bdi, :scope > .woocommerce-Price-amount > bdi",
    );
    const unit = krw(current.textContent.trim().replace(/₩$/, ""));
    if (!current.textContent.trim().endsWith("₩"))
      throw Error("Wrong currency");
    if (
      box.querySelector(".out-of-stock") ||
      !box.querySelector(".single_add_to_cart_button:not([disabled])")
    )
      throw Error("Unavailable");
    const block = one(doc, 'script[type="application/ld+json"]');
    const graph = JSON.parse(block.textContent);
    const products = graph["@graph"].filter(
      (obj) => obj["@type"] === "Product",
    );
    let shipping = null;
    if (products.length) {
      const product = products[0];
      if (
        products.length !== 1 ||
        product.sku !== sku ||
        product.offers.length !== 1
      )
        throw Error("Ambiguous listing");
      const [offer] = product.offers;
      if (
        offer["@type"] !== "Offer" ||
        offer.price !== String(unit) ||
        offer.priceCurrency !== "KRW" ||
        offer.availability !== "https://schema.org/InStock"
      )
        throw Error("Conflicting offer");
      const [detail] = offer.shippingDetails;
      if (
        offer.shippingDetails.length !== 1 ||
        detail["@type"] !== "OfferShippingDetails" ||
        detail.shippingDestination.length !== 1 ||
        detail.shippingDestination[0].addressCountry !== "KR"
      )
        throw Error("Unexpected destination");
      if (Object.hasOwn(detail, "shippingRate")) {
        const rate = detail.shippingRate;
        if (
          rate["@type"] !== "MonetaryAmount" ||
          rate.currency !== "KRW" ||
          !Number.isSafeInteger(rate.value) ||
          rate.value < 0
        )
          throw Error("Invalid postage");
        shipping = rate.value;
      }
    }
    if (doc.querySelector("[data-shipping]")) {
      const row = one(doc, "[data-shipping]");
      const text = row.textContent.match(/^배송비 ([\d,]+)원$/);
      if (shipping !== null || row.dataset.shipping !== "KR" || !text)
        throw Error("Unexpected tariff");
      shipping = krw(text[1]);
    }
    return { unit, shipping };
  };
}

async function readPhase({ order, sku, active, hold }) {
  document.querySelector("main").replaceChildren();
  const frame = () => new Promise((r) => requestAnimationFrame(r));
  const base = performance.now();
  const tick = () => Math.round((performance.now() - base) * 1000);
  async function get(url, options) {
    const reply = await fetch(url, {
      cache: "no-store",
      credentials: "omit",
      ...options,
    });
    if (!reply.ok) throw Error("Request failed");
    return reply.text();
  }
  async function run(k) {
    const start = tick();
    const html = await get("page/" + k);
    const loaded = tick();
    const { unit, shipping } = window.readListing(html, sku);
    const v = {
      start,
      loaded,
      parsed: tick(),
      unit,
      shipping,
      quote: null,
      checked: null,
      sent: null,
      received: null,
      append: null,
      frame: null,
      shown: null,
      sku: null,
      total: null,
    };
    if (!active[k] || unit + (shipping ?? 0) > 100000) return v;
    v.quote = tick();
    const cart = JSON.parse(await get("quote/" + k));
    v.checked = tick();
    if (
      cart.sku !== sku ||
      !Number.isSafeInteger(cart.total) ||
      cart.total < unit
    )
      throw Error("Invalid verification");
    if (cart.total > 100000) return v;
    while (tick() < hold)
      await new Promise((r) =>
        setTimeout(r, Math.max(0, (hold - tick()) / 1000)),
      );
    v.sent = tick();
    const message = JSON.parse(
      await get("deliver/" + k, { method: "POST", body: JSON.stringify(cart) }),
    );
    v.received = tick();
    v.sku = message.sku;
    v.total = message.total;
    const card = document.createElement("output");
    card.textContent =
      message.sku + " · " + message.total.toLocaleString("ko-KR") + "원";
    document.querySelector("main").append(card);
    v.append = tick();
    await frame();
    v.frame = tick();
    await frame();
    const rect = card.getBoundingClientRect();
    if (
      document.visibilityState !== "visible" ||
      !card.checkVisibility({
        opacityProperty: true,
        visibilityProperty: true,
      }) ||
      rect.width < 300 ||
      rect.bottom > innerHeight ||
      rect.top < 0 ||
      document.elementFromPoint(rect.x + 8, rect.y + 8) !== card ||
      card.innerText !== sku + " · " + cart.total.toLocaleString("ko-KR") + "원"
    )
      throw Error("Screen confirmation failed");
    v.shown = tick();
    return v;
  }
  return Object.fromEntries(
    await Promise.all(order.map(async (k) => [k, await run(k)])),
  );
}

async function measure(records, run) {
  const { chromium } = require("playwright");
  const test = host();
  const { server, prefix } = test;
  const result = {
    browser: null,
    run,
    plan_sha256: digest(readFileSync(plan)),
    pages: [],
    trials: [],
    boundary: [],
  };
  const browser = await chromium.launch({ args: ["--disable-gpu"] });
  try {
    result.browser = browser.version();
    server.listen(0, "127.0.0.1");
    await once(server, "listening");
    const origin = "http://127.0.0.1:" + server.address().port + prefix;
    const page = await browser.newPage({
      locale: "ko-KR",
      viewport: { width: 1080, height: 800 },
      serviceWorkers: "block",
    });
    await page.route("**/*", (route) =>
      route.request().url().startsWith(origin)
        ? route.continue()
        : route.abort(),
    );
    await page.goto(origin);
    await page.evaluate(installReader);
    const byID = new Map();
    const expected = phases.flatMap((phase) => keys.map((key) => [phase, key]));
    assert.deepEqual(
      records.map((r) => [r.phase, r.key]),
      expected,
    );
    for (const record of records) {
      const { pages, ...meta } = record;
      assert.equal(meta.sku, skuFor(record.key));
      const docs = ["A", "B", "C", "D"].map((k) => pages[k]);
      const same_text = await page.evaluate(parity, { pages });
      assert(same_text, "Main text changed");
      result.pages.push({
        ...meta,
        bytes: docs.map((v) => Buffer.byteLength(v)),
        sha256: docs.map(digest),
        same_text,
      });
      byID.set(record.phase + record.key, record);
    }
    const sequence = run === "first" ? modes : modes.toReversed();
    let i = 0;
    for (const episode of [
      ["sale", "shipping"],
      ["sale_again", "shipping_again"],
      ["reprice"],
      ["fee"],
    ]) {
      const watches = new Map();
      for (const phase of episode)
        for (const key of keys) {
          const row = byID.get(phase + key);
          test.activate(row);
          const allowance = watches.get(key) ?? {
            A: 1,
            B: 1,
            C: 1,
            D: 1,
            retry: 2,
          };
          const active = Object.fromEntries(
            modes.map((k) => [k, allowance[k] > 0]),
          );
          const offset = i++ % sequence.length;
          const order = sequence
            .slice(offset)
            .concat(sequence.slice(0, offset));
          const lanes = await page.evaluate(readPhase, {
            order,
            sku: row.sku,
            active,
            hold: 0,
          });
          test.validate(lanes);
          result.trials.push({ phase, key, lanes });
          for (const k of modes) {
            if (lanes[k].quote !== null) allowance[k]--;
            if (lanes[k].received !== null) allowance[k] = 0;
          }
          watches.set(key, allowance);
        }
    }
    const row = byID.get("shipping11");
    for (let j = 0; j < 3; j++)
      for (const hold of [650000, 745000, 750000]) {
        test.activate(row);
        const lanes = await page.evaluate(readPhase, {
          order: ["C"],
          sku: row.sku,
          active: { C: true },
          hold,
        });
        test.validate(lanes);
        result.boundary.push({ hold, lane: lanes.C });
      }
    return result;
  } finally {
    await browser.close();
    server.close();
  }
}

async function main() {
  const run = process.argv[2];
  assert(["first", "repeat"].includes(run));
  const lines = readFileSync(0, "utf8").trimEnd().split("\n");
  const result = await measure(
    lines.map((line) => JSON.parse(line)),
    run,
  );
  console.log(JSON.stringify(result));
}
if (require.main === module)
  main().catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
module.exports = { installReader, measure, parity };
