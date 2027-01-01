"use strict";
// Two local roles. Only a successful final commit can reach the display sink.
const { execFile } = require("node:child_process");
const { lstatSync } = require("node:fs");
const { join, resolve } = require("node:path");
const { setTimeout: delay } = require("node:timers/promises");
const bridge = require("./openclaw.cjs");

const timeout = new Error("Local operation timed out");
const hold = () => ({ state: "hold", items: [] });
const label = (value) =>
  typeof value === "string" && /^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/.test(value);
const inRange = (x, lo, hi) => Number.isSafeInteger(x) && x >= lo && x <= hi;
const timestamp = (value) => inRange(value, 1, 253402300799999);
function need(ok) {
  if (!ok) throw new Error("Invalid local queue request");
}
// The MCP response contains just the SKU. Also guard the short interval between
// finish and display against replacement by a different, already-due revision.
function mark(file) {
  const meta = lstatSync(file, { bigint: true });
  need(meta.isFile() && meta.nlink === 1n);
  return [meta.dev, meta.ino, meta.size, meta.mtimeNs, meta.ctimeNs].join("/");
}
function keyOf(value, initial = false) {
  need(value && label(value.sku) && label(value.event));
  need(Object.keys(value).length === (initial ? 3 : 2));
  if (initial) need(timestamp(value.receivedAt));
  return { sku: value.sku, event: value.event };
}
function settings(file, db, options) {
  const { ttlMs = 2000, waitMs = 400, timeoutMs = 8000, signal } = options;
  need(
    inRange(ttlMs, 50, 60000) &&
      inRange(waitMs, 50, 60000) &&
      inRange(timeoutMs, 1, 86400000),
  );
  need(signal === undefined || signal instanceof AbortSignal);
  need(
    typeof db === "string" && db.length > 0 && resolve(file) !== resolve(db),
  );
  const { command } = bridge.server(file, options);
  return {
    command,
    file: resolve(file),
    db: resolve(db),
    ttlMs,
    waitMs,
    timeoutMs,
    signal,
  };
}
async function bounded(ms, signal, work) {
  if (ms <= 0 || signal?.aborted) throw timeout;
  const controller = new AbortController();
  const aborted = new Promise((_, reject) => {
    controller.signal.addEventListener("abort", () => reject(timeout), {
      once: true,
    });
  });
  const stop = () => controller.abort();
  const until = performance.now() + ms;
  const timer = setTimeout(stop, Math.ceil(ms));
  signal?.addEventListener("abort", stop, { once: true });
  try {
    const value = await Promise.race([aborted, work(controller.signal)]);
    if (performance.now() >= until) throw timeout;
    return value;
  } finally {
    clearTimeout(timer);
    signal?.removeEventListener("abort", stop);
  }
}
function request(cfg, input, signal) {
  return new Promise((accept, reject) => {
    const child = execFile(
      cfg.command,
      ["-I", "-B", "-S", join(__dirname, "dispatch.py"), cfg.db, cfg.file],
      {
        env: {},
        encoding: "utf8",
        maxBuffer: 65536,
        signal,
        killSignal: "SIGKILL",
      },
      (error, out, stderr) => {
        if (error || stderr) return reject(new Error("Queue unavailable"));
        try {
          accept(JSON.parse(out));
        } catch {
          reject(new Error("Invalid queue reply"));
        }
      },
    );
    child.stdin.on("error", () => {});
    child.stdin.end(JSON.stringify(input) + "\n");
  });
}
async function pending(file, db, options = {}) {
  const cfg = settings(file, db, options);
  try {
    const body = await bounded(cfg.timeoutMs, cfg.signal, (s) =>
      request(cfg, { op: "list" }, s),
    );
    need(
      body.state === "ready" &&
        Array.isArray(body.items) &&
        body.items.length <= 128,
    );
    const items = body.items.map((item) => keyOf(item));
    need(
      new Set(items.map((item) => item.sku.toLowerCase())).size ===
        items.length,
    );
    return { state: "ready", items };
  } catch {
    return hold();
  }
}

async function perform(
  runtime,
  file,
  db,
  item,
  verify,
  display,
  options,
  initial,
) {
  const cfg = settings(file, db, options);
  const { signal, ttlMs, waitMs, timeoutMs } = cfg;
  const key = keyOf(item, initial);
  const receivedAt = item.receivedAt;
  need(
    typeof verify === "function" && (initial || typeof display === "function"),
  );
  const stop = performance.now() + timeoutMs;
  const remaining = () => stop - performance.now();
  const ask = (input) =>
    bounded(remaining(), signal, (s) => request(cfg, input, s));
  const report = { ...key, claims: 0, waits: 0, checks: 0, display: "none" };
  const result = (state) => ({ ...report, state });
  const available = async (ms) => {
    const body = await bounded(ms, signal, () =>
      bridge.readNow(runtime, options),
    );
    if (body.state !== "ready") return "hold";
    return body.items.some((i) => i.sku === key.sku) ? "ready" : "stale";
  };
  try {
    for (;;) {
      const current = await available(remaining());
      if (current !== "ready") return result(current);
      report.claims++;
      const claim = await ask(
        initial
          ? { ...key, op: "claim", ttl: ttlMs, receivedAt }
          : { ...key, op: "take", ttl: ttlMs },
      );
      if (["done", "hold", "stale"].includes(claim.state))
        return result(claim.state);
      const { until } = claim;
      need(timestamp(until));
      if (claim.state === "wait") {
        report.waits++;
        const pause = Math.max(1, Math.min(waitMs, until - Date.now() + 1));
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
      const budget = () => Math.min(remaining(), until - Date.now());
      if (budget() <= 0) return result("stale");
      report.checks++;
      const verdict = await bounded(budget(), signal, (s) =>
        verify({ ...key, until, signal: s }),
      );
      need(["accept", "reject", "retry"].includes(verdict));
      if (budget() <= 0) return result("stale");
      const before = !initial && verdict === "accept" ? mark(cfg.file) : null;
      const reply = await ask({
        ...key,
        op: initial ? "resolve" : "finish",
        token: claim.token,
        verdict,
      });
      const expected = {
        accept: initial ? "queued" : "won",
        reject: "rejected",
        retry: "retry",
      }[verdict];
      need([expected, "hold", "stale"].includes(reply.state));
      if (reply.state !== "won") return result(reply.state);
      // A consumed grant cannot be replayed even if the resource or display fails.
      report.display = "skipped";
      try {
        if (
          (await available(budget())) === "ready" &&
          before === mark(cfg.file) &&
          budget() > 0
        ) {
          await bounded(budget(), signal, (s) => {
            report.display = "unconfirmed";
            return display({ ...key, until, signal: s });
          });
          report.display = "returned";
        }
      } catch {
        // Preserve the committed state and the point reached by the local sink.
      }
      return result("won");
    }
  } catch (error) {
    if (signal?.aborted) return result("cancelled");
    return result(error === timeout ? "timeout" : "hold");
  }
}
function stage(runtime, file, db, item, verify, options = {}) {
  return perform(runtime, file, db, item, verify, undefined, options, true);
}
function present(runtime, file, db, item, verify, onDisplay, options = {}) {
  return perform(runtime, file, db, item, verify, onDisplay, options, false);
}
async function listen(runtime, file, db, options = {}) {
  const { signal, timeoutMs } = settings(file, db, options);
  const { eventFor, verify, onResult } = options;
  need(
    typeof eventFor === "function" &&
      typeof verify === "function" &&
      typeof onResult === "function",
  );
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
      for (const { sku } of body.items) {
        if (signal?.aborted) break;
        let item;
        try {
          const { event, receivedAt } = eventFor(sku);
          item = { sku, event, receivedAt };
          keyOf(item, true);
        } catch {
          await deliver({ sku, state: "hold" });
          continue;
        }
        const outcome = await stage(runtime, file, db, item, verify, options);
        if (!signal?.aborted) await deliver(outcome);
      }
    },
    options,
  );
}
module.exports = {
  server: bridge.server,
  uri: bridge.uri,
  listen,
  stage,
  pending,
  present,
};
