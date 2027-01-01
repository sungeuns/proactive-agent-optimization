"use strict";
// A local merchant, an MCP resource and one authorized follower. No network or OS alert.
const { spawn } = require("node:child_process");
const fs = require("node:fs");
const { join } = require("node:path");
const { tmpdir } = require("node:os");
const { createInterface } = require("node:readline");
const assert = require("node:assert/strict");

const bell = require("./unit.cjs");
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
      until: Number(process.argv[2]),
    };
    const account = await bell.openAccount(file, db, opts);
    stops.push(account.close);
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

    const prefs = {
      sku: "OW-A",
      guard: "registration1",
      cap: 196000,
      qty: 2,
      series: "local",
      repeat: true,
      returns: true,
      active: true,
    };
    const send = (...args) => console.log(JSON.stringify(args));
    let count = 0,
      visible = null;
    const tasks = [];
    async function inspect(handle, entry) {
      if (!prefs.active || !prefs.repeat || Date.now() >= market.until) return;
      // A fresh, single-use ticket is scoped to this explicit repeat permission.
      const at = Date.now();
      const row = {
        sku: prefs.sku,
        state: "active",
        receivedAt: at,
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
      let reads = 0,
        shown = null;
      const request = {
        runtime: {
          async readResource(...args) {
            const result = await runtime.readResource(...args);
            reads++;
            // Change the private quantity as the final MCP read returns.
            if (entry === 11 && reads === 3) prefs.qty = 1;
            return result;
          },
        },
        file,
        db,
        current: () => ({ ...prefs, receivedAt: at }),
        onDisplay(req, offer) {
          assert.ok(
            prefs.active &&
              !req.signal.aborted &&
              Date.now() < Math.min(req.until, offer.until),
          );
          assert.equal(req.event, "local-" + entry);
          assert.equal(shown, null);
          assert.equal(visible, null);
          visible = offer.entry;
          assert.ok(offer.reason === "price" || prefs.returns);
          assert.equal(offer.qty, prefs.qty);
          shown = [
            offer.entry,
            offer.revision,
            offer.total,
            offer.reason,
            offer.qty,
          ];
        },
        options: { ...opts, account, name: "prices" },
      };
      const result = await bell.review(handle, 0, entry, request);
      assert.equal(
        (await bell.review(handle, 0, entry, request)).display,
        "none",
      );
      send("review", entry, result.display, shown, reads);
    }
    const handle = await bell.listen({
      input: 0,
      market,
      watches: [prefs],
      format: "json",
      onStop() {
        send("stop", count);
      },
      onTrigger(h, b) {
        for (const [_, entry] of b.stops) {
          if (entry === visible) {
            visible = null;
            send("withdraw", b.revision, entry);
          }
        }
        for (const [i, entry, reason] of b.wakes) {
          assert.equal(i, 0);
          assert.deepEqual(
            [entry, reason],
            [
              [2, "price"],
              [7, "return"],
              [11, "return"],
            ][count],
          );
          count++;
          tasks.push(inspect(h, entry));
        }
      },
    });
    stops.push(handle.stop);
    send("ready");
    // Each checkpoint pauses the writer before the next frame. A nonbinding
    // limit changes the frame count but must not refresh the last complete quote.
    for (const [target, basis, shows, wakes] of [
      [3, 2, 2, 1],
      [4, 4, 2, 1],
      [6, 5, null, 1],
      [9, 9, null, 2],
    ]) {
      const deadline = Date.now() + 6000;
      while (true) {
        const [frames, , revision] = await handle.stats();
        if (frames === target) {
          assert.equal(revision, basis);
          assert.equal(count, wakes);
          assert.equal(visible, shows);
          send("observed", frames, revision, visible);
          break;
        }
        assert.ok(frames < target && Date.now() < deadline);
        await new Promise((resolve) => setTimeout(resolve, 5));
      }
    }
    const status = await handle.done;
    await Promise.all(tasks);
    assert.equal(status, 0);
    assert.equal(count, 3);
    assert.equal(prefs.active, true);
    assert.equal(prefs.returns, true);
    assert.equal(prefs.qty, 1);
    assert.equal(visible, null);
  } finally {
    await Promise.allSettled(stops.map((stop) => stop()));
    fs.rmSync(folder, { recursive: true, force: true });
  }
}
trial().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
