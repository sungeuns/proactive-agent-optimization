"use strict";
// One stdio pipe per trust scope. No automatic replay of interrupted operations.
const { spawn } = require("node:child_process");
const { join, isAbsolute, resolve } = require("node:path");
const channels = new WeakMap();
const failure = () => new Error("Local worker unavailable");
function need(ok) {
  if (!ok) throw failure();
}
async function launch(
  args,
  { python = "/usr/bin/python3", timeoutMs = 4000 } = {},
) {
  need(
    isAbsolute(python) &&
      Number.isInteger(timeoutMs) &&
      timeoutMs >= 1 &&
      timeoutMs <= 30000,
  );
  const child = spawn(
    python,
    ["-I", "-B", "-S", join(__dirname, "ready.py"), ...args],
    { env: {}, stdio: ["pipe", "pipe", "ignore"] },
  );
  let dead = false,
    next = 0,
    expected = 0,
    buf = "";
  const pending = new Map();
  const closed = new Promise((res) => child.once("close", () => res()));
  function stop() {
    if (!dead) {
      dead = true;
      child.stdin.destroy();
      if (child.exitCode === null && !child.killed) child.kill("SIGKILL");
      for (const job of pending.values()) {
        job.clean();
        job.reject(failure());
      }
      pending.clear();
    }
    return closed;
  }
  for (const io of [child, child.stdin, child.stdout]) io.on("error", stop);
  child.once("exit", stop);
  child.once("close", stop);
  function wait(id, ms, signal) {
    return new Promise((accept, reject) => {
      const timeout = setTimeout(stop, ms);
      const clean = () => {
        clearTimeout(timeout);
        signal?.removeEventListener("abort", stop);
      };
      pending.set(id, { clean, accept, reject });
      signal?.addEventListener("abort", stop, { once: true });
    });
  }
  child.stdout.setEncoding("ascii");
  child.stdout.on("data", (chunk) => {
    if (dead) return;
    try {
      buf += chunk;
      let pos;
      while ((pos = buf.indexOf("\n")) !== -1) {
        need(pos <= 65536 && buf.startsWith(String(expected) + " "));
        const data = JSON.parse(buf.slice(buf.indexOf(" ") + 1, pos));
        buf = buf.slice(pos + 1);
        const job = pending.get(expected);
        need(job);
        pending.delete(expected++);
        job.clean();
        job.accept(data);
      }
      need(buf.length <= 65536);
    } catch {
      stop();
    }
  });
  const hello = await wait(0, timeoutMs);
  if (hello !== "ready" || dead) {
    await stop();
    throw failure();
  }
  const token = Object.freeze({ close: stop });
  channels.set(token, {
    python,
    args,
    ask(body, signal, ms) {
      need(
        !dead &&
          !signal?.aborted &&
          pending.size < 32 &&
          Number.isSafeInteger(next + 1),
      );
      const line = JSON.stringify(body) + "\n";
      need(Buffer.byteLength(line) <= (args[0] === "account" ? 4096 : 160000));
      const reply = wait(++next, Math.min(ms, timeoutMs), signal);
      try {
        child.stdin.write(String(next) + " " + line);
      } catch {
        stop();
      }
      return reply;
    },
  });
  return token;
}
function openReader(options) {
  return launch(["reader"], options);
}
function openAccount(file, db, options) {
  need(file && db && resolve(file) !== resolve(db));
  return launch(["account", resolve(file), resolve(db)], options);
}
function read(feed, data, signal) {
  const pipe = channels.get(feed.reader);
  need(pipe && pipe.args[0] === "reader" && pipe.python === feed.python);
  return pipe.ask(data, signal, feed.timeoutMs);
}
function record(cfg, input, signal) {
  const pipe = channels.get(cfg.account);
  need(
    pipe &&
      pipe.args[0] === "account" &&
      pipe.args[1] === cfg.file &&
      pipe.args[2] === cfg.db &&
      pipe.python === cfg.command,
  );
  return pipe.ask(input, signal, cfg.timeoutMs);
}
module.exports = { openReader, openAccount, read, record };
