"use strict";
// An opt-in, session-local wake-up hint. Only the host's fresh read has authority.
const fs = require("node:fs");
const { resolve } = require("node:path");
const uri = "offerwatch://local/board";
const name = "offerwatch-bulletin";
function need(ok) {
  if (!ok) throw new Error("Invalid local bulletin");
}
async function read(runtime) {
  const reply = await runtime.readResource(name, uri);
  need(reply?.contents?.length === 1);
  const [item] = reply.contents;
  need(item.uri === uri && item.mimeType === "application/json");
  need(typeof item.text === "string" && Buffer.byteLength(item.text) <= 256);
  const value = JSON.parse(item.text);
  if (value?.state === "quiet" && Object.keys(value).length === 1) return null;
  const { state, atMs, untilMs } = value;
  need(
    Object.keys(value).length === 3 &&
      ["candidate", "submitted", "unconfirmed"].includes(state),
  );
  need(
    Number.isSafeInteger(atMs) &&
      Number.isSafeInteger(untilMs) &&
      atMs > 0 &&
      atMs < untilMs &&
      untilMs <= atMs + 15000,
  );
  const now = Date.now();
  return atMs <= now && now < untilMs ? { state, atMs, untilMs } : null;
}
// Coalesce concurrent reads. Keep only live signal identities, never user data.
function reader(runtime, receive) {
  let busy = false,
    dirty = false,
    closed = false;
  const seen = new Map();
  const stats = { reads: 0, quiet: 0, repeats: 0, failures: 0 };
  async function wake() {
    if (closed) return;
    dirty = true;
    if (busy) return;
    busy = true;
    try {
      while (!closed && dirty) {
        dirty = false;
        stats.reads++;
        try {
          const signal = await read(runtime);
          const now = Date.now();
          for (const [id, end] of seen) if (end <= now) seen.delete(id);
          if (closed) return;
          if (!signal || signal.untilMs <= now) {
            stats.quiet++;
            continue;
          }
          const id = JSON.stringify(signal);
          if (seen.has(id)) {
            stats.repeats++;
            continue;
          }
          seen.set(id, signal.untilMs);
          await receive(signal);
        } catch {
          // An unreadable or ambiguous result never opens a delivery path.
          stats.failures++;
        }
      }
    } finally {
      busy = false;
    }
  }
  return {
    wake,
    stats,
    close() {
      closed = true;
      seen.clear();
    },
  };
}
function listen(runtime, folder, receive, guardMs = 5000) {
  need(resolve(folder) === folder && fs.realpathSync(folder) === folder);
  const info = fs.lstatSync(folder);
  need(
    info.isDirectory() &&
      info.uid === process.geteuid() &&
      (info.mode & 0o7777) === 0o700,
  );
  need(Number.isSafeInteger(guardMs) && guardMs >= 100 && guardMs <= 15000);
  const channel = reader(runtime, receive);
  const watcher = fs.watch(folder, (_, file) => {
    if (!file || file === "notice.json") void channel.wake();
  });
  watcher.on("error", () => {
    channel.stats.failures++;
    watcher.close();
  });
  const guard = setInterval(channel.wake, guardMs);
  return {
    ready: channel.wake(),
    stats: channel.stats,
    close() {
      channel.close();
      clearInterval(guard);
      watcher.close();
    },
  };
}
module.exports = { uri, name, read, reader, listen };
