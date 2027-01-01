"use strict";
// Bind one private watch to the public MCP reader. All cart and receipt
// exchange stays on a separate, short-lived Python stdio connection.
const { spawn } = require("node:child_process");
const fs = require("node:fs");
const path = require("node:path");
const { createInterface } = require("node:readline");
const { setTimeout: delay } = require("node:timers/promises");
const {
  monitor,
  publicResponse,
} = require("./offerwatch_renew_firstecho_mcp.cjs");
const live = new Map();

function check(ok) {
  if (!ok) throw new Error("FirstEcho local operation unavailable");
}

function options({ kit, db }, create = false) {
  check(typeof db === "string" && path.isAbsolute(db) && !db.startsWith("//"));
  const folder = path.dirname(db);
  check(path.join(fs.realpathSync.native(folder), path.basename(db)) === db);
  if (kit !== undefined) {
    check(
      typeof kit === "string" &&
        path.basename(kit) === "OfferWatch-FirstEcho.zip" &&
        path.isAbsolute(kit) &&
        fs.realpathSync.native(kit) === kit &&
        fs.lstatSync(kit).isFile() &&
        kit !== db,
    );
  }
  if (create) {
    try {
      fs.closeSync(fs.openSync(db, "wx", 0o600));
    } catch (e) {
      if (e.code !== "EEXIST") throw e;
    }
  }
  const info = fs.lstatSync(db);
  check(info.isFile() && info.nlink === 1 && (info.mode & 0o077) === 0);
  return { kit, db };
}

function line(obj) {
  const data = JSON.stringify(obj);
  check(typeof data === "string" && Buffer.byteLength(data) < 65536);
  return data + "\n";
}

// A callback must honor its AbortSignal. Never leak callback errors on either
// pipe. An interrupted display is looked up by its stable ticket on resume.
async function invoke(config, command, ask, outer) {
  const { kit, db } = options(config);
  const source =
    "import sys; sys.path.insert(0,sys.argv.pop(1)); from tools import offerwatch_renew_firstecho as echo; sys.exit(echo.main())";
  const args = kit
    ? [kit, "echo", db]
    : ["-c", source, path.resolve(__dirname, ".."), db];
  const control = new AbortController();
  const { signal } = control;
  check(!outer?.aborted);
  const child = spawn("python3", ["-I", "-B", "-S", ...args], {
    cwd: path.dirname(db),
    env: { PATH: process.env.PATH },
    shell: false,
    stdio: ["pipe", "pipe", "ignore"],
  });
  const exit = new Promise((resolve) => {
    child.once("error", () => resolve(-1));
    child.once("close", resolve);
  });
  let interrupt;
  const interrupted = new Promise((resolve) => {
    interrupt = resolve;
  });
  const abort = () => {
    control.abort();
    interrupt();
    if (child.exitCode === null) child.kill();
  };
  const timeout = setTimeout(abort, 10000);
  outer?.addEventListener("abort", abort, { once: true });
  child.stdin.on("error", () => {});
  const lines = createInterface({ input: child.stdout, crlfDelay: Infinity });
  let result = null;
  try {
    child.stdin.write(line(command));
    let n = 0;
    for await (const raw of lines) {
      check(
        !signal.aborted &&
          !result &&
          ++n <= 5 &&
          Buffer.byteLength(raw) <= 65536,
      );
      const message = JSON.parse(raw);
      if (message.result) {
        result = message.result;
        child.stdin.end();
        continue;
      }
      check(typeof ask === "function" && command.op === "tick");
      const pending = ask(message.request, message.data, signal);
      const reply = await Promise.race([pending, interrupted]);
      check(!signal.aborted);
      child.stdin.write(line(reply));
    }
    check((await exit) === 0 && result && !signal.aborted);
    return result;
  } catch {
    abort();
    throw new Error("FirstEcho local operation failed");
  } finally {
    clearTimeout(timeout);
    outer?.removeEventListener("abort", abort);
    lines.close();
    child.stdin.end();
    await exit;
  }
}

async function register({ db, kit, watch, cart }) {
  check(!live.has(db));
  const config = options({ kit, db }, true);
  const out = await invoke(config, {
    op: "register",
    mode: "json",
    watch,
    cart,
  });
  check(out.action === "registered");
  return out;
}
async function cancel({ db, kit }) {
  const sub = live.get(db);
  if (sub) return sub.cancel();
  return invoke({ kit, db }, { op: "cancel" });
}
async function status({ db, kit }) {
  return invoke({ kit, db }, { op: "status" });
}

function published(file) {
  const s = fs.lstatSync(file, { bigint: true });
  check(s.isFile() && s.nlink === 1n);
  return [s.dev, s.ino, s.size, s.mtimeNs, s.ctimeNs].join("-");
}

async function subscribe({
  db,
  kit,
  file,
  periodMs,
  retryMs = 0,
  version,
  signal,
  cart,
  show,
  lookup,
}) {
  const config = options({ db, kit });
  check(
    !live.has(db) &&
      file !== db &&
      Number.isInteger(retryMs) &&
      retryMs >= 0 &&
      retryMs <= 5000 &&
      !signal?.aborted &&
      [cart, show, lookup].every((fn) => typeof fn === "function"),
  );
  let reader, closing, complete, terminal;
  const control = new AbortController();
  const done = new Promise((resolve) => {
    complete = resolve;
  });
  const metrics = {
    ticks: 0,
    public200: 0,
    public304: 0,
    carts: 0,
    fastRetries: 0,
    shows: 0,
    lookups: 0,
    failed: 0,
  };
  const stats = () => ({ ...metrics, mcp: reader?.stats() ?? null });

  async function finish(result) {
    if (closing) return closing;
    terminal = result;
    closing = Promise.resolve().then(async () => {
      await reader?.stop();
      if (result.action === "cancelled") {
        try {
          terminal = await invoke(config, { op: "cancel" });
        } catch {
          terminal = { action: "hold" };
        }
      }
      live.delete(db);
      complete(terminal);
      return terminal;
    });
    signal?.removeEventListener("abort", pause);
    control.abort();
    return closing;
  }
  const pause = () => finish(terminal ?? { action: "stopped" });
  const handle = Object.freeze({
    stop: pause,
    cancel: () => finish({ action: "cancelled" }),
    check: async () => {
      if (!terminal) await reader?.check();
    },
    stats,
    done,
  });
  live.set(db, handle);
  signal?.addEventListener("abort", pause, { once: true });

  async function tick(hint, reason, retryOf = null) {
    let served = false,
      confirmed = false,
      unavailable = false,
      snapshot;
    const ask = async (op, data, active) => {
      check(!terminal && !active.aborted);
      const ctx = Object.freeze({ signal: active, reason });
      if (op === "lookup") {
        check(typeof data.ticket === "string" && !served);
        metrics.lookups++;
        return lookup(Object.freeze(data), ctx);
      }
      if (op === "public") {
        check(!served && data.style === "json");
        // A resume probe may have no snapshot yet. Yield and subscribe.
        if (!hint) return null;
        const response = publicResponse(hint, data.match);
        metrics["public" + response.status]++;
        served = true;
        return response;
      }
      if (op === "cart") {
        check(served && !confirmed && JSON.stringify(data.headers) === "{}");
        if (retryMs) snapshot = published(file);
        if (retryOf !== null) {
          check(snapshot === retryOf && Date.now() < hint.now[4] * 1000);
          metrics.fastRetries++;
        }
        metrics.carts++;
        const quote = await cart(data, ctx);
        check(!active.aborted);
        unavailable = quote === null;
        check(quote);
        confirmed = true;
        return quote;
      }
      check(
        op === "show" &&
          confirmed &&
          data.sku === "INBOX-0" &&
          data.seq === hint.now[0] &&
          Date.now() < data.before_ms,
      );
      metrics.shows++;
      return show(Object.freeze(data), ctx);
    };
    metrics.ticks++;
    try {
      const result = await invoke(config, { op: "tick" }, ask, control.signal);
      if (["done", "inactive"].includes(result.action)) {
        terminal = result;
        // Let monitor return the initial read before closing its connection.
        if (reader) setImmediate(pause);
        return "accepted";
      }
      return result.action === "retry" ? "retry" : "accepted";
    } catch {
      if (!terminal && hint) metrics.failed++;
      // A literal null alone requests one extra attempt. Reopen SQLite so
      // cancellation, watch expiry and cached evidence are checked again.
      if (
        !terminal &&
        unavailable &&
        retryOf === null &&
        retryMs &&
        Date.now() + retryMs < hint.now[4] * 1000
      ) {
        try {
          await delay(retryMs, undefined, { signal: control.signal });
          if (
            !terminal &&
            Date.now() < hint.now[4] * 1000 &&
            snapshot === published(file)
          ) {
            return tick(hint, "retry", snapshot);
          }
        } catch {
          /* No retry after cancellation or publication loss. */
        }
      }
      return "retry";
    }
  }
  try {
    const state = await status(config);
    if (!terminal && state.action === "inactive") terminal = state;
    if (!terminal && (state.pending || state.action === "expired")) {
      // A receipt can already exist even if the seller has gone offline.
      await tick(null, "resume");
    }
    if (!terminal) {
      reader = await monitor({
        kit,
        file,
        version,
        periodMs,
        signal: control.signal,
        onHint: (hint, { reason }) => (terminal ? "retry" : tick(hint, reason)),
      });
    }
    if (terminal) {
      await reader?.stop();
      await pause();
    }
    return handle;
  } catch {
    if (closing) {
      await closing;
      return handle;
    }
    await finish({ action: "hold" });
    throw new Error("FirstEcho could not start the private watch");
  }
}

module.exports = { register, subscribe, status, cancel };
