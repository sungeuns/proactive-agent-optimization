// Native 2.6.18 exports only. Offline Node test, no store, browser or network.
"use strict";
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const { publisher } = require("../tools/offerwatch_renew_rulerelay.cjs");

const capture = (name) =>
  JSON.parse(
    readFileSync(
      join(__dirname, "../results/measured/catch-renew-" + name + ".json"),
      "utf8",
    ),
  );
const native = capture("rulefeed-exports");
assert.equal(native.versions[2], "2.6.18");
const cfg = Object.freeze({
  channel: "Local-Q.2",
  count: 2,
  product: native.product,
  offset: 540,
  ttl: 6000,
  shareAllTimes: true,
});
const start = Date.UTC(2032, 0, 1);
const now = start - 60000;
const span = (hours = 0) => [
  start + hours * 3600000,
  start + hours * 3600000 + 601000,
];
const wire = (issued, changed, windows, channel = cfg.channel) => ({
  channel,
  issued,
  until: issued + 6000,
  changed,
  windows,
});

// These fixed captures contain no embedded newlines. Keep their quoted CSV fields intact.
const split = (source) => {
  const lines = source.trimEnd().split("\n");
  assert.equal(lines.length, 14);
  const [header, ...rows] = lines;
  return {
    header,
    rows: Object.fromEntries(
      rows.map((line) => [Number(line.split(",", 1)[0]), line]),
    ),
  };
};
const before = split(native.before),
  after = split(native.after);
const csv = (...rows) => [before.header, ...rows, ""].join("\n");
const from = (doc, ...ids) =>
  csv(
    ...ids.map((id) => {
      assert.ok(doc.rows[id]);
      return doc.rows[id];
    }),
  );
const old = (...ids) => from(before, ...ids);
const fresh = (...ids) => from(after, ...ids);
const one = old(4);
const off = old(1, 2, 3);
const refuses = (fn) =>
  assert.throws(
    fn,
    (e) =>
      e instanceof Error &&
      !/오전|private|Local window|product_variants|wdr_bulk_discount/.test(
        e.message,
      ),
  );

// Explicit, exact publication permission. Some scope checks happen on the first CSV.
for (const wrong of [
  null,
  [],
  {},
  Object.create(cfg),
  { ...cfg, shop: "another" },
  ...[false, null, 0, 1, "true", undefined].map((shareAllTimes) => ({
    ...cfg,
    shareAllTimes,
  })),
])
  refuses(() => publisher(wrong)(one, now));
for (const [key, values] of Object.entries({
  channel: ["", " local", "a/b", "한글", "_test", "x".repeat(65), 42, null],
  product: [false, 0, "10", -1, 1.2, 2147483648],
  count: [true, 0, "2", 10000, 2.01],
  offset: [1, "540", null, -540, Infinity],
  ttl: [999, 86400001, 1000.1, "6000", false],
})) {
  for (const val of values)
    refuses(() => publisher({ ...cfg, [key]: val })(one, now));
}
for (const ttl of [1000, 86400000]) {
  const channel = "M".repeat(64);
  assert.deepEqual(publisher({ ...cfg, ttl, channel })(one, now), {
    ...wire(now, now, [span()], channel),
    until: now + ttl,
  });
}

// One channel remains bound to the selected product, count and timezone.
const scope = { ...cfg };
const send = publisher(scope);
Object.assign(scope, {
  product: native.other,
  count: 3,
  channel: "elsewhere",
  offset: 0,
});
const initial = send(old(10, 4, 1, 2, 3), now);
assert.deepEqual(initial, wire(now, now, [span()]));
initial.windows[0][0] = 1;
assert.deepEqual(
  send("\uFEFF" + one.replaceAll("\n", "\r\n"), now + 1),
  wire(now + 1, now, [span()]),
);
assert.deepEqual(
  publisher({ ...cfg, product: native.other })(native.after, now),
  wire(now, now, [span(6), span(9)]),
);
assert.deepEqual(
  publisher({ ...cfg, count: 3 })(fresh(4, 6, 7, 10), now),
  wire(now, now, [span(2)]),
);
assert.deepEqual(
  publisher({ ...cfg, offset: 0 })(one, now),
  wire(now, now, [span(9)]),
);

// Numeric helper and string-valued admin forms represent the same terms.
const equivalent = csv(
  before.rows[5]
    .replace("1956564000", "1956560400")
    .replace("1956564600", "1956561000"),
);
assert.deepEqual(send(equivalent, now + 2), wire(now + 2, now, [span()]));
const decorated = one
  .replace('두 개, ""오전"" 할인', 'private, ""do not publish""')
  .replace(/^4,/m, "7654321,");
const privateWire = send(decorated, now + 3);
assert.deepEqual(privateWire, wire(now + 3, now, [span()]));
assert.doesNotMatch(
  JSON.stringify(privateWire),
  /private|discount|percent|product|7654321|author|오전|window 5/,
);

// Same price-only edit changes the stamp exactly once; changes to priority do not.
const update = publisher(cfg);
const step = (i, raw, last, windows) =>
  assert.deepEqual(update(raw, now + i), wire(now + i, now + last, windows));
step(0, old(5, 9), 0, [span(1), span(5)]);
step(1, old(9, 5), 0, [span(1), span(5)]);
step(2, csv(after.rows[5], before.rows[9]), 2, [span(1), span(5)]);
step(3, csv(after.rows[5], before.rows[9]), 2, [span(1), span(5)]);
step(4, fresh(5, 9), 4, [span(1), span(5.5)]);
step(5, fresh(5), 5, [span(1)]);
step(6, off, 6, []);
step(7, csv(), 6, []);
for (const [id, why] of [
  [6, "new count"],
  [7, "disabled"],
  [8, "disappeared"],
  [13, "other product"],
]) {
  const publish = publisher(cfg);
  assert.deepEqual(publish(old(id), now).windows, [span(id - 4)]);
  const removed = id === 8 ? off : fresh(id);
  assert.deepEqual(publish(removed, now + 1), wire(now + 1, now + 1, []), why);
  assert.deepEqual(
    publish(old(id), now + 2),
    wire(now + 2, now + 2, [span(id - 4)]),
  );
}

// An invalid update cannot consume the clock, reset the signature or leak raw data.
const restart = publisher(cfg);
restart(one, now);
for (const at of [
  now,
  now - 1,
  Date.UTC(2100, 0, 1) - 6000,
  now + 0.1,
  String(now + 1),
  NaN,
  null,
])
  refuses(() => restart(off, at));
for (const bad of [
  null,
  42,
  "",
  one.slice(0, -1),
  one.slice(0, -15) + "\n",
  one + "\n",
  old(4, 4),
  old(4, 11),
  old(4, 12),
  native.before,
  native.after,
  one.replace("enabled", "listed"),
  one.replace("percentage", "fixed"),
  one.replace("1956561000", "1956560300"),
  one.replace('""to"":""2""', '""to"":""3""'),
  one.replace("오전", "\0private"),
  one.replace("오전", "\uFFFD"),
])
  refuses(() => restart(bad, now + 1));
assert.deepEqual(restart(one, now + 1), wire(now + 1, now, [span()]));

// Size limit counts eligible records, including simultaneous windows.
const many = (n) =>
  csv(
    ...Array.from({ length: n }, (_, i) =>
      before.rows[4].replace(/^4,/, String(i + 20) + ","),
    ),
  );
assert.equal(publisher(cfg)(many(256), now).windows.length, 256);
refuses(() => publisher(cfg)(many(257), now));
assert.deepEqual(
  publisher(cfg)(native.large, now),
  wire(
    now,
    now,
    Array.from({ length: 120 }, (_, i) => span(i)),
  ),
);

// Real admin actions can move priorities while the scheduled terms stay fixed.
const audit = publisher(cfg);
const actions = capture("rulerelay-hooks");
assert.deepEqual(audit(actions.initial, now), wire(now, now, []));
const ruleWindows = [
  [[0, 601]],
  [[300, 901]],
  [[300, 901]],
  [],
  [],
  [[300, 901]],
  [
    [300, 901],
    [360, 961],
  ],
  [
    [300, 901],
    [360, 961],
    [480, 1081],
  ],
  [
    [300, 901],
    [360, 961],
    [480, 1081],
  ],
  [[480, 1081]],
  [
    [300, 901],
    [360, 961],
    [480, 1081],
  ],
  [
    [300, 901],
    [480, 1081],
  ],
  [],
  [[1800, 2401]],
];
let revision = now;
for (const [i, step] of actions.steps.entries()) {
  const at = now + i + 1;
  if (!["same_save", "same_off", "reorder"].includes(step.name)) revision = at;
  const windows = ruleWindows[i].map((pair) =>
    pair.map((t) => start + t * 1000),
  );
  assert.deepEqual(audit(step.csv, at), wire(at, revision, windows), step.name);
}
assert.equal(actions.steps.length, ruleWindows.length);

// Every recorded outgoing packet must be reproducible using just the fresh export and clock.
const live = publisher({ ...cfg, channel: "Demo" });
let count = 0;
for (const row of capture("rulerelay").records) {
  if (!row.native) continue;
  assert.deepEqual(live(row.native.csv, row.native.at), row.packet);
  count++;
}
assert.equal(count, 44);
console.log(
  "RuleRelay publisher OK · native CSV · consent and scope · timestamps and withdrawals · 44 packets",
);
