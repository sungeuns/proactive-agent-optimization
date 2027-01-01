"use strict";
// A local merchant, an MCP resource and one authorized follower. No network or OS alert.
const { spawn } = require("node:child_process");
const fs = require("node:fs");
const { join } = require("node:path");
const { tmpdir } = require("node:os");
const { createInterface } = require("node:readline");
const assert = require("node:assert/strict");
const { setTimeout: pause } = require("node:timers/promises");
const cast = require("./readycast.cjs");
const queue = require("./readyqueue.cjs");

async function trial() {
  const folder = fs.mkdtempSync(join(tmpdir(), "offerwatch-"));
  const file = join(folder, "w.json");
  const db = join(folder, "q.sqlite");
  const stops = [];
  const opts = { python: "/usr/bin/python3", timeoutMs: 5000 };
  function pipe(command, args) {
    const child = spawn(command, args, {
      env: {},
      stdio: ["pipe", "pipe", "inherit"],
      timeout: 24000,
    });
    child.stdin.on("error", () => {});
    const done = new Promise((res) => {
      child.once("close", res);
      child.once("error", () => res(null));
    });
    stops.push(async () => {
      child.stdin.end();
      await done;
    });
    const lines = createInterface({ input: child.stdout })[
      Symbol.asyncIterator
    ]();
    return {
      write(obj) {
        child.stdin.write(JSON.stringify(obj) + "\n");
      },
      async line() {
        const { done, value } = await lines.next();
        assert.equal(done, false);
        return value;
      },
    };
  }
  try {
    const market = {
      shop: "seller",
      zone: "north",
      block: "fixed",
      codes: ["OW-A"],
      until: Date.now() + 60000,
    };
    const reader = await cast.openReader(opts);
    stops.push(reader.close);
    const account = await cast.openAccount(file, db, opts);
    stops.push(account.close);
    const source = pipe(opts.python, [
      "-I",
      "-B",
      "-S",
      join(__dirname, "publish.py"),
      "--ready",
    ]);
    assert.equal(await source.line(), ":keep");
    assert.equal(await source.line(), "");
    const config = queue.server(file, opts);
    const resource = pipe(config.command, config.args);
    let seq = 0;
    async function rpc(method, params) {
      const id = ++seq;
      resource.write({ id, jsonrpc: "2.0", method, params });
      const msg = JSON.parse(await resource.line());
      assert.equal(msg.id, id);
      assert.ok(msg.result);
      return msg.result;
    }
    await rpc("initialize", {
      protocolVersion: "2025-11-25",
      clientInfo: { name: "local-test", version: "1" },
      capabilities: {},
    });
    resource.write({ jsonrpc: "2.0", method: "notifications/initialized" });
    const runtime = {
      readResource(name, uri) {
        assert.equal(name, "prices");
        assert.equal(uri, queue.uri);
        return rpc("resources/read", { uri });
      },
    };
    const feed = cast.create(market, { ...opts, reader });
    const watch = cast.follow(feed, "OW-A", "trial");
    const shown = [];
    const states = [];
    let previous = null;
    for (const [n, value] of [105000, 100000, 99000, 100001, 99000].entries()) {
      await pause(5);
      const at = Date.now();
      const current = [n + 1, at, [value]];
      source.write({ ...market, previous, current });
      const data = [
        await source.line(),
        await source.line(),
        await source.line(),
      ];
      assert.equal(data[2], "");
      const packet = Buffer.from(data.join("\n") + "\n");
      const answer = await feed.push(packet);
      assert.equal(answer.revision, n + 1);
      previous = current;
      const row = {
        sku: "OW-A",
        state: "active",
        receivedAt: Date.now(),
        until: market.until,
        cost: 25,
        hint: { reviewAt: at },
      };
      fs.writeFileSync(
        file + ".next",
        JSON.stringify({ format: "OfferWatch-Recheck-1", watches: [row] }),
        { flag: "wx", mode: 0o600 },
      );
      fs.renameSync(file + ".next", file);
      const inspect = () =>
        watch.review(
          runtime,
          file,
          db,
          {
            current(sku) {
              const w = JSON.parse(fs.readFileSync(file, "utf8")).watches[0];
              return {
                sku,
                cap: 100000,
                guard: "grant1",
                active: w.sku === sku && w.state === "active",
                receivedAt: w.receivedAt,
              };
            },
            onDisplay(req, offer) {
              assert.ok(!req.signal.aborted && Date.now() < req.until);
              shown.push([offer.revision, offer.total]);
            },
          },
          { ...opts, account, ttlMs: 2300 },
        );
      states.push((await inspect()).state);
      assert.equal((await inspect()).state, "seen");
    }
    feed.disconnect();
    assert.deepEqual(states, ["baseline", "won", "quiet", "quiet", "won"]);
    assert.deepEqual(shown, [
      [2, 100000],
      [5, 99000],
    ]);
    console.log(
      JSON.stringify({ states, shown, reads: seq - 1, notifications: 0 }),
    );
  } finally {
    await Promise.allSettled(stops.map((stop) => stop()));
    fs.rmSync(folder, { recursive: true, force: true });
  }
}
trial().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
