"use strict";
// One private agent. The public feed and cart transport use loopback only.
const { setTimeout: wait } = require("node:timers/promises");
const { gzipSync } = require("node:zlib");
const assert = require("node:assert/strict");
const { feed, serve } = require("./rejoin_serve.cjs");
const { open } = require("./tray.cjs");
const { run } = require("./refill_agent.cjs");
const { group } = require("./refill.cjs");
const { select, view } = require("./rejoin.cjs");
const M = require("./meter.cjs");
const { encode, decode } = require("./fold.cjs");
const scope = { store: "shop", country: "KR", currency: "KRW", edition: "winter" };
async function until(t) {
  while (Date.now() < t) await wait(t - Date.now());
}
function offer(initial, current, start, duration, registeredAt) {
  const pairs = initial.products.map(({ id, sku }) => [id, sku]);
  let s = M.start({ scope, depth: 2, approved: true, pairs, duration });
  s = M.observe(s, initial, registeredAt).state;
  s = M.observe(s, current, start).state;
  return view(s, current);
}
async function trial({
  approved,
  initial,
  current,
  items,
  read,
  publication,
  fold,
  registeredAt,
  start,
  duration,
  latency = () => 0,
  host = 0,
  deliver = () => {},
  cap = 25,
  shipping = false,
  maxShipping,
  reportSize,
  intercept,
  reviseBefore,
  expectedFailure,
}) {
  assert(approved === true && typeof fold === "boolean" && Number.isInteger(host) && host >= 0);
  const source = feed({ publication });
  let socket;
  const attach = source.attach;
  source.attach = (res, twice) => {
    assert(!socket && !twice);
    socket = res.socket;
    attach(intercept ? intercept(res) : res, twice);
  };
  const endpoint = await serve({ source, approved, port: 0 });
  const controller = new AbortController();
  let transport, timer, job;
  try {
    transport = await open({ scope, items, approved, read, shipping });
    let observed = offer(initial, current, start, duration, registeredAt);
    let raw = select(null, observed),
      body = publication === "json" ? raw : encode(raw, publication);
    if (publication !== "json") assert.equal(decode(body, publication), raw);
    let bytes = body.length,
      gzip = gzipSync(body).length,
      lag = latency(bytes, gzip);
    assert(Number.isSafeInteger(lag) && lag >= 0 && lag < duration);
    const before = start + duration;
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
      maxChecks: 1,
      ...(maxShipping === undefined ? {} : { maxShipping }),
      until: before + 2000,
    }));
    const saves = [],
      calls = [],
      checks = [];
    let stored;
    const ms = () => Date.now() - start;
    async function handoff(tasks, signal) {
      signal.throwIfAborted();
      const row = { at: ms(), items: tasks.map((x) => x.item) };
      for (const t of tasks)
        assert(stored.state[3][items.indexOf(t.item)][1] && t.before === before);
      calls.push(row);
      if (host)
        await wait(host, undefined, { signal }).catch((e) => {
          signal.throwIfAborted();
          throw e;
        });
      signal.throwIfAborted();
      if (Date.now() >= before) return;
      row.ready = ms();
      await deliver(tasks, signal);
    }
    job = run({
      port: Number(new URL(endpoint.url).port),
      grants,
      publication,
      signal: controller.signal,
      retries: 0,
      quoteMany(tasks, signal) {
        for (const t of tasks) assert.equal(stored.state[3][items.indexOf(t.item)][0], 1);
        checks.push({ at: ms(), items: tasks.map((x) => x.item) });
        return transport.quoteMany(tasks, signal);
      },
      batchSize: cap,
      reportSize,
      save(cp) {
        stored = structuredClone(cp);
        saves.push([ms(), cp.state[3].filter((r) => r[1]).length]);
      },
      ...(fold ? { reportMany: handoff } : { report: (t, s) => handoff([t], s) }),
    });
    job.catch(() => {});
    // Subscribe before publication and stop even a reader that missed its only packet.
    timer = setTimeout(() => source.stop(), Math.max(1, before - Date.now() + 120));
    if (reviseBefore) {
      assert(shipping && publication === "json" && lag === 0);
      const refreshed = await reviseBefore(current);
      observed = offer(initial, refreshed, start, duration, registeredAt);
      raw = select(null, observed);
      bytes = raw.length;
      gzip = gzipSync(raw).length;
    }
    await until(start + lag);
    assert(socket);
    const sent = ms();
    if (sent < duration) assert.equal(source.publish(observed), raw);
    let interrupted = false;
    try {
      await job;
    } catch (error) {
      if (!expectedFailure || error !== expectedFailure) throw error;
      interrupted = true;
    }
    assert.equal(interrupted, Boolean(expectedFailure));
    const restored = group(grants, stored);
    assert(restored.done());
    if (interrupted) {
      assert.deepEqual(restored.observe(raw, Date.now()), []);
      assert(stored.state[3].every(([used]) => used === 1));
    }
    const wire = transport.measure({ includeCancelled: true });
    return {
      publication,
      fold,
      bytes,
      gzip,
      lag,
      sent,
      ...(interrupted ? { restoredDone: true } : {}),
      publicHttp: socket.bytesRead + socket.bytesWritten,
      wire,
      saves,
      checks,
      calls,
    };
  } finally {
    clearTimeout(timer);
    controller.abort();
    await job?.catch(() => {});
    if (transport) await transport.close();
    await endpoint.close();
  }
}
async function main(args) {
  if (
    args[0] !== "--allow-local" ||
    !(
      args.length === 1 ||
      (args.length === 3 && args[1] === "--miss" && /^(?:[1-9]|1[0-9]|2[0-5])$/.test(args[2]))
    )
  )
    throw Error("node tools/fold_demo.cjs --allow-local [--miss 1..25]");
  const sample = require("./tray_demo.cjs").recorded(25);
  console.log("기록된 단품 카트 5종을 25개로 반복 · 외부 전송 및 주문 없음");
  if (args.length === 3) {
    console.log("호스트가 첫 보고를 버렸습니다. 이후 보고는 정상 처리합니다.");
    for (const reportSize of new Set([1, Number(args[2]), 25])) {
      const shown = [];
      let first = true;
      const start = Date.now() + 150;
      const r = await trial({
        ...sample,
        publication: "json",
        approved: true,
        fold: true,
        reportSize,
        registeredAt: start - 5000,
        start,
        duration: 3000,
        deliver(ts) {
          if (first) {
            first = false;
            return;
          }
          shown.push(...ts.map((t) => t.item));
        },
      });
      assert.deepEqual(shown, sample.items.slice(reportSize));
      console.log(
        [
          "한 번에 " + reportSize + "개",
          "카트 요청 " + r.checks.length + "회",
          "호스트 호출 " + r.calls.length + "회",
          "수신 " + shown.length + "/25개",
        ].join(" · "),
      );
    }
    return;
  }
  for (const publication of ["table", "plain", "json"])
    for (const fold of [false, true]) {
      const shown = [],
        start = Date.now() + 150;
      const r = await trial({
        ...sample,
        publication,
        fold,
        approved: true,
        registeredAt: start - 5000,
        start,
        duration: 3000,
        deliver(ts) {
          shown.push(...ts.map((t) => t.item));
        },
      });
      assert.deepEqual(shown, sample.items);
      console.log(
        [
          publication === "table" ? "HTML 표" : publication === "plain" ? "간결한 HTML" : "JSON",
          r.bytes + " B",
          fold ? "일괄" : "개별",
          "확인 " + shown.length + "개",
          "저장 " + r.saves.length + "회",
          "호스트 호출 " + r.calls.length + "회",
        ].join(" · "),
      );
    }
}
module.exports = { trial, offer, until };
if (require.main === module)
  main(process.argv.slice(2)).catch((e) => {
    console.error(e.message);
    process.exitCode = 1;
  });
