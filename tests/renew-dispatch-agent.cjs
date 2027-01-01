"use strict";
const fs = require("node:fs"),
  path = require("node:path"),
  assert = require("node:assert/strict");
const kit = path.basename(__filename) === "check.cjs";
const tool = (name) =>
  require(
    path.join(
      __dirname,
      kit ? "" : "../tools",
      "offerwatch_renew_dispatch" + name + ".js",
    ),
  );
const core = tool(""),
  feed = tool("_feed");
const read = (f) => fs.readFileSync(path.join(__dirname, f), "utf8");
const data = JSON.parse(
  kit
    ? read("data.json")
    : read("../docs/renew-dispatch.ko.html").match(/const data = (.+);/)[1],
);
assert.equal(data.episodes.length, 33);
const pace = tool("_pace"),
  times = [[], [], [], []];
const all = { plain: [0, 0, 0, 0], sorted: [0, 0, 0, 0], slow: [0, 0, 0, 0] };
all.pace = [0, 0, 0, 0];
let checked = 0,
  shown = 0;
for (const e of data.episodes) {
  const config = { allowed: true, cap: 100000, skus: Object.keys(e.catalog) };
  const test = feed.inspect(
    JSON.stringify(config.skus.map((sku) => e.catalog[sku].offer)),
    e.base,
  );
  assert.deepEqual(test.summary, { timed: 3 });
  for (const [i, fmt] of ["html", "html", "json", "json"].entries()) {
    const timed = !!(i % 2) || e.group === "pace";
    let state = core.begin(e.case);
    for (const [j, slot] of e.slots.entries()) {
      const row = slot.choices[i];
      const items = slot.keys.map((k) => {
        const src = e.catalog[k],
          obj = structuredClone(src.offer);
        const until = obj.offers[0].validThrough;
        if (!timed) delete obj.offers[0].validThrough;
        const raw =
          fmt === "json"
            ? JSON.stringify(obj)
            : src.html +
              (timed
                ? '<time datetime="' + until + '">' + until + "</time>"
                : "");
        const parsed = core.read(raw, k, fmt);
        assert.equal(parsed.due, timed ? src.until : null);
        return { ...parsed, shipping: 4000 };
      });
      const board = { series: e.case, rev: slot.rev, items };
      const cfg = { ...config, allowed: e.case !== "withdraw" || j === 0 };
      const history = e.group === "pace" && i % 2 ? times[i] : [];
      if (e.group === "pace") assert.equal(pace.forecast(history), row.guard);
      const d = pace.choose(state, board, row.loaded, cfg, history);
      state = JSON.parse(JSON.stringify(d.state));
      assert.equal(core.choose(state, board, row.loaded, cfg).status, "repeat");
      assert.deepEqual(d.ticket ?? null, row.ticket);
      let status = d.status;
      if (d.ticket) {
        checked++;
        if (e.group === "pace")
          times[i] = [...times[i], row.received - row.loaded].slice(-3);
        const verify = (bill, now = row.received, ok = true) =>
          core.gate(d.ticket, bill, now, ok);
        status = verify(row.bill, row.received, e.case !== "withdraw");
        if (status === "candidate") {
          assert.equal(verify(row.bill, row.bill.until - 1400), "late");
          for (const key of Object.keys(row.bill))
            assert.equal(verify({ ...row.bill, [key]: null }), "reject", key);
          status = "sent";
        }
      }
      assert.equal(row.status, status);
      assert.equal(status === "sent", !!row.screen);
      if (row.screen) {
        shown++;
        assert(
          row.screen.span >= 1000 && row.screen.last < row.bill.until - e.base,
        );
        if (/^(slow)?[357]{3}$/.test(e.case)) all[e.group][i]++;
      }
    }
  }
}
assert.deepEqual(all.plain, [12, 18, 12, 18]);
const sample = data.episodes.find(
  (e) => e.case === "735" && e.group === "plain",
);
const raw = Object.values(sample.catalog).map((x) => x.offer);
if (kit) assert.deepEqual(JSON.parse(read("products.json")), raw);
const report = (items) => feed.inspect(JSON.stringify(items), sample.base);
assert.deepEqual(
  report({ "@graph": raw }).order.map((x) => x.sku),
  ["OW-B", "OW-C", "OW-A"],
);
assert.throws(() => report([raw[0], ...raw]));
assert.throws(() => report([]));
assert.throws(() => feed.inspect("<script>", sample.base));
for (const [change, status] of [
  [(p) => delete p.sku, "sku"],
  [(p) => p.offers.push(p.offers[0]), "ambiguous"],
  [(p) => delete p.offers[0].validThrough, "date"],
  [(p) => (p.offers[0].validThrough = "2026-12-30"), "date"],
  [(p) => (p.offers[0].validThrough = "2026-02-30T12:34:00Z"), "invalid"],
  [(p) => (p.offers[0].validThrough = "2026-01-01T21:23:04"), "invalid"],
  [
    (p) =>
      (p.offers[0].validFrom = new Date(sample.base + 2000)
        .toISOString()
        .replace(".000Z", "Z")),
    "future",
  ],
]) {
  const p = structuredClone(raw[0]);
  change(p);
  assert.equal(report(p).rows[0].status, status);
}
assert.equal(
  feed.inspect(JSON.stringify(raw), sample.base + 7000).summary.expired,
  3,
);
assert.equal(
  core.instant("2026-12-30T09:00:00+09:00"),
  core.instant("2026-12-30T00:00:00Z"),
);
console.log({ checked, shown, ...all });
