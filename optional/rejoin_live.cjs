"use strict";
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path");
const M = require("../tools/meter.cjs"),
  R = require("../tools/rejoin.cjs"),
  H = require("../tools/rejoin_serve.cjs");
const { watch } = require("../tools/frontier_agent.cjs"),
  { htmlPrice, label } = require("./pricewindow_live.cjs");
const { cellBytes } = require("./windowcap_check.cjs");
const profiles = ["stay", "back"],
  modes = ["lifetime", "topup", "all", "html", "stream"];
const ids = ["A0", "A1", "A2", "A3", "A4"],
  scope = { store: "A", country: "KR", currency: "KRW", edition: "winter" };
const palette = ["", ...ids.flatMap((s) => [98000, 99000, 100000].map((p) => label(s, p)))];
const pins = [
  "5fd3383aacc66153dc581796c15ebff1998a0c58c6b53d8dcb7d7d889ae62ab9",
  "abef01d4115b1ec93c2a86d79e0df8da0b3cb3049e0350bb66f1196401143686",
];
function setup(r) {
  const pairs = r.meter.products.map((x) => [x.id, x.sku]);
  const merchant = M.start({ scope, pairs, approved: true, depth: 2, duration: 3000 });
  const entries = [];
  for (const when of profiles)
    for (const policy of modes)
      for (const item of ids) {
        const config = {
          scope,
          item,
          format: "meter-1",
          registeredStep: 0,
          registeredAt: r.begin,
          approved: true,
          price: "110000",
          localId: item + "-" + when + "-" + policy,
          unitLimit: "97000",
          ceiling: "100000",
          until: r.begin + 120000,
          depth: 2,
          reserve: 100,
          maxAge: 3000,
        };
        entries.push({ config, when, policy, item, agent: watch(config) });
      }
  return { merchant, entries, prior: null };
}
function update(g, r) {
  const b = M.observe(g.merchant, r.meter, r.begin);
  g.merchant = b.state;
  const v = R.view(b.state, r.meter),
    full = R.select(null, v),
    adjacent = R.select(g.prior, v);
  g.prior = v;
  const streams = [adjacent, r.step === 3 ? full : [1, 2].includes(r.step) ? null : adjacent];
  const packets = streams.map((stream, i) => {
    if (i && [1, 2].includes(r.step)) return modes.map(() => null);
    // Re-extract the same price and terms from a controlled HTML fixture.
    let html = null;
    if (stream) {
      const data = JSON.parse(stream);
      data[7] = data[7].map(([sku]) => {
        const page =
          r.html[sku] + "<p>" + r.meter.fee + " KRW under " + r.meter.threshold + " KRW</p>";
        const [, fee, min] = page.match(/<p>(\d+) KRW under (\d+) KRW<\/p>$/);
        const p = htmlPrice(page);
        return [sku, p, String(+p + (+p < +min ? +fee : 0))];
      });
      html = JSON.stringify(data);
      assert.equal(html, stream);
    }
    return [b.file, i && r.step === 3 ? full : b.file, full, html, stream];
  });
  return { streams, packets, v };
}
function plan(g, r, { packets, streams }) {
  assert.deepEqual(
    r.messages.map((x) => x?.text ?? null),
    streams,
  );
  const stamp = { step: r.step, observedAt: r.begin, validUntil: r.deadline };
  return g.entries.map((e) => {
    if (e.when === "back" && r.step === 3)
      e.agent = watch(e.config, structuredClone(e.agent.checkpoint()));
    const i = profiles.indexOf(e.when),
      text = e.policy === "stream" ? r.messages[i]?.text : packets[i][modes.indexOf(e.policy)];
    e.task = text ? e.agent.observe(text, stamp, r.now).task : null;
    return e.task?.price ?? null;
  });
}
function settle(g, r) {
  const screen = Array(120).fill("");
  for (const [i, e] of g.entries.entries()) {
    if (!e.task) continue;
    const c = r.carts[e.item],
      t = e.task;
    const quote = {
      ...scope,
      item: c.sku,
      step: r.step,
      forTask: t,
      quantity: c.count,
      price: String(c.total - c.shipping),
      extra: String(c.shipping),
      total: String(c.total),
      observedAt: r.cartMs,
      available: c.status === "ready" && c.currency === "KRW" && c.tax === 0 && !c.coupon_applied,
    };
    if (e.agent.accepts(t, quote, r.cartMs)) {
      screen[i] = label(e.item, c.total);
      assert(!e.agent.accepts(t, quote, r.cartMs));
    }
  }
  return screen;
}
async function lab() {
  const source = H.feed(),
    doc =
      `<!doctype html><meta charset="utf-8"><style>body{margin:0;display:grid;grid-template-columns:repeat(5,160px)}div{background:#f3f7fc;color:#163042;text-align:center;white-space:pre;font:14px/28px monospace;height:28px;box-shadow:inset 0 0 0 1px #b8cbdb}</style>` +
      '<div role="status"></div>'.repeat(120);
  const service = await H.serve({ source, port: 0, approved: true, page: doc });
  const browser = await require("playwright").chromium.launch();
  try {
    const page = await browser.newPage({
      serviceWorkers: "block",
      viewport: { width: 800, height: 672 },
      deviceScaleFactor: 1,
    });
    page.setDefaultTimeout(1350);
    const links = [];
    await page.route("**/*", (route) => {
      const u = new URL(route.request().url());
      if (u.origin !== service.url || !["/", "/offers"].includes(u.pathname)) return route.abort();
      links.push(u.pathname);
      return route.continue();
    });
    await page.goto(service.url, { waitUntil: "domcontentloaded" });
    await page.evaluate(() => {
      window.connections = [];
      window.inboxes = [[], []];
      window.errors = [];
      window.attach = (i) =>
        new Promise((resolve, reject) => {
          const link = (connections[i] = new EventSource("/offers"));
          link.onopen = () => resolve(true);
          link.onmessage = (e) => inboxes[i].push({ text: e.data, at: Date.now() });
          link.onerror = () => {
            errors.push(i);
            reject(Error("connection error"));
          };
        });
      return document.fonts.ready.then(() => true);
    });
    const send = (x) => process.stdout.write(JSON.stringify(x) + "\n");
    const paint = (values) =>
      page.evaluate(
        (values) =>
          new Promise((resolve) => {
            document.querySelectorAll("div").forEach((v, i) => {
              v.textContent = values[i] ?? "";
            });
            requestAnimationFrame(() => requestAnimationFrame(() => resolve(true)));
          }),
        values,
      );
    async function picture() {
      const start = Date.now(),
        image = (await page.screenshot()).toString("base64");
      return { start, image, end: Date.now() };
    }
    let g;
    for await (const line of require("node:readline").createInterface({ input: process.stdin })) {
      const { op, row: r } = JSON.parse(line);
      if (op === "open") {
        await paint(Array.from({ length: 120 }, (_, i) => palette[i % palette.length]));
        const calibration = (await picture()).image;
        await paint([]);
        await page.evaluate(async () => {
          await attach(0);
          await attach(1);
        });
        send({ version: browser.version(), calibration });
      } else if (op === "plan") {
        if (!r.step) g = setup(r);
        if (r.step === 1) await page.evaluate(() => connections[1].close());
        const next = update(g, r);
        if (r.step === 1)
          for (let t = 0; t < 100 && source.size() !== 1; t++)
            await new Promise((resolve) => setTimeout(resolve, 5));
        r.sent = Date.now();
        source.publish(next.v);
        if (r.step === 3) await page.evaluate(() => attach(1));
        await page.waitForFunction(
          (flags) => flags.every((b, i) => !b || inboxes[i].length),
          next.streams.map(Boolean),
        );
        const q = await page.evaluate(() => ({ messages: inboxes.map((x) => x.splice(0)), errors }));
        assert.deepEqual(q.errors, []);
        assert(q.messages.every((a) => a.length < 2));
        r.messages = q.messages.map((x) => x[0] ?? null);
        r.now = Date.now();
        send({
          clients: source.size(),
          sent: r.sent,
          messages: r.messages,
          now: r.now,
          decision: plan(g, r, next),
        });
      } else if (op === "show") {
        await paint(settle(g, r));
        const first = await picture();
        await new Promise((resolve) => setTimeout(resolve, 510));
        const second = await picture();
        await paint([]);
        const clear = await picture();
        send({ first, second, clear });
      } else if (op === "finish") {
        assert(
          await page.evaluate(() => {
            connections.forEach((x) => x.close());
            return !errors.length && inboxes.every((a) => !a.length);
          }),
        );
        send(links);
        break;
      } else throw Error(op);
    }
  } finally {
    await browser.close();
    await service.close();
  }
}
if (require.main === module && process.argv[2] === "--lab")
  lab().catch((error) => {
    console.error(error);
    process.stdin.destroy();
    process.exitCode = 1;
  });
const out = path.resolve(__dirname, "../results/rejoin-live.json");
function load(i) {
  const raw = fs.readFileSync(
    path.join(path.dirname(out), "measured", i ? "rejoin-repeat.json" : "rejoin-live.json"),
  );
  assert.equal(require("node:crypto").createHash("sha256").update(raw).digest("hex"), pins[i]);
  return JSON.parse(raw);
}
function scan(d) {
  const reference = cellBytes(d.screen.calibration).slice(0, palette.length);
  return (png) =>
    cellBytes(png).map((bytes) => {
      const match = reference
        .map((cell, i) => {
          if (bytes.equals(cell)) return i;
          let changed = 0;
          for (let j = 0; j < cell.length; j++)
            if (cell[j] !== bytes[j]) {
              if (
                Math.min(cell[j], bytes[j]) < 230 ||
                Math.abs(cell[j] - bytes[j]) > 20 ||
                ++changed > 1
              )
                return -1;
            }
          return i;
        })
        .filter((i) => i >= 0);
      assert.equal(match.length, 1);
      return palette[match[0]];
    });
}
function audit(d) {
  assert.equal(d.orders, 0);
  assert.deepEqual(d.links, ["/", "/offers", "/offers", "/offers"]);
  const read = scan(d),
    g = setup(d.rows[0]);
  const summary = {},
    timing = [];
  for (const [i, r] of d.rows.entries()) {
    assert.equal(r.step, i);
    const next = update(g, r);
    assert.deepEqual(plan(g, r, next), r.decision);
    const labels = settle(g, r);
    assert.deepEqual(read(r.screen.first.image), labels);
    assert.deepEqual(read(r.screen.second.image), labels);
    assert.deepEqual(read(r.screen.clear.image), Array(120).fill(""));
    const times = r.messages.filter(Boolean).map((m) => m.at - r.sent);
    const gap = r.screen.second.start - r.screen.first.end,
      slack = r.deadline - r.end;
    assert(times.every((n) => n >= 0 && n <= r.now - r.sent) && gap >= 500 && slack > 0);
    timing.push({ i, times, gap, slack });
    for (const [a, k] of profiles.entries()) {
      for (const [b, m] of modes.entries()) {
        const s = (summary[k + "-" + m] ??= { packets: 0, rows: 0, bytes: 0, checks: 0, hits: {} });
        const file = next.packets[a][b];
        if (file) {
          s.packets++;
          s.rows += JSON.parse(file)[7].length;
          s.bytes += Buffer.byteLength(file);
        }
        const offset = (a * modes.length + b) * ids.length;
        ids.forEach((sku, j) => {
          if (r.decision[offset + j]) s.checks++;
          if (labels[offset + j]) {
            assert.equal(s.hits[sku], undefined);
            s.hits[sku] = r.step;
          }
        });
      }
    }
  }
  return { summary, timing };
}
function report() {
  const [a, b] = [0, 1].map((i) => audit(load(i)));
  assert.deepEqual(a.summary, b.summary);
  return { pins, summary: a.summary, timing: [a.timing, b.timing] };
}
if (require.main === module && process.argv[2] !== "--lab") {
  const r = report();
  if (process.argv[2] === "--record") fs.writeFileSync(out, JSON.stringify(r, null, 2) + "\n");
  else assert.deepEqual(r, JSON.parse(fs.readFileSync(out)));
  console.table(
    Object.fromEntries(
      Object.entries(r.summary).map(([k, x]) => [k, { ...x, hits: Object.keys(x.hits).length }]),
    ),
  );
}
module.exports = { load, report, audit };
