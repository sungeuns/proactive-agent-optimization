"use strict";
const fs = require("node:fs"),
  path = require("node:path"),
  assert = require("node:assert/strict");
const { lab } = require("./postage_live.cjs");
const { cellBytes } = require("./windowcap_check.cjs");
const api = require("../tools/pricewindow_agent.cjs");
const hash = (s) => require("node:crypto").createHash("sha256").update(s).digest("hex");
const pin = "3e3eda51ca3a5468fd7a3c5d12ffd7898b7df67c9449c8c4d572bb4c462835e4";
const repeatPin = "35d173dc1fe2bc1de84da33419afc6a6c909cb6561a3a9572ee0e885f878891d";
const out = path.resolve(__dirname, "../results/pricewindow-live.json");
const scope = { store: "test", country: "KR", currency: "KRW", edition: "series" };
const policies = ["page", "full", "sale", "previous", "windowHtml", "windowJson"];
const schedules = ["1234", "234", "2", "13"];
const label = (item, total) => item + " " + total.toLocaleString("en-US");
const palette = [
  "",
  ...["A", "B"].flatMap((k) =>
    [0, 1, 2, 3, 4].flatMap((i) => [97000, 98000, 99000, 100000].map((total) => label(k + i, total))),
  ),
];
// Use only the independently painted calibration chart. Chromium left one
// faint background subpixel different in some cells. Never use cart truth,
// predicted values or the position of the label to break a tie.
function decoder(chart, diagnostics) {
  const ref = cellBytes(chart);
  const exact = new Map();
  ref.forEach((pixels, i) => {
    const key = hash(pixels),
      text = palette[i % palette.length];
    if (exact.has(key)) assert.equal(exact.get(key), text);
    exact.set(key, text);
  });
  assert.equal(exact.size, palette.length);
  function distance(a, b) {
    let delta = 0;
    for (let i = 0; i < a.length; i++) {
      if (a[i] === b[i]) continue;
      if (delta || Math.min(a[i], b[i]) < 230 || Math.abs(a[i] - b[i]) > 20) return Infinity;
      delta = Math.abs(a[i] - b[i]);
    }
    return delta;
  }
  const references = ref.slice(0, palette.length);
  return (image) =>
    cellBytes(image).map((bytes) => {
      const key = hash(bytes);
      if (exact.has(key)) return exact.get(key);
      const differences = references.map((other) => distance(other, bytes));
      const matches = differences.filter(Number.isFinite);
      assert.equal(matches.length, 1);
      diagnostics.adjusted++;
      diagnostics.largest = Math.max(diagnostics.largest, matches[0]);
      return palette[differences.indexOf(matches[0])];
    });
}
function htmlPrice(s) {
  const block = s.match(/<ins[^>]*>([\s\S]*?)<\/ins>/)?.[1] ?? s;
  const prices = Array.from(block.matchAll(/<bdi>([\d,]+)<span[^>]+>&#8361;<\/span><\/bdi>/g));
  assert.equal(prices.length, 1);
  return prices[0][1].replaceAll(",", "");
}
function table(text, step) {
  return api.read(text, { scope, pin: hash(text), step });
}
function convert(wire) {
  const { prices, ...meta } = JSON.parse(wire);
  const html =
    "<table>" +
    prices.map(([id, price]) => "<tr><td>" + id + "</td><td>" + price + "</td></tr>").join("") +
    "</table>";
  const rows = Array.from(html.matchAll(/<tr><td>([AB][0-4])<\/td><td>(\d+)<\/td><\/tr>/g), (m) => [
    m[1],
    m[2],
  ]);
  const json = JSON.stringify({ ...meta, prices: rows });
  assert.equal(json, wire);
  return json;
}
function register(_, first) {
  const entries = policies.flatMap((policy) =>
    schedules.flatMap((when) =>
      first.rows.map((row) => {
        assert.equal(row.price, htmlPrice(row.html));
        const item = row.id;
        const w = api.watch({
          scope,
          localId: item + when + policy,
          item,
          registeredStep: 0,
          registeredAt: first.observedAt,
          price: row.price,
          ceiling: "100000",
          approved: true,
          priceOnly: true,
          until: first.observedAt + 60000,
          reserve: 1000,
          maxAge: 3000,
        });
        return { policy, when, item, w };
      }),
    ),
  );
  return { entries, files: [] };
}
function select(group, row) {
  const { step, observedAt, deadline: validUntil, rows, now } = row;
  assert.equal(step, group.files.length);
  const available = rows.filter((x) => x.stock);
  const current = { step, observedAt, validUntil, prices: available.map((r) => [r.id, r.price]) };
  group.files.push(current);
  if (!step) return Array(120).fill(null);
  const pack = api.build(scope, group.files, true);
  const head = JSON.parse(pack.full);
  const replace = (prices) => JSON.stringify({ ...head, prices });
  const fromPages = available.map((r) => [r.id, htmlPrice(r.html)]);
  assert.deepEqual(fromPages, current.prices);
  const earlier = new Map(group.files.at(-2).prices);
  const texts = {
    page: replace(fromPages),
    full: pack.full,
    sale: replace(available.filter((r) => r.sale).map((r) => [r.id, r.price])),
    previous: replace(current.prices.filter(([id, p]) => earlier.has(id) && +p < +earlier.get(id))),
    windowHtml: convert(pack.below),
    windowJson: pack.below,
  };
  const tables = Object.fromEntries(Object.entries(texts).map(([k, v]) => [k, table(v, step)]));
  return group.entries.map((x) => {
    x.task = null;
    if (!x.when.includes(String(step))) return null;
    const decision = x.w.observe(tables[x.policy], now);
    assert.ok(["quiet", "closed", "check"].includes(decision.state));
    x.task = decision.task;
    return x.task?.price ?? null;
  });
}
function settle(group, { rows, at }) {
  return group.entries.map((x) => {
    if (!x.task) return "";
    const r = rows[x.item],
      task = x.task;
    const quote = {
      ...scope,
      item: x.item,
      step: task.step,
      forTask: task,
      price: String(r.total - r.shipping),
      extra: String(r.shipping),
      total: String(r.total),
      observedAt: at,
      quantity: r.count,
      available:
        r.status === "ready" &&
        r.sku === x.item &&
        r.currency === "KRW" &&
        r.tax === 0 &&
        !r.coupon_applied,
    };
    const ok = x.w.accepts(task, quote, at);
    if (!ok) return "";
    assert.equal(x.w.accepts(task, quote, at), false);
    return label(x.item, r.total);
  });
}
function audit(data) {
  assert.equal(data.network, 0);
  assert.equal(data.orders, 0);
  assert.deepEqual(Object.keys(data.scenes), ["A", "B"]);
  const diagnostics = { adjusted: 0, largest: 0 };
  const decode = decoder(data.screen.calibration, diagnostics);
  const fresh = () => ({
    all: 0,
    anyTime: 0,
    eligible: 0,
    first: 0,
    recovered: 0,
    miss: 0,
    invalid: 0,
    late: 0,
    duplicate: 0,
    checks: 0,
  });
  const summary = Object.fromEntries(policies.map((p) => [p, fresh()]));
  const bySchedule = Object.fromEntries(
    schedules.map((k) => [k, Object.fromEntries(policies.map((p) => [p, fresh()]))]),
  );
  const timings = [],
    marks = {};
  for (const [k, series] of Object.entries(data.scenes)) {
    const group = register("", series[0]);
    const traces = group.entries.map(() => ({
      eligible: [],
      visible: [],
      checked: 0,
      late: 0,
      invalid: 0,
      anyTime: false,
    }));
    assert.equal(series.length, 6);
    for (const r of series) {
      const {
        step,
        begin,
        deadline,
        observedAt,
        now,
        planned,
        cartMs,
        cleared,
        screen,
        decision,
        carts,
      } = r;
      assert.equal(deadline, begin + 3000);
      if (step) assert.ok(begin >= series[step - 1].deadline);
      assert.deepEqual(select(group, r), decision);
      const { first, second, cleared: blank } = screen;
      const ticks = [
        begin,
        observedAt,
        now,
        planned,
        cartMs,
        now + first.start,
        now + first.finish,
        now + second.start,
        now + second.finish,
        now + blank.start,
        now + blank.finish,
        cleared,
      ];
      assert.ok(ticks.every((t, i) => Number.isSafeInteger(t) && (!i || ticks[i - 1] <= t)));
      assert.ok(second.start - first.finish >= 500);
      const values = decode(first.image);
      assert.deepEqual(values, settle(group, { rows: carts, at: cartMs }));
      assert.deepEqual(values, decode(second.image));
      assert.deepEqual(decode(blank.image), Array(120).fill(""));
      timings.push({ k, step, gap: second.start - first.finish, remaining: deadline - cleared });
      for (const [i, x] of group.entries.entries()) {
        const trace = traces[i],
          c = carts[x.item];
        if (decision[i]) trace.checked++;
        const eligible =
          c.status === "ready" && c.sku === x.item && c.count === 1 && c.total <= 100000;
        if (eligible) trace.anyTime = true;
        const ok = eligible && x.when.includes(String(step));
        if (ok) trace.eligible.push(step);
        if (!values[i]) continue;
        if (!ok || values[i] !== label(x.item, c.total)) trace.invalid++;
        else if (cleared >= deadline) trace.late++;
        else trace.visible.push(step);
      }
    }
    for (const [i, entry] of group.entries.entries()) {
      const t = traces[i];
      marks[entry.item + "-" + entry.when + "-" + entry.policy] = [
        t.eligible[0] ?? null,
        t.visible[0] ?? null,
      ];
      for (const target of [summary[entry.policy], bySchedule[entry.when][entry.policy]]) {
        target.all++;
        target.anyTime += Number(t.anyTime);
        target.invalid += t.invalid;
        target.late += t.late;
        target.checks += t.checked;
        target.duplicate += Math.max(0, t.visible.length - 1);
        if (t.eligible.length) {
          target.eligible++;
          if (!t.visible.length) target.miss++;
          else if (t.visible[0] === t.eligible[0]) target.first++;
          else target.recovered++;
        }
      }
    }
  }
  return { version: data.screen.version, diagnostics, summary, bySchedule, timings, marks };
}
function read(repeat = false) {
  const file = repeat ? "pricewindow-repeat.json" : "pricewindow-live.json";
  const raw = fs.readFileSync(path.join(path.dirname(out), "measured", file));
  assert.equal(hash(raw), repeat ? repeatPin : pin);
  return JSON.parse(raw);
}
function report() {
  const first = audit(read()),
    repeat = audit(read(true));
  for (const key of ["summary", "bySchedule", "marks"]) assert.deepEqual(repeat[key], first[key]);
  const { version, diagnostics, timings } = repeat;
  return { pin, ...first, replication: { pin: repeatPin, version, diagnostics, timings } };
}
if (require.main === module) {
  const mode = process.argv[2];
  if (mode === "--lab")
    lab({ palette, register, select, settle }).catch((e) => {
      console.error(e);
      process.stdin.destroy();
      process.exitCode = 1;
    });
  else {
    const result = mode === "--pipe" ? audit(JSON.parse(fs.readFileSync(0))) : report();
    if (mode === "--record") fs.writeFileSync(out, JSON.stringify(result, null, 2) + "\n");
    else if (!mode) assert.deepEqual(result, JSON.parse(fs.readFileSync(out)));
    console.table(result.summary);
  }
}
module.exports = { audit, read, htmlPrice, convert, palette, decoder, label };
