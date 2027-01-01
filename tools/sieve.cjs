"use strict";
// Trusted merchant simulation. One fixed cohort, one guest single-unit delivery
// context. A token certifies *equal total charges* for its entire lifetime.
(() => {
  const number = (n) => Number.isSafeInteger(n) && n >= 0 && !Object.is(n, -0);
  const money = (n) => number(n) && n <= 1e12;
  const id = (s) =>
    typeof s === "string" && /^[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}$/.test(s);
  const tuple = (a, n) =>
    Array.isArray(a) && a.length === n && Object.keys(a).length === n;
  function check(
    ok,
    message = "상품 순서와 입력 형식, 금액 범위, 적용 회차를 확인하세요.",
  ) {
    if (!ok) throw Error(message);
  }
  function fields(obj, keys) {
    check(
      obj &&
        Object.getPrototypeOf(obj) === Object.prototype &&
        Object.keys(obj).length === keys.length &&
        keys.every((k) => Object.hasOwn(obj, k)),
    );
  }
  function open(config, mode = "shared") {
    fields(config, ["scope", "caps"]);
    const scope = config.scope;
    check(["none", "sku", "shared"].includes(mode) && id(scope));
    check(
      Array.isArray(config.caps) &&
        config.caps.length &&
        config.caps.length <= 10000,
    );
    const caps = new Map();
    for (const r of config.caps) {
      check(tuple(r, 2) && id(r[0]) && !caps.has(r[0]) && money(r[1]));
      caps.set(r[0], r[1]);
    }
    const keys = [...caps.keys()],
      history = new Map(),
      known = new Map();
    let last = 0,
      clock = 0,
      pending;
    function prepare(packet, now) {
      fields(packet, ["scope", "rev", "until", "items"]);
      const { rev, until, items } = packet;
      check(
        packet.scope === scope &&
          number(rev) &&
          rev === last + 1 &&
          number(now) &&
          now >= clock &&
          number(until) &&
          now < until &&
          tuple(items, keys.length),
      );
      const updates = new Map();
      const batch = keys.map((k, i) => {
        const r = items[i];
        check(tuple(r, 5));
        const [sku, unit, low, high, token] = r;
        check(
          sku === k &&
            money(unit) &&
            money(low) &&
            money(high) &&
            low <= high &&
            money(unit + high) &&
            (token === null || id(token)),
        );
        const key =
          mode === "none" || token === null
            ? null
            : mode === "sku"
              ? k + "/" + token
              : token;
        const fee =
          key === null
            ? [low, high]
            : updates.get(key) ||
              (known.has(key) ? [...known.get(key)] : [low, high]);
        fee[0] = Math.max(low, fee[0]);
        fee[1] = Math.min(high, fee[1]);
        check(fee[0] <= fee[1], "같은 요금 버전의 보증 범위가 충돌합니다.");
        if (key !== null) updates.set(key, fee);
        return { k, unit, fee };
      });
      // Only two past minima (including ties) can affect future decisions.
      // Intersect all bounds before selecting representatives, even for silent rows.
      const quotes = [],
        paid = new Set();
      for (const row of batch) {
        const { k, unit, fee } = row;
        const second = history.get(k)?.[1] ?? Infinity;
        row.limit = Math.min(caps.get(k), second - 1);
        if (unit + fee[0] <= row.limit && fee[0] !== fee[1] && !paid.has(fee)) {
          paid.add(fee);
          quotes.push(row);
        }
      }
      // Bind replacement attempts even if the sku and unit are unchanged.
      const attempt = (pending?.attempt ?? 0) + 1;
      pending = { rev, until, batch, quotes, updates, attempt };
      clock = now;
      const want = quotes.map((r) => r.k);
      return attempt === 1 ? { want } : { want, attempt };
    }
    function finish(reply, now) {
      if (pending?.attempt > 1) {
        fields(reply, ["scope", "rev", "rows", "attempt"]);
        check(reply.attempt === pending.attempt);
      } else fields(reply, ["scope", "rev", "rows"]);
      check(
        pending &&
          reply.scope === scope &&
          reply.rev === pending.rev &&
          number(now) &&
          now >= clock &&
          now < pending.until &&
          tuple(reply.rows, pending.quotes.length),
      );
      // Validate the whole receipt before changing any fee or rank.
      const charges = pending.quotes.map(({ k, unit, fee }, i) => {
        const r = reply.rows[i];
        check(
          tuple(r, 4) &&
            r[0] === k &&
            r[1] === unit &&
            money(r[2]) &&
            r[2] >= fee[0] &&
            r[2] <= fee[1] &&
            money(r[3]) &&
            unit + r[2] === r[3],
        );
        return r[2];
      });
      pending.quotes.forEach(({ fee }, i) => fee.fill(charges[i]));
      const issued = [];
      for (const { k, unit, fee, limit } of pending.batch) {
        const total = unit + fee[0];
        if (total > limit) continue;
        issued.push([k, total]);
        const first = history.get(k)?.[0] ?? Infinity;
        history.set(k, [Math.min(total, first), Math.max(total, first)]);
      }
      for (const [key, fee] of pending.updates) known.set(key, fee);
      last = pending.rev;
      pending = undefined;
      clock = now;
      return issued;
    }
    return Object.freeze({ prepare, finish });
  }

  // Shadow audit only. The engine never receives a held-out fee for an unrequested row.
  function audit(input) {
    fields(input, ["scope", "caps", "ticks"]);
    const { scope, caps, ticks } = input,
      modes = ["none", "sku", "shared"];
    const engines = modes.map((m) => [m, open({ scope, caps }, m)]);
    check(
      Array.isArray(ticks) &&
        ticks.length &&
        ticks.length * caps.length <= 100000,
    );
    const out = Object.fromEntries(
      ["full", ...modes].map((m) => [m, { carts: 0, posts: [] }]),
    );
    const seen = new Map(),
      minima = new Map();
    for (let i = 0; i < ticks.length; i++) {
      const rev = i + 1,
        tick = ticks[i],
        oracle = [],
        receipts = new Map();
      check(tuple(tick, caps.length));
      const items = tick.map((r) => {
        check(tuple(r, 6));
        return r.slice(0, 5);
      });
      const jobs = engines.map(([m, engine]) => [
        m,
        engine,
        engine.prepare({ scope, rev, items, until: rev + 1 }, rev).want,
      ]);
      for (const [j, r] of tick.entries()) {
        const [k, unit, lo, hi, token, fee] = r;
        check(
          money(fee) && lo <= fee && fee <= hi,
          "검증용 실비가 보증 범위를 벗어났습니다.",
        );
        if (token !== null) {
          check(
            !seen.has(token) || seen.get(token) === fee,
            "같은 요금 버전에서 서로 다른 실비가 관측됐습니다. 버전을 분리하거나 null로 바꾸세요.",
          );
          seen.set(token, fee);
        }
        const x = unit + fee;
        receipts.set(k, [k, unit, fee, x]);
        const old = minima.get(k) || [];
        if (x <= caps[j][1] && old.filter((v) => v <= x).length < 2)
          oracle.push([k, x]);
        minima.set(
          k,
          old
            .concat(x)
            .sort((a, b) => a - b)
            .slice(0, 2),
        );
      }
      out.full.carts += tick.length;
      for (const [k, x] of oracle) out.full.posts.push([rev, k, x]);
      for (const [m, engine, want] of jobs) {
        const posts = engine.finish(
          { scope, rev, rows: want.map((k) => receipts.get(k)) },
          rev,
        );
        check(
          JSON.stringify(posts) === JSON.stringify(oracle),
          "전수 확인 결과와 불일치합니다.",
        );
        out[m].carts += want.length;
        for (const [k, x] of posts) out[m].posts.push([rev, k, x]);
      }
    }
    return out;
  }
  function parse(text) {
    check(typeof text === "string" && text.length <= 2000000);
    // Only the three literal root keys and array contents are admitted.
    const value = JSON.parse(text);
    check(
      !text.includes("\\") &&
        (text.match(/:/g) || []).length === 3 &&
        !/(?:^|[\s,\[])-?\d+[.eE]/.test(text),
      "중복 키, 이스케이프, 소수 또는 지수 표기를 확인하세요.",
    );
    return value;
  }
  const api = Object.freeze({ open, parse, audit });
  if (typeof module === "undefined" || !module.exports) {
    window.Sieve = api;
    return;
  }
  module.exports = api;
  if (require.main !== module) return;
  try {
    check(
      process.argv.length === 3,
      "node tools/sieve.cjs examples/sieve/public.json",
    );
    const fs = require("node:fs"),
      path = process.argv[2],
      file = fs.lstatSync(path);
    check(file.isFile() && file.size <= 2000000);
    process.stdout.write(
      JSON.stringify(audit(parse(fs.readFileSync(path, "utf8")))) + "\n",
    );
  } catch (e) {
    console.error(
      e instanceof SyntaxError ? "JSON 형식을 확인하세요." : e.message,
    );
    process.exitCode = 1;
  }
})();
