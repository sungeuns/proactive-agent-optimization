"use strict";
// Pipe peer for rejoin_cli.py, run inside its private disposable working directory.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const { createInterface } = require("node:readline");
const { setTimeout: delay } = require("node:timers/promises");
const W = require("../tools/meter_watch.cjs");
const { feed, reader, serve } = require("../tools/rejoin_serve.cjs");
const { run } = require("../tools/rejoin_agent.cjs");

async function main() {
  assert.deepEqual(process.argv.slice(2), ["--lab"]);
  const input = createInterface({ input: process.stdin });
  const stream = input[Symbol.asyncIterator]();
  const read = async () => JSON.parse((await stream.next()).value);
  const send = (data) => process.stdout.write(JSON.stringify(data) + "\n");
  const source = feed();
  const sync = reader("private", source);
  const service = await serve({ source, sync, approved: true, port: 0 });
  const scope = { store: "shop", country: "KR", currency: "KRW", edition: "winter" };
  const config = {
    scope,
    approved: true,
    localId: "owned",
    item: "A0",
    price: "110000",
    unitLimit: "97000",
    ceiling: "100000",
    depth: 2,
    format: "meter-1",
    registeredStep: 0,
    maxAge: 3000,
    reserve: 100,
  };
  let candidate, control, task, restored;
  const steps = [],
    stopSteps = [];
  const joined = Promise.withResolvers();
  const waiting = Promise.withResolvers();
  const opts = {
    port: Number(new URL(service.url).port),
    config,
    signal: new AbortController().signal,
    retries: 0,
    timeoutMs: 15000,
    save(snapshot) {
      const [step, at, observed, closed, , deadline] = snapshot.state;
      assert(observed <= at && at < deadline && deadline - observed === 3000);
      steps.push([step, closed]);
      fs.writeFileSync("checkpoint-" + steps.length, JSON.stringify(snapshot), {
        flag: "wx",
        mode: 0o600,
      });
      if (step === 3) joined.resolve();
    },
    async quote(t, signal) {
      signal.throwIfAborted();
      assert.deepEqual(steps, [
        [3, false],
        [4, false],
      ]);
      assert.equal(task, undefined);
      assert.deepEqual([t.item, t.step, t.price, t.total], ["A0", 4, "97000", "100000"]);
      task = t;
      send({ quote: t.item, step: t.step });
      const c = await read();
      const observedAt = Date.now();
      signal.throwIfAborted();
      assert(t.at <= observedAt && observedAt < t.before);
      assert.deepEqual(c, {
        status: "ready",
        sku: t.item,
        currency: "KRW",
        decimals: 0,
        count: 1,
        coupon_applied: false,
        shipping: 3000,
        discount: 0,
        tax: 0,
        total: 100000,
      });
      return {
        ...scope,
        item: c.sku,
        step: t.step,
        forTask: t,
        quantity: c.count,
        available: true,
        observedAt,
        price: String(c.total - c.shipping),
        extra: String(c.shipping),
        total: String(c.total),
      };
    },
  };
  try {
    for (let step = 0; step <= 4; step++) {
      assert.equal(await read(), step);
      const { state, view } = W.read("private").record;
      assert.equal(state.step, step);
      assert.deepEqual(state.initial, Array(5).fill(110000));
      if (!step) {
        config.registeredAt = view.observedAt;
        config.until = config.registeredAt + 60000;
      }
      assert(sync());
      if (!step) {
        // Exercise an actual connection before the privately requested
        // disconnect. Nothing is on sale yet, so enrollment is the last state.
        const controller = new AbortController();
        const first = run({ ...opts, signal: controller.signal });
        for (let i = 0; i < 100 && !source.size(); i++) await delay(10);
        assert.equal(source.size(), 1);
        controller.abort();
        await assert.rejects(first, { name: "AbortError" });
        for (let i = 0; i < 100 && source.size(); i++) await delay(10);
        assert.deepEqual(steps, []);
      }
      if (step < 3) assert.equal(source.size(), 0);
      if (step === 3) {
        candidate = run(opts);
        await Promise.race([
          joined.promise,
          candidate.then(() => assert.fail("premature completion")),
        ]);
        assert.equal(source.size(), 1);
        assert.equal(task, undefined);
      }
      if (step === 4) {
        const result = await candidate;
        assert(result && result === task && result.before === view.validUntil);
        assert.deepEqual(steps, [
          [3, false],
          [4, false],
          [4, true],
        ]);
        const saved = JSON.parse(fs.readFileSync("checkpoint-3", "utf8"));
        restored = await run({ ...opts, saved });
        assert.equal(restored, null);
        assert.equal(steps.length, 3);
        // Keep a second, never-eligible watch open to verify stop delivery.
        control = run({
          ...opts,
          config: { ...config, item: "A4", localId: "control" },
          save(snapshot) {
            const [n, , , closed] = snapshot.state;
            stopSteps.push([n, closed]);
            waiting.resolve();
          },
          quote: () => assert.fail("unexpected cart"),
        });
        await Promise.race([waiting.promise, control.then(() => assert.fail("missing control"))]);
        assert.deepEqual(stopSteps, [[4, false]]);
      }
      send({ step, slack: view.validUntil - Date.now(), candidate: task?.total ?? null });
    }
    assert.equal(await read(), "stop");
    assert.equal(sync(), false);
    assert.equal(await control, null);
    assert.deepEqual(stopSteps, [
      [4, false],
      [4, true],
    ]);
    assert.equal(source.size(), 0);
    send({ stopped: true, restored });
  } finally {
    input.close();
    process.stdin.pause();
    await service.close();
  }
}

if (require.main === module)
  main().catch((error) => {
    console.error(error);
    process.exitCode = 1;
  });
