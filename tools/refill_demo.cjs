"use strict";
// Real loopback SSE with recorded, separate WooCommerce cart responses.
// Registration and checkpoints are private to this replay and live in memory.
const { setTimeout: wait } = require("node:timers/promises");
const { start, observe } = require("./meter.cjs");
const { view } = require("./rejoin.cjs");
const { feed, serve } = require("./rejoin_serve.cjs");
const { run } = require("./refill_agent.cjs");
const frames = require("../examples/rejoin/offers.json").slice(0, 3);
const scope = { store: "shop", country: "KR", currency: "KRW", edition: "winter" };
const initial = frames[0].meter.products;
const duration = 1200;

async function trial(mode) {
  const maxChecks = mode === "once" ? 1 : 2;
  const registeredAt = Date.now() - duration;
  const grants = initial.map(({ sku, prices }) => ({
    scope,
    format: "meter-1",
    item: sku,
    localId: "demo-" + sku,
    price: prices.price,
    approved: true,
    depth: 2,
    registeredStep: 0,
    registeredAt,
    unitLimit: "97000",
    ceiling: "100000",
    maxChecks,
    maxAge: duration,
    reserve: 50,
    until: registeredAt + 20000,
  }));
  const pairs = initial.map(({ id, sku }) => [id, sku]);
  let seller = start({ scope, pairs, duration, depth: 2, approved: true });
  seller = observe(seller, frames[0].meter, registeredAt).state;
  const source = feed(),
    connected = Promise.withResolvers();
  let opens = 0,
    saved;
  const checks = [],
    reports = [],
    bodyBytes = [];
  // Measure the JSON bodies handed to this demo's HTTP stream, before framing.
  const attach = source.attach;
  source.attach = (response, twice) => {
    const write = response.write.bind(response);
    response.write = (chunk, ...args) => {
      if (chunk.startsWith("data: ")) bodyBytes.push(Buffer.byteLength(chunk.slice(6, -2)));
      return write(chunk, ...args);
    };
    attach(response, twice);
    opens++;
    connected.resolve();
  };
  const service = await serve({ source, port: 0, approved: true });
  const controller = new AbortController();
  try {
    const agent = run({
      port: Number(new URL(service.url).port),
      grants,
      signal: controller.signal,
      recovery: mode === "repeat" ? "repeat" : "reopen",
      timeoutMs: 10000,
      retries: 0,
      save(checkpoint) {
        saved = structuredClone(checkpoint);
      },
      quote(task) {
        const { item, step } = task;
        const c = frames[step].carts[item];
        const fault =
          step === 1 && item === "A0" ? "lost" : step === 1 && item === "A2" ? "unbound" : null;
        checks.push({ step, item, fault });
        if (fault === "lost") return null;
        return {
          ...scope,
          item: c.sku,
          step,
          forTask: fault === "unbound" ? { ...task } : task,
          quantity: c.count,
          price: String(c.total - c.shipping),
          extra: String(c.shipping),
          total: String(c.total),
          observedAt: Date.now(),
          available:
            c.status === "ready" &&
            c.currency === "KRW" &&
            !c.coupon_applied &&
            !c.tax &&
            !c.discount,
        };
      },
      report({ item, step, total }) {
        reports.push({ step, item, total: Number(total) });
      },
    });
    let finished = false;
    const early = agent.then(() => {
      if (!finished) throw Error("조기 종료");
    });
    await Promise.race([connected.promise, early]);
    for (const { meter } of frames.slice(1)) {
      seller = observe(seller, meter, Date.now()).state;
      source.publish(view(seller, meter));
      while (Date.now() < seller.validUntil)
        await Promise.race([early, wait(seller.validUntil - Date.now())]);
    }
    finished = true;
    source.stop();
    await early;
    if (!saved?.state[3].every(([, closed]) => closed)) throw Error("미완료");
    return {
      mode,
      maxChecks,
      opens,
      jsonBytes: bodyBytes.reduce((n, x) => n + x, 0),
      cartCount: checks.length,
      reportCount: reports.length,
      bodyBytes,
      checks,
      reports,
    };
  } finally {
    controller.abort();
    await service.close();
  }
}

function summary({ runs }) {
  const names = {
    once: "상품별 1회",
    reopen: "2회 허용 · 재접속",
    repeat: "2회 허용 · 같은 연결에서 반복",
  };
  const lines = [
    "기록된 비회원 카트 재생 · 로컬 SSE · 상품가 97,000원 이하 · 배송 포함 100,000원 이하",
    "첫 회차에 A0 응답을 누락하고 A2 응답을 다른 요청에 연결합니다. A4는 한도를 넘습니다.",
  ];
  for (const r of runs) {
    lines.push(
      [
        names[r.mode],
        "연결 " + r.opens + "회",
        "JSON " + r.jsonBytes + "바이트",
        "카트 " + r.cartCount + "회",
        "후보 " + r.reportCount + "건",
      ].join(" · "),
    );
    lines.push(
      "  " +
        r.reports
          .map((x) => x.item + " " + x.total.toLocaleString("ko-KR") + "원(" + x.step + "회차)")
          .join(", "),
    );
  }
  lines.push(
    "실제 매장에 연결할 때는 tools/refill_agent.cjs의 quote에 새 카트 조회를, save에 비공개 저장을, report에 동의한 알림 처리를 연결하세요.",
  );
  return lines.join("\n");
}
async function main(args) {
  if (
    args[0] !== "--allow-local" ||
    !(args.length === 1 || (args.length === 2 && args[1] === "--json"))
  ) {
    console.error(
      "이 예시는 이 기기의 임시 포트만 사용합니다.\nnode tools/refill_demo.cjs --allow-local [--json]",
    );
    process.exitCode = 1;
    return;
  }
  const runs = await Promise.all(["once", "reopen", "repeat"].map(trial));
  const result = { source: "recorded-carts", transport: "loopback-sse", items: initial.length, runs };
  console.log(args.length === 2 ? JSON.stringify(result) : summary(result));
}
if (require.main === module)
  main(process.argv.slice(2)).catch(() => {
    console.error("예시를 마치지 못했습니다. Node.js 24와 로컬 연결 권한을 확인하세요.");
    process.exitCode = 1;
  });
