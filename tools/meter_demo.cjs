"use strict";
// Replay a consenting, single-item watch in historical time. The local
// fixture supplies both seller inputs and separate, already collected carts.
const merchant = require("./meter.cjs");
const { watch } = require("./frontier_agent.cjs");
const scenes = require("../examples/meter/carts.json");

function replay(item, unitLimit, ceiling, miss, depth, src = scenes) {
  if (!/^[AB][0-4]$/.test(item) || !Number.isInteger(miss) || miss < 0 || miss > 8)
    throw Error("상품 번호와 유실 회차를 확인하세요.");
  const store = item[0],
    rows = src[store],
    first = rows[0];
  const scope = { store, country: "KR", currency: "KRW", edition: "winter" };
  const duration = first.deadline - first.begin;
  const pairs = first.meter.products.map((p) => [p.id, p.sku]);
  let seller = merchant.start({ scope, pairs, duration, depth, approved: true });
  const config = {
    scope,
    format: "meter-1",
    depth,
    registeredStep: 0,
    registeredAt: first.begin,
    price: first.meter.products.find((p) => p.sku === item).prices.price,
    item,
    unitLimit,
    ceiling,
    until: rows.at(-1).begin,
    reserve: 100,
    maxAge: duration,
    approved: true,
    localId: "local-demo",
  };
  let agent = watch(config);
  const checks = [];
  let match = null;
  for (const r of rows.slice(0, -1)) {
    if (r.step === 5) {
      agent = watch(config, JSON.parse(JSON.stringify(agent.checkpoint())));
      seller = JSON.parse(JSON.stringify(seller));
    }
    const result = merchant.observe(seller, r.meter, r.begin);
    seller = result.state;
    if (!result.file || r.step === miss) continue;
    const stamp = { step: r.step, observedAt: r.begin, validUntil: r.deadline };
    const { task } = agent.observe(result.file, stamp, r.now);
    if (!task) continue;
    checks.push(r.step);
    const c = r.carts[item];
    const quote = {
      ...scope,
      forTask: task,
      step: r.step,
      item: c.sku,
      quantity: c.count,
      price: String(c.total - c.shipping),
      extra: String(c.shipping),
      total: String(c.total),
      observedAt: r.cartMs,
      available:
        c.currency === "KRW" &&
        c.status === "ready" &&
        !c.coupon_applied &&
        c.tax === 0 &&
        c.discount === 0,
    };
    if (agent.accepts(task, quote, r.cartMs))
      match = {
        step: r.step,
        item,
        price: c.total - c.shipping,
        shipping: c.shipping,
        total: c.total,
      };
  }
  return { depth, checks, match };
}
function compare(args) {
  if (args.length !== 0 && args.length !== 4) throw Error("인수를 확인하세요.");
  const [item, unitLimit, ceiling, raw] = args.length ? args : ["B0", "97000", "100000", "6"];
  if (!/^[0-8]$/.test(raw)) throw Error("유실 회차를 확인하세요.");
  const missed = Number(raw),
    runs = [];
  for (const loss of new Set([0, missed]))
    for (const depth of [1, 2])
      runs.push({ missed: loss, ...replay(item, unitLimit, ceiling, loss, depth) });
  return { source: "offline-replay", item, unitLimit, ceiling, runs };
}
if (require.main === module) {
  try {
    const args = process.argv.slice(2);
    const out = compare(args);
    if (args.length) console.log(JSON.stringify(out));
    else {
      console.log("임시 매장 기록 재생 · B0 · 상품가 97,000원 이하 · 배송 포함 100,000원 이하");
      for (const r of out.runs) {
        const label = r.match
          ? r.match.step + "회차에 " + r.match.total.toLocaleString("ko-KR") + "원 확인"
          : "조건 확인 없음";
        console.log(
          [
            r.missed ? "6회차 유실" : "유실 없음",
            r.depth === 2 ? "두 번째까지" : "첫 기회만",
            "카트 " + r.checks.length + "회",
            label,
          ].join(" · "),
        );
      }
      console.log("다른 예시를 JSON으로 보려면 node tools/meter_demo.cjs A0 97000 100000 3");
    }
  } catch {
    console.error(
      "node tools/meter_demo.cjs B0 97000 100000 6\n상품 A0~B4 · 상품가 한도 1~109999 · 총액 한도(원) · 놓칠 회차 0~8(0은 유실 없음)",
    );
    process.exitCode = 1;
  }
}
module.exports = { replay, compare };
