"use strict";
// Local test of stale displays. An isolated TLS origin and a prerecorded shop.
const fs = require("node:fs"),
  path = require("node:path"),
  https = require("node:https"),
  crypto = require("node:crypto"),
  assert = require("node:assert/strict");
const { continuous } = require("../tools/offerwatch_renew_finishline.js");
const root = path.resolve(__dirname, "..");
const scripts = [
  "offerwatch_renew_finishline.js",
  "offerwatch_renew_crossing.js",
  "offerwatch_renew_crossing_check.js",
].map((n) => path.join(root, "tools", n));
const hash = (s) => crypto.createHash("sha256").update(s).digest("hex");
const stages = {
  stable: 0,
  early: 100,
  soon: 240,
  late: 650,
  revoke: 240,
  lost: 100,
};
const lanes = ["snapshot", "check", "push", "both"];
const sleep = (t) =>
  new Promise((resolve) => setTimeout(resolve, Math.max(0, t)));
function source(live) {
  const bytes = fs.readFileSync(
    path.join(
      root,
      live ? "ground.json" : "results/measured/catch-renew-crossing.json",
    ),
  );
  assert.equal(
    hash(bytes),
    "a27c51948d20c06ba9e235785f4c6859daf99d8fbc0f8aa3f189ad3bb8a94bf9",
  );
  return JSON.parse(bytes).runs.map(({ worlds: w }) => {
    const a = w.plain.groups["04524"].bills["OW-A"],
      b = w.fee.groups["04524"].bills["OW-A"],
      old = w.plain.frames[1].carts["04524"]["OW-A"];
    assert.deepEqual([old.total, a.total, b.total], [101000, 100000, 100001]);
    return {
      total: a.total,
      next: b.total,
      unit: a.unit,
      delivery: a.shipping,
      old: old.unit,
    };
  });
}
function packet(s, rev) {
  const t = s.start,
    p = s.price,
    at = t + (rev === 3 ? 0 : s.changed);
  return JSON.stringify([
    ["OfferWatch1", "Lab", "04524", rev, at, t + 1750],
    ["P", "OW-A", 2, t - 100, p.old, p.delivery, 1, t + 500],
    ["P", "OW-A", rev, at, p.unit, p.delivery, 1, t + 1750],
    [
      "Q",
      "OW-A",
      201,
      rev === 3 ? p.total : p.next,
      rev === 3 ? t + s.issued : at,
    ],
  ]);
}
const etag = (body) => '"' + hash(body) + '"';
async function observe({ test, lanes }) {
  document.body.replaceChildren();
  const signal = new EventSource("/events");
  let arrived = null,
    revoked = null,
    start;
  const views = lanes.map((name, i) => {
    const node = document.createElement("p");
    document.body.appendChild(node);
    return {
      node,
      name,
      checks: i % 2 === 1,
      listen: i >= 2,
      seen: [],
      http: [],
    };
  });
  const clear = (v) => {
    v.node.textContent = "";
  };
  await new Promise((resolve, reject) => {
    signal.onerror = () => reject(Error("SSE"));
    signal.onmessage = (e) => {
      if (e.data === "ready") return resolve();
      arrived = Date.now() - start;
      for (const v of views)
        if (v.listen) {
          v.gate?.invalidate(Number(e.data));
          clear(v);
        }
    };
  });
  start = Date.now();
  const elapsed = () => Date.now() - start;
  const after = (t, f) => setTimeout(f, Math.max(0, t - elapsed()));
  if (test === "revoke")
    after(240, () => {
      revoked = elapsed();
      for (const v of views) {
        v.gate?.revoke("OW-A");
        clear(v);
      }
    });
  const frames = [];
  let done = false;
  function sample() {
    if (done) return;
    const ms = elapsed();
    frames.push(ms);
    for (const v of views) {
      const b = v.node.getBoundingClientRect();
      if (
        v.node.textContent &&
        b.height > 0 &&
        b.top >= 0 &&
        b.bottom <= innerHeight &&
        document.elementFromPoint(b.x + 5, b.y + 10) === v.node
      )
        v.seen.push([ms, v.node.textContent]);
    }
    requestAnimationFrame(sample);
  }
  requestAnimationFrame(sample);
  await window.begin(start);
  async function read(v, tag) {
    const at = elapsed(),
      r = await fetch("/offers", {
        credentials: "omit",
        cache: "no-store",
        headers: tag ? { "If-None-Match": tag } : {},
      });
    const text = await r.text(),
      id = r.headers.get("ETag");
    v.http.push({ at, end: elapsed(), code: r.status, tag: id });
    return { id, text, code: r.status };
  }
  await Promise.all(
    views.map(async (v) => {
      const first = await read(v);
      const scope = { shop: "Lab", zone: "04524", html: false };
      const gate = (v.gate = QuoteCheck.attach(first.text, scope, {
        publicTerms: true,
        now: Date.now,
        allowed: () => revoked === null,
        recheck: v.checks
          ? async () => {
              const r = await read(v, first.id);
              return r.code === 304 && r.id === first.id;
            }
          : undefined,
      }));
      if (arrived !== null && v.listen) gate.close();
      if (revoked !== null) gate.revoke("OW-A");
      const checks = {
        status: "check",
        items: [
          { sku: "OW-A", revision: 3, total: 100000, until: start + 1750 },
        ],
      };
      v.result = await FinishLine.run(
        { ...scope, checks },
        {
          now: Date.now,
          allowed: gate.allowed,
          cart: gate.cart,
          show: (row) => {
            if (!gate.allowed(row)) return false;
            v.node.textContent = row.sku + " · " + row.total + "원";
            v.draw = elapsed();
            return true;
          },
        },
      );
    }),
  );
  await new Promise((resolve) => after(1710, resolve));
  for (const v of views) {
    v.gate.close();
    clear(v);
  }
  await new Promise((resolve) => after(1750, resolve));
  done = true;
  signal.close();
  return {
    arrived,
    revoked,
    frames,
    views: views.map(({ name, result, http, draw, seen }) => ({
      name,
      result,
      http,
      draw: draw ?? null,
      seen,
    })),
    end: elapsed(),
    blank: !document.body.innerText.trim(),
  };
}
async function measure() {
  assert.equal(root, "/lab");
  assert.deepEqual(Object.keys(require("node:os").networkInterfaces()), ["lo"]);
  const prices = source(true);
  require("node:child_process").execFileSync(
    "openssl",
    [
      "req",
      "-x509",
      "-nodes",
      "-newkey",
      "rsa:2048",
      "-days",
      "1",
      "-subj",
      "/CN=127.0.0.1",
      "-addext",
      "subjectAltName=IP:127.0.0.1",
      "-keyout",
      "/tmp/key",
      "-out",
      "/tmp/cert",
    ],
    { stdio: "ignore" },
  );
  let state, stream;
  const server = https.createServer(
    { key: fs.readFileSync("/tmp/key"), cert: fs.readFileSync("/tmp/cert") },
    async (req, res) => {
      assert.equal(req.method, "GET");
      assert.equal(req.socket.remoteAddress, "127.0.0.1");
      assert(!req.headers.cookie && !req.headers.authorization);
      const s = state;
      res.setHeader("Cache-Control", "no-store");
      if (req.url === "/") {
        res.setHeader("Content-Type", "text/html; charset=utf-8");
        res.end(
          "<!doctype html><style>p{font:22px sans-serif;padding:8px}</style><body></body>",
        );
        return;
      }
      if (req.url === "/events") {
        stream = res;
        res.setHeader("Content-Type", "text/event-stream");
        res.write("data: ready\n\n");
        return;
      }
      if (req.url !== "/offers") {
        res.writeHead(404);
        res.end();
        return;
      }
      const tag = req.headers["if-none-match"] || null;
      const log = {
        tls: req.socket.getProtocol(),
        begin: Date.now() - s.start,
        tag,
      };
      s.wire.push(log);
      await sleep((tag ? log.begin + 90 : 20) - (Date.now() - s.start));
      s.issued ??= Date.now() - s.start;
      log.at = Date.now() - s.start;
      log.revision = s.changed === null ? 3 : 4;
      const body = packet(s, log.revision);
      log.etag = etag(body);
      log.code = log.etag === tag ? 304 : 200;
      await sleep((tag ? log.at + 90 : 180) - (Date.now() - s.start));
      log.end = Date.now() - s.start;
      res.writeHead(log.code, {
        "Content-Type": "application/json",
        ETag: log.etag,
      });
      res.end(log.code === 304 ? "" : body);
    },
  );
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  const browser = await require("playwright").chromium.launch({
    executablePath: "/chrome/chrome-headless-shell",
    args: ["--disable-dev-shm-usage", "--no-sandbox"],
  });
  const d = {
    browser: browser.version(),
    hashes: scripts.map((p) => hash(fs.readFileSync(p))),
    cases: [],
  };
  try {
    const page = await browser.newPage({ ignoreHTTPSErrors: true });
    await page.goto("https://127.0.0.1:" + server.address().port);
    for (const p of scripts) await page.addScriptTag({ path: p });
    await page.exposeFunction("begin", (t) => {
      const s = state,
        events = stream;
      s.start = t;
      if (s.test !== "stable" && s.test !== "revoke")
        setTimeout(
          () => {
            s.changed = Date.now() - t;
            if (s.test !== "lost")
              setTimeout(() => {
                s.sent = Date.now() - t;
                events.write("data: 4\n\n");
              }, 90);
          },
          Math.max(0, t + stages[s.test] - Date.now()),
        );
    });
    for (const [rep, price] of prices.entries()) {
      let list = Object.keys(stages);
      if (rep) list.reverse();
      for (const test of list) {
        state = { rep, price, test, changed: null, sent: null, wire: [] };
        state.page = await page.evaluate(observe, { test, lanes });
        d.cases.push(state);
        stream.end();
        console.log(
          rep,
          test,
          state.issued,
          state.changed,
          state.page.arrived,
          state.page.views.map((v) => v.seen.length),
        );
      }
    }
    fs.writeFileSync("/out/run.json", JSON.stringify(d) + "\n", { flag: "wx" });
  } finally {
    await browser.close();
    server.close();
  }
}
function validate(d) {
  const prices = source(false);
  assert.deepEqual(
    d.hashes,
    scripts.map((p) => hash(fs.readFileSync(p))),
  );
  assert.equal(d.browser, "153.0.8010.12");
  assert.equal(d.cases.length, 12);
  const out = [];
  for (const [i, s] of d.cases.entries()) {
    const p = s.page,
      rep = i < 6 ? 0 : 1;
    assert.equal(s.rep, rep);
    assert.deepEqual(s.price, prices[rep]);
    assert.equal(s.test, Object.keys(stages)[rep ? 11 - i : i]);
    assert(p.end >= 1748 && p.blank && p.frames.length > 65);
    assert(
      p.frames.every(
        (v, j) =>
          Number.isInteger(v) &&
          v >= 0 &&
          v <= p.end &&
          (!j || v >= p.frames[j - 1]),
      ),
    );
    assert(s.issued >= 18 && s.issued <= 60);
    const changed = !["stable", "revoke"].includes(s.test);
    const cut = changed ? s.changed : p.revoked;
    if (changed) assert(Math.abs(cut - stages[s.test]) < 30);
    else assert.equal(s.changed, null);
    if (s.test === "revoke") assert(Math.abs(p.revoked - 240) < 30);
    else assert.equal(p.revoked, null);
    if (changed && s.test !== "lost") {
      assert(
        s.sent >= cut + 87 &&
          p.arrived >= s.sent - 2 &&
          p.arrived < s.sent + 50,
      );
    } else assert(s.sent === null && p.arrived === null);
    const old = etag(packet(s, 3));
    // A delivered invalidation can close the gate before the first fetch resolves.
    const stopped = p.arrived !== null && p.arrived < p.views[3].http[0].end;
    assert.equal(s.wire.length, stopped ? 5 : 6);
    assert.equal(s.wire.filter((w) => w.tag === null).length, 4);
    for (const w of s.wire) {
      assert.equal(w.tls, "TLSv1.3");
      assert(w.begin >= 0 && w.at >= w.begin && w.end >= 178);
      if (w.tag)
        assert(w.tag === old && w.at >= w.begin + 88 && w.end >= w.at + 88);
      else assert(w.at >= s.issued && w.at < 60);
      assert.equal(w.revision, changed && w.at >= cut ? 4 : 3);
      assert.equal(w.etag, etag(packet(s, w.revision)));
      assert.equal(w.code, w.etag === w.tag ? 304 : 200);
    }
    assert.deepEqual(
      p.views.map((v) => v.name),
      lanes,
    );
    const wire = s.wire.slice();
    for (const [j, v] of p.views.entries()) {
      assert.equal(v.http.length, j === 3 && stopped ? 1 : 1 + (j % 2));
      for (const [idx, h] of v.http.entries()) {
        const n = wire.findIndex(
          (w) =>
            w.tag === (idx ? old : null) &&
            w.etag === h.tag &&
            w.code === h.code &&
            w.begin >= h.at - 2 &&
            w.end <= h.end + 2,
        );
        assert(n >= 0);
        wire.splice(n, 1);
        if (idx) assert(h.at >= v.http[0].end);
      }
      const stamps = v.seen.map(([t, label]) => {
        assert.equal(label, "OW-A · 100000원");
        assert(p.frames.includes(t) && t >= v.draw && t < 1750);
        return t;
      });
      assert.deepEqual(v.result, [
        ["OW-A", v.draw === null ? "hold" : "drawn"],
      ]);
      assert.equal(stamps.length === 0, v.draw === null);
      if (stamps.length) assert(v.http.at(-1).end <= v.draw && v.draw < 750);
      const stale = stamps.filter((t) => cut !== null && t >= cut);
      out.push({
        rep,
        test: s.test,
        method: v.name,
        cut,
        signal: p.arrived,
        draw: v.draw,
        first: stamps[0] ?? null,
        last: stamps.at(-1) ?? null,
        valid: continuous(stamps, cut ?? 1750) >= 1000,
        wrong: stale.length,
        span: stale.length ? stale.at(-1) - stale[0] : 0,
        wrongFirst: !!stale.length && stale[0] === stamps[0],
      });
    }
    assert.equal(wire.length, 0);
  }
  return out;
}
function report(rows) {
  return Object.fromEntries(
    lanes.map((k) => {
      const a = rows.filter((r) => r.method === k);
      return [
        k,
        {
          stable: a.filter((r) => r.test === "stable" && r.valid).length,
          revoked: a.filter((r) => r.test === "revoke" && r.wrong).length,
          wrong: a.filter((r) => r.wrong).length,
          wrongFirst: a.filter((r) => r.wrongFirst).length,
          frames: a.reduce((n, r) => n + r.wrong, 0),
          worst: Math.max(...a.map((r) => r.span)),
        },
      ];
    }),
  );
}
if (require.main === module) {
  if (process.argv[2] === "--measure")
    measure().catch((e) => {
      console.error(e);
      process.exit(1);
    });
  else {
    const raw = fs.readFileSync(
      path.join(root, "results/measured/catch-renew-crossing-change.json"),
    );
    const a = validate(JSON.parse(raw));
    console.log(JSON.stringify(report(a)));
  }
}
module.exports = { validate, report };
