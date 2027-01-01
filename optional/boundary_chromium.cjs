"use strict";
// One disposable, same-origin Chromium cache. Never install routing or a worker.
const { chromium } = require("playwright");
const { createServer } = require("node:http");
const { once } = require("node:events");
const { createHash } = require("node:crypto");
const assert = require("node:assert/strict");
const { setTimeout: sleep } = require("node:timers/promises");

const repair = process.argv[2] === "--repair";
const phase = repair || process.argv[2] === "--phase";
const rows = phase
  ? [
      ...Array.from({ length: 6 }, (_, i) => [[21, 25], 7, [7 + i, 11 + i]]),
      ...Array.from({ length: 6 }, (_, i) => [[1, 21], 8, [1, 8 + i]]),
    ]
  : [
      [[6, 12]],
      [[13, 19]],
      [[24, 30]],
      [[32, 38]],
      [[-2, 5]],
      [[24, 30], 4, [8, 14]],
      [[8, 14], 4, [30, 36]],
      [null, 4, [10, 16]],
      [[12, 35], 17, [12, 19]],
      [[10, 16], 13, [10, 30]],
      [[16, 22], 5, null],
      [null],
    ];
const policies = repair
  ? ["fixed120", "cap120", "cap6", "validate", "mark120", "pulse", "late"]
  : ["fixed120", "fixed16", "fixed6", "validate", "cap120", "cap16", "cap6"];
const routes = rows.flatMap((_, row) =>
  policies.flatMap((policy) =>
    [false, true].map((typed) => ({ row, policy, typed })),
  ),
);
const catalog = [150000, 100000].flatMap((price) =>
  [false, true].map((typed) => {
    const visible =
      '<!doctype html><meta charset="utf-8"><article><b>OW-42</b><span>' +
      price +
      " KRW</span></article>";
    const data = {
      "@context": "https://schema.org",
      "@type": "Product",
      sku: "OW-42",
      offers: { "@type": "Offer", priceCurrency: "KRW", price: String(price) },
    };
    const body =
      visible +
      (typed
        ? '<script type="application/ld+json">' +
          JSON.stringify(data) +
          "</script>"
        : "");
    return {
      body,
      etag: '"' + createHash("sha256").update(body).digest("hex") + '"',
    };
  }),
);

// The time of a future edit is not a scheduled price transition.
function offer(index, t) {
  const { row, policy: name, typed } = routes[index];
  const policy = ["pulse", "late"].includes(name) ? "cap120" : name;
  const [initial, edit, replacement] = rows[row];
  const plan = t >= edit ? replacement : initial;
  const sale = plan && t >= plan[0] && t < plan[1];
  const id = (sale ? 2 : 0) + Number(typed);
  if (policy === "validate") return [id, "no-cache"];
  const limit = Number(policy.match(/[0-9]+/)[0]);
  const next = plan?.find((x) => x > t);
  const ttl =
    policy.startsWith("cap") && next !== undefined
      ? Math.min(limit, next - t)
      : limit;
  return [id, "public, max-age=" + ttl];
}

// In Chromium. Only trust the expected product and the complete matching payload.
async function readBatch({ paths, epoch, representations, arms }) {
  const previous = window.pending || [];
  if (arms) {
    window.pending = [];
    for (const [timestamp, ids] of window.edits.splice(0)) {
      window.received.push([timestamp - epoch, ids]);
      window.pending.push(...ids);
    }
  }
  return Promise.all(
    paths.map(async (i) => {
      const name = arms && arms[Math.floor(i / 2) % arms.length];
      const pageId = arms && Math.floor(i / (2 * arms.length));
      const forced =
        ((name === "mark120" || name === "pulse") &&
          window.pending.includes(pageId)) ||
        (name === "late" && previous.includes(pageId));
      const start = Date.now() - epoch;
      const r = await fetch("/page/" + i, {
        redirect: "error",
        credentials: "omit",
        cache: forced ? "no-cache" : "default",
        signal: AbortSignal.timeout(5000),
      });
      const text = await r.text();
      const index = representations.findIndex(({ body }) => body === text);
      if (
        r.status !== 200 ||
        index === -1 ||
        r.headers.get("etag") !== representations[index].etag
      )
        throw Error("Body, status or validator changed");
      const dom = new DOMParser().parseFromString(text, "text/html");
      const typed = dom.querySelector('script[type="application/ld+json"]');
      const price = Number(dom.querySelector("span").textContent.split(" ")[0]);
      if (
        dom.querySelector("b").textContent !== "OW-42" ||
        dom.querySelector("span").textContent !== price + " KRW" ||
        Boolean(typed) !== Boolean(i % 2)
      )
        throw Error("Visible price or merchant reference mismatch");
      if (typed) {
        const p = JSON.parse(typed.textContent);
        if (
          p["@type"] !== "Product" ||
          p.sku !== "OW-42" ||
          p.offers["@type"] !== "Offer" ||
          p.offers.price !== String(price) ||
          p.offers.priceCurrency !== "KRW"
        )
          throw Error("Structured terms disagree");
      }
      const date = (Date.parse(r.headers.get("date")) - epoch) / 1000;
      const result = [
        i,
        start,
        Date.now() - epoch,
        index,
        date,
        r.headers.get("cache-control"),
      ];
      if (arms) result.push(forced);
      return result;
    }),
  );
}

async function main() {
  const browser = await chromium.launch({
    headless: true,
    args: ["--disable-background-networking"],
  });
  let epoch = 0,
    active = null,
    stream;
  const server = createServer((req, res) => {
    const at = Date.now();
    if (
      req.method !== "GET" ||
      req.headers.host !== "127.0.0.1:" + server.address().port ||
      "cookie" in req.headers ||
      "authorization" in req.headers
    ) {
      res.writeHead(400).end();
      return;
    }
    if (req.url === "/") {
      res.writeHead(200, {
        "Cache-Control": "no-store",
        "Content-Type": "text/html",
        "Content-Security-Policy": "default-src 'none'; connect-src 'self'",
      });
      res.end("<!doctype html><title>OfferWatch HTTP lab</title>");
      return;
    }
    if (repair && !stream && req.url === "/changes") {
      stream = res;
      res.writeHead(200, {
        "Content-Type": "text/event-stream",
        "Cache-Control": "no-store",
      });
      res.flushHeaders();
      return;
    }
    const match = /^\/page\/(0|[1-9]\d{0,2})$/.exec(req.url);
    const i = match ? Number(match[1]) : -1;
    if (!active || !routes[i]) {
      res.writeHead(404).end();
      return;
    }
    const [id, cc] = offer(i, Math.floor((at - epoch) / 1000));
    const { body, etag } = catalog[id];
    const prior = req.headers["if-none-match"];
    const validator =
      prior === undefined
        ? null
        : catalog.findIndex((row) => row.etag === prior);
    const status = prior === etag ? 304 : 200;
    const headers = {
      "Cache-Control": cc,
      ETag: etag,
      Date: new Date(at).toUTCString(),
    };
    const bytes = status === 304 ? 0 : Buffer.byteLength(body);
    if (status === 200) {
      headers["Content-Length"] = bytes;
      headers["Content-Type"] = "text/html; charset=utf-8";
    }
    active.origin.push([i, at - epoch, id, validator, status, cc, bytes]);
    res.writeHead(status, headers).end(status === 304 ? undefined : body);
  });
  try {
    server.listen(0, "127.0.0.1");
    await once(server, "listening");
    const page = await browser.newPage({ serviceWorkers: "block" });
    const home = "http://127.0.0.1:" + server.address().port + "/";
    const root = await page.goto(home);
    assert.equal(root.status(), 200);
    assert.equal(page.url(), home);
    const report = {
      node: process.version,
      browser: browser.version(),
      rows,
      policies,
      catalog,
      rounds: [],
    };
    if (repair) {
      report.sent = [];
      await page.evaluate(
        () =>
          new Promise((resolve, reject) => {
            window.edits = [];
            window.received = [];
            window.con = new EventSource("/changes");
            window.con.onopen = () => resolve(true);
            window.con.onmessage = (e) =>
              window.edits.push([Date.now(), JSON.parse(e.data)]);
            window.con.onerror = () =>
              reject(Error("Failed to open edit stream"));
          }),
      );
    }
    const start = performance.now();
    const wall = Date.now();
    epoch = report.epoch = Math.ceil(wall / 1000) * 1000 + 1000;
    for (let t = 0; t < (phase ? 24 : 48); ++t) {
      const target = epoch + t * 1000 + 180;
      if (repair) {
        const changed = rows.flatMap(([, edit], i) => (edit === t ? [i] : []));
        if (changed.length) {
          await sleep(Math.max(target - 160 - Date.now(), 0));
          const raw = "data: " + JSON.stringify(changed) + "\n\n";
          report.sent.push([
            Date.now() - epoch,
            changed,
            Buffer.byteLength(raw),
          ]);
          stream.write(raw);
        }
      }
      await sleep(Math.max(target - Date.now(), 0));
      const paths = routes.map((_, i) => (i + 37 * t) % routes.length);
      active = { begin: Date.now() - epoch, origin: [] };
      active.reads = await page.evaluate(readBatch, {
        paths,
        epoch,
        representations: catalog,
        arms: repair ? policies : null,
      });
      active.finished = Date.now() - epoch;
      assert(
        active.begin >= 1000 * t && active.finished < 1000 * (t + 1),
        "Batch crossed a second: " +
          JSON.stringify([t, active.begin, active.finished]),
      );
      report.rounds.push(active);
      if (t % 8 === 0)
        console.error(
          "Round",
          t,
          "origin",
          active.origin.length,
          "duration ms",
          active.finished - active.begin,
        );
      active = null;
    }
    report.drift = Math.round(Date.now() - wall - (performance.now() - start));
    assert(Math.abs(report.drift) < 50);
    if (repair)
      report.received = await page.evaluate(() => {
        window.con.close();
        return window.received;
      });
    process.stdout.write(JSON.stringify(report) + "\n");
  } finally {
    server.closeAllConnections();
    server.close();
    await browser.close();
  }
}

main().catch((err) => {
  console.error(err);
  process.exitCode = 1;
});
