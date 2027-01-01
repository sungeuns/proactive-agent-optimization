"use strict";
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path");
const { createHash } = require("node:crypto");
const { lab, decoder } = require("./postage_live.cjs");
const { start } = require("../tools/twin_agent.cjs");
const { quote } = require("../tools/voucher.js");
const root = path.resolve(__dirname, "../results");
const measured = path.join(root, "measured");
const pin = "2e1511da3de22fbd090a28d511d96b7b1bb26560a442d06981803edad7854d4e";
const prior = "57689b435243738e632f3db5012073c428b4cdd57b4b3958b6929428bba0c270";
const file = path.join(root, "voucher-live.json");
const palette = ["", "UTC   99,000 KRW", "UTC  100,000 KRW"];
const modes = ["priceHtml", "priceJson", "faceHtml", "faceJson", "termsHtml", "termsJson"];
const scope = { store: "test", country: "KR", currency: "KRW" };
const listing = (p) =>
  "Title,URL handle,Published on online store,Status,SKU,Option1 name,Option1 value,Price,Compare-at price,Inventory tracker,Inventory quantity,Continue selling when out of stock\nLamp,lamp,TRUE,Active,UTC,Color,White," +
  p +
  ",,shopify,3,DENY\n";
const request = (t, price) => ({
  ...scope,
  observedAt: t,
  now: t,
  current: listing(price),
  limit: 1,
});
function register(price, priorState) {
  assert.equal(priorState, null);
  return modes.map((mode) => {
    const config = {
      ...scope,
      baseline: listing(price),
      approved: [1],
      coupon: !mode.startsWith("price"),
      registeredAt: 0,
      expiresAt: 60,
      maxAge: 10,
      budget: { ceiling: "100000" },
    };
    const original = start(config);
    assert.deepEqual(original.plan(request(1, price)), []);
    const session = start(config, JSON.parse(JSON.stringify(original.checkpoint())));
    original.stop();
    return { session, mode };
  });
}
function encode({ priceHtml, settings: s }, mode) {
  const bare = mode.startsWith("price"),
    full = mode.startsWith("terms");
  if (mode.endsWith("Html")) {
    const terms = bare
      ? ""
      : "<p>쿠폰 " +
        s.amount +
        "원, 배송 " +
        s.fee +
        "원, " +
        (full ? (s.before ? "할인 전 " : "할인 후 ") : "") +
        s.minimum +
        "원 이상 무료</p>";
    return priceHtml + terms;
  }
  return JSON.stringify({
    price: 101000,
    ...(bare ? {} : { amount: s.amount, fee: s.fee, minimum: s.minimum }),
    ...(full ? { before: s.before } : {}),
  });
}
function parse(doc, mode) {
  if (mode.endsWith("Json")) return JSON.parse(doc);
  const price = doc
    .split("<p>쿠폰 ")[0]
    .replace(/<[^>]*>/g, "")
    .replace(/&#8361;|₩|,|\s/g, "");
  assert.equal(price, "101000");
  const result = { price: Number(price) };
  if (!mode.startsWith("price")) {
    const [, d, f, b, t] =
      /<p>쿠폰 (\d+)원, 배송 (\d+)원, (할인 전 |할인 후 )?(\d+)원 이상 무료<\/p>$/.exec(doc);
    Object.assign(result, { amount: +d, fee: +f, minimum: +t });
    if (b) result.before = b === "할인 전 ";
  }
  return result;
}
function select(group, current) {
  return group.map((x) => {
    const { mode, session } = x,
      doc = encode(current, mode);
    const r = parse(doc, mode);
    const input = request(2, r.price);
    if (r.amount)
      input.voucher = {
        ...scope,
        observedAt: 2,
        confirmed: true,
        start: 2,
        end: 7,
        amount: String(r.amount),
        fee: String(r.fee),
        threshold: String(r.minimum),
        basis: r.before === false ? "after" : "before",
      };
    [x.task] = session.plan(input);
    return { mode, bytes: Buffer.byteLength(doc), attempt: Boolean(x.task) };
  });
}
function settle(group, carts) {
  const values = Array(120).fill("");
  for (const [i, { session, task, mode }] of group.entries()) {
    if (task) {
      const { plain: a, coupon: b } = carts;
      const q = {
        ...scope,
        price: "101000",
        quantity: 1,
        before: 1,
        available: a.status === "ready" && b.status === "ready",
        applied: b.coupon_applied,
        discount: String(b.discount),
        plainExtra: String(a.shipping),
        plainTotal: String(a.total),
        extra: String(b.shipping),
        total: String(b.total),
        observedAt: 3,
      };
      // Give the incomplete message a strong final check. After selection
      // allow actual shipping to override its guess in this comparator only.
      const valid = mode.startsWith("face")
        ? q.available &&
          q.applied &&
          !a.coupon_applied &&
          b.discount === Number(task.amount) &&
          a.total === 101000 + a.shipping &&
          b.total === 101000 - b.discount + b.shipping &&
          b.total < a.total &&
          b.total <= 100000
        : session.accepts(task, q, 3);
      if (valid) {
        values[i] = "UTC " + b.total.toLocaleString("en-US").padStart(8) + " KRW";
        assert.ok(palette.includes(values[i]));
      }
      assert.equal(session.accepts(task, { ...q, applied: false }, 3), false);
      assert.equal(session.accepts(task, q, 7), false);
      assert.ok(session.remove(1));
      assert.equal(session.accepts(task, q, 7), false);
    }
    session.stop();
  }
  return values;
}
function read(name = "live", sha = pin) {
  const raw = fs.readFileSync(path.join(measured, "voucher-" + name + ".json"));
  assert.equal(createHash("sha256").update(raw).digest("hex"), sha);
  return JSON.parse(raw);
}
function references() {
  const samples = read("store", prior);
  let comparisons = 0,
    success = 0;
  for (const { price: p, ceiling: cap, variants } of samples.cases) {
    const base = quote({
      currency: "KRW",
      price: String(p),
      ceiling: String(cap),
      threshold: "100000",
      fee: "3000",
      amount: "2000",
    });
    assert.equal(base.smallest, String(variants.small.settings.amount));
    assert.equal(base.extra, String(variants.raise.settings.amount - 2000));
    assert.equal(
      base.lower,
      variants.lower ? String(100000 - variants.lower.settings.minimum) : null,
    );
    for (const { settings: s, plain, coupon, closed } of Object.values(variants)) {
      const result = quote({
        currency: "KRW",
        price: String(p),
        ceiling: String(cap),
        threshold: String(s.minimum),
        fee: String(s.fee),
        amount: String(s.amount),
      });
      const policy = s.before ? "before" : "after";
      assert.equal(result.plain, String(plain.total));
      assert.equal(result[policy], String(coupon.total));
      assert.equal(result[policy + "Hit"], coupon.total <= cap && coupon.total < plain.total);
      assert.equal(closed, "coupon_rejected");
      comparisons++;
      success += Number(result[policy + "Hit"]);
    }
  }
  return { comparisons, success, variants: samples.cases[2].variants };
}
function audit(data) {
  const { comparisons, success, variants } = references();
  assert.equal(data.network, 0);
  assert.equal(data.orders, 0);
  assert.equal(data.ttl, 5000);
  const decode = decoder(data.screen.calibration, palette);
  const tally = Object.fromEntries(
    modes.map((mode) => [
      mode,
      { opportunities: 0, pairs: 0, received: 0, falseDisplays: 0, bytes: 0 },
    ]),
  );
  const details = [];
  assert.deepEqual(Object.keys(data.scenes), [
    "current",
    "small",
    "smallLess",
    "raise",
    "raiseLess",
    "before",
    "lower",
    "lowerLess",
  ]);
  for (const [k, x] of Object.entries(data.scenes)) {
    assert.deepEqual({ ...x.carts, settings: x.current.settings, closed: x.rejected }, variants[k]);
    const group = register(101000, null);
    assert.deepEqual(select(group, x.current), x.decision);
    const values = settle(group, x.carts);
    const { first, second, cleared } = x.screen;
    const gap = second.start - first.finish;
    const starts = [
      0,
      x.planMs,
      x.cartsMs,
      first.start,
      first.finish,
      second.start,
      second.finish,
      cleared.start,
      cleared.finish,
      x.paintMs,
      x.closeMs,
    ];
    assert.ok(starts.every((n, i) => Number.isSafeInteger(n) && (!i || n >= starts[i - 1])));
    assert.ok(gap >= 500);
    const a = decode(first.image),
      b = decode(second.image);
    assert.deepEqual(decode(cleared.image), Array(120).fill(""));
    assert.deepEqual(a, values);
    assert.deepEqual(b, values);
    const { plain, coupon } = x.carts;
    const good = coupon.total < plain.total && coupon.total <= 100000;
    const label = good ? "UTC " + coupon.total.toLocaleString("en-US").padStart(8) + " KRW" : "";
    for (const [i, decision] of x.decision.entries()) {
      const r = tally[decision.mode];
      r.opportunities += Number(good);
      r.pairs += Number(decision.attempt);
      r.bytes += decision.bytes;
      r.received += Number(good && a[i] === label && b[i] === label && x.paintMs < data.ttl);
      r.falseDisplays += Number(!!a[i] && a[i] !== label);
    }
    details.push({ k, total: coupon.total, good, gap, paintMs: x.paintMs, closeMs: x.closeMs });
  }
  return { pin, prior, version: data.screen.version, comparisons, success, tally, details };
}
if (require.main === module) {
  if (process.argv[2] === "--lab")
    lab({ palette, register, select, settle }).catch((e) => {
      console.error(e);
      process.stdin.destroy();
      process.exitCode = 1;
    });
  else {
    const stats = audit(process.argv[2] === "--pipe" ? JSON.parse(fs.readFileSync(0)) : read());
    if (process.argv[2] === "--record") fs.writeFileSync(file, JSON.stringify(stats, null, 2) + "\n");
    else if (!process.argv[2]) assert.deepEqual(stats, JSON.parse(fs.readFileSync(file)));
    console.table(stats.tally);
    console.table(stats.details);
  }
}
module.exports = { read, references, audit, parse, encode };
