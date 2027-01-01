"use strict";
// Local evidence selection for QueueOnce. No seller requests are made here.
const { execFile } = require("node:child_process");
const {
  closeSync,
  constants,
  fstatSync,
  openSync,
  readSync,
} = require("node:fs");
const { join, isAbsolute } = require("node:path");
const { isDeepStrictEqual: equal } = require("node:util");
const queue = require("./queueonce.cjs");

const issued = new WeakMap();
const limit = 65536;
const label = (x) =>
  typeof x === "string" && /^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/.test(x);
const hold = () => ({ state: "hold", reuse: [], verify: [], why: "invalid" });
function need(ok) {
  if (!ok) throw new Error("Invalid local offer evidence");
}
function evaluate(
  raw,
  { python = "/usr/bin/python3", timeoutMs = 3000, signal },
) {
  need(
    isAbsolute(python) &&
      Number.isSafeInteger(timeoutMs) &&
      timeoutMs >= 1 &&
      timeoutMs <= 86400000,
  );
  need(!signal?.aborted);
  return new Promise((accept, reject) => {
    const child = execFile(
      python,
      ["-I", "-B", "-S", join(__dirname, "change.py")],
      {
        env: {},
        encoding: "utf8",
        timeout: timeoutMs,
        signal,
        maxBuffer: limit,
        killSignal: "SIGKILL",
      },
      (error, out, stderr) => {
        if (error || stderr)
          return reject(new Error("Cannot read change decision"));
        try {
          accept(JSON.parse(out));
        } catch {
          reject(new Error("Invalid change response"));
        }
      },
    );
    child.stdin.on("error", () => {});
    child.stdin.end(raw);
  });
}
async function plan(input, options = {}) {
  try {
    const raw = JSON.stringify(input);
    need(Buffer.byteLength(raw) <= limit);
    const { base, head, watch } = JSON.parse(raw);
    const at = Date.now();
    const start = performance.now();
    const body = await evaluate(raw, options);
    need(!options.signal?.aborted && body.state === "ready");
    need(
      Array.isArray(watch) &&
        watch.length >= 1 &&
        watch.length <= 64 &&
        watch.every(label),
    );
    const { reuse, verify, why } = body;
    need(Array.isArray(reuse) && Array.isArray(verify));
    need(why === "matched" || (why === "fallback" && reuse.length === 0));
    need(equal([...watch].sort(), [...reuse, ...verify].sort()));
    const answer = Object.freeze({
      state: "ready",
      reuse: Object.freeze(reuse),
      verify: Object.freeze(verify),
      why,
    });
    // The decision never outlives the trusted head, even after local clock rollback.
    const budget = reuse.length ? Math.min(base.until, head.at + 3000) - at : 0;
    issued.set(answer, { base, head, at, expires: start + budget });
    return answer;
  } catch {
    return hold();
  }
}

// QueueOnce validates this registration on take and finish. Check the saved
// approval's receipt against the device itself before using an older quote.
function received(file, sku) {
  const fd = openSync(
    file,
    constants.O_RDONLY | constants.O_NOFOLLOW | constants.O_NONBLOCK,
  );
  try {
    const stat = fstatSync(fd);
    need(
      stat.isFile() && stat.nlink === 1 && stat.size > 0 && stat.size <= limit,
    );
    const buf = Buffer.alloc(stat.size + 1);
    need(readSync(fd, buf, 0, buf.length, 0) === stat.size);
    const doc = JSON.parse(
      buf.toString("utf8", 0, stat.size).replace(/^\uFEFF/, ""),
    );
    const row = doc.watches.find((r) => r.sku === sku);
    need(row?.state === "active" && Number.isSafeInteger(row.receivedAt));
    return row.receivedAt;
  } finally {
    closeSync(fd);
  }
}
function fresh(meta) {
  const now = Date.now();
  return (
    meta.at <= now &&
    meta.head.at <= now &&
    now < meta.head.at + 3000 &&
    now < meta.base.until &&
    performance.now() < meta.expires
  );
}
function snapshot(file, req, read) {
  try {
    const value = read({ ...req });
    if (!value || !label(value.guard) || !Object.hasOwn(value, "head"))
      return null;
    const { guard, head, approved = null } = value;
    return structuredClone({
      guard,
      head,
      approved,
      receivedAt: received(file, req.sku),
    });
  } catch {
    return null;
  }
}
function authorized(meta, req, view) {
  const { sku, event } = req;
  return (
    fresh(meta) &&
    equal(view.head, meta.head) &&
    equal(view.approved, {
      sku,
      event,
      guard: view.guard,
      receivedAt: view.receivedAt,
      base: meta.base,
    })
  );
}
async function present(runtime, file, db, item, decision, hooks, options = {}) {
  const meta = issued.get(decision);
  if (
    !meta ||
    (!decision.reuse.includes(item.sku) && !decision.verify.includes(item.sku))
  ) {
    return { state: "hold", display: "none", route: "none", liveCalls: 0 };
  }
  const { current, verify, onDisplay } = hooks;
  need([current, verify, onDisplay].every((fn) => typeof fn === "function"));
  let route = "none",
    liveCalls = 0,
    accepted,
    skipped = false;
  const check = async (req) => {
    const first = snapshot(file, req, current);
    if (!first) return "retry";
    if (decision.reuse.includes(req.sku) && authorized(meta, req, first)) {
      route = "reuse";
      accepted = first;
      return "accept";
    }
    route = "live";
    liveCalls++;
    const verdict = await verify(req);
    if (req.signal.aborted || !equal(first, snapshot(file, req, current)))
      return "retry";
    if (verdict === "accept") accepted = first;
    return verdict;
  };
  const show = (req) => {
    // A grant may already have been spent. Never send or retry after a late drift.
    skipped = true;
    const last = snapshot(file, req, current);
    if (
      !last ||
      !equal(accepted, last) ||
      (route === "reuse" && !authorized(meta, req, last)) ||
      req.signal.aborted ||
      Date.now() >= req.until
    )
      return;
    skipped = false;
    return onDisplay(req);
  };
  const result = await queue.present(
    runtime,
    file,
    db,
    item,
    check,
    show,
    options,
  );
  return {
    ...result,
    display: skipped ? "skipped" : result.display,
    route,
    liveCalls,
  };
}
module.exports = { plan, present };
