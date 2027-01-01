"use strict";
const bell = require("/lab/bell.cjs");
const view = require("/lab/visual.cjs");
async function measure(devices, arm, probe) {
  const [mode, period, phase] = arm;
  const dbs = devices.map(
    (d) => d.dir + "/" + mode + period + "-" + phase + ".sqlite",
  );
  const workers = await Promise.all(
    devices.map((d, i) =>
      account.run(d.id, () => bell.openAccount(d.file, dbs[i])),
    ),
  );
  const seller = view.boot(["-I", "-B", "-S", "/lab/prices.py"]);
  assert.equal(await seller.line(), "ready");
  const fifo = fs.openSync("/tmp/sales", "r");
  const batches = [],
    tasks = [],
    reviews = [],
    cases = [];
  let active = null,
    failed = false,
    stopped = false;
  const watches = devices.map((d) => ({
    sku: d.sku,
    cap: caps[d.id - 1],
    series: "store-north",
    guard: "subscription1",
  }));
  for (const d of devices) {
    publish(d, Date.now());
    write(d.profile, {
      ...read(d.profile),
      repeat: true,
      expires: market.until,
    });
  }
  async function invoke(handle, i, entry) {
    const d = devices[i],
      disk = dbs[i];
    return account.run(d.id, async () => {
      const rec = {
        id: d.id,
        entry,
        begin: stamp(),
        events: [],
        callback: null,
      };
      operations.set(d.id, rec.events);
      reviews.push(rec);
      // The simulated account explicitly authorizes each new crossing. Each
      // actual opportunity still requires its own, single-use MCP ticket.
      const permission = read(d.profile);
      assert.ok(
        permission.repeat &&
          permission.active &&
          permission.expires > Date.now(),
      );
      const ticket = Date.now();
      write(d.file, {
        format: "OfferWatch-Recheck-1",
        watches: [
          {
            sku: d.sku,
            state: "active",
            receivedAt: ticket,
            until: permission.expires,
            cost: 25,
            hint: { reviewAt: ticket },
          },
        ],
      });
      const result = await bell.review(handle, i, entry, {
        file: d.file,
        db: disk,
        current: (sku) => {
          assert.equal(account.getStore(), d.id);
          assert.equal(sku, d.sku);
          const p = read(d.profile);
          return {
            ...p,
            active: p.active && p.repeat && p.expires > Date.now(),
            receivedAt: ticket,
          };
        },
        runtime: {
          async readResource(name, uri) {
            const t = stamp();
            assert.equal(account.getStore(), d.id);
            assert.equal(name, d.name);
            assert.equal(uri, queue.uri);
            const res = await d.rt.readResource(name, uri);
            const end = stamp();
            assert.deepEqual(JSON.parse(res.contents[0].text), {
              state: "ready",
              items: [{ sku: d.sku }],
            });
            rec.events.push(["read", t, end, "ready"]);
            return res;
          },
        },
        onDisplay(req, offer) {
          assert.ok(active && !req.signal.aborted && read(d.profile).active);
          assert.equal(req.event, "store-north-" + entry);
          assert.equal(req.sku, d.sku);
          assert.equal(offer.entry, entry);
          assert.equal(offer.total, 89000);
          const t = stamp();
          rec.callback = [
            t,
            offer.revision,
            offer.total,
            Date.now(),
            offer.until,
          ];
          view.post(d.id, offer.total, d.sku, t);
        },
        options: {
          name: d.name,
          account: workers[i],
          timeoutMs: 5000,
          ttlMs: 2300,
        },
      });
      rec.state = result.state;
      rec.end = stamp();
    });
  }
  const childStart = stamp();
  const handle = await bell.listen({
    input: fifo,
    market,
    watches,
    mode,
    period,
    phase,
    onStop() {
      stopped = true;
    },
    onTrigger(h, batch) {
      const now = stamp();
      batches.push([batch.revision, batch.atUs, now, batch.stops, batch.wakes]);
      for (const [i, e] of batch.stops) {
        assert.ok(active);
        view.post("close", i + 1, e, stamp());
      }
      for (const [i, e] of batch.wakes)
        if (e !== null) {
          tasks.push(
            invoke(h, i, e).catch((err) => {
              console.error(err);
              failed = true;
            }),
          );
        }
    },
  });
  fs.closeSync(fifo);
  const ready = stamp();
  const cpu = process.cpuUsage();
  try {
    for (const name of probe
      ? ["both", "short"]
      : ["both", "A", "B", "gap", "short", "again"]) {
      active = name;
      view.arm();
      const start = stamp();
      view.begin(start);
      seller.write([market, name, start]);
      const frames = await seller.line();
      const capture = await view.finish();
      cases.push({ name, start, frames, capture, end: stamp() });
      active = null;
      assert.ok(!failed && !stopped);
    }
    await Promise.all(tasks);
    assert.ok(!failed && !stopped);
    const stats = await handle.stats();
    return {
      arm,
      childStart,
      ready,
      stats,
      cases,
      reviews,
      batches,
      hostCpu: process.cpuUsage(cpu),
    };
  } finally {
    await handle.stop();
    await seller.close();
    await Promise.all(workers.map((w) => w.close()));
  }
}
