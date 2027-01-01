"use strict";
// Host adapter. The waiter is a hint. The read-only MCP resource is authoritative.
const { spawn } = require("node:child_process");
const { createInterface } = require("node:readline");
const { join, resolve, isAbsolute } = require("node:path");
const { setTimeout: delay } = require("node:timers/promises");
const uri = "offerwatch://local/recheck";
const flags = ["-I", "-B", "-S"];
const hold = () => ({ state: "hold", items: [] });
function need(condition) {
  if (!condition) throw new Error("Invalid local recheck input");
}
function server(file, { python = "/usr/bin/python3" } = {}) {
  need(typeof file === "string" && file.length > 0 && isAbsolute(python));
  return {
    command: python,
    enabled: true,
    args: [...flags, join(__dirname, "agent.py"), "serve", resolve(file)],
  };
}
function envelope(text) {
  need(typeof text === "string" && Buffer.byteLength(text) <= 65536);
  const value = JSON.parse(text);
  need(
    value &&
      Object.keys(value).length === 2 &&
      ["ready", "hold"].includes(value.state),
  );
  need(Array.isArray(value.items) && value.items.length <= 128);
  need(value.state === "ready" || value.items.length === 0);
  const seen = new Set();
  for (const item of value.items) {
    need(
      item &&
        Object.keys(item).length === 1 &&
        typeof item.sku === "string" &&
        /^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/.test(item.sku),
    );
    const key = item.sku.toLowerCase();
    need(!seen.has(key));
    seen.add(key);
  }
  return value;
}
async function readNow(runtime, { name = "prices" } = {}) {
  const reply = await runtime.readResource(name, uri);
  need(reply?.contents?.length === 1);
  const [content] = reply.contents;
  need(content.uri === uri && content.mimeType === "application/json");
  return envelope(content.text);
}

async function listen(runtime, file, onResult, options = {}) {
  const {
    name = "prices",
    limitMs = 15000,
    guardMs = 5000,
    mergeMs = 0,
    signal,
    diagnostics = false,
  } = options;
  const config = server(file, options);
  need(
    typeof runtime?.readResource === "function" &&
      typeof onResult === "function",
  );
  need(Number.isInteger(limitMs) && limitMs >= 1 && limitMs <= 86400000);
  need(Number.isInteger(guardMs) && guardMs >= 50 && guardMs <= 3600000);
  need(Number.isInteger(mergeMs) && mergeMs >= 0 && mergeMs <= 60000);
  need(signal === undefined || signal instanceof AbortSignal);
  const stats = { signals: 0, reads: 0, holds: 0, items: 0 };
  if (signal?.aborted) return stats;
  const child = spawn(
    config.command,
    [
      ...flags,
      join(__dirname, "wait.py"),
      resolve(file),
      "--limit-ms",
      String(limitMs),
      "--guard-ms",
      String(guardMs),
      "--merge-ms",
      String(mergeMs),
      ...(diagnostics ? ["--stats"] : []),
    ],
    { env: {}, stdio: ["ignore", "pipe", diagnostics ? "pipe" : "ignore"] },
  );
  let counters = "";
  if (diagnostics)
    child.stderr.on("data", (chunk) => {
      if (counters.length <= 65536) counters += chunk.toString("utf8");
    });
  const closed = new Promise((resolveStatus) => {
    child.once("error", () => resolveStatus(null));
    child.once("close", (code) => resolveStatus(code));
  });
  const stop = () => {
    if (child.exitCode === null && !child.killed) child.kill();
  };
  signal?.addEventListener("abort", stop, { once: true });
  const lines = createInterface({ input: child.stdout, crlfDelay: Infinity });
  try {
    // Serial reads bound concurrency. A channel failure gets one extra attempt.
    for await (const line of lines) {
      if (signal?.aborted) break;
      const hint = envelope(line);
      stats.signals++;
      let current = hold();
      for (let attempt = 0; attempt < 2 && !signal?.aborted; attempt++) {
        stats.reads++;
        try {
          current = await readNow(runtime, { name });
        } catch {
          current = hold();
        }
        if (hint.state === "hold" || current.state === "ready" || attempt === 1)
          break;
        await delay(25);
      }
      if (signal?.aborted) break;
      const requested = new Set(hint.items.map((item) => item.sku));
      const result =
        hint.state === "ready" && current.state === "ready"
          ? {
              state: "ready",
              items: current.items.filter((item) => requested.has(item.sku)),
            }
          : hold();
      stats.items += result.items.length;
      if (result.state === "hold") stats.holds++;
      await onResult(result);
    }
    const status = await closed;
    if (!signal?.aborted && status !== 0)
      throw new Error("Local recheck waiter stopped");
    if (diagnostics && !signal?.aborted) {
      need(counters.length <= 65536);
      const values = JSON.parse(counters);
      stats.waiter = {};
      for (const key of [
        "scans",
        "reads",
        "timer",
        "changes",
        "guard",
        "wakes",
        "groups",
        "items",
        "holds",
      ]) {
        need(Number.isSafeInteger(values[key]) && values[key] >= 0);
        stats.waiter[key] = values[key];
      }
    }
    return stats;
  } finally {
    signal?.removeEventListener("abort", stop);
    lines.close();
    stop();
    await closed;
  }
}
module.exports = { server, readNow, listen, uri };
