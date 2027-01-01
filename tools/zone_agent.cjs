"use strict";
// Single owner, one registration, a finite private-cart budget. Serialise
// calls and save privately before any check. A crash can lose a chance.
const { createHash } = require("node:crypto");
const { group } = require("./refill.cjs");
const { context } = require("./frontier.js");
const { project } = require("./zone.cjs");
const { call } = require("./rejoin_agent.cjs");
const ok = (value) => {
  if (!value) throw Error("지역 확인 동의, 상품 순서, 한도 또는 복구 기록을 확인하세요.");
};
const tick = (n) => Number.isSafeInteger(n) && n >= 0 && !Object.is(n, -0);
const money = (s) => typeof s === "string" && /^(0|[1-9][0-9]{0,11})$/.test(s);
function agent(config, saved) {
  const {
    scope: sc,
    postcode,
    approved,
    items,
    registeredAt,
    until,
    reserve,
    maxAge,
    unitLimit,
    ceiling,
    maxShipping,
    maxChecks,
    strategy,
    allowOutsideEstimate,
    format,
    localId,
  } = structuredClone(config);
  const scope = context(sc);
  ok(approved === true && typeof postcode === "string" && /^\d{5}$/.test(postcode));
  ok(
    ["price", "flat", "html", "json"].includes(format) &&
      ["prefer", "cheap", "all", "pair"].includes(strategy),
  );
  ok(Array.isArray(items) && items.length >= 1 && items.length <= 100 && money(maxShipping));
  const pair = strategy === "pair";
  ok(maxChecks === (strategy === "all" ? items.length : pair ? 2 : 1));
  if (pair) ok(allowOutsideEstimate === true && items.length >= 2);
  ok(
    tick(registeredAt) &&
      tick(until) &&
      until > registeredAt &&
      tick(maxAge) &&
      maxAge <= 86400000 &&
      tick(registeredAt + maxAge),
  );
  const grants = items.map((row) => {
    ok(Array.isArray(row) && row.length === 2);
    const [item, price] = row;
    return {
      scope,
      item,
      price,
      approved,
      localId,
      registeredAt,
      registeredStep: 0,
      format: "meter-1",
      depth: 1,
      unitLimit,
      ceiling,
      maxShipping,
      maxChecks: 1,
      until,
      reserve,
      maxAge,
    };
  });
  // Check private identifiers and all monetary limits with the existing receiver.
  const enrollment = grants.map((g, i) => ({ ...g, localId: "P" + i }));
  group(enrollment);
  group([grants[0]]);
  const bind = (state) =>
    createHash("sha256")
      .update(JSON.stringify(["zone-1", grants, postcode, maxChecks, format, strategy, state]))
      .digest("hex");
  let state = [0, registeredAt, registeredAt, 0, false],
    busy = false,
    halted = false;
  if (saved !== undefined) {
    ok(
      Array.isArray(saved?.state) &&
        saved.state.length === 5 &&
        bind(saved.state) === saved.binding,
    );
    state = saved.state.slice();
    const [step, end, clock, used, closed] = state;
    ok(
      [step, end, clock, used].every(tick) &&
        clock >= registeredAt &&
        end >= registeredAt &&
        used <= maxChecks &&
        typeof closed === "boolean" &&
        (used === 0 || closed),
    );
  }
  const checkpoint = () => ({ state: state.slice(), binding: bind(state) });
  const done = () => halted || state[4];
  async function handle({ text, save, quote, report, signal, clock = Date.now }) {
    ok(
      !busy &&
        typeof save === "function" &&
        typeof quote === "function" &&
        typeof report === "function" &&
        signal instanceof AbortSignal,
    );
    if (done()) return;
    busy = true;
    const time = () => {
      signal.throwIfAborted();
      const t = clock();
      ok(tick(t) && t >= state[2]);
      state[2] = t;
      return t;
    };
    try {
      const { step, at, end, rows } = project(text, format, postcode, scope);
      const now = time();
      if (step <= state[0]) return;
      ok(at > registeredAt && at >= state[1] && at <= now && tick(at + maxAge));
      const before = Math.min(until, at + maxAge, end);
      if (now >= until) {
        state[4] = true;
        await save(checkpoint());
        return;
      }
      if (before - now <= reserve) return;
      const map = new Map(rows.map((row) => [row[0], row]));
      const eligible = items
        .map(([sku]) => map.get(sku))
        .filter(
          (r) =>
            r &&
            Number(r[1]) <= Number(unitLimit) &&
            Number(r[2]) <= Number(ceiling) &&
            Number(r[2]) - Number(r[1]) <= Number(maxShipping),
        );
      if (strategy === "cheap") eligible.sort((a, b) => Number(a[1]) - Number(b[1]));
      let selected = eligible.slice(0, maxChecks);
      if (pair) {
        // This opt-in allows two unit-price candidates even when one estimate
        // exceeds the ceiling. Neither can pass without its own fresh receipt.
        const available = items
          .map(([s]) => map.get(s))
          .filter((r) => r && Number(r[1]) <= Number(unitLimit) && Number(r[1]) <= Number(ceiling));
        const primary = eligible[0] ?? available[0];
        const extra =
          primary === available[0]
            ? available.slice(1).sort((a, b) => Number(a[1]) - Number(b[1]))[0]
            : available[0];
        selected = available.filter((r) => r === primary || r === extra).map(([s, p]) => [s, p, p]);
      }
      state = [step, end, now, selected.length, Boolean(selected.length)];
      if (!selected.length) {
        await save(checkpoint());
        return;
      }
      const packet = JSON.stringify([
        "meter-1",
        Object.values(scope),
        0,
        step,
        at,
        end,
        1,
        selected,
      ]);
      const g = group(enrollment);
      const pending = g.observe(packet, now);
      const tasks = selected.map(([sku]) => pending.find((t) => t.item === sku));
      ok(tasks.every((t) => t && t.before === before));
      const request = Object.freeze({
        postcode,
        scope: Object.freeze({ ...scope }),
        step,
        items: Object.freeze(tasks.map((t) => t.item)),
        before,
      });
      await save(checkpoint());
      const remaining = before - time();
      if (remaining <= reserve) return;
      const bound = AbortSignal.any([signal, AbortSignal.timeout(remaining)]);
      let requestedAt;
      const reply = await call(
        (v, s) => {
          requestedAt = time();
          return before - requestedAt > reserve ? quote(v, s) : null;
        },
        request,
        bound,
      );
      const confirmedAt = time();
      if (confirmedAt >= before || !reply) return;
      ok(
        Object.keys(reply).sort().join(",") === "forRequest,observedAt,postcode,rows" &&
          Object.keys(reply).length === 4 &&
          reply.forRequest === request &&
          reply.postcode === postcode &&
          Array.isArray(reply.rows) &&
          reply.rows.length === tasks.length,
      );
      ok(
        tick(reply.observedAt) &&
          reply.observedAt >= requestedAt &&
          reply.observedAt <= confirmedAt,
      );
      const confirmed = [];
      for (const [i, t] of tasks.entries()) {
        const row = reply.rows[i];
        ok(Array.isArray(row) && row.length === 4 && row[0] === t.item);
        const [item, price, total, shipping] = row;
        if (price === null) {
          ok(total === null && shipping === null);
          continue;
        }
        ok(
          money(price) &&
            money(total) &&
            money(shipping) &&
            price !== "0" &&
            Number(price) + Number(shipping) === Number(total),
        );
        const verified = g.confirm(
          t,
          {
            ...scope,
            step,
            item,
            forTask: t,
            price,
            total,
            extra: shipping,
            shipping,
            quantity: 1,
            available: true,
            observedAt: reply.observedAt,
          },
          confirmedAt,
        );
        if (verified) confirmed.push(verified);
      }
      if (confirmed.length) {
        const { item, price, total, shipping } = confirmed[0];
        const notice = Object.freeze({ item, price, total, shipping, step, before, localId });
        await call((n, s) => (time() < before ? report(n, s) : undefined), notice, bound);
      }
    } catch (error) {
      // Persistence failure has unknown commit status. Never continue with
      // this live instance. Recover from the last trusted durable record.
      halted = true;
      throw error;
    } finally {
      busy = false;
    }
  }
  return Object.freeze({ handle, checkpoint, done });
}
module.exports = { agent };
