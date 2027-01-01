"use strict";
const bell = require("/lab/bell.cjs");
const view = require("/lab/visual.cjs");
const { createInterface } = require("node:readline");
async function measure(devices) {
  const dbs = devices.map((d) => d.dir + "/cart.sqlite");
  const workers = await Promise.all(
    devices.map((d, i) =>
      account.run(d.id, () => bell.openAccount(d.file, dbs[i])),
    ),
  );
  const batches = [],
    tasks = [],
    reviews = [],
    handles = [],
    pipes = [];
  let failed = false,
    stopped = false;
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
      const result = await bell.review(handle, 0, entry, {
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
          assert.ok(!req.signal.aborted && read(d.profile).active);
          assert.equal(req.event, "store-north-" + entry);
          assert.equal(req.sku, d.sku);
          assert.equal(offer.entry, entry);
          assert.equal(offer.total, 100000);
          const t = stamp();
          rec.callback = [
            t,
            offer.revision,
            offer.total,
            Date.now(),
            offer.until,
          ];
          view.post(d.id, offer.total, entry, t);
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

  try {
    for (const [i, d] of devices.entries()) {
      const path = "/tmp/prices-" + d.id;
      execFileSync("/usr/bin/mkfifo", ["-m", "600", path]);
      const fd = fs.openSync(path, "r+");
      pipes.push(fd);
      const h = await bell.listen({
        input: fd,
        market,
        watches: [
          {
            sku: d.sku,
            cap: caps[i],
            series: "store-north",
            guard: "subscription1",
          },
        ],
        onStop() {
          stopped = true;
        },
        onTrigger(handle, batch) {
          const { revision, atUs, stops, wakes } = batch;
          batches.push([i, revision, atUs, stamp(), stops, wakes]);
          for (const [slot, e] of stops) {
            assert.equal(slot, 0);
            view.post("close", d.id, e, stamp());
          }
          for (const [slot, e] of wakes) {
            assert.equal(slot, 0);
            assert.ok(e);
            tasks.push(
              invoke(handle, i, e).catch((err) => {
                console.error(err);
                failed = true;
              }),
            );
          }
        },
      });
      handles.push(h);
    }
    const accepted = [];
    view.arm();
    const start = stamp();
    view.begin(start);
    process.stdout.write(JSON.stringify({ ready: market }) + "\n");
    for await (const line of createInterface({ input: process.stdin })) {
      const [i, b64] = JSON.parse(line);
      const payload = Buffer.from(b64, "base64");
      assert.ok(payload.length <= 4096 && !failed && !stopped);
      const now = stamp();
      assert.equal(fs.writeSync(pipes[i], payload), payload.length);
      accepted.push([i, now, stamp(), payload.length]);
    }
    await Promise.all(tasks);
    assert.ok(!failed && !stopped);
    const stats = await Promise.all(handles.map((h) => h.stats()));
    view.post("end");
    const capture = await view.finish();
    return { batches, reviews, accepted, stats, capture, start, end: stamp() };
  } finally {
    await Promise.all(handles.map((h) => h.stop()));
    for (const fd of pipes) fs.closeSync(fd);
    await Promise.all(workers.map((w) => w.close()));
  }
}
