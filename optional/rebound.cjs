"use strict";
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const { createInterface } = require("node:readline");
const fs = require("node:fs"),
  path = require("node:path"),
  os = require("node:os");
const { setup } = require("./fold.cjs");
const { schedule } = require("../tools/rebound.cjs");
const { launch, table } = require("./rebound_sink.cjs");
const send = (msg) => process.stdout.write(JSON.stringify(msg) + "\n");
const modes = ["low", "two", "html", "pull", "all", "fast"];
function packets(history, rows) {
  const one = [],
    two = [];
  for (const [id, price] of rows) {
    const series = history.get(id);
    series.push(price);
    for (const [k, target] of [
      [1, one],
      [2, two],
    ]) {
      if (schedule(series, k).at(-1) === series.length - 1) target.push([id, price]);
    }
  }
  return {
    low: JSON.stringify(one),
    two: JSON.stringify(two),
    html: table(two),
    all: JSON.stringify(rows),
  };
}
async function run() {
  assert.equal(process.argv[2], "--lab");
  const rl = createInterface({ input: process.stdin }),
    it = rl[Symbol.asyncIterator]();
  const read = async () => JSON.parse((await it.next()).value);
  const base = fs.mkdtempSync(path.join(os.tmpdir(), "ow-rebound-"));
  const clients = new Map(),
    lost = new Map();
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({
      offline: true,
      serviceWorkers: "block",
      viewport: { width: 2560, height: 1920 },
    });
    const errors = [];
    page.on("request", () => errors.push("request"));
    page.on("pageerror", (e) => errors.push(e.message));
    await page.setContent(
      `<!doctype html><html lang="ko"><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline'"><title>저장 후 재시작</title><style>body{font:12px/16px monospace}main{display:grid;grid-template-columns:repeat(18,minmax(0,1fr));gap:5px}article{background:#f1f3f6;padding:3px}strong{display:block;font:17px/24px system-ui;min-height:24px}</style><main></main></html>`,
    );
    send({
      ready: {
        node: process.version,
        chromium: browser.version(),
        sqlite: process.versions.sqlite,
      },
    });
    const { keys, stops } = await read();
    const labels = [],
      ids = ["A0", "A1", "B0", "B1"];
    const past = new Map(keys.map((k) => [k, []]));
    for (const name of ["A", "B"])
      for (const m of modes) for (const k of keys) labels.push(name + m + "." + k);
    async function boot(id) {
      assert(!clients.has(id));
      const child = await launch(base, id);
      clients.set(id, child);
      return child.opened;
    }
    for (const id of ids) assert.deepEqual(await boot(id), { state: [0, 0], head: 0 });
    send({ count: labels.length });
    let rev = 0;
    for (;;) {
      const initial = await read();
      if (!initial) break;
      assert.equal(initial.begin, ++rev);
      const start = Date.now(),
        end = start + 4000;
      await page.evaluate(setup, { items: labels, start, duration: 4000 });
      assert(
        await page.evaluate(() =>
          [...document.querySelectorAll("article")].every((el) => {
            const r = el.getBoundingClientRect();
            return (
              r.x >= 0 &&
              r.y >= 0 &&
              r.right <= innerWidth &&
              r.bottom <= innerHeight &&
              el.scrollWidth <= el.clientWidth
            );
          }),
        ),
      );
      send({ start });
      const actual = await read();
      const at = Date.now();
      assert.deepEqual(Object.keys(actual), keys);
      const bodies = packets(
        past,
        keys.map((k) => [k, actual[k][2]]),
      );
      const bytes = Object.fromEntries(
        Object.entries(bodies).map(([k, v]) => [k, Buffer.byteLength(v)]),
      );
      const records = {},
        jobs = {};
      async function advance(id) {
        const quick = id[1] === "1",
          stop = stops[id[0]],
          wake = !quick && rev === stop + 1;
        const record = (records[id] = {});
        if (wake) record.boot = await boot(id);
        const { low, two, html, all } = bodies;
        const note = {
          rev,
          start,
          end,
          bodies: quick ? { fast: low } : { low, two, html, pull: wake ? all : low, all },
        };
        const push = async (note) => clients.get(id).rpc({ op: "save", note });
        const saved = (record.saved = await push(note));
        record.stored = Date.now();
        assert(!saved.duplicate && saved.head === rev);
        if (rev === stop) {
          // The harness sees a durable commit. Withhold it from the mock
          // publisher, then kill before the worker can spend any grant.
          lost.set(id, note);
          record.killed = await clients.get(id).close(true);
          clients.delete(id);
          if (!quick) return;
          record.boot = await boot(id);
        }
        if (lost.has(id)) {
          const old = lost.get(id);
          const duplicate = (record.replayed = await push(old));
          record.replayRev = old.rev;
          record.replayAt = Date.now();
          assert(duplicate.duplicate && duplicate.head === rev);
          lost.delete(id);
        }
        const cmd = { op: "reserve", rev, approved: true };
        const claim = await clients.get(id).rpc(cmd);
        record.counts = claim.state;
        assert.deepEqual(await clients.get(id).rpc(cmd), { jobs: {}, state: claim.state });
        for (const [m, v] of Object.entries(claim.jobs)) jobs[id[0] + m] = v;
      }
      await Promise.all(ids.map(advance));
      const ordered = {};
      for (const id of Object.keys(jobs).sort()) ordered[id] = jobs[id];
      send({ at, bytes, records, jobs: ordered, ready: Date.now() });
      const receipts = [];
      for (;;) {
        const delivery = await read();
        if (delivery.done) break;
        const { name, rows } = delivery;
        const received = Date.now();
        const mode = name.slice(1),
          id = name[0] + (mode === "fast" ? "1" : "0");
        assert.deepEqual(Object.keys(rows), ordered[name]);
        const rpc = clients.get(id).rpc;
        const cmd = { op: "finish", mode, rows, approved: true, rev };
        const { good } = await rpc(cmd);
        assert.deepEqual(await rpc(cmd), { good: [] });
        const confirmed = Date.now();
        if (good.length)
          await page.evaluate(
            (xs) => window.put(xs),
            good.map(([key, v]) => [name[0] + key, v]),
          );
        receipts.push([name, received, confirmed, good.length]);
      }
      const screen = await page.evaluate(() => window.result);
      assert.deepEqual(errors, []);
      send({ screen, receipts });
    }
  } finally {
    rl.close();
    await Promise.all([...clients.values()].map((c) => c.close()));
    await browser.close();
    fs.rmSync(base, { recursive: true, force: true });
  }
}
run().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
