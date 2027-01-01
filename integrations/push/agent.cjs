"use strict";
const path = require("node:path");
const { setTimeout: sleep } = require("node:timers/promises");
const { Client } = require("@modelcontextprotocol/client");
const { StdioClientTransport } = require("@modelcontextprotocol/client/stdio");
const {
  EventsClientExtension,
} = require("@modelcontextprotocol/client/ext/events");
const { requireValue, openState, now } = require("./state.cjs");
const { binding } = require("./binding.cjs");
const { watch: watchDirectory, writeFileSync } = require("node:fs");
const { watch } = require("./watch.cjs");

function publicConfig(env) {
  return Object.fromEntries(
    Object.entries(env).filter(([key]) =>
      /^(OW_(SOURCE|SUBJECT|RESOURCE_(URL|SECRET|READ_TOKEN)|SKU|MERCHANT|PORT|STATE_DIR|DELIVERY_KRW|WOO_(SECRET|PRODUCT_ID|QUOTE_URL|READ_TOKEN))|SHOPIFY_(SHOP|PRODUCT_ID|VARIANT_ID|CLIENT_SECRET|ACCESS_TOKEN|CLIENT_ID))$/.test(
        key,
      ),
    ),
  );
}
async function run(env, options = {}) {
  const { tool, event, args } = binding(env);
  const db = openState(env.OW_STATE_DIR);
  const grant = watch(db, env);
  const report = options.report ?? ((msg) => console.log(JSON.stringify(msg)));
  const counts = { streams: 0, polls: 0, reads: 0 };
  const stats = () => ({ ...counts });
  const source = new EventsClientExtension();
  const client = new Client(
    { name: "offerwatch-agent", version: "0.1.0" },
    {
      versionNegotiation: { mode: { pin: "2026-07-28" } },
      extensions: [source],
    },
  );
  const transport = new StdioClientTransport({
    command: process.execPath,
    args: [options.entry ?? path.join(__dirname, "server.cjs")],
    env: { ...publicConfig(env), ...options.labEnv },
    stderr: "inherit",
  });
  const send = transport.send.bind(transport);
  transport.send = (msg, ...args) => {
    if (msg.method) {
      if (msg.method === "events/stream") counts.streams++;
      if (msg.method === "events/poll") counts.polls++;
      if (msg.method === "tools/call") counts.reads++;
      requireValue(msg.method !== "events/poll");
    }
    return send(msg, ...args);
  };
  let subscription,
    deadline,
    changes,
    closed = false,
    disconnected = false;
  const stop = new AbortController();
  const halt = () => stop.abort();
  const failed = () => {
    if (!closed) {
      disconnected = true;
      halt();
    }
  };
  async function waitForEvent(iterator) {
    let cancel;
    const stopped = new Promise((resolve) => {
      cancel = () => resolve(null);
    });
    stop.signal.addEventListener("abort", cancel, { once: true });
    try {
      return await Promise.race([iterator.next(), stopped]);
    } finally {
      stop.signal.removeEventListener("abort", cancel);
    }
  }
  const arm = () => {
    const ms = (grant.get().expires - now()) * 1000;
    if (ms <= 0) return halt();
    deadline = setTimeout(arm, Math.min(ms, 2147483647));
  };
  async function sync(hint) {
    for (let attempt = 0; attempt < 3; attempt++) {
      if (stop.signal.aborted || !grant.eligibleToRead())
        return { decision: "stop", reason: "inactive" };
      if (attempt) await sleep(200 * attempt);
      if (stop.signal.aborted || !grant.eligibleToRead())
        return { decision: "stop", reason: "inactive" };
      const response = await client.callTool({ name: tool, arguments: args });
      if (response.isError) continue;
      if (stop.signal.aborted) return { decision: "stop", reason: "inactive" };
      const outcome = grant.commit(response.content[0].text, hint);
      if (outcome.decision !== "retry") return outcome;
    }
    throw new Error("Unable to reconcile. Restart with the same watch.");
  }
  async function finish(outcome) {
    requireValue(!disconnected);
    if (outcome.alert) {
      const { kind, ...fields } = outcome.alert;
      report({ kind: "alert", ...fields, ...(kind ? { rule: kind } : {}) });
      if (env.OW_OPENCLAW_PORT) {
        try {
          await require("./openclaw.cjs").wake(outcome.alert, env);
          report({ kind: "host", admitted: true });
        } catch {
          report({ kind: "host", admitted: false });
        }
      }
      return true;
    }
    if (
      outcome.decision === "stop" ||
      (outcome.decision === "baseline" && outcome.reason !== "active")
    ) {
      report({ kind: "stopped", reason: outcome.reason });
      return true;
    }
    return false;
  }
  try {
    const status = grant.enroll();
    // A cancellation file only wakes the process. SQLite is authoritative.
    changes = watchDirectory(env.OW_STATE_DIR, (_, name) => {
      if (!closed && name === "revoked" && !grant.eligibleToRead()) halt();
    });
    changes.on("error", failed);
    options.signal?.addEventListener("abort", halt, { once: true });
    if (!grant.eligibleToRead()) {
      report({ kind: "stopped", reason: status });
      return stats();
    }
    arm();
    process.once("SIGTERM", halt);
    process.once("SIGINT", halt);
    await client.connect(transport);
    client.onclose = failed;
    requireValue(source.supported);
    const catalog = await source.list();
    requireValue(
      catalog.events.some(
        (x) => x.name === event && x.delivery.includes("push"),
      ),
    );
    subscription = await source.subscribe({
      name: event,
      arguments: args,
      delivery: "push",
      onGap: failed,
    });
    requireValue(subscription.deliveryMode === "push");
    // The bridge commits its floor before emitting. A later change therefore
    // invalidates a pending response even while this iterator is busy reading.
    const iterator = subscription[Symbol.asyncIterator]();
    const initial = await sync();
    if (await finish(initial)) return stats();
    report({
      kind: "ready",
      delivery: "push",
      version: initial.version,
      ...stats(),
    });
    while (!stop.signal.aborted) {
      const next = await waitForEvent(iterator);
      if (!next || next.done) break;
      if (!grant.eligibleToRead()) break;
      if (!grant.note(next.value)) continue;
      const result = await sync(next.value);
      if (await finish(result)) return stats();
      report({ kind: "observation", ...result, ...stats() });
    }
    if (disconnected || (!stop.signal.aborted && grant.eligibleToRead()))
      throw new Error("Stream ended");
    return stats();
  } finally {
    closed = true;
    options.signal?.removeEventListener("abort", halt);
    changes?.close();
    clearTimeout(deadline);
    process.removeListener("SIGTERM", halt);
    process.removeListener("SIGINT", halt);
    try {
      if (subscription) await subscription.cancel();
    } finally {
      await client.close();
      db.close();
    }
  }
}
function local(action, env) {
  const db = openState(env.OW_STATE_DIR);
  try {
    const g = watch(db, env);
    if (action === "revoke") {
      const revoked = g.revoke();
      if (revoked)
        writeFileSync(path.join(env.OW_STATE_DIR, "revoked"), "", {
          mode: 0o600,
        });
      return { revoked };
    }
    if (action === "inbox") {
      const w = g.get(),
        r = g.receipt();
      const status =
        w && ["active", "pending"].includes(w.status) && w.expires <= now()
          ? "expired"
          : (w?.status ?? "absent");
      return {
        status,
        receipt: r ? { ...JSON.parse(r.payload), checked: r.checked } : null,
      };
    }
    throw new Error("Unknown action");
  } finally {
    db.close();
  }
}
if (require.main === module) {
  const action = process.argv[2];
  Promise.resolve()
    .then(async () => {
      if (action === "watch")
        console.log(
          JSON.stringify({ kind: "closed", ...(await run(process.env)) }),
        );
      else console.log(JSON.stringify(local(action, process.env)));
    })
    .catch(() => {
      console.error(
        "Watch unavailable. Check configuration or reconnect with the same watch ID to recover.",
      );
      process.exitCode = 1;
    });
}
module.exports = { run, local, publicConfig };
