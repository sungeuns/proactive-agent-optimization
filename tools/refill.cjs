"use strict";
// Private, fixed group for a single registration and a single device.
// Restore only trusted, exclusively owned checkpoints. Binding detects a
// mix-up or accidental edit. It provides no rollback protection.
const { createHash } = require("node:crypto");
const F = require("./frontier.js");
const { watch } = require("./frontier_agent.cjs");
const check = (ok) => {
  if (!ok) throw Error("승인된 상품 목록과 조회 한도, 저장 상태 및 회차를 확인하세요.");
};
const tick = (n) => Number.isSafeInteger(n) && n >= 0 && !Object.is(n, -0);
const fare = (value) => typeof value === "string" && /^(?:0|[1-9][0-9]{0,11})$/.test(value);

// A trusted guest-cart adapter must obtain shipping separately and reject
// other charges. Never infer shipping here by subtracting two totals.
// The original task carries the intersection of all three expiry times.
function shippingConfirmation(c, task, q, now) {
  if (!q || typeof q !== "object" || Array.isArray(q) || !Object.hasOwn(q, "shipping")) return null;
  const { observedAt, shipping, total } = q;
  if (
    q.forTask !== task ||
    q.item !== task.item ||
    q.step !== task.step ||
    q.quantity !== 1 ||
    q.available !== true ||
    !Object.keys(c.scope).every((k) => c.scope[k] === q[k]) ||
    !tick(observedAt) ||
    observedAt < task.at ||
    observedAt > now ||
    now >= task.before ||
    q.price !== task.price ||
    !fare(shipping) ||
    shipping !== q.extra ||
    Number(shipping) > Number(c.maxShipping) ||
    total !== String(Number(task.price) + Number(shipping)) ||
    Number(total) > Number(c.ceiling)
  )
    return null;
  return Object.freeze({ ...task, publishedTotal: task.total, shipping, total });
}

function group(grants, saved) {
  check(Array.isArray(grants) && grants.length > 0 && grants.length <= 100);
  const items = new Set(),
    ids = new Set(),
    keys = [];
  const list = structuredClone(grants);
  const { registeredAt, depth } = list[0],
    scope = F.context(list[0].scope);
  for (const c of list) {
    check(
      c.format === "meter-1" &&
        c.approved === true &&
        [1, 2].includes(c.maxChecks) &&
        c.registeredAt === registeredAt &&
        c.depth === depth &&
        JSON.stringify(F.context(c.scope)) === JSON.stringify(scope),
    );
    const key = [watch(c).checkpoint().binding, c.maxChecks];
    if (Object.hasOwn(c, "maxShipping")) {
      check(fare(c.maxShipping));
      key.push(c.maxShipping);
    }
    keys.push(key);
    const item = c.item.toLowerCase(),
      id = c.localId.toLowerCase();
    check(!items.has(item) && !ids.has(id));
    items.add(item);
    ids.add(id);
  }
  const bind = (state) =>
    createHash("sha256")
      .update(JSON.stringify(["refill-1", keys, state]))
      .digest("hex");
  let step = 0,
    until = registeredAt,
    clock = registeredAt;
  const slots = list.map((c) => ({
    c,
    used: 0,
    closed: false,
    renew: false,
    agent: null,
    task: null,
  }));
  const pending = new Map();
  if (saved !== undefined) {
    check(
      Array.isArray(saved?.state) &&
        saved.binding === bind(saved.state) &&
        saved.state.length === 4,
    );
    let records;
    [step, until, clock, records] = saved.state;
    check(
      tick(step) &&
        tick(until) &&
        tick(clock) &&
        clock >= registeredAt &&
        (step === 0 ? until === registeredAt : until > registeredAt) &&
        Array.isArray(records) &&
        records.length === list.length,
    );
    for (const [i, x] of slots.entries()) {
      const r = records[i];
      check(Array.isArray(r) && r.length === 3);
      [x.used, x.closed, x.renew] = r;
      check(
        tick(x.used) &&
          x.used <= x.c.maxChecks &&
          typeof x.closed === "boolean" &&
          typeof x.renew === "boolean" &&
          (!x.renew || (!x.closed && x.used < x.c.maxChecks && step > 0 && until < x.c.until)),
      );
    }
  }
  const checkpoint = () => {
    const state = [step, until, clock, slots.map((x) => [x.used, x.closed, x.renew])];
    return { state, binding: bind(state) };
  };
  const active = (x) => !x.closed && x.used < x.c.maxChecks && clock < x.c.until;
  const done = () => !pending.size && !slots.some(active);
  // A sender may have promised to refresh some rows on the current stream.
  // That promise never survives reconnection and is not checkpointed.
  const resumeAt = (promised) =>
    slots.some((x) => x.renew && active(x) && !promised?.has(x.c.item)) ? until : null;
  function remove(x) {
    pending.delete(x.task);
    x.task = x.agent = null;
  }
  function advance(now) {
    clock = now;
    for (const [task, slot] of pending) if (now >= task.before) remove(slot);
  }
  function fail(task) {
    const x = pending.get(task);
    if (!x) return false;
    remove(x);
    return true;
  }
  function stop() {
    for (const x of slots) {
      remove(x);
      x.closed = true;
      x.renew = false;
    }
  }
  function observe(text, now) {
    check(tick(now) && now >= clock && typeof text === "string" && text.length <= 16384);
    const packet = JSON.parse(text);
    check(Array.isArray(packet));
    const [, , , index, observedAt, validUntil] = packet;
    const stamp = { step: index, observedAt, validUntil };
    const data = F.readMeter(text, { scope, approved: true, registeredStep: 0, depth, ...stamp });
    if (index <= step || done()) {
      advance(now);
      return [];
    }
    check(observedAt > registeredAt && observedAt <= now && observedAt >= until);
    // When a repair is due, the transport must start a NEW subscription.
    // Its first data is the current snapshot, or the first new candidate
    // after a complete observation with no discounts.
    const rows = new Map(data.rows.map((r) => [r[0], r]));
    const tasks = [];
    clock = now;
    step = index;
    until = validUntil;
    for (const x of slots) {
      const { c } = x;
      remove(x);
      x.renew = false;
      if (!active(x)) continue;
      const row = rows.get(c.item);
      if (!row || Number(row[1]) > Number(c.unitLimit) || Number(row[2]) > Number(c.ceiling))
        continue;
      // The original multi-item file was validated once, above. Delegate
      // freshness and cart checks to the existing single-watch implementation.
      const agent = watch(c);
      const local = JSON.stringify([...packet.slice(0, 7), [row]]);
      const { task } = agent.observe(local, stamp, now);
      if (task) {
        x.task = task;
        x.agent = agent;
        pending.set(task, x);
        tasks.push(task);
        x.used++;
      }
      // Count before I/O. A crash after saving may lose one opportunity
      // but cannot refill the granted budget. A late packet costs no cart.
      x.renew = x.used < c.maxChecks && validUntil < c.until;
    }
    return tasks;
  }
  function confirm(task, q, now) {
    const x = pending.get(task);
    if (!x) return null;
    const { agent, c } = x;
    remove(x);
    if (!tick(now) || now < clock) return null;
    advance(now);
    let result = task;
    if (Object.hasOwn(c, "maxShipping")) {
      result = shippingConfirmation(c, task, q, now);
      if (!result) return null;
    } else if (!agent.accepts(task, q, now)) return null;
    x.renew = false;
    x.closed = true;
    return result;
  }
  const accepts = (task, q, now) => confirm(task, q, now) !== null;
  return Object.freeze({ observe, confirm, accepts, fail, done, resumeAt, checkpoint, stop });
}
module.exports = { group };
