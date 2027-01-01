"use strict";
// Local verification only. Never expose owner tokens or use a check to submit an order.
const { execFile } = require("node:child_process");
const { join, resolve } = require("node:path");
const { setTimeout: delay } = require("node:timers/promises");
const bridge = require("./openclaw.cjs");
const label = /^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/;
function need(ok) {
  if (!ok) throw new Error("Invalid local verification request");
}
function valid(value) {
  return typeof value === "string" && label.test(value);
}
function between(value, low, high) {
  return Number.isSafeInteger(value) && value >= low && value <= high;
}
function version(value) {
  need(
    value &&
      valid(value.event) &&
      between(value.receivedAt, 1, 253402300799999),
  );
  return { event: value.event, receivedAt: value.receivedAt };
}
function validate(options) {
  const { ttlMs = 2000, timeoutMs = 8000, waitMs = 500, signal } = options;
  need(
    between(ttlMs, 50, 60000) &&
      between(timeoutMs, 1, 86400000) &&
      between(waitMs, 50, 60000),
  );
  need(signal === undefined || signal instanceof AbortSignal);
  return { ttlMs, timeoutMs, waitMs, signal };
}

const timeout = new Error("Local verification timed out");
async function bounded(ms, signal, work) {
  if (ms <= 0 || signal?.aborted) throw timeout;
  const controller = new AbortController();
  const aborted = new Promise((_, reject) => {
    controller.signal.addEventListener("abort", () => reject(timeout), {
      once: true,
    });
  });
  const stop = () => controller.abort();
  signal?.addEventListener("abort", stop, { once: true });
  const timer = setTimeout(stop, Math.ceil(ms));
  try {
    const until = performance.now() + ms;
    const result = await Promise.race([aborted, work(controller.signal)]);
    if (performance.now() >= until) throw timeout;
    return result;
  } finally {
    signal?.removeEventListener("abort", stop);
    clearTimeout(timer);
  }
}
function request(command, file, db, input, signal) {
  return new Promise((accept, reject) => {
    const child = execFile(
      command,
      ["-I", "-B", "-S", join(__dirname, "share.py"), db, file],
      {
        env: {},
        encoding: "utf8",
        maxBuffer: 8192,
        signal,
        killSignal: "SIGKILL",
      },
      (err, out, stderr) => {
        if (err || stderr)
          return reject(new Error("Local verification unavailable"));
        try {
          accept(JSON.parse(out));
        } catch {
          reject(new Error("Invalid local verification response"));
        }
      },
    );
    child.stdin.on("error", () => {});
    child.stdin.end(JSON.stringify(input) + "\n");
  });
}
async function check(runtime, file, db, sku, event, verify, options = {}) {
  const { ttlMs, timeoutMs, waitMs, signal } = validate(options);
  const { receivedAt } = version({ event, receivedAt: options.receivedAt });
  need(valid(sku) && typeof verify === "function");
  const config = bridge.server(file, options);
  file = resolve(file);
  db = resolve(db);
  need(file !== db);
  const stop = performance.now() + timeoutMs;
  const remaining = () => stop - performance.now();
  const key = { sku, event };
  const report = { ...key, claims: 0, waits: 0, checks: 0 };
  const finish = (state) => ({ ...report, state });
  const current = () => {
    if (!options.eventFor) return true;
    const meta = options.eventFor(sku);
    return meta?.event === event && meta.receivedAt === receivedAt;
  };
  const ask = (input) =>
    bounded(remaining(), signal, (s) =>
      request(config.command, file, db, input, s),
    );
  try {
    for (;;) {
      if (!current()) return finish("stale");
      const body = await bounded(remaining(), signal, () =>
        bridge.readNow(runtime, options),
      );
      if (body.state !== "ready") return finish("hold");
      if (!body.items.some((item) => item.sku === sku)) return finish("stale");
      report.claims++;
      const claim = await ask({ ...key, op: "claim", ttl: ttlMs, receivedAt });
      if (claim.state === "hold" || claim.state === "done")
        return finish(claim.state);
      if (claim.state === "stale") return finish("stale");
      need(between(claim.until, 1, 253402300799999));
      if (claim.state === "wait") {
        report.waits++;
        const pause = Math.max(
          1,
          Math.min(waitMs, claim.until - Date.now() + 1),
        );
        await bounded(remaining(), signal, (s) =>
          delay(pause, null, { signal: s }),
        );
        continue;
      }
      need(
        claim.state === "owner" &&
          typeof claim.token === "string" &&
          /^[0-9a-f]{32}$/.test(claim.token),
      );
      if (!current() || Date.now() >= claim.until) return finish("stale");
      report.checks++;
      const verdict = await bounded(
        Math.min(remaining(), claim.until - Date.now()),
        signal,
        (s) => verify({ ...key, until: claim.until, signal: s }),
      );
      need(["accept", "reject", "retry"].includes(verdict));
      if (!current() || Date.now() >= claim.until) return finish("stale");
      const result = await ask({
        ...key,
        op: "resolve",
        token: claim.token,
        verdict,
      });
      need(
        [
          "hold",
          "stale",
          { accept: "won", reject: "rejected", retry: "retry" }[verdict],
        ].includes(result.state),
      );
      return finish(result.state);
    }
  } catch (error) {
    if (signal?.aborted) return finish("cancelled");
    return finish(error === timeout ? "timeout" : "hold");
  }
}

async function listen(runtime, file, db, options = {}) {
  const { eventFor, verify, onResult, concurrency = 2 } = options;
  const { timeoutMs, signal } = validate(options);
  need(
    typeof eventFor === "function" &&
      typeof verify === "function" &&
      typeof onResult === "function",
  );
  need(between(concurrency, 1, 8));
  const guarded = {
    readResource: (...args) =>
      bounded(timeoutMs, signal, () => runtime.readResource(...args)),
  };
  const deliver = async (result) => {
    try {
      await bounded(timeoutMs, signal, (s) => onResult(result, s));
    } catch (error) {
      if (!signal?.aborted) throw error;
    }
  };
  return bridge.listen(
    guarded,
    file,
    async (body) => {
      if (body.state !== "ready") return deliver({ state: "hold" });
      let next = 0;
      async function worker() {
        while (next < body.items.length && !signal?.aborted) {
          const { sku } = body.items[next++];
          let meta;
          try {
            meta = version(eventFor(sku));
          } catch {
            await deliver({ sku, state: "hold" });
            continue;
          }
          const result = await check(
            runtime,
            file,
            db,
            sku,
            meta.event,
            verify,
            { ...options, receivedAt: meta.receivedAt },
          );
          if (!signal?.aborted) await deliver(result);
        }
      }
      await Promise.all(
        Array.from(
          { length: Math.min(concurrency, body.items.length) },
          worker,
        ),
      );
    },
    options,
  );
}
module.exports = { server: bridge.server, uri: bridge.uri, listen, check };
