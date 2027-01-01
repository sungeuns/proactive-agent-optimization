"use strict";
// Re-run local watches on archived store evidence. No actual push traffic.
const fs = require("node:fs"),
  assert = require("node:assert/strict");
const B = require("../tools/bounds.js"),
  W = require("../tools/bounds_watch.cjs"),
  { watch } = require("../tools/frontier_agent.cjs");
const { htmlPrice } = require("./pricewindow_live.cjs");
const data = require("../results/measured/bounds-store.json");
const filename = __dirname + "/../results/bounds-replay.json";
const modes = [
  "htmlExact",
  "htmlWide",
  "htmlSame",
  "maximum",
  "unit",
  "wide",
  "retry",
  "policy",
  "observed",
  "probe",
];
function compile(store, mode) {
  const series = data.scenes[store];
  const scope = { store, country: "KR", currency: "KRW", edition: "one" };
  const depth = mode === "retry" ? 2 : 1;
  const history = [],
    packets = [];
  const traffic = { offers: 0, rows: 0, probes: 0 };
  const ids = series[0].products.map((x) => x.id);
  const rule = mode === "policy" ? "1000,6000,100000,100000" : "6000";
  let state = W.initial(
    W.settings(
      "https://store.example",
      series[0].products.map((x) => x.id + "=" + x.sku).join(","),
      store,
      "one",
      rule,
      "2",
      String(depth),
    ),
  );
  for (const r of series.slice(0, 11)) {
    const { step, observedAt, validUntil } = r;
    const source = JSON.stringify(r.products);
    const products = B.parse(source, ids);
    if (mode.startsWith("html")) {
      products.rows = products.rows.map(([id, p]) => {
        if (p === null) return [id, p];
        const parsed = htmlPrice(r.html[id]);
        assert.equal(parsed, p);
        return [id, parsed];
      });
    }
    let range = B.rule(rule);
    if (mode === "htmlExact" || mode === "observed") {
      const { fee, minimum } = r.terms;
      range = B.rule([fee, fee, minimum, minimum].join(","));
    }
    if (mode === "probe" && step) {
      // Prior approval covers the common flat fee below a fixed 100k threshold.
      const target = products.rows.find(
        ([id, p], i) => p !== null && Number(p) < 100000 && Number(p) < Number(history[0].rows[i][1]),
      );
      if (target) {
        const cart = r.carts[target[0]];
        assert.equal(cart.status, "ready");
        traffic.probes++;
        range = B.rule([cart.shipping, cart.shipping, 100000, 100000].join(","));
      } else range = B.rule("0,6000,100000,100000");
    }
    if (mode === "maximum") range = { minimumFee: 6000, maximumFee: 6000 };
    const frame = B.frame(products, { step, observedAt, validUntil, ...range });
    history.push(frame);
    const automated = W.advance(state, source, observedAt);
    state = automated.state;
    if (!step) continue;
    const stamp = { scope, registeredStep: 0, step, observedAt, validUntil, depth };
    const chosen = B.issue({ scope, history, depth, approved: true });
    let file = chosen.file;
    if (["wide", "retry", "policy"].includes(mode)) {
      assert.equal(file, automated.file);
      file = automated.file;
    }
    if (["unit", "maximum", "htmlExact", "htmlWide"].includes(mode)) {
      const rows = frame.rows.filter(
        ([id, p], i) =>
          p !== null &&
          (mode !== "unit" ||
            history
              .slice(0, -1)
              .every((f) => f.rows[i][1] === null || Number(f.rows[i][1]) > Number(p))),
      );
      file = rows.length
        ? JSON.stringify([
            "bounds-1",
            Object.values(scope),
            0,
            step,
            observedAt,
            validUntil,
            depth,
            rows,
          ])
        : null;
    }
    if (file) {
      traffic.offers++;
      traffic.rows += JSON.parse(file)[7].length;
    }
    packets.push(file ? B.open(file, { ...stamp, approved: true }) : null);
  }
  return { packets, scope, depth, series, traffic };
}
function trial(streams, { unit = 97000, cap = 100000, limit = 10, loss = false } = {}) {
  const sums = { eligible: 0, possible: 0, first: 0, found: 0, checks: 0, rejected: 0 };
  const details = {};
  for (const { packets, scope, depth, series } of streams) {
    for (const product of series[0].products) {
      const item = product.sku;
      const grant = {
        scope,
        depth,
        approved: true,
        registeredStep: 0,
        registeredAt: series[0].observedAt,
        until: series.at(-1).validUntil,
        item,
        localId: item + "-run",
        price: product.prices.price,
        unitLimit: String(unit),
        ceiling: String(cap),
        reserve: 10,
        maxAge: 2000,
      };
      const eligible = series
        .slice(1, 11)
        .filter((r) => {
          const c = r.carts[item];
          return c.status === "ready" && c.total <= cap && c.total - c.shipping <= unit;
        })
        .map((r) => r.step);
      let a = watch(grant),
        found = null;
      const checks = [];
      for (const [i, packet] of packets.entries()) {
        const r = series[i + 1];
        if (r.step === 6) a = watch(grant, JSON.parse(JSON.stringify(a.checkpoint())));
        if (!packet || checks.length >= limit || (loss && r.step === eligible[0])) continue;
        const { text, stamp, view } = packet;
        let d = a.observe(text, stamp, r.observedAt);
        if (view) d = a.complete(view, r.observedAt);
        if (!d.task) continue;
        const c = r.carts[item];
        checks.push(r.step);
        assert.equal(c.status, "ready");
        if (
          a.accepts(
            d.task,
            {
              ...scope,
              forTask: d.task,
              item: c.sku,
              step: r.step,
              price: String(c.total - c.shipping),
              total: String(c.total),
              extra: String(c.shipping),
              observedAt: r.cartMs,
              quantity: c.count,
              available: true,
            },
            r.cartMs,
          )
        ) {
          assert(eligible.includes(r.step) && found === null && r.cartMs < r.validUntil);
          found = r.step;
        }
      }
      sums.eligible += Number(eligible.length > 0);
      sums.possible += Number(eligible.length > Number(loss));
      sums.first += Number(found !== null && found === eligible[0]);
      sums.found += Number(found !== null);
      sums.checks += checks.length;
      sums.rejected += checks.length - Number(found !== null);
      details[item] = { eligible, checks, found };
    }
  }
  return { sums, details };
}
function report() {
  const results = {};
  for (const mode of modes) {
    const streams = ["A", "B"].map((store) => compile(store, mode));
    const traffic = Object.fromEntries(
      ["offers", "rows", "probes"].map((k) => [k, streams[0].traffic[k] + streams[1].traffic[k]]),
    );
    const caps = [1, 2, 10].map((limit) => trial(streams, { limit }));
    const loss = [1, 2, 10].map((limit) => trial(streams, { limit, loss: true }));
    const sweep = { eligible: 0, first: 0, found: 0, checks: 0, rejected: 0 };
    for (let unit = 95000; unit <= 100000; unit += 1000)
      for (let cap = 96000; cap <= 105000; cap += 1000) {
        const { sums } = trial(streams, { unit, cap });
        for (const key of Object.keys(sweep)) sweep[key] += sums[key];
      }
    results[mode] = {
      traffic,
      normal: caps.map((x) => x.sums),
      loss: loss.map((x) => x.sums),
      details: caps[2].details,
      afterLoss: loss[2].details,
      sweep,
    };
  }
  return results;
}
if (require.main === module) {
  const r = report();
  const raw = JSON.stringify(r, null, 2) + "\n";
  if (process.argv[2] === "--record") fs.writeFileSync(filename, raw, { flag: "wx" });
  else assert.equal(fs.readFileSync(filename, "utf8"), raw);
  console.table(
    Object.fromEntries(
      Object.entries(r).map(([k, x]) => [
        k,
        {
          ...x.traffic,
          ...x.normal[2],
          b1: x.normal[0].found,
          b2: x.normal[1].found,
          loss: x.loss[2].found,
          sweepFirst: x.sweep.first,
        },
      ]),
    ),
  );
}
module.exports = { report, compile, trial };
