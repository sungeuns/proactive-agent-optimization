"use strict";

// A single confirmation slot shared by three independent watches.
// Each strategy commits to a row before seeing a cart. Receipts are labels only.
const fs = require("node:fs");
const path = require("node:path");
const { createHash } = require("node:crypto");
const assert = require("node:assert/strict");
const { start } = require("../tools/twin_agent.cjs");
const { compare } = require("../tools/twin.js");
const { rule } = require("../tools/patience.js");
const root = path.resolve(__dirname, "../results");
const sourceFile = path.join(root, "measured/patience-store.json");
const target = path.join(root, "patience-rank.json");
const pin = "5ed4f671393fabd61d65fe1c5591a29d4624f73c7573d69561107a32050a013f";
const policies = ["drop", "price", "flat", "initial", "refresh", "soft"];
const scope = { store: "local-disposable", currency: "KRW" };
const ceiling = "100000",
  ids = [1, 2, 3];
const orders = ids.flatMap((a) => ids.filter((b) => b !== a).map((b) => [a, b, 6 - a - b]));

function data() {
  const bytes = fs.readFileSync(sourceFile);
  assert.equal(createHash("sha256").update(bytes).digest("hex"), pin);
  return JSON.parse(bytes);
}

// Strictly the fixture's WooCommerce price fragment. Do not interpret other
// themes, structured metadata, or the duplicate accessibility text as a price.
function html(fragment, sale) {
  const match =
    /^<article><span class="sku">(RANK-[ABC])<\/span><p class="price">(.+)<\/p><\/article>$/.exec(
      fragment,
    );
  assert.ok(match);
  const amount =
    /<span class="woocommerce-Price-amount amount"><bdi><span class="woocommerce-Price-currencySymbol" translate="no" dir="auto">&#8361;<\/span>([1-9]\d{0,2}(?:,\d{3})*)<\/bdi><\/span>/g;
  const amounts = [...match[2].matchAll(amount)];
  assert.equal(amounts.length, sale ? 2 : 1);
  const numeric = (a) => Number(a[1].replaceAll(",", ""));
  assert.equal(numeric(amounts[0]), 125000);
  if (sale) {
    const labels = match[2]
      .replace(amount, "AMOUNT")
      .replaceAll(/<span class="screen-reader-text">[^<>]*<\/span>/g, "")
      .trim();
    assert.equal(labels, '<del aria-hidden="true">AMOUNT</del> <ins aria-hidden="true">AMOUNT</ins>');
    assert.ok(numeric(amounts[1]) < 125000);
  } else assert.equal(amounts[0][0], match[2]);
  return [match[1], numeric(amounts.at(-1))];
}
function products(snapshot, source, sale) {
  assert.ok(["html", "api"].includes(source));
  const rows =
    source === "html"
      ? snapshot.html.map((s) => html(s, sale))
      : snapshot.api.map(([, sku, amount]) => [sku, amount]);
  assert.deepEqual(
    rows.map((r) => r[0]),
    ["RANK-A", "RANK-B", "RANK-C"],
  );
  return [
    "URL handle,SKU,Option1 name,Option1 value,Price,Compare-at price,Status,Published on online store,Inventory tracker,Inventory quantity",
    ...rows.map(
      ([sku, amount]) =>
        `local-${sku.toLowerCase()},${sku},Title,Default Title,${amount},,active,true,shopify,1`,
    ),
  ].join("\n");
}
function plan(baseline, current, policy, order, initial, final) {
  assert.ok(policies.includes(policy));
  function run(fees, snapshot) {
    const budget =
      fees && ids.map((before) => ({ before, ceiling, minFee: String(fees[before - 1]) }));
    const session = start({
      ...scope,
      baseline,
      registeredAt: 0,
      expiresAt: 3600,
      maxAge: 60,
      approved: order,
      priority: "unseen",
      budget,
    });
    const costs = snapshot && {
      ...scope,
      observedAt: 100,
      confirmed: true,
      rows: compare(baseline, current, scope.currency).rows.map((r) => ({
        before: r.before,
        price: r.to,
        minFee: String(snapshot[r.before - 1]),
      })),
    };
    const [task] = session.plan({
      ...scope,
      current,
      observedAt: 100,
      now: 101,
      limit: 1,
      fees: costs,
    });
    return { session, task };
  }
  const zero = [0, 0, 0];
  if (policy === "drop") return run(undefined);
  if (policy === "price") return run(zero);
  if (policy === "flat") return run([2500, 2500, 2500]);
  if (policy === "refresh") return run(zero, final ?? undefined);
  const first = run(initial ?? zero);
  if (policy === "soft" && !first.task && initial !== null) {
    first.session.stop();
    return run(zero);
  }
  return first;
}
function qualify({ session, task }, receipts, policy) {
  if (!task) return { picked: null, accepted: false, total: null };
  const picked = task.before,
    r = receipts[picked - 1];
  assert.equal(r.item, picked + 9);
  const q = {
    ...scope,
    before: picked,
    observedAt: 102,
    price: String(r.unit),
    extra: String(r.shipping),
    total: String(r.total),
    quantity: 1,
    available:
      r.calculated && r.total !== null && r.rates.some(([, n, active]) => active && n === r.shipping),
  };
  const accepted =
    policy === "drop" ? rule("KRW", { ceiling }).verify(task.to, q) : session.accepts(task, q, 103);
  return { picked, accepted, total: r.total };
}
function trials() {
  const d = data(),
    out = [];
  for (const source of ["html", "api"]) {
    const baseline = products(d.baseline, source, false);
    assert.equal(baseline, products(d.baseline, "api", false));
    for (const [scene, c] of Object.entries(d.cases)) {
      const current = products(c, source, true);
      assert.equal(current, products(c, "api", true));
      for (const policy of policies)
        for (const order of orders) {
          const action = plan(baseline, current, policy, order, c.initial.floor, c.final.floor);
          const result = qualify(action, c.receipts, policy);
          const eligible = c.receipts.map((r) => r.total !== null && r.total <= 100000);
          assert.equal(result.accepted, result.picked !== null && eligible[result.picked - 1]);
          out.push({ scene, source, policy, order, ...result, opportunity: eligible.some(Boolean) });
          action.session.stop();
        }
    }
  }
  assert.deepEqual(
    out.filter((x) => x.source === "html").map((x) => ({ ...x, source: "api" })),
    out.filter((x) => x.source === "api"),
  );
  return out;
}
function aggregate(rows) {
  const n = (f) => rows.filter(f).length;
  return {
    schedules: rows.length,
    opportunities: n((x) => x.opportunity),
    attempts: n((x) => x.picked !== null),
    confirmed: n((x) => x.accepted),
    emptyDespiteOpportunity: n((x) => x.opportunity && x.picked === null),
    wrongChoice: n((x) => x.opportunity && x.picked !== null && !x.accepted),
    unavailable: n((x) => x.picked !== null && x.total === null),
  };
}
// Sum local response bodies per replay. No transport, request headers, or cost
// of finding the product. The alternative orders reuse the same measurements.
function volume(picks, cases) {
  let carts = 0,
    initial = 0,
    refreshed = 0;
  for (const { scene, policy, picked } of picks) {
    const c = cases[scene];
    if (picked) carts += c.receipts[picked - 1].bytes;
    if (["initial", "soft", "refresh"].includes(policy)) initial += c.initial.bytes;
    if (policy === "refresh") refreshed += c.final.bytes;
  }
  return { carts, initial, refreshed, combined: carts + initial + refreshed };
}
function report() {
  const all = trials();
  const d = data();
  const rows = all.filter((x) => x.source === "html");
  const summary = (test) =>
    Object.fromEntries(
      policies.map((policy) => [
        policy,
        aggregate(rows.filter((x) => x.policy === policy && test(x))),
      ]),
    );
  const fixed = (x) => !["waived_late", "fee_late"].includes(x.scene);
  return {
    source: pin,
    fixtures: Object.keys(d.cases).length,
    measuredCarts: 36,
    capKRW: 100000,
    channels: ["html", "api"],
    sameDecisions: true,
    primary: summary(() => true),
    responseBytes: Object.fromEntries(
      policies.map((policy) => [
        policy,
        volume(
          rows.filter((x) => x.policy === policy),
          d.cases,
        ),
      ]),
    ),
    unchanged: summary(fixed),
    changed: summary((x) => !fixed(x)),
    byCondition: Object.fromEntries(
      Object.keys(d.cases).map((k) => [k, summary((x) => x.scene === k)]),
    ),
  };
}
if (require.main === module) {
  const result = report();
  if (process.argv[2] === "--record")
    fs.writeFileSync(target, JSON.stringify(result, null, 2) + "\n");
  else {
    assert.equal(process.argv.length, 2);
    assert.deepEqual(result, JSON.parse(fs.readFileSync(target)));
  }
  console.table(result.primary);
}
module.exports = { data, html, products, plan, qualify, trials, report };
