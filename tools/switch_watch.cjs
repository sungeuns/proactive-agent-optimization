"use strict";
// Public loopback pilot, with no personalized path. Single process, single
// edition. Reconnects receive the latest entire document while it is valid.
const http = require("node:http");
const { once } = require("node:events");
const fs = require("node:fs"),
  path = require("node:path");
const { execFile } = require("node:child_process");
const { promisify } = require("node:util");
const { setTimeout: delay } = require("node:timers/promises");
const { publisher, parse } = require("./switch.cjs");
const { packets } = require("./rejoin_agent.cjs");
const ok = (v) => {
  if (!v) throw Error("한시적 실습의 승인, 포트, 상품 목록, 매장과 기한을 확인하세요.");
};
const formats = ["html", "json", "price"];
const validPort = (p) => Number.isInteger(p) && p >= 1024 && p <= 65535;
const num = (s) =>
  typeof s === "string" && /^[1-9][0-9]{0,15}$/.test(s) && Number.isSafeInteger(Number(s));
async function collect(site, ids, signal) {
  ok(
    Array.isArray(ids) &&
      ids.length >= 1 &&
      ids.length <= 100 &&
      ids.every((id, i) => Number.isSafeInteger(id) && id > (ids[i - 1] ?? 0)),
  );
  const cwd = path.resolve(site);
  ok(fs.realpathSync(cwd) === cwd && fs.statSync(cwd).isDirectory());
  const { stdout } = await promisify(execFile)(
    "wp",
    ["--skip-packages", "eval-file", path.join(__dirname, "switch.php"), ids.join(",")],
    { cwd, signal, timeout: 30000, maxBuffer: 65536, encoding: "buffer" },
  );
  return parse(new TextDecoder("utf-8", { fatal: true }).decode(stdout));
}
async function open({ scope, port = 0, approved, end }) {
  const source = publisher({ scope, approved, end });
  ok((port === 0 || validPort(port)) && end > Date.now() && end - Date.now() <= 86400000);
  let current = null,
    host,
    stopped = false,
    lastScan = 0;
  const viewers = new Map();
  function push(res, body) {
    if (!res.write(body)) {
      viewers.delete(res);
      res.destroy();
    }
  }
  const server = http.createServer((req, res) => {
    const format = req.url.slice(1);
    if (
      stopped ||
      Date.now() >= end ||
      req.method !== "GET" ||
      req.headers.host !== host ||
      req.headers.cookie ||
      req.headers.authorization ||
      req.headers.origin ||
      !formats.includes(format) ||
      viewers.size >= 128
    ) {
      res.writeHead(404);
      res.end();
      return;
    }
    res.writeHead(200, {
      "Content-Type": "text/event-stream; charset=utf-8",
      "Cache-Control": "no-store, no-transform",
      "X-Content-Type-Options": "nosniff",
    });
    viewers.set(res, format);
    res.once("close", () => viewers.delete(res));
    push(res, "retry: 1000\n: open\n\n");
    if (current) push(res, "data: " + current.docs[format] + "\n\n");
  });
  server.listen(port, "127.0.0.1");
  await once(server, "listening");
  const actual = server.address().port;
  host = "127.0.0.1:" + actual;
  function publish(snapshot, at) {
    const now = Date.now();
    ok(!stopped && at <= now && now < end && at >= lastScan);
    const next = source.scan(snapshot, at);
    lastScan = at;
    if (!next) return null;
    ok(Date.now() < end);
    current = next;
    for (const [res, key] of viewers) push(res, "data: " + next.docs[key] + "\n\n");
    return structuredClone(next);
  }
  let closing;
  function close() {
    if (closing) return closing;
    stopped = true;
    clearTimeout(timer);
    for (const res of viewers.keys()) res.end("event: stop\ndata: stopped\n\n");
    viewers.clear();
    current = null;
    closing = new Promise((resolve) => server.close(() => resolve()));
    server.closeIdleConnections();
    return closing;
  }
  const timer = setTimeout(close, Math.max(0, end - Date.now()));
  return Object.freeze({ publish, close, port: actual, count: () => viewers.size });
}
async function* read(port, format, signal) {
  ok(validPort(port) && formats.includes(format) && signal instanceof AbortSignal);
  const controller = new AbortController(),
    both = AbortSignal.any([controller.signal, signal]);
  try {
    const res = await fetch("http://127.0.0.1:" + port + "/" + format, {
      signal: both,
      credentials: "omit",
      redirect: "error",
      cache: "no-store",
    });
    ok(
      res.status === 200 && res.headers.get("content-type") === "text/event-stream; charset=utf-8",
    );
    for await (const frame of packets(res.body, both)) {
      if (frame === null) return;
      yield frame;
    }
    throw Error("정상 종료 전에 연결이 끊겼습니다.");
  } finally {
    controller.abort();
  }
}
function settings(args) {
  const [site, list, store, edition, until, pause, port, approval] = args;
  ok(
    args.length === 8 &&
      site &&
      approval === "--approve-local" &&
      [until, pause, port].every(num) &&
      validPort(Number(port)) &&
      Number(pause) >= 250 &&
      Number(pause) <= 60000,
  );
  const strings = list.split(",");
  ok(
    strings.length <= 100 &&
      strings.every((s, i) => num(s) && Number(s) > Number(strings[i - 1] ?? 0)),
  );
  const scope = { store, edition, country: "KR", currency: "KRW" },
    end = Number(until);
  publisher({ scope, end, approved: true });
  return {
    site,
    ids: strings.map(Number),
    scope,
    end,
    port: Number(port),
    interval: Number(pause),
    approved: true,
  };
}
async function run(args) {
  const config = settings(args);
  const { site, ids, end, interval } = config;
  const service = await open(config);
  const ctrl = new AbortController();
  const stop = () => ctrl.abort();
  process.once("SIGINT", stop);
  process.once("SIGTERM", stop);
  try {
    console.log("공개 실습 포트", service.port, "· 이 컴퓨터에서만 읽을 수 있습니다.");
    while (!ctrl.signal.aborted && Date.now() < end) {
      const at = Date.now();
      if (at >= end) break;
      const snapshot = await collect(site, ids, ctrl.signal);
      if (Date.now() >= end || ctrl.signal.aborted) break;
      const doc = service.publish(snapshot, at);
      if (doc) console.log("새 공지", doc.step);
      await delay(Math.max(0, Math.min(interval, end - Date.now())), null, { signal: ctrl.signal });
    }
  } catch (err) {
    if (!ctrl.signal.aborted) throw err;
  } finally {
    process.off("SIGINT", stop);
    process.off("SIGTERM", stop);
    await service.close();
  }
}
module.exports = { collect, open, read, settings };
if (require.main === module)
  run(process.argv.slice(2)).catch(() => {
    console.error("발행 중지 · 승인과 지원 조건은 pilot/switch.ko.md에서 확인하세요.");
    process.exitCode = 1;
  });
