"use strict";
// Run the same public stream and the same cart confirmation rules for each
// cap. All sockets, tasks and reports remain on the host.
const assert = require("node:assert/strict");
const { setTimeout: delay } = require("node:timers/promises");
const M = require("./meter.cjs"),
  R = require("./rejoin.cjs"),
  S = require("./rejoin_serve.cjs");
const { run } = require("./refill_agent.cjs");
const { open } = require("./tray.cjs");
const scope = { store: "shop", country: "KR", currency: "KRW", edition: "winter" };
async function trial({
  initial,
  current,
  items,
  read,
  batchSize,
  firstBatchSize,
  onReport,
  approved,
  loss = "none",
  retry = false,
  duration = 14000,
}) {
  assert.equal(approved, true);
  assert(["none", "batch", "item"].includes(loss));
  const source = S.feed();
  let publicSocket;
  const attach = source.attach;
  source.attach = (res, repeat) => {
    assert(!publicSocket);
    publicSocket = res.socket;
    attach(res, repeat);
  };
  const channels = await S.serve({ source, port: 0, approved });
  const controller = new AbortController();
  let transport;
  try {
    transport = await open({ scope, items, approved, read });
    const pairs = initial.products.map(({ id, sku }) => [id, sku]);
    const time = Date.now(),
      registeredAt = time - duration;
    let state = M.start({ scope, pairs, depth: 2, approved, duration });
    function observe(frame, t) {
      state = M.observe(state, frame, t).state;
      if (state.step > 0) source.publish(R.view(state, frame));
    }
    observe(initial, registeredAt);
    observe(current, time);
    const grants = items.map((item) => ({
      format: "meter-1",
      scope,
      item,
      approved,
      localId: "my-" + item,
      registeredAt,
      registeredStep: 0,
      price: "110000",
      unitLimit: "98000",
      ceiling: "101000",
      reserve: 50,
      maxAge: duration,
      depth: 2,
      maxChecks: retry ? 2 : 1,
      until: time + duration * 2,
    }));
    const reports = [],
      checks = [];
    let stored,
      firstMs = null,
      lastMs = null;
    const start = performance.now();
    const job = run({
      port: Number(new URL(channels.url).port),
      grants,
      signal: controller.signal,
      timeoutMs: duration * 2,
      retries: 0,
      recovery: "repeat",
      batchSize,
      firstBatchSize,
      save(cp) {
        stored = structuredClone(cp);
      },
      async quoteMany(tasks, signal) {
        assert.equal(stored.state[0], tasks[0].step);
        for (const t of tasks) assert.equal(stored.state[3][items.indexOf(t.item)][0], t.step);
        checks.push([tasks[0].step, tasks.map((t) => t.item)]);
        const quotes = await transport.quoteMany(tasks, signal);
        // Deliberately discard a completed reply. All work and bytes count.
        if (checks.length === 1) {
          if (loss === "batch") return null;
          if (loss === "item") quotes[0] = null;
        }
        return quotes;
      },
      report(t, signal) {
        signal.throwIfAborted();
        assert(stored.state[3][items.indexOf(t.item)][1]);
        assert(!reports.some((r) => r[1] === t.item));
        assert(Date.now() < t.before);
        lastMs = Math.round(performance.now() - start);
        firstMs ??= lastMs;
        reports.push([t.step, t.item, t.total]);
        return onReport?.(t, signal);
      },
    });
    if (retry && loss !== "none") {
      job.catch(() => {});
      while (Date.now() < state.validUntil) await delay(state.validUntil - Date.now());
      observe(current, Date.now());
    }
    await job;
    const elapsedMs = Math.round(performance.now() - start);
    const wire = transport.measure({ includeCancelled: true });
    const publicRequest = publicSocket.bytesRead,
      publicResponse = publicSocket.bytesWritten;
    const privateBytes = wire.reduce((n, x) => n + x.request + x.response, 0);
    assert.equal(wire.length, checks.length);
    return {
      batchSize,
      loss,
      retry,
      checks,
      reports,
      wire,
      cartCount: checks.reduce((n, x) => n + x[1].length, 0),
      publicRequest,
      publicResponse,
      privateBytes,
      total: privateBytes + publicRequest + publicResponse,
      timing: { firstMs, lastMs, elapsedMs },
    };
  } finally {
    controller.abort();
    if (transport) await transport.close();
    await channels.close();
  }
}
function recorded(n = 5) {
  const frames = require("../examples/rejoin/offers.json");
  const initial = structuredClone(frames[0].meter),
    current = structuredClone(frames[1].meter);
  const items = [],
    carts = new Map();
  assert(Number.isInteger(n) && n >= 1 && n <= 100);
  for (let i = 0; i < n; i++) {
    const item = n === 5 ? "A" + i : "S" + String(i).padStart(3, "0");
    items.push(item);
    const c = frames[1].carts["A" + (i % 5)];
    assert(
      c.status === "ready" &&
        c.currency === "KRW" &&
        c.decimals === 0 &&
        c.count === 1 &&
        !c.coupon_applied &&
        c.discount === 0 &&
        c.tax === 0,
    );
    carts.set(item, [item, String(c.total - c.shipping), String(c.total)]);
  }
  for (const panel of [initial, current]) {
    const rows = panel.products;
    panel.products = items.map((sku, i) => ({ ...rows[i % 5], id: 10 + i, sku }));
  }
  return { initial, current, items, read: async (skus) => skus.map((k) => carts.get(k)) };
}
async function main(args) {
  if (
    args[0] !== "--allow-local" ||
    !(args.length === 1 || (args.length === 2 && args[1] === "--json"))
  ) {
    console.error(
      "기록된 카트와 이 기기의 임시 포트만 사용합니다.\nnode tools/tray_demo.cjs --allow-local [--json]",
    );
    process.exitCode = 1;
    return;
  }
  const runs = [];
  for (const batchSize of [1, 5])
    runs.push(await trial({ ...recorded(), batchSize, approved: true }));
  assert.deepEqual(runs[0].reports, runs[1].reports);
  assert.equal(runs[0].reports.length, 5);
  if (args[1]) return console.log(JSON.stringify({ source: "recorded-carts", runs }));
  console.log("관심 상품 5개 · 각각 한 개만 구매할 때의 배송 포함 금액 · 기록된 카트 재생");
  for (const x of runs)
    console.log(
      "요청당 " +
        x.batchSize +
        "개 · 요청 " +
        x.wire.length +
        "회 · 단품 카트 " +
        x.cartCount +
        "개 · 카트 HTTP " +
        x.privateBytes +
        " B · 공지 포함 " +
        x.total +
        " B",
    );
  console.log(
    runs[0].reports.map(([, s, t]) => s + " " + Number(t).toLocaleString("ko-KR") + "원").join(" · "),
  );
  console.log("같은 결과를 확인했습니다. 주문이나 외부 전송은 없습니다.");
}
module.exports = { trial, recorded };
if (require.main === module)
  main(process.argv.slice(2)).catch(() => {
    console.error("실습을 완료하지 못했습니다. Node.js 24와 로컬 연결 허용을 확인하세요.");
    process.exitCode = 1;
  });
