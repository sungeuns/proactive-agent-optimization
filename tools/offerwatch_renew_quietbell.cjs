"use strict";
// This object belongs to one trusted local installation. Keep it out of the store.
const { spawn } = require("node:child_process");
const { join, isAbsolute } = require("node:path");
const { createInterface } = require("node:readline");
const { isDeepStrictEqual: equal } = require("node:util");
const queue = require("./readyqueue.cjs");
const sessions = new WeakMap();
const error = () => new Error("Local watch unavailable");
function need(ok) {
  if (!ok) throw error();
}
const label = (v) =>
  typeof v === "string" && /^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/.test(v);

async function listen({
  input,
  market,
  watches,
  mode = "entry",
  period = 2000,
  phase = 0,
  onTrigger,
  onStop,
  python = "/usr/bin/python3",
  timeoutMs = 4000,
}) {
  need(
    isAbsolute(python) &&
      Number.isSafeInteger(timeoutMs) &&
      timeoutMs > 0 &&
      timeoutMs <= 30000,
  );
  need(
    typeof onTrigger === "function" &&
      typeof onStop === "function" &&
      input !== undefined &&
      input !== null,
  );
  need(Array.isArray(watches) && watches.length >= 1 && watches.length <= 64);
  const local = watches.map(({ sku, cap, guard, series }) => {
    need(
      label(sku) &&
        label(guard) &&
        label(series) &&
        series.length <= 40 &&
        Number.isInteger(cap) &&
        cap > 0 &&
        cap <= 3000000000,
    );
    return { sku, cap, guard, series };
  });
  const start = JSON.stringify([
    market,
    local.map((w) => [w.sku, w.cap]),
    mode,
    period,
    phase,
  ]);
  need(Buffer.byteLength(start) < 32768);
  const child = spawn(python, ["-I", "-B", "-S", join(__dirname, "gate.py")], {
    env: {},
    stdio: [input, "pipe", "ignore", "pipe"],
  });
  const ctl = child.stdio[3],
    pending = new Map(),
    live = new Map();
  let closed = false,
    next = 0,
    active = false;
  const done = new Promise((resolve) =>
    child.once("close", (code) => resolve(code)),
  );
  function stop() {
    if (!closed) {
      closed = true;
      for (const p of pending.values()) {
        clearTimeout(p.timer);
        p.reject(error());
      }
      pending.clear();
      live.clear();
      ctl?.destroy();
      if (child.exitCode === null && !child.killed) child.kill("SIGKILL");
      try {
        onStop();
      } catch {}
    }
    return done;
  }
  function wait(n) {
    return new Promise((resolve, reject) => {
      pending.set(n, { resolve, reject, timer: setTimeout(stop, timeoutMs) });
    });
  }
  function ask(...fields) {
    need(!closed && pending.size < 128);
    const n = ++next;
    const answer = wait(n);
    try {
      ctl.write(JSON.stringify([n, ...fields]) + "\n");
    } catch {
      stop();
    }
    return answer;
  }
  const handle = Object.freeze({ stop, done, stats: () => ask("stats") });
  sessions.set(handle, {
    ask,
    live,
    local,
    used: new Map(),
    alive: () => !closed,
  });
  const ready = wait(0);
  child.on("error", stop);
  child.once("exit", stop);
  child.once("close", stop);
  ctl?.on("error", stop);
  child.stdout?.on("error", stop);
  if (!ctl || !child.stdout) stop();
  else {
    const lines = createInterface({ input: child.stdout });
    lines.on("error", stop);
    lines.on("line", (line) => {
      if (closed) return;
      try {
        const [kind, n, value, stops, wakes] = JSON.parse(line);
        if (kind === "trigger") {
          need(active);
          for (const [i, e] of stops) if (live.get(i) === e) live.delete(i);
          for (const [i, e] of wakes) if (e !== null) live.set(i, e);
          const result = onTrigger(handle, {
            revision: n,
            atUs: value,
            stops,
            wakes,
          });
          Promise.resolve(result).catch(stop);
          return;
        }
        const id = kind === "ready" ? 0 : n;
        need(
          (kind === "ready" && !active) ||
            (kind === "reply" && active && id > 0),
        );
        const p = pending.get(id);
        need(p);
        clearTimeout(p.timer);
        pending.delete(id);
        active = true;
        p.resolve(value);
      } catch {
        stop();
      }
    });
    ctl.write(start + "\n");
  }
  await ready;
  return handle;
}

async function review(
  handle,
  index,
  entry,
  { runtime, file, db, current, onDisplay, options = {} },
) {
  const s = sessions.get(handle);
  need(
    s &&
      Number.isInteger(index) &&
      s.local[index] &&
      Number.isSafeInteger(entry) &&
      entry > 0,
  );
  const { sku, cap, guard, series } = s.local[index];
  const item = { sku, event: series + "-" + entry };
  const local = () => s.alive() && s.live.get(index) === entry;
  const pref = () => {
    const p = current(sku);
    if (
      !p ||
      p.sku !== sku ||
      p.active !== true ||
      p.cap !== cap ||
      p.guard !== guard ||
      !Number.isSafeInteger(p.receivedAt) ||
      p.receivedAt <= 0 ||
      p.receivedAt > Date.now()
    )
      return null;
    return { sku, cap, guard, receivedAt: p.receivedAt };
  };
  const hold = { state: "hold", display: "none" };
  try {
    if (!local() || s.used.get(index) === entry) return hold;
    s.used.set(index, entry);
    const user = pref();
    if (!user) return hold;
    async function check(mark) {
      if (!local() || !equal(user, pref())) return null;
      const row = await s.ask(index, entry, mark);
      if (!row || !local() || !equal(user, pref())) return null;
      const [revision, at, total, until] = row;
      const now = Date.now();
      if (!(
        revision >= entry &&
        at <= now &&
        now < until &&
        total > 0 &&
        total <= cap
      ))
        return null;
      return Object.freeze({ revision, entry, at, total, until });
    }
    const verify = async () => ((await check(false)) ? "accept" : "retry");
    const stage = await queue.stage(
      runtime,
      file,
      db,
      { ...item, receivedAt: user.receivedAt },
      verify,
      options,
    );
    if (!["queued", "done"].includes(stage.state)) return stage;
    let skip = false;
    const result = await queue.present(
      runtime,
      file,
      db,
      item,
      verify,
      async (req) => {
        skip = true;
        const offer = await check(true);
        if (
          !offer ||
          !local() ||
          req.signal.aborted ||
          Date.now() >= Math.min(req.until, offer.until) ||
          !equal(user, pref())
        )
          return;
        skip = false;
        return onDisplay(req, offer);
      },
      options,
    );
    return skip ? { ...result, display: "skipped" } : result;
  } catch {
    return hold;
  }
}
module.exports = {
  listen,
  review,
  openAccount: require("./channel.cjs").openAccount,
};
