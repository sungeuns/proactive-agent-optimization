"use strict";
// Share only unfinished public reads. All authorization and pricing stay local.
const { isDeepStrictEqual: equal } = require("node:util");
const { AsyncLocalStorage } = require("node:async_hooks");
const queue = require("./queueonce.cjs");
const sources = new WeakMap();
const validLabel = (x) =>
  typeof x === "string" && /^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/.test(x);
const integer = (n, lo, hi) => Number.isSafeInteger(n) && n >= lo && n <= hi;
function need(ok) {
  if (!ok) throw new Error("Public quote unavailable");
}
function fields(obj, keys) {
  need(
    obj &&
      typeof obj === "object" &&
      !Array.isArray(obj) &&
      equal(Object.keys(obj).sort(), keys),
  );
}
function fresh(head) {
  const now = Date.now();
  return head.at <= now && now < head.at + 3000;
}
function publicRequest(head, skus) {
  fields(head, ["at", "scope", "seq", "zone"]);
  const { scope, zone, seq, at } = head;
  need(
    validLabel(scope) &&
      validLabel(zone) &&
      integer(seq, 1, Number.MAX_SAFE_INTEGER) &&
      integer(at, 1, 253402300799999) &&
      fresh(head),
  );
  need(
    Array.isArray(skus) &&
      integer(skus.length, 1, 64) &&
      skus.every(validLabel),
  );
  need(new Set(skus.map((k) => k.toLowerCase())).size === skus.length);
  return { head: Object.freeze({ scope, zone, seq, at }), skus: [...skus] };
}
function board(data, head, skus) {
  fields(data, ["head", "items"]);
  need(equal(data.head, head) && fresh(head));
  need(Array.isArray(data.items) && data.items.length === skus.length);
  const rows = new Map();
  for (const [i, item] of data.items.entries()) {
    fields(item, ["fee", "held", "promo", "shipping", "sku", "stock", "unit"]);
    const { sku, unit, shipping, fee, stock, held, promo } = item;
    need(
      sku === skus[i] &&
        integer(unit, 1, 999999999) &&
        integer(shipping, 0, 999999999) &&
        integer(fee, 0, 999999999),
    );
    need(
      integer(stock, 0, 9999) &&
        integer(held, 0, stock) &&
        typeof promo === "boolean",
    );
    rows.set(
      sku,
      Object.freeze({ sku, unit, shipping, fee, stock, held, promo }),
    );
  }
  return rows;
}
function create(load, { timeoutMs = 1500, maxPending = 32 } = {}) {
  need(
    typeof load === "function" &&
      integer(timeoutMs, 1, 3000) &&
      integer(maxPending, 1, 256),
  );
  const handle = Object.freeze({});
  // Create once at account-free startup. A loader started in the first
  // subscriber's async context could otherwise inherit that subscriber's login.
  const runPublic = AsyncLocalStorage.snapshot();
  sources.set(handle, {
    load,
    timeoutMs,
    maxPending,
    running: new Map(),
    runPublic,
  });
  return handle;
}
function begin(source, key, { head, skus }) {
  const { running, maxPending, load, timeoutMs } = source;
  need(running.size < maxPending);
  const controller = new AbortController();
  const slot = { controller, users: 0 };
  running.set(key, slot);
  const ms = Math.min(timeoutMs, head.at + 3000 - Date.now());
  const end = performance.now() + ms;
  const stop = new Promise((_, reject) => {
    controller.signal.addEventListener(
      "abort",
      () => reject(new Error("Public read stopped")),
      { once: true },
    );
  });
  const timer = setTimeout(() => controller.abort(), Math.max(1, ms));
  // No individual signal, watched SKU, queue identifier or private preferences
  // are supplied to the public loader.
  const request = Promise.resolve().then(() => {
    need(!controller.signal.aborted && fresh(head));
    return load(head, controller.signal);
  });
  slot.promise = Promise.race([request, stop])
    .then((raw) => {
      need(performance.now() < end && !controller.signal.aborted);
      return board(raw, head, skus);
    })
    .finally(() => {
      clearTimeout(timer);
      if (running.get(key) === slot) running.delete(key);
    });
  return slot;
}
async function join(source, request, signal) {
  need(!signal.aborted);
  const key = JSON.stringify(request);
  const slot =
    source.running.get(key) ?? source.runPublic(begin, source, key, request);
  slot.users++;
  let cancel;
  const aborted = new Promise((_, reject) => {
    cancel = () => reject(new Error("Device cancelled"));
    signal.addEventListener("abort", cancel, { once: true });
  });
  try {
    return await Promise.race([slot.promise, aborted]);
  } finally {
    signal.removeEventListener("abort", cancel);
    slot.users--;
    if (slot.users === 0 && source.running.get(key) === slot) {
      source.running.delete(key);
      source.runPublic(() => slot.controller.abort());
    }
  }
}
function local(current, req) {
  const value = current({ ...req });
  fields(value, [
    "cap",
    "eligible",
    "event",
    "guard",
    "head",
    "sku",
    "skus",
    "want",
  ]);
  const { head, skus, sku, event, guard, want, cap, eligible } = value;
  need(sku === req.sku && event === req.event && validLabel(guard));
  need(
    integer(want, 1, 9999) &&
      integer(cap, 1, 999999999) &&
      typeof eligible === "boolean",
  );
  const request = publicRequest(head, skus);
  need(request.skus.includes(sku));
  return { request, guard, want, cap, eligible };
}
async function present(
  runtime,
  file,
  db,
  item,
  handle,
  { current, onDisplay },
  options = {},
) {
  const source = sources.get(handle);
  need(
    source && typeof current === "function" && typeof onDisplay === "function",
  );
  let accepted,
    quote,
    expires,
    skipped = false;
  const verify = async (req) => {
    try {
      const before = local(current, req);
      expires =
        performance.now() + (before.request.head.at + 3000 - Date.now());
      const data = await join(source, before.request, req.signal);
      if (
        req.signal.aborted ||
        performance.now() >= expires ||
        !equal(before, local(current, req))
      )
        return "retry";
      const { want, cap, eligible } = before;
      const { unit, shipping, fee, stock, held, promo } = data.get(req.sku);
      const total = unit * want + shipping + fee;
      if (!eligible || !promo || stock - held < want || total > cap)
        return "reject";
      accepted = before;
      quote = Object.freeze({ want, total });
      return "accept";
    } catch {
      return "retry";
    }
  };
  const show = (req) => {
    skipped = true;
    if (
      !equal(accepted, local(current, req)) ||
      performance.now() >= expires ||
      Date.now() >= req.until ||
      req.signal.aborted
    )
      return;
    skipped = false;
    return onDisplay(req, quote);
  };
  const result = await queue.present(
    runtime,
    file,
    db,
    item,
    verify,
    show,
    options,
  );
  return skipped ? { ...result, display: "skipped" } : result;
}
module.exports = { create, present };
