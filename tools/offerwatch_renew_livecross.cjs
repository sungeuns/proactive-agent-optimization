"use strict";
// One public reader per fixed market. Keep budget comparisons inside each account.
const { AsyncLocalStorage } = require("node:async_hooks");
const { isDeepStrictEqual: equal } = require("node:util");
const channel = require("./cross_channel.cjs");
const queue = require("./readyqueue.cjs");
const feeds = new WeakMap();
const delimiter = Buffer.from("\n\n");
const valid = (x) =>
  typeof x === "string" && /^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/.test(x);
const positive = (n, top = 253402300799999) =>
  Number.isSafeInteger(n) && n > 0 && n <= top;
function need(ok) {
  if (!ok) throw new Error("Invalid local price state");
}
function clear(f, blocked) {
  f.epoch++;
  f.blocked = blocked;
  f.busy?.abort();
  f.busy = null;
  f.partial = Buffer.alloc(0);
  f.quote = null;
  f.rows = [];
  f.changed = [];
}
function status(f) {
  if (f.blocked) return { state: "hold" };
  if (f.partial.length || f.busy) return { state: "waiting" };
  if (f.quote) {
    const [revision, at] = f.quote,
      now = Date.now();
    if (
      at <= now &&
      now < Math.min(at + 3000, f.market.until) &&
      performance.now() < f.deadline
    )
      return { state: "ready", revision, at };
  }
  return { state: "hold" };
}
async function accept(f, chunk, archive) {
  const epoch = f.epoch;
  if (f.blocked) return { state: "hold", count: 0 };
  try {
    need(!f.busy && Buffer.isBuffer(chunk) && chunk.length <= 65536);
    let packet = chunk;
    if (archive) need(f.quote && !f.partial.length && chunk.length);
    else {
      const data = Buffer.concat([f.partial, chunk]);
      const end = data.lastIndexOf(delimiter) + 2;
      if (end === 1) {
        need(data.length < 32768);
        f.partial = data;
        return { ...status(f), count: 0 };
      }
      packet = data.subarray(0, end);
      f.partial = Buffer.from(data.subarray(end));
      need(f.partial.length < 32768);
    }
    f.busy = new AbortController();
    const rows = await channel.read(
      f,
      [
        f.market,
        archive ? "window" : "stream",
        f.quote,
        f.high,
        packet.toString("base64"),
      ],
      f.busy.signal,
    );
    need(
      epoch === f.epoch &&
        Array.isArray(rows) &&
        rows.length <= 128 &&
        (!archive || rows.length),
    );
    if (rows.length) {
      const tip = rows.at(-1),
        now = Date.now(),
        until = Math.min(tip[1] + 3000, f.market.until);
      need(tip[1] <= now && now < until);
      for (const row of rows) {
        const [revision, at, totals] = row;
        need(
          positive(revision) &&
            positive(at) &&
            totals.length === f.market.codes.length,
        );
        if (f.quote) need(revision === f.quote[0] + 1 && at > f.quote[1]);
        for (let i = 0; i < totals.length; i++) {
          if (!f.quote || f.quote[2][i] !== totals[i]) f.changed[i] = revision;
        }
        f.quote = row;
      }
      f.rows = f.rows.concat(rows).slice(-128);
      f.high = tip;
      f.deadline = performance.now() + until - now;
    }
    f.busy = null;
    return { ...status(f), count: rows.length };
  } catch {
    if (epoch === f.epoch) clear(f, true);
    return { state: "hold", count: 0 };
  }
}
function create(
  market,
  { reader, python = "/usr/bin/python3", timeoutMs = 2000 } = {},
) {
  need(
    reader &&
      positive(timeoutMs, 30000) &&
      equal(Object.keys(market).sort(), [
        "block",
        "codes",
        "shop",
        "until",
        "zone",
      ]),
  );
  const { shop, zone, block, codes, until } = market;
  need(
    [shop, zone, block].every(valid) &&
      positive(until) &&
      Array.isArray(codes) &&
      positive(codes.length, 64) &&
      Array.from(codes).every(valid) &&
      new Set(codes.map((k) => k.toLowerCase())).size === codes.length,
  );
  const f = {
    market: { shop, zone, block, codes: [...codes], until },
    reader,
    python,
    timeoutMs,
    epoch: 0,
    high: null,
  };
  clear(f, false);
  const run = AsyncLocalStorage.snapshot();
  const handle = Object.freeze({
    status: () => status(f),
    push: (chunk) => run(accept, f, chunk, false),
    resume: (packet) => run(accept, f, packet, true),
    disconnect: () => run(clear, f, true),
    reconnect: () => run(clear, f, false),
  });
  feeds.set(handle, f);
  return handle;
}
function profile(current, sku, at) {
  try {
    const x = current(sku);
    if (
      x &&
      x.active === true &&
      x.sku === sku &&
      valid(x.guard) &&
      positive(x.cap, 3000000000) &&
      positive(x.receivedAt) &&
      x.receivedAt >= at &&
      x.receivedAt <= Date.now()
    )
      return { guard: x.guard, cap: x.cap, receivedAt: x.receivedAt };
  } catch {}
  return null;
}
// Walk back from today's price to the start of its current eligible run.
function crossing(rows, index, prior, cap) {
  const tip = rows.at(-1)[0];
  const count = tip - prior.revision;
  if (count > rows.length) return undefined;
  for (let j = 1; j <= count; j++) {
    const [revision, , values] = rows.at(-j);
    if (values[index] === null || values[index] > cap) return null;
    const previous = j === count ? prior.total : rows.at(-j - 1)[2][index];
    if (previous !== null && previous > cap) return revision;
  }
  return null;
}
function follow(handle, sku, series) {
  const f = feeds.get(handle);
  need(f && valid(series) && series.length <= 40);
  const index = f.market.codes.indexOf(sku);
  need(index >= 0);
  let last,
    pending = false;
  async function review(
    runtime,
    file,
    db,
    { current, onDisplay },
    options = {},
  ) {
    need(typeof current === "function" && typeof onDisplay === "function");
    const info = status(f);
    const { revision, at } = info;
    const quiet = (state) => ({ state, revision, display: "none" });
    if (pending) return quiet("waiting");
    if (info.state !== "ready") return quiet(info.state);
    const epoch = f.epoch,
      deadline = f.deadline,
      change = f.changed[index],
      total = f.quote[2][index],
      user = profile(current, sku, at);
    if (!user) {
      last = null;
      return quiet("inactive");
    }
    const prior = last;
    const same =
      prior?.epoch === epoch &&
      prior.user.guard === user.guard &&
      prior.user.cap === user.cap;
    const repeat = same && prior.revision === revision;
    if (repeat && !prior.retry) return quiet("seen");
    const entry = repeat
      ? prior.entry
      : same
        ? crossing(f.rows, index, prior, user.cap)
        : undefined;
    const observed = { epoch, user, revision, total, entry, retry: false };
    last = observed;
    if (entry === undefined) return quiet("baseline");
    if (entry === null) return quiet("quiet");
    const event = series + "-" + entry;
    const live = () =>
      f.epoch === epoch &&
      status(f).state === "ready" &&
      f.changed[index] === change &&
      performance.now() < deadline &&
      Date.now() < at + 3000 &&
      equal(profile(current, sku, at), user);
    const verify = () => (live() ? "accept" : "retry");
    pending = true;
    try {
      const stage = await queue.stage(
        runtime,
        file,
        db,
        { sku, event, receivedAt: user.receivedAt },
        verify,
        options,
      );
      if (!["queued", "done"].includes(stage.state)) {
        observed.retry = live();
        return { ...stage, revision, entry };
      }
      let skipped = false;
      const result = await queue.present(
        runtime,
        file,
        db,
        { sku, event },
        verify,
        (req) => {
          if (!live() || req.signal.aborted || Date.now() >= req.until) {
            skipped = true;
            return;
          }
          return onDisplay(
            req,
            Object.freeze({ entry, revision: f.quote[0], total }),
          );
        },
        options,
      );
      observed.retry =
        !["done", "won", "rejected"].includes(result.state) && live();
      return {
        ...result,
        display: skipped ? "skipped" : result.display,
        revision,
        entry,
      };
    } finally {
      pending = false;
    }
  }
  return Object.freeze({ review });
}
module.exports = {
  create,
  follow,
  openReader: channel.openReader,
  openAccount: require("./channel.cjs").openAccount,
};
