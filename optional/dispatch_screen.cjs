"use strict";
// One disposable SQLite database per trial. Only the isolated Python CLI can
// supply a real checkout. No endpoint or external notifications.
const assert = require("node:assert/strict");
const { createInterface } = require("node:readline");
const { setImmediate: yieldTurn, setTimeout: wait } = require("node:timers/promises");
const { createHash } = require("node:crypto");
const { DatabaseSync } = require("node:sqlite");
const { chromium } = require("playwright");
const { open, setup } = require("./fold.cjs");
const { policy } = require("../tools/stamp_run.cjs");
const { watch, prepare, dispatch } = require("../tools/stamp_agent.cjs");
const S = require("../tools/stamp.js");
const R = require("../tools/rung.js");
const { recorder, project } = require("../tools/patrol.cjs");

async function compare(text, entries, mode) {
  if (mode === "fifo16Batch") return dispatch({ text, entries, parallel: 16 });
  if (["unitFirst", "upperFirst", "upper4Batch", "upper16", "upper16Batch"].includes(mode))
    return require("../tools/dispatch_first.cjs").readyFirst({
      text,
      entries,
      parallel: mode.startsWith("upper16") ? 16 : 4,
      order: mode === "unitFirst" ? "unit" : "upper",
    });
  if (!["direct", "chunk"].includes(mode)) return dispatch({ text, entries, parallel: 4 });
  const work = entries.map(({ config, saved, ...args }) => ({ agent: watch(config, saved), args }));
  const results = [],
    chunks = [];
  let next = 0;
  async function worker() {
    let count = 0;
    while (next < work.length) {
      const i = next++,
        j = Math.floor(i / 16);
      const { agent, args } = work[i];
      const input =
        mode === "direct"
          ? { text }
          : { offer: (chunks[j] ??= prepare(text, entries[i].config.method)) };
      try {
        results[i] = await agent.accept({ ...args, ...input });
      } catch (err) {
        assert.equal(err.name, "TimeoutError");
        results[i] = "failed";
      }
      if (++count % 8 === 0 && next < work.length) await yieldTurn();
    }
  }
  await Promise.all(Array.from({ length: 4 }, worker));
  return results;
}
const counts = (xs) =>
  Object.fromEntries([...new Set(xs)].sort().map((k) => [k, xs.filter((v) => k === v).length]));
function database(file, log) {
  const db = new DatabaseSync(file);
  db.exec(
    "PRAGMA journal_mode=WAL; PRAGMA synchronous=FULL; CREATE TABLE IF NOT EXISTS states (k TEXT PRIMARY KEY, record TEXT NOT NULL)",
  );
  assert.equal(db.prepare("PRAGMA journal_mode").get().journal_mode, "wal");
  assert.equal(db.prepare("PRAGMA synchronous").get().synchronous, 2);
  const put = db.prepare("INSERT OR REPLACE INTO states VALUES (?,?)");
  const get = db.prepare("SELECT record FROM states WHERE k=?");
  const queue = log?.batch ? require("../tools/dispatch_holds.cjs").newHolds(db) : undefined;
  return {
    queue,
    put: (k, x) => {
      if (log) log.single++;
      put.run(k, JSON.stringify(x));
      assert.equal(db.isTransaction, false);
    },
    get: (k) => {
      const r = get.get(k);
      return r ? JSON.parse(r.record) : undefined;
    },
    close: () => db.close(),
  };
}
async function trial(page, job, send, get) {
  const { samples, order, duration, width, n, mode, file } = job;
  const near = job.near ? {} : null;
  const link = job.leg === undefined || near ? null : { offer: [], trips: {} };
  async function travel(timing) {
    const at = Date.now();
    timing.push(at);
    while (Date.now() - at < job.leg) await wait(job.leg - (Date.now() - at));
    timing.push(Date.now());
  }
  if (link) {
    assert(job.standby && [0, 20, 50, 100, 150].includes(job.leg));
    await travel(link.offer);
  }
  const method = R.method(
    mode === "unit"
      ? "price"
      : mode === "html" || job.standby === "html"
        ? "totalSafe"
        : "totalJSON",
    500,
  );
  const history = recorder();
  samples.forEach(history.push);
  const frame = project(history.finish(), "special").at(-1);
  const sample = samples.at(-1);
  const source = frame.map(([p, f], j) => [sample[2].items[j][0], p, f]);
  const rows = source.concat(
    Array.from({ length: width - 8 }, (_, i) => ["S" + i, job.dense ? 9700 : 13000 + i, 301]),
  );
  const items = Array(n).fill(null);
  for (let i = 0; i < 4; i++) items[Math.round((i * (n - 1)) / 3)] = order[i];
  const rest = rows.map((r) => r[0]).filter((item) => !order.includes(item));
  for (let i = 0, k = 0; i < n; i++) if (!items[i]) items[i] = rest[k++];
  assert.equal(new Set(items).size, n);
  const log =
    /^(upper4|upper16|fifo16)/.test(mode) || job.log
      ? { batch: mode.endsWith("Batch"), groups: [], single: 0, peak: 0 }
      : null;
  let db = database(file, log);
  // The post-edit lab includes publication and page setup in its deadline.
  const start = job.standby ? sample[0] : Date.now() + 250,
    until = start + duration;
  const configs = items.map((item) => ({
    ...policy(method, item, samples[0][0], until),
    localId: item,
    checks: 1,
    maxAge: 60000,
  }));
  const state = S.next(null, {
    market: configs[0].market,
    at: sample[0],
    until,
    rows,
    approved: true,
  });
  const text = R.pack(state, R.parse(method));
  const built = Date.now();
  await page.evaluate(setup, { items: source.map((r) => r[0]), start, duration });
  if (near)
    await page.evaluate((skus) => {
      window.grants = new Map(skus.map((sku) => [sku, { consent: true, version: 1 }]));
    }, order);
  if (job.standby) assert(start <= built);
  else assert(Date.now() < start);
  const pending = new Map(),
    outstanding = [],
    events = {},
    errors = [];
  let writes = 0,
    replaying = false;
  const entries = () =>
    configs.map((config) => {
      const k = config.item;
      const entry = {
        config,
        signal: new AbortController().signal,
        saved: db.get(k),
        async save(x, signal) {
          assert(!replaying);
          if (db.queue && x.state.spent === 0) {
            const size = await db.queue(k, x, signal);
            if (size) log.groups.push(size);
          } else db.put(k, x);
          writes++;
          if (!k.startsWith("S"))
            (events[k] ??= []).push(["write", Date.now(), x.state.spent, x.state.done]);
        },
        async quote(request, signal) {
          const check = db.get(k).state;
          assert(
            request.item === k &&
              request.before === until &&
              check.spent === 1 &&
              !check.done &&
              !pending.has(k),
          );
          assert(!replaying && !k.startsWith("S"));
          signal.throwIfAborted();
          if (link) {
            await travel((link.trips[k] = []));
            signal.throwIfAborted();
          }
          const q = Promise.withResolvers();
          pending.set(k, q);
          if (log) log.peak = Math.max(log.peak, pending.size);
          outstanding.push(q.promise);
          events[k].push(["quote", Date.now()]);
          send({ item: k });
          const { at, row } = await q.promise;
          if (link) await travel(link.trips[k]);
          signal.throwIfAborted();
          return { forRequest: request, observedAt: at, row };
        },
        async report(notice, signal) {
          assert(
            !replaying && db.get(k).state.done && notice.item === k && notice.before === until,
          );
          signal.throwIfAborted();
          events[k].push(["report", Date.now(), notice.total]);
          if (near) {
            // One simulated hop from a trusted personal host. Exercise the
            // device's own consent and active edition after transfer.
            const trip = (near[k] = { times: [] });
            const delivery = travel(trip.times);
            if (job.cancel && order.slice(0, 2).includes(k)) {
              trip.changed = await page.evaluate(
                ({ sku, withdraw }) => {
                  const grant = window.grants.get(sku);
                  if (withdraw) grant.consent = false;
                  else grant.version++;
                  return Date.now();
                },
                { sku: k, withdraw: k === order[0] },
              );
            }
            await delivery;
            if (signal.aborted) trip.status = "timeout";
            signal.throwIfAborted();
            trip.status = await page.evaluate(
              ({ v, version }) => {
                const grant = window.grants.get(v.item);
                if (!grant?.consent) return "revoked";
                if (grant.version !== version) return "superseded";
                if (Date.now() >= v.before) return "expired";
                window.put([[v.item, v.total]]);
                return "accepted";
              },
              { v: notice, version: 1 },
            );
            return;
          }
          const p = page.evaluate((v) => {
            if (Date.now() < v.before && window.put) window.put([[v.item, v.total]]);
          }, notice);
          outstanding.push(p);
          await p;
        },
      };
      for (const key of ["save", "quote", "report"]) {
        const fn = entry[key];
        entry[key] = async (...args) => {
          try {
            return await fn(...args);
          } catch (e) {
            if (e.name !== "TimeoutError") errors.push(e);
            throw e;
          }
        };
      }
      return entry;
    });
  const inbox = (async () => {
    while (true) {
      const m = await get();
      if (m.end) return;
      const p = pending.get(m.item);
      assert(p);
      pending.delete(m.item);
      p.resolve(m);
    }
  })();
  try {
    await wait(Math.max(0, start - Date.now()));
    const begin = Date.now();
    const outcomes = await compare(text, entries(), mode);
    const finish = Date.now();
    await Promise.all(outstanding);
    assert.equal(pending.size, 0);
    send({ done: true });
    await inbox;
    const screen = await page.evaluate(() => window.result);
    db.close();
    db = database(file);
    replaying = true;
    const replay = await compare(text, entries(), mode);
    assert(replay.every((r) => ["closed", "duplicate", "late"].includes(r)));
    assert.deepEqual(errors, []);
    const checks = items.filter((k) => db.get(k)?.state.spent).length;
    const approved = items.filter((k) => db.get(k)?.state.done).length;
    return {
      start,
      until,
      built,
      begin,
      finish,
      writes,
      checks,
      approved,
      events,
      ...(log ? { log } : {}),
      ...(link ? { link } : {}),
      ...(near ? { transfers: near } : {}),
      screen,
      outcomes: counts(outcomes),
      replay: counts(replay),
      bytes: text.length,
      sha256: createHash("sha256").update(text).digest("hex"),
    };
  } finally {
    db.close();
  }
}
async function main() {
  assert.deepEqual(process.argv.slice(2), ["--lab"]);
  const input = createInterface({ input: process.stdin }),
    it = input[Symbol.asyncIterator]();
  const get = async () => {
    const m = await it.next();
    assert(!m.done);
    return JSON.parse(m.value);
  };
  const send = (m) => process.stdout.write(JSON.stringify(m) + "\n");
  const browser = await chromium.launch(),
    errors = [];
  try {
    const page = await open(browser, errors);
    send({
      ready: {
        chromium: browser.version(),
        node: process.version,
        sqlite: process.versions.sqlite,
      },
    });
    for (;;) {
      const job = await get();
      if (!job) break;
      const data = await trial(page, job, send, get);
      assert.deepEqual(errors, []);
      send(data);
    }
  } finally {
    await browser.close();
    input.close();
  }
}
main().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
