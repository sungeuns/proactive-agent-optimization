"use strict";

// Only static files from this temporary fixture can reach Chromium.
// Browser contexts never receive cookies, cart links, the PHP port or its lab key.
const fs = require("node:fs");
const path = require("node:path");
const readline = require("node:readline");
const { chromium } = require("playwright");
const guard = require("../tools/lantern_porch.cjs");
const root = fs.realpathSync(process.argv[2]);
if (!/^\/tmp\/ow-wc-[a-zA-Z0-9_-]+\/wordpress$/.test(root))
  throw Error("Invalid store");
const home = "http://offerwatch.invalid";
const href = home + "/checkout/";
const cache = new Map();

function observe() {
  // Expose no original addresses, cart keys or cookies to the caller.
  const all = (q, scope = document) => Array.from(scope.querySelectorAll(q));
  const visible = (element) => {
    const r = element.getBoundingClientRect();
    const x = r.x + r.width / 2,
      y = r.y + r.height / 2;
    return (
      r.width > 0 &&
      r.height > 0 &&
      y >= 0 &&
      y < innerHeight &&
      x >= 0 &&
      x < innerWidth &&
      element.checkVisibility({
        opacityProperty: true,
        visibilityProperty: true,
      }) &&
      element.contains(document.elementFromPoint(x, y))
    );
  };
  const time = () => Math.round(performance.now());
  const read = (v) =>
    typeof v === "string" && /^(0|[1-9][0-9]{0,9})$/.test(v) ? Number(v) : null;
  const project = () => {
    if (!window.wp?.data?.select) return null;
    const store = wp.data.select("wc/store/cart"),
      checkout = wp.data.select("wc/store/checkout");
    if (!checkout || !store || !store.hasFinishedResolution("getCartData", []))
      return null;
    const cart = store.getCartData();
    const rates = cart.shippingRates[0]?.shipping_rates;
    const mode = rates?.[0];
    const t = cart.totals;
    return {
      items: cart.items
        .map((i) => [
          i.sku,
          i.quantity,
          read(i.prices.price),
          read(i.totals.line_total),
        ])
        .sort(),
      count: cart.itemsCount,
      code:
        cart.coupons.length === 1 &&
        cart.coupons[0].discount_type === "fixed_product"
          ? cart.coupons[0].code
          : null,
      currency: t.currency_code,
      prec: t.currency_minor_unit,
      gross: read(t.total_items),
      discount: read(t.total_discount),
      shipping: read(t.total_shipping),
      tax: read(t.total_tax),
      fees: read(t.total_fees),
      net: read(t.total_price),
      destination:
        cart.shippingAddress.country === "KR" &&
        cart.shippingAddress.postcode === "04524",
      free:
        cart.hasCalculatedShipping === true &&
        cart.shippingRates.length === 1 &&
        rates?.length === 1 &&
        mode.selected === true &&
        mode.method_id === "free_shipping" &&
        mode.price === "0",
      stockError: cart.errors.some(
        (e) => e.code === "woocommerce_rest_product_out_of_stock",
      ),
      clean:
        cart.errors.length === 0 &&
        store.getCartErrors().length === 0 &&
        cart.fees.length === 0 &&
        cart.items.every(
          (i) =>
            i.backorders_allowed === false &&
            i.quantity_limits.maximum >= i.quantity,
        ),
      ready:
        checkout.isCalculating() === false &&
        store.hasPendingItemsOperations() === false,
    };
  };
  const out = (window.porch = {
    money: [],
    rows: [],
    firstData: null,
    ready: null,
    error: null,
    first: null,
    details: null,
    frames: 0,
    zeroFrames: 0,
  });
  const step = () => {
    const ms = time();
    const totals = all(
      ".wc-block-components-totals-footer-item .wc-block-formatted-money-amount,.wc-block-components-checkout-order-summary__title-price",
    )
      .filter(visible)
      .map((e) => read(e.innerText.replace(/[,₩\s]/g, "")))
      .filter((x) => x !== null);
    if (new Set(totals).size > 1) out.conflict = true;
    const rows = all(".wc-block-components-order-summary-item")
      .flatMap((el) => {
        const qty = el.querySelector(
          ".wc-block-components-order-summary-item__quantity",
        );
        const name = el.querySelector(".wc-block-components-product-name");
        if (!qty || !name || !visible(qty) || !visible(name)) return [];
        const item = name.innerText.match(/^Item (51|52)$/);
        const n = qty.innerText.match(/^([0-9]+)/);
        return item && n ? [[Number(item[1]), Number(n[1])]] : [];
      })
      .sort();
    out.frames++;
    if (all(".wc-block-components-notice-banner.is-error").some(visible))
      out.error ??= ms;
    const current = totals[0];
    if (current === 0) out.zeroFrames++;
    if (current !== undefined && out.money.at(-1)?.[1] !== current) {
      out.money.push([ms, current]);
      out.first ??= ms;
    }
    if (!out.details && rows.length === 2 && current !== undefined) {
      out.rows = rows;
      out.details = ms;
    }
    if (!out.ready || out.details) {
      const data = project();
      if (data?.ready) {
        out.firstData ??= ms;
        if (current !== undefined) {
          out.ready ??= ms;
          out.readyPrice ??= current;
          out.data ??= data;
          if (out.details) out.endData = data;
        }
      }
    }
    out.last = ms;
    if (!out.stop) requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
}

async function render(browser, html, spec, width, reduced) {
  const context = await browser.newContext({
    offline: true,
    serviceWorkers: "block",
    viewport: { width, height: 900 },
    reducedMotion: reduced ? "reduce" : "no-preference",
  });
  try {
    const page = await context.newPage();
    let assets = 0,
      placeholder = 0,
      blocked = 0,
      errors = 0;
    page.on("pageerror", () => errors++);
    await page.addInitScript(observe);
    await page.route("**/*", (route) => {
      const r = route.request(),
        u = new URL(r.url()),
        key = u.pathname;
      if (u.origin === home && r.method() === "GET") {
        if (r.url() === href && r.isNavigationRequest())
          return route.fulfill({
            body: html,
            contentType: "text/html; charset=utf-8",
          });
        if (
          /^\/(wp-includes|wp-content\/(plugins\/woocommerce|themes))\/[a-zA-Z0-9_.\/-]+\.(css|js|woff2?|png|jpg|svg)$/.test(
            key,
          ) ||
          key === "/wp-content/uploads/woocommerce-placeholder.webp"
        ) {
          const file = path.join(root, key);
          if (
            !cache.has(file) &&
            fs.existsSync(file) &&
            file.startsWith(root + "/") &&
            fs.realpathSync(file) === file
          ) {
            cache.set(file, fs.readFileSync(file));
          }
          if (cache.has(file)) {
            assets++;
            const ext = path.extname(file);
            const type = {
              ".js": "application/javascript",
              ".css": "text/css",
              ".svg": "image/svg+xml",
              ".woff2": "font/woff2",
              ".woff": "font/woff",
              ".png": "image/png",
              ".jpg": "image/jpeg",
              ".webp": "image/webp",
            };
            return route.fulfill({
              body: cache.get(file),
              contentType: type[ext],
            });
          }
          if (key === "/wp-content/uploads/woocommerce-placeholder.webp") {
            placeholder++;
            return route.fulfill({ status: 404, body: "" });
          }
        }
      }
      blocked++;
      return route.abort();
    });
    const begin = Date.now();
    await page.goto(href, { waitUntil: "commit" });
    let expanded = null;
    await page
      .waitForFunction(() => window.porch?.ready, {}, { timeout: 6000 })
      .catch(() => {});
    const stage = await page.evaluate(() => ({
      at: Date.now(),
      p: window.porch,
    }));
    const data = stage.p?.data || null;
    const verdict = guard.decide({
      permitted: true,
      start: spec.start,
      now: stage.at,
      until: spec.until,
      expected: spec.expected,
      budget: 297700,
      same: spec.same,
      total: stage.p?.readyPrice,
      data,
    });
    if (width === 390) {
      const head = page
        .locator(
          '.wc-block-components-checkout-order-summary__title[aria-expanded="false"]',
        )
        .first();
      if (await head.isVisible()) {
        expanded = await page.evaluate(() => Math.round(performance.now()));
        await head.click({ timeout: 1500 });
      }
    }
    await page
      .waitForFunction(() => window.porch?.details, {}, { timeout: 3400 })
      .catch(() => {});
    await page.waitForTimeout(220);
    const trace = await page.evaluate(() => {
      window.porch.stop = true;
      return window.porch;
    });
    delete trace.stop;
    return {
      width,
      reduced,
      assets,
      placeholder,
      blocked,
      errors,
      begin,
      at: stage.at,
      end: Date.now(),
      expanded,
      verdict,
      trace,
    };
  } finally {
    await context.close();
  }
}

(async () => {
  const browser = await chromium.launch();
  try {
    console.log(JSON.stringify({ version: browser.version() }));
    for await (const line of readline.createInterface({
      input: process.stdin,
    })) {
      const { html, ...spec } = JSON.parse(line);
      const raw = Buffer.from(html, "base64");
      const modes = [
        [1200, false],
        [390, false],
      ];
      if (spec.motion) modes.push([1200, true], [390, true]);
      const reports = await Promise.all(
        modes.map(([width, reduced]) =>
          render(browser, raw, spec, width, reduced),
        ),
      );
      console.log(JSON.stringify(reports));
    }
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e.name, "Checkout observation failed");
  process.exitCode = 1;
});
