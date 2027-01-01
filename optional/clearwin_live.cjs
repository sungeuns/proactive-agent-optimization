"use strict";
const fs = require("node:fs"),
  path = require("node:path"),
  assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const hash = (s) => require("node:crypto").createHash("sha256").update(s).digest("hex");
const { lab, decoder } = require("./postage_live.cjs");
const previous = require("./splitfare_live.cjs");
const agent = require("../tools/splitfare_agent.cjs");
const pin = "29e80142ebdbd61fba1724c05c8efe01e95b65ab45682815ab3b2c3dbf533daa";
const out = path.resolve(__dirname, "../results/clearwin-live.json");
const scope = { store: "lab", country: "KR", currency: "KRW", product: "UTC", reserve: 2 };
const caps = ["95000", "99000", "100000", "101000", "102000", "105000"];
const delays = [1, 3, 4, null];
const policies = ["wait", "instant", "rankHtml", "rankJson"];
const modes = [
  "priceHtml",
  "priceJson",
  "allHtml",
  "allJson",
  ...policies.flatMap((p) => delays.map((d) => p + "-" + d)),
];
const label = (id, total) => "UTC " + id + " " + total.toLocaleString("en-US");
const palette = [
  "",
  ...Array.from("ABCDEF").flatMap((id, i) => {
    const net = 110000 - [18000, 17000, 16000, 10000, 9000, 8000][i];
    return (net >= 100000 ? [0] : [0, 6000, 12000]).map((f) => label(id, net + f));
  }),
];
function bodies(priceHtml, terms) {
  const { allHtml, full, bands } = previous.emit(priceHtml, terms);
  const decode = (body) => {
    const { info, offers } = previous.parse(body, terms.registered);
    return agent.build(info, offers, true).full;
  };
  assert.equal(decode(allHtml), full);
  const b = JSON.parse(bands);
  const ids = new Set(b.bands.map((r) => r[2]));
  const shortTerms = { ...terms, offers: terms.offers.filter((r) => ids.has(r.id)) };
  const html =
    previous.emit(priceHtml, shortTerms).allHtml +
    "<p>전체 " +
    b.count +
    "장 · 원본 " +
    b.source +
    "</p>";
  const [, body, count, source] = /^(.+)<p>전체 (\d+)장 · 원본 ([a-f0-9]{64})<\/p>$/s.exec(html);
  const parsed = JSON.parse(decode(body));
  const converted = JSON.stringify({
    version: 1,
    info: parsed.info,
    count: +count,
    source,
    bands: parsed.offers,
  });
  assert.equal(converted, bands);
  return {
    full,
    bands,
    converted,
    all: decode(allHtml),
    shortBytes: Buffer.byteLength(bands),
    htmlBytes: Buffer.byteLength(html),
    fullBytes: Buffer.byteLength(full),
  };
}
// No full file is given to the delayed arms in this process.
function save(jobs) {
  return jobs.map(({ text, q, t }) => agent.follow(text, q, t).checkpoint());
}
function register(priceHtml, { terms, private: local }, child = false) {
  const t = terms.registered;
  const { full, bands, converted, all } = bodies(priceHtml, terms);
  const group = modes.flatMap((mode) =>
    caps.map((ceiling) => {
      const [method, arrival] = mode.split("-");
      const always = method === "allHtml" || method === "allJson";
      const text = always
        ? method === "allHtml"
          ? all
          : full
        : method === "rankHtml"
          ? converted
          : bands;
      const q = {
        ...local,
        basis: "after",
        ceiling,
        scope,
        revision: 1,
        approved: true,
        allowFull: !always,
        fixedTerms: true,
        ready: t,
        until: t + 9,
        maxAge: 8,
        localId: mode + "-" + ceiling,
        pin: hash(text),
      };
      return {
        t,
        mode,
        method,
        arrival: arrival === "null" ? null : Number(arrival),
        text,
        q,
        full,
        always,
      };
    }),
  );
  const jobs = group
    .filter((x) => !x.method.startsWith("price"))
    .map(({ text, q, t }) => ({ text, q, t }));
  const checkpoints = child
    ? JSON.parse(
        execFileSync(process.execPath, [__filename, "--save"], {
          input: JSON.stringify(jobs),
          timeout: 5000,
        }),
      )
    : save(jobs);
  assert.equal(checkpoints.length, jobs.length);
  let index = 0;
  for (const x of group) {
    if (x.method.startsWith("price")) continue;
    x.saved = checkpoints[index++];
    if (x.method === "wait") x.needs = agent.open(x.text, x.q, t).needFull;
  }
  return group;
}
function select(group, now) {
  return group.map((x) => {
    x.task = null;
    if (!x.saved || x.done) return null;
    if (!x.w) x.w = agent.follow(x.text, x.q, now, { saved: x.saved });
    if (!x.always && x.arrival !== null && now - x.t >= x.arrival && !x.got) {
      x.got = x.w.arrive(x.full, now);
    }
    if (x.method === "wait" && x.needs && !x.got) return null;
    if (x.method === "instant" && x.w.inspect(now)?.uncertain) return null;
    x.task = x.w.issue(now);
    return x.task?.id ?? null;
  });
}
function settle(group, { rows, at }) {
  return group.map((x) => {
    const task = x.task;
    if (!task) return "";
    const a = rows.plain,
      b = rows[task.id];
    const pair = {
      ...scope,
      forTask: task,
      quantity: 1,
      available: a.status === "ready" && b.status === "ready",
      applied: b.coupon_applied,
      id: task.id,
      observedAt: at,
      revision: 1,
      price: "110000",
      discount: String(b.discount),
      extra: String(b.shipping),
      total: String(b.total),
      plainTotal: String(a.total),
      plainExtra: String(a.shipping),
    };
    if (!x.w.accepts(task, pair, at)) return "";
    x.done = true;
    return label(task.id, b.total);
  });
}
function audit(data) {
  assert.equal(data.orders, 0);
  assert.equal(data.network, 0);
  assert.deepEqual(Object.keys(data.scenes), ["base", "remote", "blockDE", "blockAB", "lower"]);
  const decode = decoder(data.screen.calibration, palette);
  const summary = Object.fromEntries(
    modes.map((mode) => [
      mode,
      { eligible: 0, first: 0, recovered: 0, miss: 0, nonoptimal: 0, late: 0, duplicate: 0 },
    ]),
  );
  const timings = [],
    cases = {};
  for (const [k, s] of Object.entries(data.scenes)) {
    const t = s.terms.registered;
    assert.ok(s.interestMs < t * 1000 && s.stoppedMs >= t * 1000 && s.stoppedMs < (t + 1) * 1000);
    const group = register(data.priceHtml, s);
    const marks = group.map(() => ({ seen: 0, eligible: false, success: false }));
    assert.deepEqual(
      s.checks.map((r) => r.now - t),
      [1, 3, 4, 6],
    );
    let past = s.stoppedMs;
    for (const r of s.checks) {
      const { now, ms, planMs, cartMs, clearMs, carts, screen, decision } = r;
      assert.deepEqual(select(group, now), decision);
      const { first, second, cleared } = screen;
      const elapsed = [
        past,
        ms,
        planMs,
        cartMs,
        ms + first.start,
        ms + first.finish,
        ms + second.start,
        ms + second.finish,
        ms + cleared.start,
        ms + cleared.finish,
        clearMs,
      ];
      assert.equal(Math.floor(ms / 1000), now);
      assert.ok(elapsed.every((v, i) => Number.isSafeInteger(v) && (!i || elapsed[i - 1] <= v)));
      past = clearMs;
      const gap = second.start - first.finish;
      assert.ok(gap >= 500);
      const one = decode(first.image);
      assert.deepEqual(one, settle(group, { rows: carts, at: Math.floor(cartMs / 1000) }));
      assert.deepEqual(decode(second.image), one);
      assert.deepEqual(decode(cleared.image), Array(120).fill(""));
      for (const [i, x] of group.entries()) {
        const a = summary[x.mode],
          m = marks[i];
        const valid = s.terms.offers.filter(
          (o) =>
            o.start <= now &&
            now + 2 < o.end &&
            carts[o.id].status === "ready" &&
            carts[o.id].coupon_applied &&
            carts[o.id].total < carts.plain.total &&
            carts[o.id].total <= +x.q.ceiling,
        );
        valid.sort(
          (u, v) => carts[u.id].total - carts[v.id].total || v.end - u.end || (u.id < v.id ? -1 : 1),
        );
        const pick = valid[0];
        const firstChance = pick && !m.eligible;
        if (firstChance) {
          a.eligible++;
          m.eligible = true;
        }
        if (!one[i]) continue;
        if (m.seen++) a.duplicate++;
        if (!pick || one[i] !== label(pick.id, carts[pick.id].total)) a.nonoptimal++;
        else if (clearMs >= pick.end * 1000) a.late++;
        else if (!m.success) {
          m.success = true;
          m.offset = now - t;
          a[firstChance ? "first" : "recovered"]++;
        }
      }
      timings.push({
        k,
        offset: now - t,
        gap,
        elapsed: clearMs - ms,
        remaining: one.some(Boolean) ? (t + 6) * 1000 - clearMs : null,
      });
    }
    cases[k] = {};
    for (const mode of modes) {
      const ids = group.map((x, i) => (x.mode === mode ? i : -1)).filter((i) => i >= 0);
      cases[k][mode] = ids.map((i) => marks[i].offset ?? null);
    }
    for (const [i, m] of marks.entries()) if (m.eligible && !m.success) summary[group[i].mode].miss++;
  }
  return { pin, version: data.screen.version, summary, cases, timings };
}
function read() {
  const raw = fs.readFileSync(path.join(path.dirname(out), "measured/clearwin-live.json"));
  assert.equal(hash(raw), pin);
  return JSON.parse(raw);
}
if (require.main === module) {
  const mode = process.argv[2];
  if (mode === "--save") process.stdout.write(JSON.stringify(save(JSON.parse(fs.readFileSync(0)))));
  else if (mode === "--lab") {
    let intent;
    lab({
      palette,
      register: (price, prior) => {
        if (prior.interest === "UTC") {
          intent = prior.case;
          return [];
        }
        assert.ok(intent);
        intent = null;
        return register(price, prior, true);
      },
      select,
      settle,
    }).catch((e) => {
      console.error(e);
      process.stdin.destroy();
      process.exitCode = 1;
    });
  } else {
    const result = audit(mode === "--pipe" ? JSON.parse(fs.readFileSync(0)) : read());
    if (mode === "--record") fs.writeFileSync(out, JSON.stringify(result, null, 2) + "\n");
    else if (!mode) assert.deepEqual(result, JSON.parse(fs.readFileSync(out)));
    console.table(result.summary);
  }
}
module.exports = { register, read, audit, select, settle, bodies };
