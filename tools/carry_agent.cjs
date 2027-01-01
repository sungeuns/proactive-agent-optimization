"use strict";
// One durable local subscriber for one independently authenticated public group.
// A message can request a check. It never substitutes for a private cart quote.
const C = require("./carry.js"),
  A = require("./aisle.js"),
  Agent = require("./aisle_agent.cjs");
const { createHash } = require("node:crypto");
const hash = (s) => createHash("sha256").update(s).digest("hex");
const tick = (n) => Number.isSafeInteger(n) && n >= 0;
function check(ok) {
  if (!ok) throw Error("구독 권한, 묶음, 시각과 저장 상태를 확인하세요.");
}
function subscribe(grant, saved) {
  const {
    parts,
    index,
    registeredStep,
    registeredAt,
    until,
    reserve,
    maxAge,
    localId,
    maxMessages,
    maxReads,
  } = grant;
  const scope = C.context(grant.scope, parts);
  const { matchingOnly = false } = grant;
  check(typeof matchingOnly === "boolean");
  // Optional, explicitly authorized checks on the host's trusted catalog clock.
  // A store message cannot add an appointment or set that clock.
  let schedule = null;
  if (grant.schedule !== undefined) {
    const { approved, steps, useFree = false } = grant.schedule;
    check(approved === true && typeof useFree === "boolean" && Array.isArray(steps));
    check(steps.length > 0 && steps.length <= Math.min(maxReads, 32));
    for (let i = 0; i < steps.length; i++) {
      check(tick(steps[i]) && steps[i] > (i ? steps[i - 1] : registeredStep));
    }
    schedule = { steps: steps.slice(), useFree };
    if (grant.schedule.calendar) {
      const { digest, slack } = grant.schedule.calendar;
      check(typeof digest === "string" && /^[0-9a-f]{64}$/.test(digest) && tick(slack));
      schedule.calendar = { digest, slack };
    }
  }
  check(
    grant.approved === true &&
      (parts === 1 || grant.groupApproved === true) &&
      tick(index) &&
      index < parts,
  );
  check([registeredStep, registeredAt, until, reserve, maxAge, maxMessages, maxReads].every(tick));
  check(
    until > registeredAt + reserve &&
      maxAge > 0 &&
      maxMessages <= 4096 &&
      maxReads <= maxMessages + (schedule?.steps.length ?? 0),
  );
  check(typeof localId === "string" && /^[A-Za-z0-9._-]{1,50}$/.test(localId));
  check(Array.isArray(grant.items) && grant.items.length > 0 && grant.items.length <= 2000);
  const items = structuredClone(grant.items);
  const seen = new Set();
  for (const x of items) {
    check(x.approved === true && A.group(x.item, parts) === index && !seen.has(x.item.toLowerCase()));
    seen.add(x.item.toLowerCase());
  }
  const key = JSON.stringify([
    "carry-1",
    localId,
    scope,
    parts,
    index,
    registeredStep,
    registeredAt,
    until,
    reserve,
    maxAge,
    maxMessages,
    maxReads,
    matchingOnly,
    items,
    ...(schedule ? [schedule] : []),
  ]);
  const bind = (state) => hash(key + JSON.stringify(state));
  let s = {
    clock: registeredAt,
    step: registeredStep,
    observed: registeredAt,
    messages: 0,
    reads: 0,
    stopped: false,
    pending: null,
    packet: null,
    recovered: null,
    ...(schedule ? { round: registeredStep, attempted: 0 } : {}),
  };
  if (saved !== undefined) {
    check(saved?.state && bind(saved.state) === saved.binding);
    const { watches, ...state } = structuredClone(saved.state);
    check(
      watches.length === items.length &&
        tick(state.clock) &&
        state.clock >= registeredAt &&
        tick(state.step) &&
        state.step >= registeredStep &&
        tick(state.observed) &&
        state.observed <= state.clock &&
        tick(state.messages) &&
        state.messages <= maxMessages &&
        tick(state.reads) &&
        (!schedule ||
          (tick(state.round) &&
            state.round >= registeredStep &&
            tick(state.attempted) &&
            state.attempted <= schedule.steps.filter((t) => t <= state.round).length)) &&
        state.reads <= Math.min(state.messages + (schedule ? state.attempted : 0), maxReads) &&
        typeof state.stopped === "boolean",
    );
    s = state;
    // Do not repeat a debited read or resurrect a pending quote after a crash.
    s.pending = null;
  }
  const watches = new Map(
    items.map(({ item, price, ceiling }, i) => [
      item,
      Agent.watch(
        {
          scope,
          item,
          price,
          ceiling,
          localId,
          registeredStep,
          registeredAt,
          until,
          reserve,
          maxAge,
          approved: true,
          priceOnly: true,
          sinceApproved: true,
        },
        saved?.state.watches[i],
      ),
    ]),
  );
  const active = () => [...watches.keys()].filter((id) => watches.get(id).anchor() !== null);
  function checkpoint() {
    const state = structuredClone({
      ...s,
      watches: [...watches.values()].map((w) => w.checkpoint()),
    });
    return { state, binding: bind(state) };
  }
  function stop() {
    s.stopped = true;
    s.pending = null;
    for (const w of watches.values()) w.stop();
  }
  function remove(id) {
    check(watches.has(id));
    watches.get(id).stop();
    if (!active().length) stop();
  }
  function alive(now) {
    check(tick(now) && now >= s.clock);
    s.clock = now;
    if (now >= until - reserve) stop();
    return !s.stopped;
  }
  function use(record, now) {
    const options = {
      scope,
      step: record.step,
      observedAt: record.observedAt,
      validUntil: record.validUntil,
      parts: 1,
    };
    const table = new Map(record.prices);
    const ids = active().filter((id) => record.kind === "group" || table.has(id));
    const tasks = [];
    if (ids.length) {
      const text = A.create({ ...options, prices: record.prices, approved: true });
      const view = Agent.whole(options, ids, text);
      for (const id of ids) {
        const out = watches.get(id).observe(view, now);
        if (out.state === "check") tasks.push(out.task);
      }
    }
    return { state: tasks.length ? "check" : "quiet", tasks };
  }
  function receive(text, now) {
    if (!alive(now)) return { state: "closed" };
    const record = C.read(text, { scope, parts, index });
    if (schedule?.calendar) check(record.step === record.observedAt);
    if (record.step <= s.step) {
      if (record.step === s.step) {
        const proof = s.recovered;
        const known = proof && new Map(proof.items);
        const conflict =
          proof &&
          (record.observedAt !== s.observed ||
            record.validUntil !== proof.until ||
            (record.kind === "group" && hash(JSON.stringify(JSON.parse(text)[2])) !== proof.group) ||
            record.prices.some(([id, p]) => watches.has(id) && known.get(id) !== p));
        if (conflict || (s.packet && s.packet !== hash(text))) {
          stop();
          return { state: "conflict" };
        }
      }
      return { state: "old" };
    }
    check(record.observedAt > s.observed && record.observedAt <= now);
    // The host may already be waiting for this round's authoritative price
    // table when a delayed packet arrives. Preserve the charged request.
    if (s.pending?.scheduled && record.step < s.pending.step) return { state: "old" };
    if (s.messages >= maxMessages) {
      stop();
      return { state: "limit" };
    }
    s.packet = hash(text);
    s.recovered = null;
    s.messages++;
    s.pending = null;
    s.step = record.step;
    s.observed = record.observedAt;
    if (schedule) s.emptyUntil = record.kind === "refresh" ? record.validUntil : null;
    const stale =
      (schedule && record.step < s.round) ||
      Math.min(record.validUntil, record.observedAt + maxAge) - now <= reserve;
    if (stale && matchingOnly && record.kind !== "refresh") {
      const parse = require("./patience.js").money(scope.currency).parse;
      const allowed = new Map(items.map((x) => [x.item, parse(x.ceiling)]));
      if (
        !record.prices.some(
          ([id, p]) =>
            allowed.has(id) && watches.get(id).anchor() !== null && parse(p) <= allowed.get(id),
        )
      )
        return { state: "ignored" };
    }
    if (stale || record.kind === "refresh") {
      if (s.reads >= maxReads) return { state: stale ? "expired" : "limit" };
      if (schedule) {
        const reserved = schedule.steps.filter((n) => n > s.round).length;
        if (!schedule.useFree || s.reads + reserved >= maxReads) return { state: "reserved" };
      }
      s.reads++;
      if (schedule) s.emptyUntil = null;
      s.pending = Object.freeze({
        step: s.step,
        observedAt: s.observed,
        validUntil: record.validUntil,
        newer: stale,
      });
      return { state: "refresh", request: s.pending };
    }
    return use(record, now);
  }
  function advance(round, now) {
    check(schedule && tick(round) && round >= s.round);
    if (!alive(now)) return { state: "closed" };
    if (round === s.round) return { state: "old" };
    s.round = round;
    const empty = s.step === round && s.emptyUntil;
    if (!schedule.steps.includes(round) || (s.step >= round && !empty)) return { state: "wait" };
    if (s.reads >= maxReads) return { state: "limit" };
    s.reads++;
    s.attempted++;
    s.pending = Object.freeze({
      step: round,
      scheduled: true,
      newer: !empty,
      validUntil: empty || null,
    });
    s.emptyUntil = null;
    return { state: "refresh", request: s.pending };
  }
  function refresh(request, full, now) {
    if (!alive(now) || !s.pending || request !== s.pending) return { state: "closed" };
    s.pending = null;
    const current = A.read(full);
    if (schedule?.calendar) check(current.step === current.observedAt);
    if (schedule) check(current.step >= s.round);
    if (request.scheduled) check(s.round === request.step && current.step === request.step);
    check(
      JSON.stringify(current.scope) === JSON.stringify(scope) &&
        current.parts === parts &&
        current.observedAt <= now,
    );
    check(
      (current.step > s.step && current.observedAt > s.observed) ||
        (!request.newer &&
          current.step === s.step &&
          current.observedAt === s.observed &&
          current.validUntil === request.validUntil),
    );
    if (current.step > s.step) s.packet = null;
    s.recovered = {
      until: current.validUntil,
      group: hash(full.split("\n")[index].trimEnd()),
      items: current.prices.filter(([id]) => watches.has(id)),
    };
    s.step = current.step;
    s.observed = current.observedAt;
    if (Math.min(current.validUntil, current.observedAt + maxAge) - now <= reserve)
      return { state: "expired" };
    return use(current, now);
  }
  function accepts(task, quote, now) {
    if (
      !alive(now) ||
      !task ||
      task.step !== s.step ||
      (schedule && task.step < s.round) ||
      !watches.has(task.item)
    )
      return false;
    const result = watches.get(task.item).accepts(task, quote, now);
    if (result && !active().length) stop();
    return result;
  }
  function status() {
    return { messages: s.messages, reads: s.reads, active: active().length, stopped: s.stopped };
  }
  function wake(now) {
    if (!alive(now)) return { state: "closed" };
    const { slack } = schedule.calendar;
    // Only explicitly paired epoch-second publications may be fetched here.
    const after = () =>
      schedule.steps.find((t) => t > s.round && (t > s.step || (t === s.step && s.emptyUntil))) ??
      null;
    for (const step of schedule.steps) {
      if (step <= s.round) continue;
      if (step > now) break;
      if (now - step > slack) {
        s.round = step;
        continue;
      }
      const decision = advance(step, now);
      return { ...decision, next: after() };
    }
    return { state: "wait", next: after() };
  }
  return Object.freeze({
    receive,
    refresh,
    accepts,
    remove,
    stop,
    status,
    checkpoint,
    ...(schedule?.calendar ? { wake } : schedule ? { advance } : {}),
  });
}
// The host authenticates the notice and declares the publication cadence.
// A clock alarm is only permission to attempt one current table lookup.
function book(text, grant, saved) {
  const {
    calendarApproved,
    created,
    slots,
    slack,
    registeredAt,
    registeredStep,
    maxReads,
    until,
    reserve,
  } = grant;
  check(
    calendarApproved === true &&
      tick(slack) &&
      registeredStep === registeredAt &&
      created <= registeredAt,
  );
  const { combined } = require("./meet.js").review(text, {
    ...grant,
    items: grant.items.map((x) => x.item),
    budget: maxReads,
  });
  check(
    combined.covered.length > 0 &&
      combined.times.every((t) => t > registeredAt && t + slack < until - reserve),
  );
  for (let i = 1; i < slots.length; i++) check(slots[i] - slots[i - 1] > slack);
  const schedule = {
    approved: true,
    steps: combined.times,
    calendar: { slack, digest: hash(JSON.stringify([text, slots])) },
  };
  return subscribe({ ...grant, schedule }, saved);
}
module.exports = { subscribe, book };
function demo() {
  const scope = { store: "local", country: "KR", currency: "KRW", edition: "one" };
  const history = [
    ["110000", "90000"],
    ["96000", "90000"],
    ["98000", "87000"],
  ].map(([p, q], step) =>
    A.create({
      scope,
      step,
      observedAt: 100 + 60 * step,
      validUntil: 160 + 60 * step,
      parts: 1,
      prices: [
        ["LAMP", p],
        ["BAG", q],
      ],
      approved: true,
    }),
  );
  const grant = {
    scope,
    registeredAt: 100,
    registeredStep: 0,
    until: 300,
    reserve: 5,
    maxAge: 60,
    approved: true,
    localId: "local",
    parts: 1,
    index: 0,
    maxMessages: 2,
    maxReads: 0,
    items: [{ item: "LAMP", price: "110000", ceiling: "100000", approved: true }],
  };
  const states = {};
  for (const kind of ["drops", "recent", "group"]) {
    const packet = C.issue(history, { kind, approved: true }).packets[0];
    const agent = subscribe(grant);
    const decision = agent.receive(packet.text, 222);
    let displayed = false;
    const [task] = decision.tasks;
    if (task) {
      const quote = {
        ...scope,
        forTask: task,
        step: task.step,
        price: task.price,
        item: task.item,
        quantity: 1,
        available: true,
        extra: "2000",
        total: "100000",
        observedAt: 224,
      };
      displayed = agent.accepts(task, quote, 224);
      check(displayed && !agent.accepts(task, quote, 224));
    }
    const next = subscribe(grant, agent.checkpoint());
    const again = next.receive(packet.text, 225);
    check(["old", "closed"].includes(again.state));
    states[kind] = { bytes: packet.text.length, displayed, again: again.state };
  }
  check(!states.drops.displayed && states.recent.displayed && states.group.displayed);
  return states;
}
if (require.main === module) {
  try {
    if (process.argv[2] === "demo" && process.argv.length === 3) console.log(JSON.stringify(demo()));
    else if (process.argv[2] === "check" && process.argv.length === 4) {
      const fs = require("node:fs");
      const f = process.argv[3],
        stat = fs.lstatSync(f);
      check(stat.isFile() && stat.size <= C.limit);
      const text = fs.readFileSync(f, "utf8");
      const { grant, saved } = JSON.parse(fs.readFileSync(0, "utf8"));
      const subscriber = subscribe(grant, saved);
      const decision = subscriber.receive(text, Math.floor(Date.now() / 1000));
      console.log(
        JSON.stringify({
          state: decision.state,
          candidates: decision.tasks?.length || 0,
          remaining: subscriber.status().active,
        }),
      );
    } else throw Error();
  } catch {
    console.error("node tools/carry_agent.cjs demo 또는 check 메시지.json < 개인설정.json");
    process.exitCode = 1;
  }
}
