"use strict";
// The public reader holds no device state. Create outside any account context.
const { AsyncLocalStorage } = require("node:async_hooks");
const { execFile } = require("node:child_process");
const { join, isAbsolute } = require("node:path");
const { isDeepStrictEqual: equal } = require("node:util");
const queue = require("./queueonce.cjs");
const feeds = new WeakMap();
const limit = 32768;
const delimiter = Buffer.from("\n\n");
const valid = (x) =>
  typeof x === "string" && /^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/.test(x);
const integer = (x, top = 253402300799999) =>
  Number.isSafeInteger(x) && x >= 1 && x <= top;
function need(ok) {
  if (!ok) throw new Error("Invalid public price input");
}

// Always run the bundled receiver. Do not import a second copy of group.py.
const decoder = String.raw`
import base64, json, runpy, sys
def decode():
    api=runpy.run_path(sys.argv[1])
    fg=api["fg"]
    m,mode,prior,floor,raw=json.load(sys.stdin)
    market=fg.Market(m["shop"],m["zone"],m["block"],tuple(m["codes"]),m["until"])
    prev=fg.Quote(market,prior[0],prior[1],tuple(prior[2])) if prior else None
    packet=base64.b64decode(raw,validate=True)
    parts=packet.split(b"\n\n")
    fg.require(parts[-1]==b"" and len(parts)<=129)
    count=0
    for part in parts[:-1]:
        frame=part+b"\n\n"
        if frame==api["PING"]:
            continue
        quote=api["receive"](market,frame,prev if mode=="stream" else None)
        if prev:
            fg.require(quote.revision==prev.revision+1 and quote.at>prev.at)
        elif floor:
            same=(quote.revision==floor[0] and quote.at==floor[1] and list(quote.totals)==floor[2])
            fg.require(same or (quote.revision>floor[0] and quote.at>floor[1]))
        prev=quote
        count+=1
    return [count,[prev.revision,prev.at,prev.totals] if count else None]
try:
    print(json.dumps(decode(),separators=(",",":")))
except (ValueError,OverflowError,KeyError,IndexError,TypeError,RecursionError):
    print("null")
`;
function decode(feed, packet, signal) {
  const data = [
    feed.market,
    feed.mode,
    feed.quote,
    feed.high,
    packet.toString("base64"),
  ];
  return new Promise((resolve, reject) => {
    const child = execFile(
      feed.python,
      ["-I", "-B", "-S", "-c", decoder, join(__dirname, "cast.py")],
      {
        signal,
        env: {},
        encoding: "utf8",
        maxBuffer: 8192,
        killSignal: "SIGKILL",
        timeout: feed.timeoutMs,
      },
      (error, out, err) => {
        if (error || err) return reject(new Error("Cannot read public prices"));
        try {
          resolve(JSON.parse(out));
        } catch {
          reject(new Error("Invalid public prices"));
        }
      },
    );
    child.stdin.on("error", () => {});
    child.stdin.end(JSON.stringify(data));
  });
}
function invalidate(feed, blocked) {
  feed.epoch++;
  feed.quote = null;
  feed.partial = Buffer.alloc(0);
  feed.busy?.abort();
  feed.busy = null;
  feed.blocked = blocked;
}
function status(f) {
  if (f.blocked) return { state: "hold" };
  if (f.busy || f.partial.length) return { state: "waiting" };
  if (!f.quote) return { state: "hold" };
  const [revision, at] = f.quote,
    now = Date.now();
  return at <= now &&
    now < Math.min(at + 3000, f.market.until) &&
    performance.now() < f.deadline
    ? { state: "ready", revision, at }
    : { state: "hold" };
}
async function push(f, chunk) {
  if (f.blocked) return { state: "hold", count: 0 };
  const epoch = f.epoch;
  try {
    need(!f.busy && Buffer.isBuffer(chunk) && chunk.length <= 65536);
    const buf = Buffer.concat([f.partial, chunk]);
    const end = buf.lastIndexOf(delimiter);
    if (end === -1) {
      need(buf.length < limit);
      f.partial = buf;
      return { ...status(f), count: 0 };
    }
    f.partial = Buffer.from(buf.subarray(end + 2));
    need(f.partial.length < limit);
    f.busy = new AbortController();
    const [count, quote] = await decode(
      f,
      buf.subarray(0, end + 2),
      f.busy.signal,
    );
    need(epoch === f.epoch);
    f.busy = null;
    if (count > 0) {
      const now = Date.now(),
        until = Math.min(quote[1] + 3000, f.market.until);
      need(quote[1] <= now && now < until);
      f.deadline = performance.now() + until - now;
      f.quote = quote;
      f.high = quote;
    }
    return { ...status(f), count };
  } catch {
    if (epoch === f.epoch) invalidate(f, true);
    return { state: "hold", count: 0 };
  }
}
function create(
  market,
  { mode = "stream", python = "/usr/bin/python3", timeoutMs = 2000 } = {},
) {
  need(
    isAbsolute(python) &&
      integer(timeoutMs, 30000) &&
      ["stream", "full"].includes(mode),
  );
  need(
    equal(Object.keys(market).sort(), [
      "block",
      "codes",
      "shop",
      "until",
      "zone",
    ]),
  );
  const { shop, zone, block, codes, until } = market;
  need([shop, zone, block].every(valid) && integer(until));
  need(
    Array.isArray(codes) &&
      integer(codes.length, 64) &&
      codes.every(valid) &&
      new Set(codes.map((code) => code.toLowerCase())).size === codes.length,
  );
  const f = {
    market: { shop, zone, block, codes: [...codes], until },
    mode,
    python,
    timeoutMs,
    epoch: 0,
    high: null,
  };
  invalidate(f, false);
  const run = AsyncLocalStorage.snapshot();
  const handle = Object.freeze({
    status: () => status(f),
    push: (chunk) => run(push, f, chunk),
    disconnect: () => run(invalidate, f, true),
    reconnect: () => run(invalidate, f, false),
  });
  feeds.set(handle, f);
  return handle;
}

function profile(current, sku, at) {
  try {
    const x = current(sku);
    if (
      !x ||
      x.active !== true ||
      x.sku !== sku ||
      !valid(x.guard) ||
      !integer(x.cap, 3000000000) ||
      !integer(x.receivedAt) ||
      x.receivedAt < at ||
      x.receivedAt > Date.now()
    )
      return null;
    return { guard: x.guard, cap: x.cap, receivedAt: x.receivedAt };
  } catch {
    return null;
  }
}
function follow(handle, sku, series) {
  const feed = feeds.get(handle);
  need(feed && valid(series) && series.length <= 40);
  const index = feed.market.codes.indexOf(sku);
  need(index >= 0);
  let last;
  async function review(
    runtime,
    file,
    db,
    { current, onDisplay },
    options = {},
  ) {
    need(typeof current === "function" && typeof onDisplay === "function");
    const info = status(feed);
    if (info.state !== "ready") {
      if (info.state === "hold") last = null;
      return { state: info.state, display: "none" };
    }
    const { revision, at } = info;
    const epoch = feed.epoch;
    const user = profile(current, sku, at);
    const quiet = (state) => ({ state, revision, display: "none" });
    if (!user) {
      last = null;
      return quiet("inactive");
    }
    const total = feed.quote[2][index];
    const prior = last;
    const same =
      prior?.epoch === epoch &&
      prior.user.guard === user.guard &&
      prior.user.cap === user.cap;
    const repeat = same && prior.revision === revision;
    if (repeat && !prior.retry) return quiet("seen");
    const observed = { epoch, user, revision, total, retry: false };
    last = observed;
    if (!repeat) {
      if (!same || prior.revision + 1 !== revision) return quiet("baseline");
      if (
        total === null ||
        prior.total === null ||
        prior.total <= user.cap ||
        total > user.cap
      )
        return quiet("quiet");
    }
    const event = series + "-" + revision;
    const live = () =>
      last === observed &&
      feed.epoch === epoch &&
      status(feed).revision === revision &&
      equal(profile(current, sku, at), user);
    const verify = () => (live() ? "accept" : "retry");
    const initial = await queue.stage(
      runtime,
      file,
      db,
      { sku, event, receivedAt: user.receivedAt },
      verify,
      options,
    );
    if (!["queued", "done"].includes(initial.state)) {
      observed.retry = live();
      return { ...initial, revision };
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
        return onDisplay(req, Object.freeze({ revision, total }));
      },
      options,
    );
    observed.retry =
      !["done", "won", "rejected"].includes(result.state) && live();
    return {
      ...result,
      display: skipped ? "skipped" : result.display,
      revision,
    };
  }
  return Object.freeze({ review });
}
module.exports = { create, follow };
