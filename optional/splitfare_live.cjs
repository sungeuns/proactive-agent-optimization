"use strict";
const fs = require("node:fs"),
  path = require("node:path"),
  assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const { lab, decoder } = require("./postage_live.cjs");
const Relay = require("../tools/relaytime.js");
const pin = "cc5744ac19197b6a4884dcb13aef8abc9972b8902fe84d2e7fa1598bb5ee55f6";
const out = path.resolve(__dirname, "../results/splitfare-live.json");
const scope = { store: "lab", country: "KR", currency: "KRW", product: "UTC", reserve: 2 };
const Agent = require("../tools/splitfare_agent.cjs");
const modes = ["priceHtml", "priceJson", "allHtml", "allJson", "globalTwo", "bands", "recovery"];
const caps = ["95000", "99000", "100000", "101000", "102000", "105000"];
const scenarios = {
  base: { fee: "6000", threshold: "100000", exclude: [] },
  remote: { fee: "12000", threshold: "100000", exclude: [] },
  blockDE: { fee: "12000", threshold: "100000", exclude: ["D", "E"] },
  blockAB: { fee: "12000", threshold: "100000", exclude: ["A", "B"] },
  lower: { fee: "12000", threshold: "94000", exclude: [] },
};
const palette = [
  "",
  ...["A", "B", "C", "D", "E", "F"].flatMap((id, i) => {
    const net = 110000 - [18000, 17000, 16000, 10000, 9000, 8000][i];
    return (net >= 100000 ? [0] : [0, 6000, 12000]).map((f) => label(id, net + f));
  }),
];
function label(k, total) {
  return "UTC " + k + " " + total.toLocaleString("en-US");
}
function emit(priceHtml, { registered: t, offers, rules }) {
  const price = priceHtml.replace(/<[^>]*>/g, "").replace(/&#8361;|₩|,|\s/g, "");
  assert.equal(price, "110000");
  const info = {
    ...scope,
    revision: 1,
    observedAt: t,
    price,
    fee: String(rules.fee),
    threshold: String(rules.minimum),
    basis: rules.before_coupon ? "before" : "after",
  };
  const html =
    priceHtml +
    "<p>배송 " +
    info.fee +
    "원, 할인 후 " +
    info.threshold +
    "원부터 무료</p>" +
    offers
      .map(
        (r) =>
          "<p>" + r.id + " 할인 " + r.amount + "원, " + r.start + "초부터 " + r.end + "초 전까지</p>",
      )
      .join("");
  const { reduced, full } = Agent.build(info, offers, true);
  const table = Relay.compile(
    {
      currency: info.currency,
      price,
      threshold: info.threshold,
      basis: info.basis,
      fee: info.fee,
      reserve: info.reserve,
      offers,
    },
    true,
  );
  const ids = new Set([...table.windows, ...table.alternatives].map((row) => row.id));
  return {
    priceHtml,
    priceJson: JSON.stringify({ price }),
    allHtml: html,
    allJson: JSON.stringify({ info, offers }),
    globalTwo: JSON.stringify({ info, offers: offers.filter((r) => ids.has(r.id)) }),
    bands: reduced,
    recovery: reduced,
    full,
  };
}
function parse(html, t) {
  const [p, terms, ...lines] = html.split("<p>");
  const price = p.replace(/<[^>]*>/g, "").replace(/&#8361;|₩|,|\s/g, "");
  const [, fee, threshold] = /^배송 (\d+)원, 할인 후 (\d+)원부터 무료<\/p>$/.exec(terms);
  const info = { ...scope, revision: 1, observedAt: t, price, fee, threshold, basis: "after" };
  const offers = lines.map((s) => {
    const [, id, amount, start, end] = /^([A-F]) 할인 (\d+)원, (\d+)초부터 (\d+)초 전까지<\/p>$/.exec(
      s,
    );
    return { id, amount, start: +start, end: +end };
  });
  return { info, offers };
}
function register(priceHtml, { terms, private: local }) {
  const bodies = emit(priceHtml, terms),
    t = terms.registered;
  const decoded = parse(bodies.allHtml, t);
  assert.deepEqual(decoded, JSON.parse(bodies.allJson));
  return modes.flatMap((mode) => {
    const body = bodies[mode];
    return caps.map((ceiling) => {
      const config = {
        scope,
        ceiling,
        ready: t,
        until: t + 12,
        maxAge: 10,
        approved: true,
        localId: "trial",
        revision: 1,
        fixedTerms: true,
        basis: "after",
        ...local,
      };
      const x = { mode, ceiling, bytes: Buffer.byteLength(body) };
      if (mode === "bands" || mode === "recovery") {
        const pin = createHash("sha256").update(body).digest("hex");
        x.fresh = () => {
          const res = Agent.open(body, { ...config, pin, allowFull: mode === "recovery" }, t, {
            full: mode === "recovery" ? bodies.full : undefined,
          });
          x.fullUsed = res.fullUsed;
          x.needFull = res.needFull;
          return res.watch;
        };
      } else if (["allHtml", "allJson", "globalTwo"].includes(mode)) {
        const { info, offers } = mode === "allHtml" ? decoded : JSON.parse(body);
        const table = Relay.read(
          Relay.publish(
            { ...info, fee: local.fee, threshold: local.threshold },
            offers.filter((o) => !local.exclude.includes(o.id)),
            true,
          ),
          scope,
        );
        x.fresh = () => {
          const w = Relay.watch({ ...config, exclude: undefined });
          assert.equal(w.load(table, t), true);
          return w;
        };
      }
      return x;
    });
  });
}
function select(group, now) {
  return group.map((x) => {
    x.w = x.fresh?.();
    x.task = x.w?.issue(now);
    return x.task?.id ?? null;
  });
}
function settle(group, { rows, at }) {
  const values = Array(120).fill("");
  for (const [i, { w, task, ceiling }] of group.entries()) {
    if (!task) continue;
    const a = rows.plain,
      b = rows[task.id];
    const ok =
      a.status === "ready" &&
      b.status === "ready" &&
      b.coupon_applied &&
      b.total < a.total &&
      b.total <= Number(ceiling) &&
      at < task.expires;
    if (w) {
      const pair = {
        forTask: task,
        ...scope,
        id: task.id,
        available: a.status === "ready" && b.status === "ready",
        quantity: 1,
        observedAt: at,
        applied: b.coupon_applied,
        revision: 1,
        price: "110000",
        discount: String(b.discount),
        plainTotal: String(a.total),
        plainExtra: String(a.shipping),
        total: String(b.total),
        extra: String(b.shipping),
      };
      assert.equal(w.accepts(task, pair, at), ok);
    }
    if (ok) values[i] = label(task.id, b.total);
  }
  return values;
}
function audit(data) {
  assert.equal(data.orders, 0);
  assert.equal(data.network, 0);
  const decode = decoder(data.screen.calibration, palette);
  const tally = {},
    details = [];
  assert.deepEqual(Object.keys(data.scenes), Object.keys(scenarios));
  for (const [k, local] of Object.entries(scenarios)) {
    const { terms, checks } = data.scenes[k];
    assert.deepEqual(data.scenes[k].private, local);
    const group = register(data.priceHtml, { terms, private: local });
    const stats = Object.fromEntries(
      modes.map((mode) => [
        mode,
        {
          eligible: 0,
          selected: 0,
          shown: 0,
          best: 0,
          wrong: 0,
          late: 0,
          bytes: group.find((x) => x.mode === mode).bytes,
        },
      ]),
    );
    tally[k] = stats;
    assert.deepEqual(
      checks.map((r) => r.now - terms.registered),
      [0, 4, 6],
    );
    for (const r of checks) {
      const { ms, now, decision, carts, screen, planMs, cartMs, clearMs } = r;
      assert.deepEqual(select(group, now), decision);
      const { first, second, cleared } = screen;
      const gap = second.start - first.finish;
      const times = [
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
      assert.ok(times.every((n, i) => Number.isSafeInteger(n) && (i === 0 || times[i - 1] <= n)));
      assert.equal(Math.floor(ms / 1000), now);
      assert.ok(gap >= 500);
      const one = decode(first.image),
        two = decode(second.image);
      const proposed = settle(group, { rows: carts, at: Math.floor(cartMs / 1000) });
      assert.deepEqual(one, proposed);
      assert.deepEqual(two, proposed);
      assert.deepEqual(decode(cleared.image), Array(120).fill(""));
      for (const [i, x] of group.entries()) {
        const s = stats[x.mode];
        if (x.fullUsed) s.additionalBytes = Buffer.byteLength(emit(data.priceHtml, terms).full);
        const valid = terms.offers.filter(
          (q) =>
            q.start <= now &&
            now + 2 < q.end &&
            carts[q.id].status === "ready" &&
            carts[q.id].total <= Number(x.ceiling) &&
            carts[q.id].total < carts.plain.total,
        );
        s.eligible += Number(valid.length > 0);
        if (decision[i]) s.selected++;
        if (!one[i]) continue;
        const match = valid.find((q) => one[i] === label(q.id, carts[q.id].total));
        if (!match) s.wrong++;
        else if (clearMs >= match.end * 1000) s.late++;
        else {
          s.shown++;
          valid.sort(
            (a, b) =>
              carts[a.id].total - carts[b.id].total || b.end - a.end || (a.id < b.id ? -1 : 1),
          );
          if (valid[0].id === match.id) s.best++;
        }
      }
      details.push({
        k,
        offset: now - terms.registered,
        gap,
        elapsed: clearMs - ms,
        remaining: group.reduce(
          (min, x, i) => (one[i] ? Math.min(min, x.task.expires * 1000 - clearMs) : min),
          Infinity,
        ),
      });
    }
  }
  for (const d of details) if (!Number.isFinite(d.remaining)) d.remaining = null;
  const summary = {};
  for (const mode of modes) {
    const counts = {};
    for (const field of ["eligible", "selected", "shown", "best", "wrong", "late"])
      counts[field] = Object.values(tally).reduce((n, group) => n + group[mode][field], 0);
    summary[mode] = counts;
  }
  return { pin, tally, details, summary, version: data.screen.version };
}
function read() {
  const raw = fs.readFileSync(path.join(path.dirname(out), "measured/splitfare-live.json"));
  assert.equal(createHash("sha256").update(raw).digest("hex"), pin);
  return JSON.parse(raw);
}
if (require.main === module) {
  const mode = process.argv[2];
  if (mode === "--lab")
    lab({ palette, register, select, settle }).catch((e) => {
      console.error(e);
      process.stdin.destroy();
      process.exitCode = 1;
    });
  else {
    const report = audit(mode === "--pipe" ? JSON.parse(fs.readFileSync(0)) : read());
    if (mode === "--record") fs.writeFileSync(out, JSON.stringify(report, null, 2) + "\n");
    else if (!mode) assert.deepEqual(report, JSON.parse(fs.readFileSync(out)));
    for (const k of Object.keys(report.tally)) console.table(report.tally[k]);
    console.table(report.details);
    console.table(report.summary);
  }
}
module.exports = { audit, read, emit, parse, register, select };
