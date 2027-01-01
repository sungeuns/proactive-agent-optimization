"use strict";
// Only the seller's public snapshot crosses this stdio connection.
const fs = require("node:fs");
const { createHash } = require("node:crypto");
const { createRequire } = require("node:module");
const path = require("node:path");

const URI = "offerwatch://local/board";
const LEGACY = "2025-11-25";
const MODERN = "2026-07-28";

function requireValid(ok) {
  if (!ok) throw new Error("FirstEcho public resource unavailable");
}
function localFile(name, isKit = false) {
  requireValid(
    typeof name === "string" &&
      path.isAbsolute(name) &&
      !name.startsWith("//") &&
      fs.realpathSync.native(name) === name,
  );
  const info = fs.lstatSync(name);
  requireValid(info.isFile() && info.size > 0);
  if (isKit)
    requireValid(
      ["OfferWatch-FirstWindow.zip", "OfferWatch-FirstEcho.zip"].includes(
        path.basename(name),
      ),
    );
  else requireValid(info.nlink === 1 && info.size <= 16384);
}
function integer(n, min = 1, max = Number.MAX_SAFE_INTEGER) {
  return Number.isSafeInteger(n) && n >= min && n <= max;
}
function parseHint(text) {
  requireValid(typeof text === "string" && Buffer.byteLength(text) <= 8192);
  const h = JSON.parse(text);
  // The local seller serializes the five allowed keys in sorted compact form.
  // Exact roundtrip also rejects duplicates and numbers rounded by JSON.parse.
  requireValid(
    h?.sku === "INBOX-0" &&
      h.currency === "KRW" &&
      Object.keys(h).join(",") === "currency,ends,now,recent,sku" &&
      JSON.stringify(h) === text,
  );
  requireValid(Array.isArray(h.now) && h.now.length === 5);
  const [seq, at, price, fee, end] = h.now;
  requireValid(
    integer(seq) &&
      integer(at, 1, 9999999999) &&
      integer(end, at + 1, 9999999999) &&
      integer(price, 1, 999999999) &&
      integer(fee, 0, 999999999),
  );
  requireValid(
    Array.isArray(h.ends) &&
      h.ends.length <= 2 &&
      Array.isArray(h.recent) &&
      h.recent.length > 0 &&
      h.recent.length <= 16 &&
      (h.ends.length === 0 || h.recent.length === 16),
  );
  let last = 0,
    total = 2000000000;
  for (const p of [...h.ends, ...h.recent]) {
    requireValid(
      Array.isArray(p) &&
        p.length === 2 &&
        integer(p[0], last + 1, seq) &&
        integer(p[1], 1, total - 1),
    );
    [last, total] = p;
    Object.freeze(p);
  }
  requireValid(last === seq && total === price + fee);
  for (const a of [h.now, h.ends, h.recent]) Object.freeze(a);
  return Object.freeze(h);
}

// Reply to the host's JSON public request. The local ETag does not save any
// bytes on the MCP read. The host should still retry a pending cart on 304.
function publicResponse(hint, match = null) {
  const body = JSON.stringify(hint);
  const { now } = parseHint(body);
  const t = Date.now();
  requireValid(now[1] * 1000 <= t && t < now[4] * 1000);
  const etag = '"' + createHash("sha256").update(body).digest("hex") + '"';
  return {
    status: etag === match ? 304 : 200,
    etag,
    media: "application/json",
    body: etag === match ? "" : body,
  };
}

function sdk() {
  const load = process.env.OW_MCP_DIR
    ? createRequire(path.join(process.env.OW_MCP_DIR, "package.json"))
    : require;
  return {
    Client: load("@modelcontextprotocol/client").Client,
    StdioClientTransport: load("@modelcontextprotocol/client/stdio")
      .StdioClientTransport,
  };
}

async function connect(config, notice) {
  const { file, kit, version, signal } = config;
  localFile(file);
  if (kit !== undefined) localFile(kit, true);
  const { Client, StdioClientTransport } = sdk();
  const client = new Client(
    { name: "firstecho", version: "1" },
    {
      versionNegotiation: {
        mode: version === MODERN ? { pin: version } : "legacy",
      },
    },
  );
  const record = { client, disconnected: false };
  client.onclose = () => {
    record.disconnected = true;
  };
  client.setNotificationHandler(
    "notifications/resources/updated",
    ({ params }) => {
      if (params.uri === URI) notice(record);
    },
  );
  const source =
    "import sys; sys.path.insert(0,sys.argv.pop(1)); from tools import offerwatch_renew_firstwindow_mcp as m; sys.exit(m.main())";
  const args = kit
    ? [kit, "mcp", file]
    : ["-c", source, path.resolve(__dirname, ".."), file];
  const transport = new StdioClientTransport({
    command: "python3",
    args: ["-I", "-B", "-S", ...args],
    cwd: path.dirname(file),
    stderr: "ignore",
    env: {},
    maxBufferSize: 65536,
  });
  const opts = { timeout: 5000, signal };
  try {
    await client.connect(transport, opts);
    requireValid(
      client.getNegotiatedProtocolVersion() === version &&
        client.getServerCapabilities()?.resources?.subscribe === true,
    );
    if (version === MODERN) {
      const handle = await client.listen(
        { resourceSubscriptions: [URI] },
        opts,
      );
      const list = handle.honoredFilter.resourceSubscriptions;
      requireValid(Array.isArray(list) && list.length === 1 && list[0] === URI);
      handle.closed.then(() => {
        record.disconnected = true;
      });
    } else await client.subscribeResource({ uri: URI }, opts);
    return record;
  } catch {
    await client.close().catch(() => {});
    throw new Error("FirstEcho subscription failed");
  }
}

/**
 * Subscribe and read before returning. The host returns "accepted" only after
 * it has taken responsibility for this revision. Another return or throw
 * permits another attempt. Abort is cooperative for callbacks already running.
 */
async function monitor({
  kit,
  file,
  onHint,
  version = MODERN,
  periodMs = 60000,
  signal,
}) {
  requireValid(
    typeof onHint === "function" &&
      [LEGACY, MODERN].includes(version) &&
      (periodMs === 0 || integer(periodMs, 100, 2147483647)) &&
      !signal?.aborted,
  );
  const control = new AbortController();
  const config = { file, kit, version, signal: control.signal };
  const metrics = {
    subscriptions: 0,
    notices: 0,
    ticks: 0,
    coalesced: 0,
    reads: 0,
    bytes: 0,
    errors: 0,
    duplicates: 0,
    delivered: 0,
    retries: 0,
    accepted: 0,
  };
  let active = null,
    stopped = false,
    closing,
    timer;
  let latest = 0,
    stamp = 0,
    wire,
    accepted = 0;
  let queued = null,
    running;
  function stop() {
    if (stopped) return closing;
    stopped = true;
    clearInterval(timer);
    queued = null;
    signal?.removeEventListener("abort", stop);
    closing = Promise.resolve()
      .then(() => active?.client.close())
      .catch(() => {});
    control.abort();
    return closing;
  }
  function notice(record) {
    if (stopped || record.disconnected || (active && record !== active)) return;
    metrics.notices++;
    void request("update");
  }
  async function read(reason) {
    if (stopped) return;
    if (!active || active.disconnected) {
      await active?.client.close().catch(() => {});
      active = null;
      if (stopped) return;
      const conn = await connect(config, notice);
      if (stopped) {
        await conn.client.close();
        return;
      }
      active = conn;
      if (metrics.subscriptions > 0) reason = "reconnect";
      metrics.subscriptions++;
    }
    metrics.reads++;
    const { contents } = await active.client.readResource(
      { uri: URI },
      { timeout: 5000, signal: control.signal, cacheMode: "bypass" },
    );
    if (stopped) return;
    requireValid(
      contents.length === 1 &&
        contents[0].uri === URI &&
        contents[0].mimeType === "application/json",
    );
    const raw = contents[0].text;
    metrics.bytes += Buffer.byteLength(raw);
    const hint = parseHint(raw);
    const [seq, at, , , until] = hint.now;
    requireValid(
      seq >= latest && at >= stamp && (seq !== latest || raw === wire),
    );
    latest = seq;
    stamp = at;
    wire = raw;
    const now = Date.now();
    requireValid(at * 1000 <= now && now < until * 1000);
    if (seq === accepted) {
      metrics.duplicates++;
      return;
    }
    metrics.delivered++;
    let answer;
    try {
      answer = await onHint(hint, { signal: control.signal, reason });
    } catch {
      // Never echo a private callback error to the seller, caller or logs.
    }
    if (stopped) return;
    if (answer === "accepted") {
      accepted = seq;
      metrics.accepted++;
    } else metrics.retries++;
  }
  // Every trigger during a read or handoff shares one follow-up read.
  function request(reason) {
    if (stopped) return Promise.resolve();
    if (queued !== null) metrics.coalesced++;
    queued = reason;
    if (!running)
      running = Promise.resolve().then(async () => {
        try {
          while (queued !== null && !stopped) {
            const next = queued;
            queued = null;
            try {
              await read(next);
            } catch {
              if (!stopped) metrics.errors++;
            }
          }
        } finally {
          running = undefined;
        }
      });
    return running;
  }
  signal?.addEventListener("abort", stop, { once: true });
  await request("start");
  if (stopped || !metrics.subscriptions) {
    await stop();
    throw new Error("FirstEcho subscription unavailable");
  }
  if (periodMs)
    timer = setInterval(() => {
      metrics.ticks++;
      void request("periodic");
    }, periodMs);
  return Object.freeze({
    stop,
    check: () => request("manual"),
    stats: () => ({ ...metrics }),
  });
}

module.exports = { monitor, parseHint, publicResponse };
