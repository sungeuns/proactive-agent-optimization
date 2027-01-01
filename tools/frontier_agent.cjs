"use strict";
// One approved private watch. A host authenticates seller metadata, supplies
// the clock and persists checkpoints with exclusive ownership. No transport.
const F = require("./frontier.js");
const { createHash } = require("node:crypto");
const check = (x) => {
  if (!x) throw Error("등록한 상품, 두 한도, 발행판, 기한과 마지막 저장 상태를 확인하세요.");
};
const tick = (x) => Number.isSafeInteger(x) && x >= 0 && !Object.is(x, -0);
const code = (x) => typeof x === "string" && /^[A-Za-z0-9][A-Za-z0-9._-]{0,49}$/.test(x);
const money = (x) => typeof x === "string" && /^[1-9][0-9]{0,11}$/.test(x);
function watch(config, saved) {
  const {
    registeredStep,
    registeredAt,
    item,
    localId,
    price,
    unitLimit,
    ceiling,
    depth,
    until,
    reserve,
    maxAge,
  } = config;
  const scope = F.context(config.scope);
  const format = config.format === undefined ? "front-1" : config.format;
  const meter = format === "meter-1";
  check(meter ? registeredStep === 0 : format === "front-1");
  check(
    config.approved === true &&
      code(item) &&
      code(localId) &&
      tick(registeredStep) &&
      tick(registeredAt) &&
      tick(until) &&
      until > registeredAt &&
      tick(reserve) &&
      reserve > 0 &&
      tick(maxAge) &&
      maxAge > reserve,
  );
  check(
    (depth === 1 || depth === 2) &&
      money(price) &&
      money(unitLimit) &&
      money(ceiling) &&
      Number(unitLimit) < Number(price),
  );
  const grant = [
    format,
    scope,
    item,
    localId,
    registeredStep,
    registeredAt,
    price,
    unitLimit,
    ceiling,
    depth,
    until,
    reserve,
    maxAge,
  ];
  const bind = (state) =>
    createHash("sha256")
      .update(JSON.stringify([grant, state]))
      .digest("hex");
  let step = registeredStep,
    clock = registeredAt,
    observed = registeredAt,
    lastUntil = registeredAt,
    quoteAt = null,
    closed = false,
    task = null,
    refresh = null,
    latestText = null;
  if (saved !== undefined) {
    check(
      Array.isArray(saved?.state) && saved.state.length === 6 && saved.binding === bind(saved.state),
    );
    [step, clock, observed, closed, refresh, lastUntil] = saved.state;
    check(
      tick(step) &&
        step >= registeredStep &&
        (meter || step - registeredStep < 64) &&
        tick(clock) &&
        tick(observed) &&
        observed >= registeredAt &&
        observed <= clock &&
        tick(lastUntil) &&
        (step === registeredStep ? lastUntil === registeredAt : lastUntil > observed) &&
        typeof closed === "boolean",
    );
    check(
      refresh === null ||
        (!meter && !closed && refresh === lastUntil && refresh > observed && step > registeredStep),
    );
  }
  function checkpoint() {
    const state = [step, clock, observed, closed, refresh, lastUntil];
    return { state, binding: bind(state) };
  }
  function stop() {
    closed = true;
    task = null;
    refresh = null;
  }
  function advance(now) {
    check(tick(now) && now >= clock);
    clock = now;
    if (until <= clock) stop();
    if (task && clock >= task.before) task = null;
  }
  function evaluate(rows, validUntil, now) {
    const before = Math.min(validUntil, until, observed + maxAge);
    if (before - now <= reserve) {
      refresh = null;
      return { state: "expired" };
    }
    if (rows === null) {
      refresh = validUntil;
      return { state: "refresh", step, before };
    }
    refresh = null;
    const row = rows.find((x) => x[0] === item);
    if (
      !row ||
      row[1] === null ||
      Number(row[1]) > Number(unitLimit) ||
      Number(row[2]) > Number(ceiling)
    )
      return { state: "quiet" };
    quoteAt = null;
    task = Object.freeze({
      ...scope,
      item,
      step,
      price: row[1],
      ...(meter ? { total: row[2] } : {}),
      at: now,
      before,
    });
    return { state: "check", task };
  }
  function observe(text, stamp, now) {
    advance(now);
    if (closed) return { state: "closed" };
    check(
      stamp &&
        typeof stamp === "object" &&
        (!("scope" in stamp) || JSON.stringify(F.context(stamp.scope)) === JSON.stringify(scope)) &&
        (!("registeredStep" in stamp) || stamp.registeredStep === registeredStep) &&
        (!("depth" in stamp) || stamp.depth === depth) &&
        (!("approved" in stamp) || stamp.approved === true),
    );
    const data = (meter ? F.readMeter : F.read)(text, {
      ...stamp,
      scope,
      registeredStep,
      depth,
      approved: true,
    });
    if (data.step === step) {
      // Only an unfinished full lookup can survive restoration.
      const conflict =
        latestText !== null
          ? latestText !== text
          : refresh !== null &&
            (data.rows !== null || data.validUntil !== refresh || data.observedAt !== observed);
      if (conflict) {
        task = null;
        refresh = null;
      }
      return { state: "old" };
    }
    if (data.step < step) return { state: "old" };
    task = null;
    refresh = null;
    latestText = text;
    check(data.observedAt > observed && data.observedAt >= lastUntil && data.observedAt <= now);
    lastUntil = data.validUntil;
    step = data.step;
    observed = data.observedAt;
    return evaluate(data.rows, data.validUntil, now);
  }
  function complete(view, now) {
    advance(now);
    if (closed) return { state: "closed" };
    check(
      refresh !== null &&
        view.validUntil === refresh &&
        view.observedAt === observed &&
        view.step === step &&
        view.registeredStep === registeredStep &&
        view.depth === depth &&
        JSON.stringify(F.context(view.scope)) === JSON.stringify(scope),
    );
    // Caller verifies the separately fetched same-generation snapshot.
    F.validateRows(view.rows);
    return evaluate(view.rows, refresh, now);
  }
  function accepts(candidate, q, now) {
    if (!tick(now) || now < clock) return false;
    advance(now);
    if (closed || !task || task !== candidate || !q || q.forTask !== task) return false;
    if (
      q.item !== item ||
      q.step !== step ||
      q.quantity !== 1 ||
      !Object.keys(scope).every((k) => scope[k] === q[k])
    )
      return false;
    if (
      !tick(q.observedAt) ||
      q.observedAt < task.at ||
      q.observedAt > now ||
      (quoteAt !== null && q.observedAt <= quoteAt)
    )
      return false;
    // A later out-of-stock or over-budget cart supersedes earlier replies.
    quoteAt = q.observedAt;
    if (
      q.available !== true ||
      q.price !== task.price ||
      (meter && q.total !== task.total) ||
      !money(q.total) ||
      !(q.extra === "0" || money(q.extra)) ||
      Number(q.price) + Number(q.extra) !== Number(q.total) ||
      Number(q.total) > Number(ceiling)
    )
      return false;
    stop();
    return true;
  }
  return Object.freeze({ observe, complete, accepts, stop, checkpoint });
}
module.exports = { watch };

if (require.main === module) {
  if (process.argv.length !== 3 || process.argv[2] !== "demo")
    throw Error("node tools/frontier_agent.cjs demo");
  const scope = { store: "shop", country: "KR", currency: "KRW", edition: "winter" };
  const history = [
    [110000, 0],
    [98000, 1000],
    [95000, 6000],
    [97000, 3000],
    [97000, 3000],
  ].map(([price, fee], step) => ({
    step,
    observedAt: 1000 + 100 * step,
    validUntil: 1050 + 100 * step,
    rows: [["LAMP", String(price), String(price + fee)]],
  }));
  for (const depth of [1, 2])
    for (const missed of [false, true]) {
      const grant = {
        scope,
        registeredStep: 0,
        registeredAt: 1000,
        approved: true,
        item: "LAMP",
        localId: "example",
        price: "110000",
        unitLimit: "97000",
        ceiling: "100000",
        depth,
        until: 1500,
        reserve: 5,
        maxAge: 45,
      };
      let reader = watch(grant),
        shownAt = null;
      for (const frame of history.slice(1)) {
        const { step, observedAt, validUntil } = frame;
        const packet = F.issue({ scope, history: history.slice(0, step + 1), depth, approved: true });
        if (step === 4) reader = watch(grant, reader.checkpoint());
        if (!packet.text || (missed && step === 3)) continue;
        const { task } = reader.observe(
          packet.text,
          { step, observedAt, validUntil },
          observedAt + 1,
        );
        if (!task) continue;
        // The demo uses a synthetic fresh cart for one item.
        const quote = {
          ...scope,
          forTask: task,
          step,
          item: "LAMP",
          available: true,
          quantity: 1,
          price: "97000",
          extra: "3000",
          total: "100000",
          observedAt: observedAt + 2,
        };
        if (reader.accepts(task, quote, observedAt + 3)) shownAt = step;
      }
      if (shownAt !== (missed ? (depth === 2 ? 4 : null) : 3))
        throw Error("Unexpected example outcome");
      console.log(JSON.stringify({ depth, missed, shownAt }));
    }
}
