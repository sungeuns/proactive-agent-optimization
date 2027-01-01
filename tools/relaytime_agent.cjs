"use strict";

// Offline sample. Both ends agree on a single catalog item and an explicit
// shipping rule. No request, budget, customer ID, email or coupon code goes in.
const { gzipSync } = require("node:zlib");
const Relay = require("./relaytime.js");
const Twin = require("./twin.js");
const Launch = require("./launch.js");
function check(ok) {
  if (!ok) throw new Error("공개 가능한 쿠폰 목록, 대상 상품, 할인 기간과 통화를 확인하세요.");
}
function interval(value) {
  const parts = value.split("/");
  check(parts.length === 2);
  const [a, b] = parts.map(Launch.time);
  check(a >= 0 && a < b);
  return [a, b];
}
// A shop-approved projection, not an upload or an unrestricted feed parser.
// Redemption codes, qualifications and unrelated items are not accepted.
function promotions(text, info, confirmed) {
  check(confirmed === true && typeof text === "string" && Buffer.byteLength(text) <= 4194304);
  const iter = Twin.records(text, "\t");
  const columns = [
    "item_id",
    "promotion_id",
    "coupon_value_type",
    "money_off_amount",
    "promotion_effective_dates",
    "promotion_display_dates",
  ];
  check(JSON.stringify(iter.next().value) === JSON.stringify(columns));
  const offers = [],
    seen = new Set();
  for (const fields of iter) {
    check(fields.length === columns.length && seen.size < 10000);
    const [product, id, kind, money, range, display] = fields;
    check(
      product === info.product &&
        kind === "money_off" &&
        /^[A-Za-z0-9][A-Za-z0-9._-]{0,49}$/.test(id) &&
        !seen.has(id.toLowerCase()),
    );
    seen.add(id.toLowerCase());
    const parts = money.split(" ");
    check(parts.length === 2 && parts[1] === info.currency);
    const [a, b] = interval(range),
      [c, d] = display ? interval(display) : [a, b];
    const start = Math.max(a, c),
      end = Math.min(b, d);
    check(start < end);
    offers.push({ id, amount: parts[0], start, end });
  }
  Relay.publish(info, offers, true, true);
  return offers;
}
// Both forms must be authorized for this shop. Compare delivered size with
// the same encoding in each arm, including the entire public header.
function pack(info, offers, confirmed, encoding = "identity") {
  check(["gzip", "identity"].includes(encoding));
  const compact = Relay.publish(info, offers, confirmed, true);
  const raw = JSON.stringify({
    version: 1,
    info: JSON.parse(compact).info,
    offers: offers.map((o) => [o.start, o.end, o.id, o.amount]),
  });
  const bytes = (text) =>
    encoding === "gzip" ? gzipSync(text, { level: 6 }).length : Buffer.byteLength(text);
  const fullBytes = bytes(raw),
    slotBytes = bytes(compact),
    small = slotBytes < fullBytes;
  return Object.freeze({
    form: small ? "slots" : "offers",
    text: small ? compact : raw,
    fullBytes,
    slotBytes,
  });
}
function receive(text, scope) {
  check(typeof text === "string" && text.length <= 25165824);
  const data = JSON.parse(text);
  if (!Object.hasOwn(data, "offers")) {
    const table = Relay.read(text, scope);
    check(table.alternatives);
    return table;
  }
  check(
    JSON.stringify(data) === text &&
      data.version === 1 &&
      Object.keys(data).length === 3 &&
      Array.isArray(data.offers) &&
      data.offers.length <= 50000,
  );
  const offers = data.offers.map((fields) => {
    check(Array.isArray(fields) && fields.length === 4);
    const [start, end, id, amount] = fields;
    return { start, end, id, amount };
  });
  return Relay.read(Relay.publish(data.info, offers, true, true), scope);
}
function demo() {
  const fs = require("node:fs"),
    path = require("node:path");
  const text = fs.readFileSync(path.join(__dirname, "../examples/twin/relaytime.tsv"), "utf8");
  const scope = { store: "demo", product: "LAMP", currency: "KRW", country: "KR", reserve: 5 };
  const origin = Launch.time("2026-12-27T10:00:00+09:00");
  const info = {
    ...scope,
    price: "101000",
    threshold: "100000",
    fee: "3000",
    basis: "after",
    observedAt: origin,
    revision: 1,
  };
  const offers = promotions(text, info, true);
  const wire = pack(info, offers, true);
  const shared = receive(wire.text, scope);
  const options = ["100000", "99000", "100000"].map((ceiling, i) => ({
    localId: "demo-" + i,
    scope,
    approved: true,
    maxAge: 90,
    ready: origin + (i === 2 ? 35 : 25),
    until: origin + 90,
    ceiling,
    ...(i === 2 ? { exclude: "C" } : {}),
  }));
  const people = options.map((config) => Relay.watch(config));
  const plans = people.map((agent) => {
    agent.load(shared, origin);
    const r = agent.plan(origin);
    return r && [r.at - origin, r.id, r.total];
  });
  const saved = JSON.parse(JSON.stringify(people[0].checkpoint()));
  people[0].stop();
  people[0] = Relay.watch(options[0], saved, shared);
  const agent = people[0],
    task = agent.issue(origin + 25);
  const pair = {
    forTask: task,
    ...scope,
    observedAt: origin + 26,
    quantity: 1,
    available: true,
    applied: true,
    revision: 1,
    id: "B",
    price: "101000",
    plainExtra: "0",
    plainTotal: "101000",
    discount: "1000",
    extra: "0",
    total: "100000",
  };
  const accepted = agent.accepts(task, pair, origin + 26);
  const duplicate = agent.accepts(task, pair, origin + 26);
  const before = people[1].plan(origin + 26);
  const closed = receive(
    pack({ ...info, observedAt: origin + 27, revision: 2 }, [], true).text,
    scope,
  );
  for (const w of people) w.load(closed, origin + 27);
  const withdrawn = Boolean(before && !people[1].plan(origin + 27));
  const replay = people[1].load(shared, origin + 28);
  for (const w of people) w.stop();
  return { form: wire.form, plans, accepted, duplicate, withdrawn, replay };
}
module.exports = { pack, receive, promotions, demo };
if (require.main === module) {
  if (process.argv.length !== 3 || process.argv[2] !== "demo") {
    console.error("node tools/relaytime_agent.cjs demo");
    process.exitCode = 1;
  } else console.log(JSON.stringify(demo(), null, 2));
}
