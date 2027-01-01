"use strict";
// One local publication per agent. Only the unit prices come from the
// recording. Fee inputs stand in for three independent store observations.
const { recorded } = require("./tray_demo.cjs");
const { trial, offer } = require("./fold_demo.cjs");
const { revise } = require("./fare.cjs");
const usage = "node tools/fare_demo.cjs --allow-local [준비배송비 재확인배송비 카트배송비]";
const modes = {
  base: "기본",
  device: "에이전트 보정",
  seller: "판매자 재확인",
  both: "두 방법 함께",
};

function fees(args) {
  if (
    args[0] !== "--allow-local" ||
    ![1, 4].includes(args.length) ||
    !args.slice(1).every((v) => typeof v === "string" && /^(?:0|[1-9][0-9]{0,11})$/.test(v))
  )
    throw Error(usage);
  return args.length === 1 ? [6000, 3000, 3000] : args.slice(1).map(Number);
}

async function compare(args) {
  const [first, second, actual] = fees(args);
  const sample = recorded(5);
  const { initial, current, items } = sample;
  // All five recorded discounts are below the free-shipping threshold.
  // Validate every candidate total before opening any local socket.
  const [prepared, refreshed, cart] = [first, second, actual].map((fee) =>
    revise(current, { fee, threshold: current.threshold }),
  );
  const start = Date.now() + 400,
    duration = 1200,
    registeredAt = start - 5000;
  const rows = (frame) => offer(initial, frame, start, duration, registeredAt).rows;
  // Reference totals cover the whole fixture, including SKUs that fail
  // the published ceiling and therefore never trigger a cart request.
  const reference = cart.products.map(({ sku, prices }) => [
    sku,
    prices.price,
    String(Number(prices.price) + cart.fee),
  ]);
  const results = await Promise.all(
    Object.keys(modes).map(async (mode) => {
      const seller = mode === "seller" || mode === "both";
      const device = mode === "device" || mode === "both";
      const frame = seller ? refreshed : prepared;
      const published = rows(frame);
      const shown = [];
      const result = await trial({
        initial,
        current: frame,
        items,
        start,
        duration,
        registeredAt,
        approved: true,
        publication: "json",
        fold: true,
        shipping: true,
        maxShipping: device ? "6000" : undefined,
        async read(skus, signal) {
          const prices = await sample.read(skus);
          signal.throwIfAborted();
          // Trusted mock cart provides an explicit shipping field. No taxes,
          // coupons, quantity discounts, or other fees in this recording.
          return prices.map(([item, price]) => [
            item,
            price,
            String(Number(price) + actual),
            String(actual),
          ]);
        },
        deliver(tasks, signal) {
          signal.throwIfAborted();
          for (const t of tasks) shown.push([t.item, t.publishedTotal ?? t.total, t.total]);
        },
      });
      return {
        mode,
        published,
        checks: result.checks.flatMap((r) => r.items),
        shown,
      };
    }),
  );
  return { fees: [first, second, actual], reference, results };
}

const won = (n) => Number(n).toLocaleString("ko-KR") + "원";
function render({ fees, reference, results }) {
  const [first, second, actual] = fees.map(won);
  const lines = [
    "관심 상품 5개 · 기록한 단가와 모의 단품 카트 · 기기 내부에서만 실행 · 주문 없음",
    "배송비   공지 준비 " + first + " → 판매자 재확인 " + second + " → 카트 " + actual,
    "단가 98,000원 이하 · 공지와 카트 총액 각각 101,000원 이하 · 보정 허용 시 배송비 6,000원 이하",
    "단가   " + reference.map(([sku, unit]) => sku + " " + won(unit)).join(" · "),
    "알림에 금액이 두 개면 공지 총액 → 카트에서 확인한 총액 순서입니다.",
  ];
  for (const { mode, published, checks, shown } of results) {
    const matches = published.filter(
      ([sku, , total], i) => sku === reference[i][0] && total === reference[i][2],
    ).length;
    lines.push(
      "",
      modes[mode] +
        "   공지와 카트 일치 " +
        matches +
        "/5 · 단품 확인 " +
        checks.length +
        "개 · 알림 표시 " +
        shown.length +
        "개",
    );
    if (shown.length)
      lines.push(
        shown
          .map(
            ([sku, previous, total]) =>
              sku + " " + (previous === total ? "" : won(previous) + " → ") + won(total),
          )
          .join(" · "),
      );
  }
  return lines.join("\n");
}
module.exports = { compare, render };
if (require.main === module)
  compare(process.argv.slice(2))
    .then((result) => console.log(render(result)))
    .catch((e) => {
      console.error(
        e.message === usage
          ? usage
          : "실습을 완료하지 못했습니다. 원화 금액과 Node.js 24의 로컬 연결 허용을 확인하세요.",
      );
      process.exitCode = 1;
    });
