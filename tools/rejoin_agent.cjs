"use strict";
// Trusted same-machine pilot. The caller owns one private checkpoint per watch.
const { setTimeout: delay } = require("node:timers/promises");
const { watch } = require("./frontier_agent.cjs");
const check = (ok) => {
  if (!ok) throw Error("로컬 연결 승인, 포트, 관측 형식과 기한을 확인하세요.");
};

// The local writer uses ASCII, LF, one data line, and no event identifiers.
// An interrupted final frame never reaches the watch.
async function* packets(body, signal) {
  const reader = body.getReader();
  let open = false,
    buffer = "";
  try {
    for (;;) {
      const chunk = await reader.read().catch(() => ({ done: true }));
      signal.throwIfAborted();
      if (chunk.done) return;
      buffer += Buffer.from(chunk.value).toString("latin1");
      let end;
      while ((end = buffer.indexOf("\n\n")) !== -1) {
        const frame = buffer.slice(0, end);
        buffer = buffer.slice(end + 2);
        if (!open) {
          check(frame === "retry: 1000\n: open");
          open = true;
        } else if (frame === "event: stop\ndata: stopped") {
          yield null;
          return;
        } else if (frame !== ": keepalive") {
          check(frame.length <= 16390 && /^data: [ -~]+$/.test(frame));
          yield frame.slice(6);
        }
      }
      check(buffer.length <= 16391);
    }
  } finally {
    reader.releaseLock();
  }
}

// Stop waiting even if a host callback fails to honor the signal. The host
// itself must cancel any outstanding side effects and serialize its writes.
async function call(fn, value, signal) {
  signal.throwIfAborted();
  const stop = Promise.withResolvers();
  const abort = () => stop.reject(signal.reason);
  signal.addEventListener("abort", abort, { once: true });
  try {
    const answer = await Promise.race([
      stop.promise,
      Promise.resolve().then(() => {
        signal.throwIfAborted();
        return fn(value, signal);
      }),
    ]);
    signal.throwIfAborted();
    return answer;
  } finally {
    signal.removeEventListener("abort", abort);
  }
}

async function run({ port, config, saved, signal, timeoutMs = 60000, retries = 2, quote, save }) {
  check(
    config?.approved === true &&
      config.format === "meter-1" &&
      Number.isInteger(port) &&
      port >= 1024 &&
      port <= 65535 &&
      Number.isInteger(timeoutMs) &&
      timeoutMs > 0 &&
      timeoutMs <= 86400000 &&
      Number.isInteger(retries) &&
      retries >= 0 &&
      retries <= 5 &&
      signal instanceof AbortSignal &&
      typeof quote === "function" &&
      typeof save === "function",
  );
  check(
    process.env.NODE_USE_ENV_PROXY !== "1" &&
      !process.execArgv.some((arg) => /^--use[-_]env[-_]proxy/.test(arg)) &&
      !/--use[-_]env[-_]proxy/.test(process.env.NODE_OPTIONS ?? ""),
  );
  const agent = watch(config, saved),
    reserve = config.reserve;
  signal.throwIfAborted();
  const start = Date.now(),
    until = Math.min(config.until, start + timeoutMs);
  if (agent.checkpoint().state[3] || until <= start) return null;
  check(start >= config.registeredAt);
  const bound = AbortSignal.any([signal, AbortSignal.timeout(until - start)]);
  const persist = () => call(save, agent.checkpoint(), bound);
  const close = async () => {
    agent.stop();
    await persist();
    return null;
  };
  const url = "http://127.0.0.1:" + port + "/offers";
  for (let attempt = 0; attempt <= retries; attempt++) {
    if (attempt) await delay(1000, undefined, { signal: bound });
    bound.throwIfAborted();
    check(Date.now() < until);
    const connection = new AbortController();
    try {
      const response = await fetch(url, {
        signal: AbortSignal.any([bound, connection.signal]),
        redirect: "manual",
        credentials: "omit",
        cache: "no-store",
        headers: { Accept: "text/event-stream", "Accept-Encoding": "identity" },
      }).catch(() => null);
      bound.throwIfAborted();
      if (!response) continue;
      if (response.status === 204) return await close();
      check(
        response.status === 200 &&
          response.url === url &&
          response.body &&
          !response.headers.has("content-encoding") &&
          response.headers.get("content-type") === "text/event-stream; charset=utf-8",
      );
      for await (const text of packets(response.body, bound)) {
        bound.throwIfAborted();
        if (text === null) return await close();
        const [, , , step, observedAt, validUntil] = JSON.parse(text);
        const { state, task } = agent.observe(text, { step, observedAt, validUntil }, Date.now());
        if (state === "old") continue;
        await persist();
        if (state === "closed") return null;
        if (!task) continue;
        const remaining = Math.min(until, task.before) - Date.now();
        if (remaining <= reserve) continue;
        const cart = AbortSignal.any([bound, AbortSignal.timeout(remaining)]);
        const answer = await call(quote, task, cart);
        const now = Date.now();
        if (now < until && agent.accepts(task, answer, now)) {
          await persist();
          return Date.now() < Math.min(until, task.before) ? task : null;
        }
      }
    } finally {
      connection.abort();
    }
  }
  throw Error("로컬 연결이 끊겨 재접속 한도를 소진했습니다.");
}
module.exports = { run, packets, call };
