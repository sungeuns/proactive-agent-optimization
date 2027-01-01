"use strict";
// Replay the compact December price archive in memory. No archived prose or
// customer data is required. Agreements are a language reference, not carts.
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { resolve } = require("node:path");
const { createHash } = require("node:crypto");
const { gunzipSync } = require("node:zlib");
const { runInNewContext } = require("node:vm");

function pinned(suffix, pin) {
  const raw = readFileSync(
    resolve(__dirname, "../results/measured/catch-renew-offercheck" + suffix),
  );
  assert.equal(createHash("sha256").update(raw).digest("hex"), pin, suffix);
  return raw;
}
const pin = "3fb03af75ceb1fc7178bac4fefa97e0bc299bd7b94cba271ec238d1dccd9b5b8";
const frozen = JSON.parse(
  pinned(
    ".json",
    "0726468ba5f101f7c39ae8b880bfd5a3f9a52e698e3188d35a78d8d29e85acfa",
  ),
);
const prices = JSON.parse(gunzipSync(pinned("-prices.json.gz", pin)));
assert.equal(frozen.file, pin);
assert.equal(prices.source, frozen.source);
assert.equal(prices.url, frozen.url);
assert.deepEqual(Object.keys(prices.year), ["2024", "2025", "2026"]);
const page = readFileSync(
  resolve(__dirname, "../docs/renew-offercheck.ko.html"),
  "utf8",
);
const script = page.match(/<script id="model">([\s\S]*?)<\/script>/)[1];
const evaluate = runInNewContext(script + "\n;evaluate");

// Use the source archive's grammar numbers, including its original precision.
// Code 2 is savings in each language. The UI has its own independent order.
const forms = [
  [
    "Buy 2 item(s) for $N",
    "Buy 2 at $N",
    "Buy 2 to save $N",
    "2 For $N",
    "2 for $N",
  ],
  ["$N任揀2件", "買2件$N", "買2件慳$N", "買2件只需$N"],
  ["$N任拣2件", "买2件$N", "买2件悭$N", "买2件只需$N"],
];
function phrase(item, i) {
  return item === null ? "?" : forms[i][item[0]].replace("N", item[1]);
}
function cents([, raw]) {
  const [whole, fraction = ""] = raw.split(".");
  return Number(whole) * 100 + Number(fraction.padEnd(2, "0"));
}
function interpret(unit, codes) {
  if (codes.some((t) => t === null)) return ["hold", null];
  const save = codes[0][0] === 2,
    amount = cents(codes[0]);
  if (codes.some((x) => (x[0] === 2) !== save || cents(x) !== amount))
    return ["conflict", null];
  const total = save ? 2 * unit - amount : amount;
  return total <= unit || total > unit * 2
    ? ["range", null]
    : ["review", total];
}
const unique = new Map();
function inc(table, key) {
  table[key] = (table[key] ?? 0) + 1;
}
function countTrace(rows, out) {
  const cap = Math.floor((rows[0][1] * 190) / 100);
  let prev = null,
    got = false;
  inc(out, "keys");
  for (const [day, unit, codes, changed] of rows) {
    // The extract distinguishes no advertised offer (plain price) from an
    // unsupported or missing translation, represented by a literal '?'.
    let observed = 2 * unit,
      truth = 2 * unit;
    if (codes !== null) {
      assert.equal(codes.length, 3);
      const labels = codes.map(phrase);
      const { state, total } = evaluate(unit, ...labels);
      const [refState, refTotal] = interpret(unit, codes.slice(1));
      const [expectedState, expectedTotal] = interpret(unit, codes);
      assert.equal(state, expectedState);
      assert.equal(total, expectedTotal);
      inc(out, "offers");
      inc(out, "all_" + state);
      inc(out, "ref_" + refState);
      if (refTotal !== null)
        inc(
          out,
          total === null
            ? "agree_hold"
            : total === refTotal
              ? "agree_match"
              : "agree_wrong",
        );
      if (state === "review")
        unique.set(JSON.stringify([unit, ...labels]), { unit, codes, labels });
      observed = total;
      truth = refTotal;
    }
    if (changed) continue;
    if (prev && day === prev.day + 1) {
      // A non-null UI reading always matches the two-language reference.
      const edge =
        truth !== null &&
        prev.truth !== null &&
        prev.truth > cap &&
        truth <= cap;
      const hit =
        observed !== null &&
        prev.observed !== null &&
        prev.observed > cap &&
        observed <= cap;
      if (edge) {
        inc(out, "opportunities");
        inc(out, "reference_hit");
        if (codes) {
          inc(out, "withTermsNow");
          if (unit === prev.unit) inc(out, "flatUnits");
        }
        if (prev.observed === null || observed === null)
          inc(out, "agree_missing");
      }
      if (hit) {
        assert.ok(edge);
        inc(out, "agree_hit");
        got = true;
      }
    }
    prev = { day, unit, truth, observed };
  }
  if (got) inc(out, "agree_item");
}
function checkCounts(actual, expected, label) {
  for (const key of new Set([
    ...Object.keys(actual),
    ...Object.keys(expected).filter((k) => /^(agree_|all_|ref_)/.test(k)),
    "all_conflict",
    "all_range",
    "all_review",
    "all_hold",
    "agree_hit",
  ])) {
    assert.equal(actual[key] ?? 0, expected[key] ?? 0, label + " " + key);
  }
  assert.equal(
    actual.agree_hit + (actual.agree_missing ?? 0),
    actual.opportunities,
  );
  console.log(
    label +
      " · offers " +
      actual.offers +
      ", review " +
      actual.all_review +
      ", hold " +
      actual.all_hold +
      ", conflict " +
      (actual.all_conflict ?? 0) +
      ", range " +
      actual.all_range +
      ", agree_hit " +
      actual.agree_hit +
      "/" +
      actual.opportunities,
  );
}
const total = {};
for (const [year, block] of Object.entries(prices.year)) {
  const byYear = {};
  for (const rows of block.traces) countTrace(rows, byYear);
  assert.equal(byYear.offers, block.counts.withOffer);
  checkCounts(byYear, frozen.year[year], year);
  for (const [key, value] of Object.entries(byYear))
    total[key] = (total[key] ?? 0) + value;
}
checkCounts(total, frozen.all, "All December traces");

const mutations = { examples: unique.size };
assert.equal(unique.size, 3730);
for (const { unit, codes, labels } of unique.values()) {
  const altered = cents(codes[0]) + 1;
  const money =
    Math.floor(altered / 100) + "." + String(altered % 100).padStart(2, "0");
  const joint = [];
  for (const [i, [rule, old]] of codes.entries()) {
    const form = forms[i][rule];
    joint.push(form.replace("N", money));
    const changes = {
      cent: joint[i],
      missing: "",
      extra: labels[i] + " / member",
      count: form.replaceAll("2", "3").replace("N", old),
    };
    for (const [fault, value] of Object.entries(changes)) {
      const modified = labels.slice();
      modified[i] = value;
      const { state, total } = evaluate(unit, ...modified);
      assert.notEqual(state, "review");
      assert.equal(total, null);
      inc(mutations, fault + "_" + state);
    }
  }
  const { state, total } = evaluate(unit, ...joint);
  inc(mutations, "joint_" + state);
  const changed = codes[0][0] === 2 ? 2 * unit - altered : altered;
  assert.equal(total, changed > unit && changed <= 2 * unit ? changed : null);
}
assert.deepEqual(mutations, frozen.perturbations);
console.log("OfferCheck mutations", mutations);
