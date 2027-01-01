"use strict";
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path"),
  { execFileSync } = require("node:child_process");
const { lab } = require("./postage_live.cjs"),
  { palette } = require("./pricewindow_live.cjs");
const { scope, register: enroll, settle } = require("./since_live.cjs");
const { audit, select, fixed } = require("./when_live.cjs"),
  agent = require("../tools/aisle_agent.cjs");
const M = require("../tools/mixed.js"),
  W = require("../tools/when.js");
const created = 1800000000,
  at = (n) => created + n * 3600,
  iso = (n) => new Date(at(n) * 1000).toISOString().replace(".000Z", "Z");
const times = {
  A: [
    [1, 3],
    [2, 5],
    [5, 8],
    [5, 7],
    [9, 11],
  ],
  B: [[1, 4], [4, 7], null, [7, 10], [7, 9]],
};
const modes = [
  "currentHtml",
  "strict",
  "noticeHtml",
  "node",
  "python",
  "partial",
  "partialPython",
  "earliest",
];
const fields = [
  "id",
  "price",
  "sale_price",
  "sale_price_effective_date",
  "availability",
  "feed_label",
  "content_language",
  "disclosure_date",
  "title",
];
const money = (n) => ({ amountMicros: String(n * 1000000), currencyCode: "KRW" });
function fixture(store, partial = false) {
  const feed = times[store].map((p, i) => [
    store + i,
    p,
    "in_stock",
    partial && ((store === "A" && i === 2) || (store === "B" && i === 1)),
  ]);
  feed.push([store + "X", null, "in_stock", false], [store + "Y", [4, 6], "out_of_stock", false]);
  const lines = feed.map(([id, p, stock, embargo]) => [
    id,
    "110000 KRW",
    p ? "98000 KRW" : "",
    p ? p.map(iso).join("/") : "",
    stock,
    "KR",
    "ko",
    embargo ? iso(1) : "",
    "Local Item " + id,
  ]);
  const table = (sep) => [fields, ...lines].map((r) => r.join(sep)).join("\n") + "\n";
  const products = feed.map(([offerId, p, stock, embargo]) => ({
    offerId,
    contentLanguage: "ko",
    feedLabel: "KR",
    productAttributes: {
      title: "Local Item " + offerId,
      price: money(110000),
      availability: stock.toUpperCase(),
      ...(p
        ? {
            salePrice: money(98000),
            salePriceEffectiveDate: { startTime: iso(p[0]), endTime: iso(p[1]) },
          }
        : {}),
      ...(embargo ? { disclosureDate: iso(1) } : {}),
    },
  }));
  const xml =
    '<rss version="2.0" xmlns:g="http://base.google.com/ns/1.0"><channel><title>Offline</title>' +
    lines
      .map(
        (r) =>
          "<item>" +
          r
            .map((v, i) => (v ? "<g:" + fields[i] + ">" + v + "</g:" + fields[i] + ">" : ""))
            .join("") +
          "</item>",
      )
      .join("") +
    "</channel></rss>";
  return { csv: table(","), tsv: table("\t"), json: JSON.stringify({ products }), xml };
}
function input(store, partial) {
  const sources = fixture(store, partial);
  const args = { identity: "same", scope, created, language: "ko" };
  const reports = ["csv", "tsv", "json"].map((kind) =>
    M.inspect({ ...args, kind, source: sources[kind] }),
  );
  for (const r of reports) assert.deepEqual(r, reports[0]);
  const r = reports[0];
  assert(r.held.length >= 2);
  assert.throws(() => W.importRows(sources.csv, "csv", created, scope));
  const text = M.publish(r, { approved: true, confirmed: true });
  return {
    text,
    report: r,
    sizes: Object.fromEntries(Object.entries(sources).map(([k, v]) => [k, Buffer.byteLength(v)])),
    bytes: Buffer.byteLength(text),
  };
}
function settings(store, budget) {
  return {
    created,
    scope,
    items: times[store].map((p, i) => store + i),
    registeredAt: created,
    until: at(12),
    budget,
    reserve: 1,
    slots: Array.from({ length: 10 }, (_, i) => at(i + 1)),
    approved: true,
    preferStarts: true,
  };
}
function runPython(text, settings) {
  return JSON.parse(
    execFileSync("python3", ["-B", path.resolve(__dirname, "../tools/mixed_agent.py"), "review"], {
      input: JSON.stringify({ text, settings }),
      encoding: "utf8",
    }),
  );
}
function plans(store) {
  const full = input(store, false),
    part = input(store, true);
  const html = times[store]
    .map((p, i) => (p ? "<p>" + store + i + " " + iso(p[0]) + " " + iso(p[1]) + "</p>" : ""))
    .join("");
  const extracted = Array.from(html.matchAll(/<p>([AB][0-4]) (\S+) (\S+)<\/p>/g), ([, id, a, b]) => [
    id,
    Date.parse(a) / 1000,
    Date.parse(b) / 1000,
  ]);
  assert.deepEqual(extracted, full.report.windows);
  const out = {};
  for (const b of [1, 2, 4]) {
    const cfg = settings(store, b);
    const even = W.plan({ ...cfg, windows: [] }).times;
    const node = W.review(full.text, cfg),
      partial = W.review(part.text, cfg);
    const python = runPython(full.text, cfg),
      partialPython = runPython(part.text, cfg);
    assert.deepEqual(python, node);
    assert.deepEqual(partialPython, partial);
    const notice = W.plan({ ...cfg, windows: extracted }).times;
    assert.deepEqual(notice, node.times);
    const starts = Array.from(new Set([...extracted.map((x) => x[1]).sort((a, b) => a - b), ...even]))
      .slice(0, b)
      .sort((a, b) => a - b);
    for (const [key, picks] of Object.entries({
      currentHtml: even,
      strict: even,
      noticeHtml: notice,
      node: node.times,
      python: python.times,
      partial: partial.times,
      partialPython: partialPython.times,
      earliest: starts,
    })) {
      assert.equal(picks.length, b);
      out[key + b] = picks.map((t) => (t - created) / 3600);
    }
  }
  return { timers: out, full, part, html };
}
function register(_, first) {
  const group = enroll(null, first, modes, () => agent.watch);
  const { timers, full, part, html } = plans(first.rows[0].id[0]);
  group.plans = { timers, full, part, htmlBytes: Buffer.byteLength(html) };
  for (const x of group.entries) {
    x.when = { all: 1, late: 2, lost: 4 }[x.when];
    x.times = timers[x.mode + x.when];
  }
  return group;
}
const trial = { register, select, settle };
const output = path.resolve(__dirname, "../results/mixed-live.json"),
  pins = [
    "c194cc99294d0454a0f65130a13e657e4f0b485785e41f5dedeaac093cc69b0d",
    "e372fdf918db26d507e66f94e00675c51df3b0a32323ff8cd9ee48d3124bd994",
  ];
function load(i) {
  const raw = fs.readFileSync(
    path.join(path.dirname(output), "measured", i ? "mixed-repeat.json" : "mixed-live.json"),
  );
  assert.equal(require("node:crypto").createHash("sha256").update(raw).digest("hex"), pins[i]);
  return JSON.parse(raw);
}
function report() {
  const first = audit(load(0), trial),
    second = audit(load(1), trial);
  for (const k of ["summary", "histories", "schedules", "bounds"])
    assert.deepEqual(first[k], second[k]);
  const { diagnostics, timings, version } = second;
  const best = {};
  for (const store of ["A", "B"])
    best[store] = fixed(
      Array.from({ length: 5 }, (_, i) => first.histories[store + i + "-currentHtml2"].eligible),
      2,
    );
  return { pins, ...first, best, repeat: { diagnostics, timings, version } };
}
if (require.main === module) {
  const mode = process.argv[2];
  if (mode === "--lab")
    lab({ ...trial, palette }).catch((e) => {
      console.error(e);
      process.stdin.destroy();
      process.exitCode = 1;
    });
  else if (mode === "--pipe") console.table(audit(JSON.parse(fs.readFileSync(0)), trial).summary);
  else {
    const result = report();
    if (mode === "--record") fs.writeFileSync(output, JSON.stringify(result, null, 2) + "\n");
    else assert.deepEqual(result, JSON.parse(fs.readFileSync(output)));
    console.table(result.summary);
  }
}
module.exports = { fixture, input, settings, plans, trial, load, report };
