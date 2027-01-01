"use strict";
// Deterministic single-subscriber model. Delivery acknowledgements are immediate and
// reliable. No transport, durable state, real clocks, customer data or authentication.
const { group } = require("./basis_groups.cjs");
const { publish, enroll } = require("./gauge_caps.cjs");
const scope = ["demo", "winter", "west"];
const caps = [9999, 10000, 10001];

// The merchant constructs the same public bands before any buyer is registered.
function notices() {
  const shop = { scope, caps, approved: true, allowInference: true };
  const items = [
    ["lead", 9701, "flat", "box"],
    ["watch", 9700, "flat", "box"],
  ];
  return [301, 299, 300].map((shipping, i) => {
    const rev = i + 1;
    const start = rev * 100;
    const end = start + 100;
    const plan = group({
      scope,
      items,
      approved: true,
      complete: true,
      revision: rev,
      now: start,
      until: end,
    });
    const rows = plan.expand({
      scope,
      revision: rev,
      approved: true,
      now: start + 1,
      rows: plan.select.map((id) => {
        const [, unit] = items.find(([sku]) => sku === id);
        return [id, unit, unit + shipping];
      }),
    });
    const at = start + 2;
    const text = publish(shop, { rev, at, end, rows });
    return { rev, at, text, merchantChecks: plan.select.length };
  });
}

// A separate mock guest cart checks the watched SKU, never the representative.
function guest({ rev, item, checked }) {
  return {
    scope: scope.slice(),
    rev,
    item,
    checked,
    available: true,
    total: [10001, 9999, 10000][rev - 1],
  };
}

function simulate({
  policy = "received",
  loss = true,
  retry = false,
  budget = 10000,
  cart = guest,
} = {}) {
  if (
    !["sent", "received"].includes(policy) ||
    typeof retry !== "boolean" ||
    typeof loss !== "boolean"
  )
    throw Error("확인 방식을 점검하세요.");
  const docs = notices();
  const current = {
    scope,
    caps,
    budget,
    approved: true,
    item: "watch",
    id: "test",
    from: 1,
    until: 500,
  };
  const reserve = enroll(current);
  const low = new Map();
  const report = { merchantChecks: 0, attempts: [], suppressed: [], checks: 0, confirmed: null };
  for (const { rev, at, text, merchantChecks } of docs) {
    report.merchantChecks += merchantChecks;
    const states = JSON.parse(text)[6];
    if (!states.some(([id, band]) => !low.has(id) || band < low.get(id))) {
      report.suppressed.push(rev);
      continue;
    }
    // A retry uses the same still-valid publication in this tick, before
    // considering a later revision. Only the first delivery of rev 2 is lost.
    for (let n = 0; n <= (retry ? 1 : 0); n++) {
      const received = !(loss && rev === 2 && n === 0);
      report.attempts.push({ rev, received });
      if (policy === "sent" || received)
        for (const [id, band] of states) low.set(id, Math.min(band, low.get(id) ?? Infinity));
      if (!received) continue;
      const now = at + 1 + n;
      const confirm = reserve({ current, text, head: rev, now });
      if (confirm) {
        report.checks++;
        const receipt = cart({ item: current.item, rev, checked: now + 1 });
        const total = confirm({ current, cart: receipt, head: rev, now: now + 2 });
        if (total !== null) report.confirmed = { rev, total };
      }
      break;
    }
  }
  return report;
}

module.exports = { notices, simulate };
if (require.main === module) {
  console.log("가상 실험 · 예산 10,000원 · 배송 포함 10,001원 → 9,999원 → 10,000원");
  for (const [name, options] of [
    ["유실 없음", { loss: false }],
    ["첫 할인 유실 · 발송 기준", { policy: "sent" }],
    ["첫 할인 유실 · 수신 기준", {}],
    ["첫 할인 유실 · 즉시 한 번 재전송", { retry: true }],
  ]) {
    const { attempts, confirmed, checks, merchantChecks } = simulate(options);
    const result = confirmed
      ? confirmed.rev + "회차 " + confirmed.total.toLocaleString("ko-KR") + "원"
      : "확인 없음";
    console.log(
      name +
        " · " +
        result +
        " · 전송 " +
        attempts.length +
        "회 · 매장 " +
        merchantChecks +
        "회 · 개인 " +
        checks +
        "회",
    );
  }
}
