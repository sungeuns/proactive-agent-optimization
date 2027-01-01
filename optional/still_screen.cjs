"use strict";
// Local synthetic trials only. A process writes the 4 paired counterfactuals
// into an isolated database. Its successor sees only approved public documents.
const assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
const { randomUUID } = require("node:crypto");
const { DatabaseSync } = require("node:sqlite");
const { readFileSync, realpathSync } = require("node:fs");
const { createServer } = require("node:http");
const { once } = require("node:events");
const { createInterface } = require("node:readline");
const { setup } = require("./fold.cjs");
const S = require("../tools/stamp.js");
const R = require("../tools/rung.js");
const Still = require("../tools/still.cjs");
const arms = { store: [8, "html"], pair: [2, "html"], item: [1, "html"], json: [1, "json"] };
const names = Object.keys(arms);
const option = R.spec("totalJSON", 500);
function db(file) {
  const d = new DatabaseSync(file);
  d.exec("PRAGMA journal_mode=WAL; PRAGMA synchronous=FULL");
  assert.equal(d.prepare("PRAGMA synchronous").get().synchronous, 2);
  return d;
}
function save({ file, grants, documents, receipts }) {
  const d = db(file);
  const w = d.prepare("INSERT INTO pending (slot,body) VALUES (?,?)");
  for (const { row, sku, checked } of receipts) {
    assert.equal(d.prepare("SELECT sku FROM reserved WHERE sku=?").get(sku).sku, sku);
    for (const arm of Object.keys(documents)) {
      const [, format] = arms[arm];
      const saved = Still.keep({
        grant: grants[sku],
        text: documents[arm],
        format,
        quote: row,
        checked,
      });
      w.run(arm + "." + sku, JSON.stringify(saved));
    }
  }
  const count = d.prepare("SELECT count(*) n FROM pending").get().n;
  d.close();
  process.stdout.write(JSON.stringify({ saved: count, at: Date.now() }));
}
async function local(handle) {
  const prefix = "/" + randomUUID() + "/",
    errors = [];
  const server = createServer((req, res) => {
    res.setHeader("Cache-Control", "no-store");
    res.setHeader("Referrer-Policy", "no-referrer");
    res.setHeader("X-Content-Type-Options", "nosniff");
    res.setHeader(
      "Content-Security-Policy",
      "default-src 'none'; style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'",
    );
    if (
      req.method !== "GET" ||
      req.headers.host !== server.address().address + ":" + server.address().port ||
      !req.url.startsWith(prefix)
    ) {
      res.writeHead(404).end();
      return;
    }
    Promise.resolve()
      .then(() => handle(req.url.slice(prefix.length), res))
      .catch((err) => {
        errors.push(err);
        console.error(err);
        if (!res.headersSent) res.writeHead(500);
        res.end();
      });
  });
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  return {
    base: "http://127.0.0.1:" + server.address().port + prefix,
    async close() {
      const closed = once(server, "close");
      server.close();
      server.closeAllConnections();
      await closed;
      assert.deepEqual(errors, []);
    },
  };
}
const html =
  '<!doctype html><html lang="ko"><meta charset="utf-8"><link rel="icon" href="data:,"><title>재접속 실험</title><style>main{display:grid;grid-template-columns:repeat(5,1fr);gap:10px}article{padding:16px;background:#f0f5f2;font:18px system-ui}strong{display:block;font-size:22px;min-height:36px}</style><h1>배송비 포함 확인 금액</h1><main></main></html>';
async function trial(browser, job, get, send) {
  const { name, items, file, initial } = job;
  const market = ["example", name, "KRW", "special"];
  const solo = job.solo;
  assert(!solo || ["item", "pool", "inline", "repair"].includes(solo));
  const prior = !solo || ["item", "repair"].includes(solo);
  const channels = solo ? ["json"] : names;
  const until = initial.at + 60000;
  const grants = Object.fromEntries(
    items.map((item) => [
      item,
      {
        approved: true,
        market,
        item,
        budget: 10000,
        grant: "allow-" + item,
        at: initial.at,
        until,
        keep: name === "expired" ? 200 : 20000,
      },
    ]),
  );
  let state = S.next(null, { ...initial, market, until, approved: true });
  const advance = (sample) => {
    state = S.next(state, { ...sample, market, until, approved: true });
  };
  const docs = () => Object.fromEntries(names.map((k) => [k, Still.publish(state, ...arms[k])]));
  const reads = [],
    networkErrors = [];
  let publicFiles = docs(),
    arrive;
  const seller = await local((key, res) => {
    assert(names.includes(key));
    const body = publicFiles[key];
    reads.push([state[3], key, Date.now(), Buffer.byteLength(body)]);
    res.setHeader("Content-Type", key === "json" ? "application/json" : "text/html");
    res.end(body);
  });
  const device = await local((key, res) => {
    if (key === "") {
      res.setHeader("Content-Type", "text/html; charset=utf-8");
      return res.end(html);
    }
    assert.equal(key, "arrive");
    res.setHeader("Content-Type", "application/x-ndjson");
    return arrive(res);
  });
  async function loadPublic() {
    const bodies = await Promise.all(
      channels.map(async (key) => {
        const r = await fetch(seller.base + key, { cache: "no-store", redirect: "error" });
        assert(r.ok);
        return [key, await r.text()];
      }),
    );
    const all = Object.fromEntries(bodies);
    if (!solo) assert.deepEqual(Still.decode(all.item, "html"), Still.decode(all.json, "json"));
    return all;
  }
  const ctx = await browser.newContext({
    serviceWorkers: "block",
    viewport: { width: 1280, height: 900 },
  });
  await ctx.route("**/*", (route) =>
    route.request().url().startsWith(device.base) ? route.continue() : route.abort(),
  );
  async function tab() {
    const page = await ctx.newPage();
    page.on("pageerror", (e) => networkErrors.push(String(e)));
    await page.goto(device.base);
    return page;
  }
  async function quotes(skus, receive) {
    const outstanding = new Set(skus);
    for (const sku of skus) send({ sku });
    while (outstanding.size) {
      const result = await get();
      assert(outstanding.delete(result.sku));
      receive(result);
    }
    send({ done: true });
  }
  try {
    const subscription = await tab();
    await subscription.evaluate((ids) => {
      localStorage.setItem("allowed", JSON.stringify(ids));
    }, items);
    await subscription.close();
    send({ disconnected: Date.now() });
    advance(await get());
    publicFiles = docs();
    const documents = prior ? await loadPublic() : {};
    const early = prior ? Still.decode(documents.json, "json") : null;
    const d = db(file);
    d.exec(
      "CREATE TABLE reserved(sku TEXT PRIMARY KEY);CREATE TABLE pending(slot TEXT PRIMARY KEY,body TEXT NOT NULL);CREATE TABLE claimed(slot TEXT PRIMARY KEY);CREATE TABLE deferred(sku TEXT PRIMARY KEY)",
    );
    for (const key of prior ? items : []) {
      const row = early[6].find((r) => r[0] === key);
      assert(row[1] !== null && row[2] <= grants[key].budget);
      d.prepare("INSERT INTO reserved VALUES (?)").run(key);
    }
    d.close();
    const receipts = [];
    await quotes(prior ? items : [], (x) => receipts.push(x));
    // Close the actual writer before processing any new editions.
    const child = spawnSync(process.execPath, [__filename, "--save"], {
      input: JSON.stringify({ file, grants, documents, receipts }),
      timeout: 5000,
      encoding: "utf8",
    });
    assert.equal(child.status, 0, child.stderr);
    const saved = JSON.parse(child.stdout);
    assert.equal(saved.saved, receipts.length * channels.length);
    send(saved);
    const { changes, complete } = await get();
    changes.forEach(advance);
    publicFiles = docs();
    const page = await tab();
    const allowed = await page.evaluate(
      (withdraw) => {
        const keep = JSON.parse(localStorage.getItem("allowed")).filter((k) => k !== withdraw);
        localStorage.setItem("allowed", JSON.stringify(keep));
        return keep;
      },
      name === "revoke" ? items[0] : "",
    );
    for (const k of items) grants[k].approved = allowed.includes(k);
    const modes = solo ? ["single"] : [...names, "fresh"];
    const status = Object.fromEntries([...names, "fresh"].map((m) => [m, {}]));
    const label = (kind, sku) => (solo ? "single" : kind) + "." + sku;
    const times = {},
      events = [];
    let calls = 0;
    arrive = async (res) => {
      const pass = ++calls;
      const connection = db(file);
      try {
        const body = await loadPublic();
        const head = state[3];
        const now = Date.now();
        const batch = [];
        function claim(slot, total) {
          const changed = connection
            .prepare("INSERT OR IGNORE INTO claimed VALUES (?)")
            .run(slot).changes;
          if (changed) {
            events.push([slot, Date.now(), total]);
            batch.push([slot, total]);
          }
        }
        function flush() {
          if (batch.length) res.write(JSON.stringify(batch.splice(0)) + "\n");
        }
        for (const { slot, body: raw } of connection
          .prepare("SELECT * FROM pending ORDER BY slot")
          .all()) {
          const [arm, sku] = slot.split(".");
          const pending = JSON.parse(raw);
          const verdict = Still.review({
            grant: grants[sku],
            saved: pending,
            current: body[arm],
            head,
            now,
            complete,
          });
          if (pass === 1) status[arm][sku] = verdict;
          if (verdict === "ready") claim(label(arm, sku), pending.quote[2]);
        }
        flush();
        const deferred = [];
        const fresh = Still.decode(body.json, "json");
        for (const k of items) {
          const g = grants[k];
          const row = fresh[6].find((r) => r[0] === k);
          if (solo === "item" || (solo === "repair" && status.json[k] === "ready")) continue;
          if (!g.approved) status.fresh[k] = "revoked";
          else if (row[1] === null || row[2] > g.budget) status.fresh[k] = "outside";
          else if (connection.prepare("INSERT OR IGNORE INTO deferred VALUES (?)").run(k).changes)
            deferred.push(k);
        }
        if (pass === 1) {
          times.read = now;
          times.request = Date.now();
          await quotes(deferred, ({ sku, row, checked }) => {
            const grant = grants[sku];
            const receipt = Still.keep({
              grant,
              text: body.json,
              format: "json",
              quote: row,
              checked,
            });
            assert(
              receipt.quote[0] === sku &&
                R.matches(
                  option,
                  fresh[6].find((r) => r[0] === sku),
                  row[2],
                ),
            );
            status.fresh[sku] = "ready";
            claim(label("fresh", sku), row[2]);
            flush();
          });
          times.complete = Date.now();
        } else assert.equal(deferred.length, 0);
        res.end();
      } finally {
        connection.close();
      }
    };
    const duration = job.short ? 700 : 1200;
    const layout = items.flatMap((k) => modes.map((m) => m + "." + k));
    const start = Date.now();
    await page.evaluate(setup, { items: layout, start, duration });
    const received = await page.evaluate(async () => {
      const marks = [Date.now()];
      const reply = await fetch("arrive", { cache: "no-store" });
      if (!reply.ok) throw Error("No response");
      const reader = reply.body.pipeThrough(new TextDecoderStream()).getReader();
      let rest = "";
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        const lines = (rest + value).split("\n");
        rest = lines.pop();
        for (const line of lines) {
          const rows = JSON.parse(line);
          marks.push([Date.now(), rows.length]);
          if (window.put) window.put(rows);
        }
      }
      if (rest) throw Error("Partial reply");
      return marks;
    });
    const screen = await page.evaluate(() => window.result);
    await page.close();
    const again = await tab();
    const replay = await again.evaluate(async () => {
      const r = await fetch("arrive", { cache: "no-store" });
      if (!r.ok) throw Error("Replay failed");
      return (await r.text()).length;
    });
    await again.close();
    assert.equal(calls, 2);
    assert.deepEqual(networkErrors, []);
    const counts = modes.map(
      (m) =>
        screen.runs.filter(([slot, , a, b]) => slot.startsWith(m + ".") && b - a >= 500).length,
    );
    return { start, duration, reads, status, events, times, received, screen, replay, counts };
  } finally {
    await ctx.close();
    await Promise.all([seller.close(), device.close()]);
  }
}
async function main() {
  if (process.argv[2] === "--save") {
    const args = JSON.parse(readFileSync(0, "utf8"));
    assert.equal(realpathSync(args.file), args.file);
    assert.equal(
      require("node:path").dirname(require("node:path").dirname(args.file)),
      require("node:path").resolve(__dirname, ".."),
    );
    assert(/\/\.still-[a-z0-9_-]+\/case-\d+\.sqlite$/.test(args.file));
    save(args);
    return;
  }
  assert.deepEqual(process.argv.slice(2), ["--lab"]);
  const io = createInterface({ input: process.stdin });
  const it = io[Symbol.asyncIterator]();
  async function get() {
    const row = await it.next();
    assert(!row.done);
    return JSON.parse(row.value);
  }
  const send = (x) => process.stdout.write(JSON.stringify(x) + "\n");
  const { chromium } = require("playwright");
  const browser = await chromium.launch();
  try {
    send({
      ready: {
        node: process.version,
        chromium: browser.version(),
        sqlite: process.versions.sqlite,
      },
    });
    for (;;) {
      const job = await get();
      if (!job) break;
      send(await trial(browser, job, get, send));
    }
  } finally {
    io.close();
    await browser.close();
  }
}
main().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
