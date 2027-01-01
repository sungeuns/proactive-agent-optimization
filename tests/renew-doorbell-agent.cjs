"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs"),
  path = require("node:path");
const dir = __dirname,
  packed = fs.existsSync(path.join(dir, "extension/worker.js"));
const base = packed ? path.join(dir, "extension") : path.join(dir, "../tools");
const watch = require(path.join(base, "offerwatch_renew_doorbell.js")),
  api = require(path.join(base, "offerwatch_renew_encore.js"));
const ext = packed
  ? base
  : path.join(dir, "../examples/renew-doorbell/extension");
const manifest = JSON.parse(fs.readFileSync(path.join(ext, "manifest.json")));
assert.deepEqual(manifest.permissions, ["notifications", "alarms", "storage"]);
assert.equal(manifest.host_permissions, undefined);
assert.match(
  manifest.content_security_policy.extension_pages,
  /connect-src 'none'/,
);
const demo = (rows) =>
  api.series(
    [
      api.header,
      ...rows.map(([p, stock = 1, fee = 4000], i) =>
        [
          "Test",
          "Mug",
          "01234",
          i + 1,
          100 + i * 100,
          p - fee,
          fee,
          stock,
          4000,
        ].join(","),
      ),
    ].join("\n"),
  );
const plan = demo([
  [105000],
  [100000],
  [99000],
  [100001, 1, 5001],
  [100000],
  [100000],
]);
const first = api.read(api.serialize(api.publish(plan, 2)));
const book = api.remember(first, "sku,budget_krw\nMug,100000\n");
const rows = (n, h = false, k = "both", s = plan) =>
  api.serialize(api.publish(s, n, k), h);
for (const html of [false, true]) {
  const w = watch.start(book, true);
  const quiet = watch.enter(w, rows(3, html), 300);
  assert.equal(quiet.status, "quiet");
  assert.equal(
    watch.enter(quiet.next, rows(5, html, "now"), 500).status,
    "quiet",
  );
  assert.equal(
    watch.enter(quiet.next, rows(5, html, "last"), 500).status,
    "inspect",
  );
  assert.equal(
    watch.enter(quiet.next, rows(6, html, "last"), 600).status,
    "quiet",
  );
  const gate = watch.enter(quiet.next, rows(6, html), 600);
  assert.equal(gate.status, "inspect");
  assert.equal(watch.enter(gate.next, rows(6, html), 608).status, "spent");
  assert.equal(watch.enter(quiet.next, rows(3, html), 800).status, "old");
  assert.equal(
    watch.enter(watch.start(book, false), rows(5, html), 500).status,
    "off",
  );
  assert.equal(watch.enter(quiet.next, rows(5, html), 2880).status, "late");
  assert.equal(watch.enter(quiet.next, rows(5, html), 2879).status, "inspect");
  assert.throws(() => watch.enter(quiet.next, rows(5, html), 499));
  assert.throws(() =>
    watch.enter(quiet.next, rows(5, html).replace("01234", "04524"), 503),
  );
  assert.throws(() => watch.enter(w, rows(5, html) + "<script>", 503));
  const p = {
    ...gate.next.held,
    quantity: 1,
    currency: "KRW",
    checked: 650,
    available: true,
  };
  assert.equal(watch.check(gate.next, p, 660), "candidate");
  assert.equal(watch.check({ ...gate.next, allowed: false }, p, 660), "off");
  assert.throws(() => watch.check(gate.next, p, 599));
  for (const [key, value] of Object.entries({
    currency: "USD",
    checked: 599,
    shop: "X",
    zone: "99999",
    sku: "Mugs",
    rev: 5,
    quantity: 2,
    total: 100001,
    end: 5000,
    available: false,
  })) {
    assert.equal(watch.check(gate.next, { ...p, [key]: value }, 660), "cart");
  }
  assert.equal(watch.check(gate.next, p, 649), "cart");
  assert.equal(watch.check(gate.next, p, 2880), "late");
  for (const s of [
    [[105000], [100000], [99000], [101000, 0], [100000]],
    [[105000], [100000], [99000], [101000], [100000, 0]],
    [[105000], [100000], [99000], [101000], [100001]],
  ])
    assert.equal(
      watch.enter(w, rows(5, html, "both", demo(s)), 501).status,
      "quiet",
    );
}
for (const [region, count] of [
  ["04524", 5],
  ["63122", 6],
]) {
  const f = path.join(
    dir,
    packed ? "woo" : "../examples/renew-doorbell/woo",
    "region-" + region + ".csv",
  );
  const s = api.series(fs.readFileSync(f, "utf8"));
  const initial = api.read(api.serialize(api.publish(s, 2)));
  const keys = [...initial.items.keys()];
  for (const html of [false, true]) {
    let selected = 0;
    for (const sku of keys) {
      const bk = api.remember(initial, "sku,budget_krw\n" + sku + ",100000\n");
      const p = api.serialize(api.publish(s), html);
      const r = watch.enter(
        watch.start(bk, true),
        p,
        s.items.get(sku).at(-1).t,
      );
      selected += Number(r.status === "inspect");
    }
    assert.equal(selected, count);
  }
}
console.log(
  "Two store zones, two formats, one-shot inspection and cart boundaries passed",
);
