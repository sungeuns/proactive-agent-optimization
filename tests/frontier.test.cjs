"use strict";
// Portable test. The oracle enumerates private shopping rules rather than
// comparing prices against a reconstructed seller-side frontier.
const assert = require("node:assert/strict"),
  test = require("node:test"),
  F = require("../tools/frontier.js");

const scope = { store: "test", country: "KR", currency: "KRW", edition: "one" };
const snapshot = (step, rows) => ({
  step,
  observedAt: 1000 + step * 100,
  validUntil: 1050 + step * 100,
  rows,
});
const offer = (sku, price, total = price) =>
  price === null ? [sku, null, null] : [sku, String(price), String(total)];
const single = (step, price, total = price) => snapshot(step, [offer("A", price, total)]);
const issue = (history, depth = 1, extra = {}) =>
  F.issue({ scope, history, depth, approved: true, ...extra });
function expected(history, depth = 1) {
  const { step, observedAt, validUntil } = history.at(-1);
  return {
    scope,
    registeredStep: history[0].step,
    step,
    observedAt,
    validUntil,
    depth,
    approved: true,
  };
}
function wire(history, rows, depth = 1) {
  const { registeredStep, step, observedAt, validUntil } = expected(history, depth);
  return JSON.stringify([
    "front-1",
    ["test", "KR", "KRW", "one"],
    registeredStep,
    step,
    observedAt,
    validUntil,
    depth,
    rows,
  ]);
}

test("Price and delivered ceilings can each make a different offer the first eligible one", () => {
  const h = [
    single(0, 110),
    single(1, 88, 105),
    single(2, 93, 96),
    single(3, 90, 99),
    single(4, 90, 101),
    single(5, 95, 97),
    single(6, 110, 110),
  ];
  // E.g. a price cap of 90 and delivered cap of 100 rules out both earlier
  // offers but matches step 3, despite neither component being a new minimum.
  for (let i = 1; i <= 3; i++) assert.deepEqual(issue(h.slice(0, i + 1)).rows, h[i].rows);
  for (let i = 4; i <= 6; i++) assert.equal(issue(h.slice(0, i + 1)).text, null);
  assert.deepEqual(issue(h.slice(0, 5), 2).rows, h[4].rows);
  assert.deepEqual(issue(h.slice(0, 6), 2).rows, h[5].rows);
  assert.equal(issue(h, 2).text, null);
});

test("A lost first packet needs a second actual observation, and sold-out intervals never count", () => {
  const h = [
    single(0, 110),
    single(1, 90, 100),
    single(2, null),
    single(3, 90, 100),
    single(4, 90, 100),
  ];
  assert.equal(issue(h.slice(0, 3), 2).text, null);
  assert.equal(issue(h.slice(0, 4)).text, null);
  assert.equal(issue(h.slice(0, 4), 2).text, wire(h.slice(0, 4), h[3].rows, 2));
  assert.equal(issue(h, 2).text, null);
  const changed = [single(0, 110), single(1, 90, 102), single(2, 90, 101), single(3, 90, 100)];
  assert.deepEqual(issue(changed).rows, changed[3].rows);
  // A cheaper unit can still interest someone who permitted a higher total.
  assert.deepEqual(issue([single(0, 110), single(1, 89, 120)]).rows, [offer("A", 89, 120)]);
});

test("Joining later starts a separate first-opportunity history", () => {
  const h = [single(7, 110), single(8, 85, 90), single(9, 108), single(10, 95, 100)];
  assert.equal(issue(h).text, null);
  const late = h.slice(2);
  const packet = issue(late);
  assert.equal(packet.text, wire(late, late[1].rows));
  assert.deepEqual(F.read(packet.text, expected(late)).rows, late[1].rows);
  assert.throws(() => F.read(packet.text, expected(h)));
});

test("A seeded full-tape oracle checks every ceiling pair and possible single-packet loss", () => {
  let seed = 709;
  function draw(max) {
    seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
    return Math.floor((seed / 4294967296) * max);
  }
  const trials = 96,
    items = ["A", "B", "C", "D"],
    days = 10;
  let pairs = 0;
  for (let trial = 0; trial < trials; trial++) {
    const at = draw(12);
    const tape = Array.from({ length: days + 1 }, (_, day) =>
      snapshot(
        at + day,
        items.map((sku) => {
          if (day && draw(6) === 0) return offer(sku, null);
          const price = day ? 2 + draw(12) : 8 + draw(5);
          return offer(sku, price, price + draw(6));
        }),
      ),
    );
    const before = JSON.stringify(tape);
    const issued = [1, 2].map((depth) =>
      tape.slice(1).map((_, i) => {
        const h = tape.slice(0, i + 2),
          r = issue(h, depth);
        if (r.text === null) {
          assert.deepEqual(r.rows, []);
          return [];
        }
        const rows = F.read(r.text, expected(h, depth)).rows;
        assert.deepEqual(rows, r.rows);
        assert.equal(r.text, wire(h, rows, depth));
        for (const row of rows)
          assert.deepEqual(
            row,
            h.at(-1).rows.find(([sku]) => sku === row[0]),
          );
        return rows;
      }),
    );
    assert.equal(JSON.stringify(tape), before);
    for (const [item, sku] of items.entries()) {
      const start = Number(tape[0].rows[item][1]);
      const stream = tape.slice(1).map((row) => row.rows[item]);
      const sent = issued.map((events) =>
        events.reduce((mask, rows, i) => (rows.some(([s]) => s === sku) ? mask | (1 << i) : mask), 0),
      );
      const required = [0, 0];
      // Every integer break point, including an unreachable cap and an upper
      // cap above all observed amounts. Visibility is checked against the tape.
      for (let price = 1; price <= 14; price++)
        for (let total = 1; total <= 19; total++) {
          pairs++;
          let hits = 0;
          for (const [i, [, p, t]] of stream.entries())
            if (p !== null && +p < start && +p <= price && +t <= total) hits |= 1 << i;
          const first = hits & -hits,
            remaining = hits ^ first;
          required[0] |= first;
          required[1] |= first | (remaining & -remaining);
          const news = hits & sent[0];
          assert.equal(news & -news, first);
          for (let drop = 0; drop < days; drop++) {
            const retained = hits & ~(1 << drop),
              received = sent[1] & retained;
            assert.equal(received & -received, retained & -retained);
          }
        }
      assert.deepEqual(sent, required, JSON.stringify({ trial, sku }));
    }
  }
  assert.equal(pairs, 102144);
});

const baseline = single(0, 110),
  sale = single(1, 90, 100);
test("A complete cohort requires consent, consecutive steps and nonoverlapping valid clocks", () => {
  for (const params of [
    { approved: false },
    { approved: 1 },
    { approved: "true" },
    { scope: null },
    { scope: { ...scope, country: "kr" } },
    { scope: { ...scope, store: "a/b" } },
    { scope: { ...scope, currency: "USD" } },
    { scope: { ...scope, edition: "" } },
    { depth: 0 },
    { depth: 3 },
    { depth: 1.5 },
    { depth: "1" },
    { depth: true },
  ]) {
    assert.throws(() => issue([baseline, sale], 1, params), JSON.stringify(params));
  }
  for (const history of [
    [],
    [baseline],
    [sale, baseline],
    [baseline, baseline],
    [baseline, single(2, 90)],
    [single(-1, 110), single(0, 99)],
    [single(0, null), sale],
    [baseline, snapshot(1, [])],
    [baseline, snapshot(1, [offer("B", 90)])],
    [baseline, snapshot(1, [offer("a", 90)])],
    [baseline, snapshot(1, [offer("A", 90), offer("B", 50)])],
    [snapshot(0, []), snapshot(1, [])],
  ]) {
    assert.throws(() => issue(history), JSON.stringify(history));
  }
  for (const delta of [
    { observedAt: 1049 },
    { observedAt: 1100.5 },
    { validUntil: sale.observedAt },
    { validUntil: Number.MAX_SAFE_INTEGER + 1 },
    { step: "1" },
    { observedAt: -1 },
  ]) {
    assert.throws(() => issue([baseline, { ...sale, ...delta }]), JSON.stringify(delta));
  }
  const adjacent = { ...sale, observedAt: baseline.validUntil };
  assert.deepEqual(issue([baseline, adjacent]).rows, sale.rows);
});

test("Invalid amounts, missing values and duplicate identities never become a candidate", () => {
  for (const v of [
    "0",
    "00",
    "-1",
    "1.0",
    "90.00",
    "+90",
    "9e1",
    " 90",
    "90 ",
    "",
    "NaN",
    "1,000",
    90,
    null,
    true,
  ]) {
    for (const row of [
      ["A", v, "100"],
      ["A", "90", v],
    ])
      assert.throws(() => issue([baseline, snapshot(1, [row])]), JSON.stringify(row));
  }
  for (const row of [
    ["A", "91", "90"],
    ["A", "90"],
    ["A", null],
    ["A", "90", "99", null],
  ]) {
    assert.throws(() => issue([baseline, snapshot(1, [row])]));
  }
  for (const ids of [["A", "A"], ["A", "a"], [""], ["bad/id"], ["A".repeat(51)]]) {
    const frame = (n, v) =>
      snapshot(
        n,
        ids.map((id) => offer(id, v)),
      );
    assert.throws(() => issue([frame(0, 100), frame(1, 80)]), JSON.stringify(ids));
  }
});

test("The reader binds immutable publication metadata and rejects malformed packets", () => {
  const h = [baseline, sale],
    s = expected(h),
    text = wire(h, sale.rows);
  for (const params of [
    { approved: false },
    { approved: 1 },
    { registeredStep: 1 },
    { step: 2 },
    { observedAt: 1101 },
    { validUntil: 1151 },
    { depth: 2 },
    ...["store", "country", "currency", "edition"].map((k) => ({
      scope: { ...scope, [k]: { store: "else", country: "JP", currency: "JPY", edition: "next" }[k] },
    })),
  ]) {
    assert.throws(() => F.read(text, { ...s, ...params }), JSON.stringify(params));
  }
  for (const bad of [
    null,
    {},
    [],
    text + " ",
    text + "\n",
    "not-json",
    text.replace("front-1", "front-2"),
    text.replace("1100", "1.1e3"),
    JSON.stringify([...JSON.parse(text), null]),
    ...[
      [],
      [offer("A", null)],
      [["A", "98", "97"]],
      [["A", "90", null]],
      [["A", 90, 100]],
      [["A", "090", "100"]],
      [offer("A", 90), offer("A", 91)],
      [offer("A", 90), offer("a", 91)],
    ].map((rows) => wire(h, rows)),
  ]) {
    assert.throws(() => F.read(bad, s), JSON.stringify(bad));
  }
});

test("A 3072-byte packet is intact and the next byte forces a full refresh", () => {
  const group = (count, padding = 0) => {
    const rows = Array.from({ length: count }, (_, i) =>
      offer("X" + String(i).padStart(3, "0") + (i ? "" : "a".repeat(padding)), 90, 100),
    );
    return [
      snapshot(
        0,
        rows.map(([id]) => offer(id, 110)),
      ),
      snapshot(1, rows),
    ];
  };
  for (const bytes of [3072, 3073]) {
    const h = group(150, bytes - 3055);
    const full = wire(h, h[1].rows);
    assert.equal(Buffer.byteLength(full), bytes);
    const r = issue(h);
    assert.equal(r.text, bytes === 3072 ? full : wire(h, null));
    assert.deepEqual(F.read(r.text, expected(h)).rows, bytes === 3072 ? h[1].rows : null);
    if (bytes === 3073) assert.throws(() => F.read(full, expected(h)));
  }
  const large = group(500);
  assert.equal(issue(large).text, wire(large, null));
  assert.throws(() => issue(group(501)));
});

const header = "step,observed_at,valid_until,sku,price,shipping,stock";
const tape = [
  "0,1000,1050,A,110,0,in",
  "0,1000,1050,B,115,1,in",
  "1,1100,1150,B,,,out",
  "1,1100,1150,A,98,4,in",
  "2,1200,1250,A,98,2,in",
  "2,1200,1250,B,105,0,in",
];
const csv = (rows) => [header, ...rows].join("\n");
test("CSV loads stockouts and reordered rows, and shipping alone can unlock an unchanged sale price", () => {
  const h = [
    snapshot(0, [offer("A", 110), offer("B", 115, 116)]),
    snapshot(1, [offer("B", null), offer("A", 98, 102)]),
    snapshot(2, [offer("A", 98, 100), offer("B", 105)]),
  ];
  assert.equal(F.header, header);
  const plain = csv(tape);
  for (const text of [plain, plain + "\n", "\uFEFF" + plain.replaceAll("\n", "\r\n") + "\r\n"]) {
    const loaded = F.parse(text);
    assert.deepEqual(loaded, h);
    const packet = issue(loaded);
    assert.deepEqual(packet.rows, h[2].rows);
    assert.equal(packet.text, wire(h, h[2].rows));
    assert.equal(packet.refresh, false);
    assert.equal(F.read(packet.text, expected(h)).refresh, false);
  }
});
test("CSV never treats unknown stock or an ambiguous delivery charge as zero", () => {
  for (const line of [
    "2,1200,1250,B,105,,in",
    "2,1200,1250,B,105,0,unknown",
    "2,1200,1250,B,105,0,out",
    "2,1200,1250,B,,0,out",
    "2,1200,1250,B,105,,out",
    "2,1200,1250,B,,,in",
    "2,1200,1250,B,105,-1,in",
    "2,1200,1250,B,105,00,in",
    "2,1200,1250,B,105,01,in",
    "2,1200,1250,B,105,0.0,in",
    "2,1200,1250,B,105,1e1,in",
    "2,1200,1250,B, 105,0,in",
    "2,1200,1250,B,0,0,in",
    "2,1200,1250,B,105,0,in,ignored",
    '2,1200,1250,"B",105,0,in',
    "2,1201,1250,B,105,0,in",
    "2,1200,1251,B,105,0,in",
    "2,1200,1250,A,105,0,in",
    "2,1200,1250,b,105,0,in",
    "02,1200,1250,B,105,0,in",
    "2,1.2e3,1250,B,105,0,in",
    "2,1200,1250,B,999999999999,1,in",
    "2,1200,1250,B,1000000000000,0,in",
  ])
    assert.throws(() => F.parse(csv([...tape.slice(0, -1), line])), line);
  for (const invalid of [
    null,
    42,
    "",
    header,
    csv(tape.slice(0, -1)),
    csv(tape) + "\n\n",
    csv(tape).replace("shipping", "shipping_cost"),
    csv(tape).replace("A,110,0,in", "A,,,out"),
    csv(tape).replaceAll("2,1200,1250", "3,1200,1250"),
    csv(tape).replaceAll("2,1200,1250", "2,1149,1250"),
    csv(tape).replace("B,,,out", "B,,,ou\rt"),
    csv(tape).replaceAll("\n", "\r"),
    csv(tape) + " ".repeat(4 * 1024 * 1024),
  ])
    assert.throws(() => F.parse(invalid));
  const high = F.parse(csv(["0,1,2,X,999999999999,0,in", "1,2,3,X,999999999998,1,in"]));
  assert.deepEqual(issue(high).rows, [offer("X", 999999999998, 999999999999)]);
});

test("Issue, CSV and reader agree at the 64-snapshot boundary for a late cohort", () => {
  const h = Array.from({ length: 65 }, (_, i) => single(120 + i, 90 - i));
  const lines = h.map((r) =>
    [r.step, r.observedAt, r.validUntil, "A", r.rows[0][1], 0, "in"].join(","),
  );
  const valid = h.slice(0, 64);
  assert.deepEqual(F.parse(csv(lines.slice(0, 64))), valid);
  assert.deepEqual(F.read(issue(valid).text, expected(valid)).rows, valid.at(-1).rows);
  assert.throws(() => F.parse(csv(lines)));
  assert.throws(() => issue(h));
  assert.throws(() => F.read(wire(h, h.at(-1).rows), expected(h)));
});
