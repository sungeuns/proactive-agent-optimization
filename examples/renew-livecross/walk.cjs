"use strict";
// A local merchant, an MCP resource and one authorized follower. No network or OS alert.
const { spawn, execFileSync } = require("node:child_process");
const fs = require("node:fs");
const { join } = require("node:path");
const { tmpdir } = require("node:os");
const { createInterface } = require("node:readline");
const assert = require("node:assert/strict");
const { setTimeout: pause } = require("node:timers/promises");
const cast = require("./livecross.cjs");
const queue = require("./readyqueue.cjs");

async function trial() {
  // Read the file once in the local account. No watch details go to either seller encoder.
  const args = process.argv.slice(2),
    check = args[0] === "--check";
  if (check) args.shift();
  if (!args.length) args.push(join(__dirname, "sample.csv"), "100000");
  if (args.length !== 2) throw Error("Usage: node walk.cjs [file.csv cap]");
  const [csv, cap] = args;
  const input = JSON.parse(
    execFileSync(
      "/usr/bin/python3",
      [
        "-I",
        "-B",
        "-S",
        "-c",
        String.raw`
import json,runpy,sys,io,csv
app=runpy.run_path(sys.argv[1])
with open(sys.argv[2],"rb") as f:
    data=f.read(app["LIMIT"]+1)
ref=app["compare"](data,app["number"](sys.argv[3]))
raw=list(csv.reader(io.StringIO(data.decode("utf-8-sig")),strict=True))[1:]
print(json.dumps([ref,[[int(s) if s else None for s in r[1:3]] for r in raw]]))
`,
        join(__dirname, "replay.py"),
        csv,
        cap,
      ],
      { env: {}, maxBuffer: 2048000, timeout: 5000 },
    ),
  );
  const [expected, values] = input;
  if (expected.windows.some((w) => w.end - w.start > 128))
    throw Error("This example requires a wake at least once per 128 releases");
  const folder = fs.mkdtempSync(join(tmpdir(), "offerwatch-"));
  const file = join(folder, "w.json");
  const db = join(folder, "q.sqlite");
  const stops = [];
  const opts = { python: "/usr/bin/python3", timeoutMs: 5000 };
  function pipe(command, args) {
    const child = spawn(command, args, {
      env: {},
      stdio: ["pipe", "pipe", "inherit"],
      timeout: 180000,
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
      codes: ["OW-A", "OW-B"],
      until: Date.now() + 180000,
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

    const store = pipe(opts.python, [
      "-I",
      "-B",
      "-S",
      join(__dirname, "window.py"),
    ]);
    let previous = null;
    const shown = [];
    let bytes = 0;
    async function row(amounts) {
      while (previous && Date.now() <= previous[1]) await pause(1);
      return [(previous?.[0] ?? 0) + 1, Date.now(), amounts];
    }
    async function release(amounts, fragment = false) {
      const current = await row(amounts);
      source.write({ ...market, previous, current });
      const data = [
        await source.line(),
        await source.line(),
        await source.line(),
      ];
      assert.equal(data[2], "");
      const packet = Buffer.from(data.join("\n") + "\n");
      bytes += packet.length;
      if (fragment)
        assert.equal((await feed.push(packet.subarray(0, 5))).state, "waiting");
      const answer = await feed.push(fragment ? packet.subarray(5) : packet);
      assert.equal(answer.revision, current[0]);
      previous = current;
    }
    async function seal(rows) {
      store.write({ market, rows });
      return Buffer.from(await store.line(), "base64");
    }
    function register() {
      const data = {
        sku: "OW-A",
        state: "active",
        receivedAt: Date.now(),
        until: market.until,
        cost: 25,
        hint: { reviewAt: previous[1] },
      };
      fs.writeFileSync(
        file + ".next",
        JSON.stringify({ format: "OfferWatch-Recheck-1", watches: [data] }),
        { flag: "wx", mode: 0o600 },
      );
      fs.renameSync(file + ".next", file);
    }
    let guard = "grant1",
      active = true;
    const inspect = (rt = runtime) =>
      watch.review(
        rt,
        file,
        db,
        {
          current(sku) {
            const w = JSON.parse(fs.readFileSync(file, "utf8")).watches[0];
            return {
              sku,
              cap: expected.cap,
              guard,
              active: active && w.sku === sku && w.state === "active",
              receivedAt: w.receivedAt,
            };
          },
          onDisplay(req, offer) {
            assert.ok(!req.signal.aborted && Date.now() < req.until);
            assert.equal(req.event, "trial-" + offer.entry);
            shown.push([offer.entry, offer.revision, offer.total]);
          },
        },
        { ...opts, account, ttlMs: 2300 },
      );
    await release(values[0], true);
    register();
    assert.equal((await inspect()).state, "baseline");
    for (const w of expected.windows) {
      const path = [previous];
      for (let i = w.start; i < w.end; i++) {
        previous = await row(values[i]);
        path.push(previous);
      }
      const packet = await seal(path);
      bytes += packet.length;
      const answer = await feed.resume(packet);
      assert.equal(answer.revision, w.end);
      register();
      assert.equal((await inspect()).state, w.entry ? "won" : "quiet");
      assert.equal((await inspect()).state, "seen");
    }
    assert.deepEqual(
      shown,
      expected.windows
        .filter((w) => w.entry)
        .map((w) => [w.entry, w.end, w.current]),
    );
    console.log(
      JSON.stringify({
        releases: values.length,
        wakes: expected.wakes,
        bytes,
        reads: seq - 1,
        shown,
        notifications: 0,
      }),
    );
    if (check) {
      assert.equal(expected.cap, 100000);
      const high = [119000, 75000],
        low = [89000, 75000];
      async function race(stage, action, won) {
        await release(high);
        register();
        await inspect();
        await release(low);
        register();
        const before = shown.length;
        let reads = 0;
        const decision = await inspect({
          async readResource(...args) {
            if (++reads === stage) {
              assert.equal((await inspect()).state, "waiting");
              await action();
            }
            return runtime.readResource(...args);
          },
        });
        assert.equal(shown.length - before, Number(won));
        if (won) {
          assert.equal(decision.display, "returned");
          assert.deepEqual(shown.at(-1), [previous[0] - 1, previous[0], 89000]);
        }
        active = true;
      }
      for (const stage of [1, 2, 3]) {
        await race(stage, () => release([89000, 76000]), true);
        await race(stage, () => release(high), false);
        await race(
          stage,
          async () => {
            await release(high);
            await release(low);
          },
          false,
        );
        await race(
          stage,
          () => {
            active = false;
          },
          false,
        );
      }
      await release(high);
      register();
      await inspect();
      await release(low);
      register();
      guard = "grant2";
      assert.equal((await inspect()).state, "baseline");
      const stale = await seal([previous, await row(high)]);
      assert.equal((await feed.resume(stale)).state, "ready");
      assert.equal((await feed.resume(stale)).state, "hold");
      assert.equal((await inspect()).state, "hold");
      console.log(
        "12 interleavings, changed grant and replay rejection passed",
      );
    }
    feed.disconnect();
  } finally {
    await Promise.allSettled(stops.map((stop) => stop()));
    fs.rmSync(folder, { recursive: true, force: true });
  }
}
trial().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
