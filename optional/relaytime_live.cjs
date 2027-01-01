"use strict";
const fs = require("node:fs"),
  path = require("node:path"),
  assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const { lab, decoder } = require("./postage_live.cjs");
const Relay = require("../tools/relaytime.js");
const pin = "d398d4120c9edb7e6dbddaebfe0ee7d59a1d7e1fa9d3d191d717537e126afca3";
const out = path.resolve(__dirname, "../results/relaytime-live.json");
const scope = { store: "lab", country: "KR", currency: "KRW", product: "UTC", reserve: 2 };
const modes = ["priceHtml", "priceJson", "face", "allHtml", "allJson", "first", "filtered", "second"];
const caps = ["99000", "100000", "101000"];
const palette = ["", "UTC A 99,000", "UTC B 100,000"];
function label(k, total) {
  return "UTC " + k + " " + total.toLocaleString("en-US");
}
function emit(priceHtml, { registered: t, offers, rules }) {
  const price = priceHtml.replace(/<[^>]*>/g, "").replace(/&#8361;|₩|,|\s/g, "");
  assert.equal(price, "101000");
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
  const payload = JSON.stringify({ info, offers });
  return {
    priceHtml,
    priceJson: JSON.stringify({ price }),
    face: JSON.stringify(offers),
    allHtml: html,
    allJson: payload,
    first: Relay.publish(info, offers, true),
    filtered: payload,
    second: Relay.publish(info, offers, true, true),
  };
}
function parse(html, t) {
  const [p, terms, ...lines] = html.split("<p>");
  const price = p.replace(/<[^>]*>/g, "").replace(/&#8361;|₩|,|\s/g, "");
  const [, fee, threshold] = /^배송 (\d+)원, 할인 후 (\d+)원부터 무료<\/p>$/.exec(terms);
  const info = { ...scope, revision: 1, observedAt: t, price, fee, threshold, basis: "after" };
  const offers = lines.map((s) => {
    const [, id, amount, start, end] = /^([AB]) 할인 (\d+)원, (\d+)초부터 (\d+)초 전까지<\/p>$/.exec(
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
    let table;
    if (mode === "first" || mode === "second") table = Relay.read(body, scope);
    else if (["allHtml", "allJson", "filtered"].includes(mode)) {
      const { info, offers } = mode === "allHtml" ? decoded : JSON.parse(body);
      const active = offers.filter((r) => mode !== "filtered" || r.id !== local.exclude);
      table = Relay.read(Relay.publish(info, active, true), scope);
    }
    return caps.map((ceiling) => {
      const x = { mode, ceiling, bytes: Buffer.byteLength(body) };
      if (table) {
        x.fresh = () => {
          const w = Relay.watch({
            scope,
            approved: true,
            ready: t,
            until: t + 15,
            maxAge: 14,
            ceiling,
            ...(mode === "second" ? local : {}),
          });
          assert.equal(w.load(table, t), true);
          return w;
        };
      }
      if (mode === "face") x.offers = JSON.parse(body);
      return x;
    });
  });
}
function select(group, now) {
  return group.map((x) => {
    x.w = x.fresh?.();
    let task = x.w?.issue(now);
    if (x.offers) {
      const active = x.offers.filter(
        (r) =>
          r.start <= now && now + scope.reserve < r.end && 101000 - r.amount <= Number(x.ceiling),
      );
      active.sort((a, b) => Number(b.amount) - Number(a.amount));
      if (active.length) task = { id: active[0].id, expires: active[0].end };
    }
    x.task = task;
    return task?.id ?? null;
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
        price: "101000",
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
  for (const k of ["early", "loss", "restricted"]) {
    const { terms, checks } = data.scenes[k];
    const group = register(data.priceHtml, {
      terms,
      private: k === "restricted" ? { exclude: "A" } : {},
    });
    const stats = Object.fromEntries(
      modes.map((mode) => [
        mode,
        {
          eligible: 0,
          selected: 0,
          shown: 0,
          wrong: 0,
          late: 0,
          bytes: group.find((x) => x.mode === mode).bytes,
        },
      ]),
    );
    tally[k] = stats;
    assert.deepEqual(
      checks.map((r) => r.now - terms.registered),
      [0, 3, 5, 10],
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
        else s.shown++;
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
  return { pin, tally, details, version: data.screen.version };
}
function read() {
  const raw = fs.readFileSync(path.join(path.dirname(out), "measured/relaytime-live.json"));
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
  }
}
module.exports = { audit, read, emit, parse, register, select };
