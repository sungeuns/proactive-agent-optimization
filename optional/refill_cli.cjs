"use strict";
// Local test peer only. Seller commands and isolated carts live in refill_cli.py.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const { createInterface } = require("node:readline");
const { setTimeout: delay } = require("node:timers/promises");
const W = require("../tools/meter_watch.cjs");
const { feed, reader, serve } = require("../tools/rejoin_serve.cjs");
const { run } = require("../tools/refill_agent.cjs");
const { unpack } = require("../tools/refill_feed.cjs");
const { createHash } = require("node:crypto");

async function main() {
  const [flag, name, stage] = process.argv.slice(2);
  assert(flag === "--lab" && ["once", "retry", "restart", "twice"].includes(name));
  const twice = name === "twice";
  assert(stage === "first" || (name === "restart" && stage === "resume"));
  const input = createInterface({ input: process.stdin });
  const lines = input[Symbol.asyncIterator]();
  const send = (x) => process.stdout.write(JSON.stringify(x) + "\n");
  const call = async (x) => {
    send(x);
    return JSON.parse((await lines.next()).value);
  };
  const file = name + "-agent.json";
  const load = () => JSON.parse(fs.readFileSync(file, "utf8"));
  const prior = stage === "resume" ? load() : null;
  const initial = W.read(name).record.view;
  const registeredAt = prior?.registeredAt ?? initial.observedAt;
  const scope = { store: "shop", country: "KR", currency: "KRW", edition: name };
  const items = ["A0", "A1", "A2", "A3", "A4"];
  const grants = items.map((item) => ({
    scope,
    item,
    approved: true,
    localId: "device-" + item,
    price: "110000",
    unitLimit: "97000",
    ceiling: "100000",
    depth: 2,
    format: "meter-1",
    maxAge: 4000,
    reserve: 100,
    registeredStep: 0,
    registeredAt,
    until: registeredAt + 60000,
    maxChecks: name === "once" ? 1 : 2,
  }));
  const session = {
    resumed: prior?.saved.state[3] ?? null,
    peak: 0,
    opens: 0,
    sparse: [],
    received: [],
    quotes: [],
    reports: [],
  };
  const source = feed();
  const sync = reader(name, source);
  assert(sync());
  let firstExpiry = prior?.saved.state[1];
  const { attach, publish } = source;
  source.publish = (v) => {
    const packet = publish(v);
    session.sparse.push(packet ? JSON.parse(packet)[7].length : 0);
    return packet;
  };
  source.attach = (res, repeated) => {
    assert.equal(res.req.url, twice ? "/twice" : "/offers");
    assert.equal(repeated, twice);
    if (session.opens) assert(Date.now() >= firstExpiry);
    else if (prior) assert(Date.now() < firstExpiry);
    const write = res.write.bind(res);
    let previous;
    res.write = (data, ...args) => {
      if (data.startsWith("data: ")) {
        const text = data.slice(6).trimEnd();
        (session.bytes ??= []).push(Buffer.byteLength(text));
        let x = JSON.parse(text);
        const v = W.read(name).record.view;
        if (twice) {
          if (v.step === 2) {
            assert.deepEqual(x, [
              "next-1",
              2,
              v.observedAt,
              v.validUntil,
              createHash("sha256").update(previous).digest("base64url"),
              null,
            ]);
            x = JSON.parse(previous);
            x.splice(3, 3, 2, v.observedAt, v.validUntil);
            assert.deepEqual(JSON.parse(unpack(previous, text)), x);
          }
          previous = text;
        }
        assert(x[4] <= Date.now() && Date.now() < x[5]);
        assert.equal(v.step, x[3]);
        assert.deepEqual(x[7], v.rows);
        session.received.push(v.step);
      }
      return write(data, ...args);
    };
    attach(res, repeated);
    session.opens++;
    session.peak = Math.max(session.peak, source.size());
  };
  const service = await serve({ source, sync, approved: true, port: 0 });
  const controller = new AbortController();
  let busy = false;
  const opts = {
    port: Number(new URL(service.url).port),
    grants,
    saved: prior?.saved,
    signal: controller.signal,
    retries: 0,
    recovery: twice ? "repeat" : "reopen",
    timeoutMs: 30000,
    concurrency: 1,
    save(saved, signal) {
      signal.throwIfAborted();
      fs.writeFileSync(file + ".part", JSON.stringify({ registeredAt, saved }), {
        flag: "wx",
        mode: 0o600,
        flush: true,
      });
      fs.renameSync(file + ".part", file);
    },
    async quote(task, signal) {
      signal.throwIfAborted();
      assert(!busy);
      busy = true;
      const { step, item } = task;
      const { saved } = load();
      assert.equal(saved.state[0], step);
      assert.equal(saved.state[3][items.indexOf(item)][0], step);
      assert(step === 1 || (step === 2 && task.at >= firstExpiry));
      const c = await call({ quote: [step, item] });
      const observedAt = Date.now();
      assert(task.at <= observedAt && observedAt < task.before);
      signal.throwIfAborted();
      assert.deepEqual(
        [c.status, c.sku, c.currency, c.count, c.tax, c.discount, c.coupon_applied],
        ["ready", item, "KRW", 1, 0, 0, false],
      );
      assert.deepEqual([task.price, task.total], [String(c.total - c.shipping), String(c.total)]);
      busy = false;
      const fault =
        step === 1 && item === "A0" ? "lost" : step === 1 && item === "A2" ? "unbound" : "ok";
      session.quotes.push([step, item, fault]);
      if (fault === "lost") return null;
      return {
        ...scope,
        item,
        step,
        forTask: fault === "unbound" ? { ...task } : task,
        quantity: c.count,
        available: true,
        observedAt,
        price: String(c.total - c.shipping),
        extra: String(c.shipping),
        total: String(c.total),
      };
    },
    async report(task, signal) {
      signal.throwIfAborted();
      const { step, item, total } = task;
      assert(Date.now() < task.before);
      assert.deepEqual(load().saved.state[3][items.indexOf(item)], [step, true, false]);
      session.reports.push([step, item, Number(total)]);
    },
  };
  const active = run(opts);
  const waitFor = async (ready) => {
    for (let i = 0; i < 500 && !ready(); i++) {
      await Promise.race([delay(10), active.then(() => assert.fail("early completion"))]);
    }
    assert(ready());
  };
  try {
    if (!prior) {
      await waitFor(() => source.size() === 1);
      assert(await call({ poll: 1 }));
      firstExpiry = W.read(name).record.view.validUntil;
      assert(sync());
      await waitFor(() => session.reports.length === 2);
      assert.equal(session.quotes.length, 4);
    }
    if (name === "restart" && !prior) {
      controller.abort();
      await assert.rejects(active, { name: "AbortError" });
      assert(Date.now() < firstExpiry);
      session.stopped = false;
    } else {
      assert(await call({ poll: 2 }));
      assert(sync());
      if (name !== "once") await waitFor(() => session.reports.length === (prior ? 2 : 4));
      assert(await call({ stop: true }));
      assert.equal(sync(), false);
      await active;
      assert.equal(source.size(), 0);
      const saved = load().saved;
      const opens = session.opens;
      await run({ ...opts, saved });
      assert.equal(session.opens, opens);
      assert.deepEqual(load().saved, saved);
      session.stopped = true;
    }
    session.slots = load().saved.state[3];
    send({ session });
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
