"use strict";
// Trusted local checkpoint and issuer. No user credentials or outbound work.
// Each private action requires a successful durable write before performing it.
const { createHash } = require("node:crypto");
const { setImmediate: yieldTurn } = require("node:timers/promises");
const S = require("./stamp.js");
const R = require("./rung.js");
const { call } = require("./rejoin_agent.cjs");
const hash = (data) => createHash("sha256").update(JSON.stringify(data)).digest("hex");
const ok = (x) => {
  if (!x) throw Error("등록 동의, 상품, 이전 기록, 관측 시각과 응답을 확인하세요.");
};
const nat = (x) => Number.isSafeInteger(x) && x >= 0 && !Object.is(x, -0);
const amount = (x) => nat(x) && x < 1e12;
const exact = (obj, keys) => obj && Object.keys(obj).sort().join(" ") === keys;

// Only validated, public data lives behind a token. Never share budgets,
// decisions, cart results, checkpoints or consent across registrations.
const editions = new WeakMap();
function format(method, rung) {
  if (rung && !rung.original)
    return [rung.kind, rung.json, rung.kind === "Z" ? 1 : rung.g].join("/");
  const mode = rung?.original ?? method;
  ok(S.methods.includes(mode));
  return mode === "change" ? "price" : mode === "gap" ? "bit" : mode;
}
function prepare(text, method) {
  ok(typeof method === "string");
  const rung = method.startsWith("rung-1/") ? R.parse(method) : null;
  const wire = format(method, rung);
  const doc = rung ? R.decode(text, rung) : S.decode(text, method);
  const token = Object.freeze(Object.create(null));
  editions.set(token, {
    wire,
    doc,
    byItem: new Map(doc[6].map((row) => [row[0], row])),
    fingerprint: hash(text),
  });
  return token;
}

function watch(input, saved) {
  const policy = structuredClone(input);
  ok(
    exact(
      policy,
      "approved budget checks feeAge item localId market maxAge method registered reserve until",
    ),
  );
  const {
    market,
    approved,
    item,
    budget,
    localId,
    method,
    checks,
    maxAge,
    feeAge,
    registered,
    until,
    reserve,
  } = policy;
  const rung = typeof method === "string" && method.startsWith("rung-1/") ? R.parse(method) : null;
  ok(
    approved === true &&
      S.key(item) &&
      S.key(localId) &&
      (rung ? checks === 1 : S.methods.includes(method)) &&
      S.scope(market),
  );
  ok(amount(budget) && budget > 0 && nat(checks) && checks >= 1 && checks <= 288);
  ok(
    [registered, until, maxAge, feeAge, reserve].every(nat) &&
      until > registered &&
      until - registered <= 86400000,
  );
  ok(reserve < maxAge && maxAge <= 86400000 && feeAge > 0 && feeAge <= 86400000);
  const bind = (x) =>
    hash([
      "stamp-agent-1",
      market,
      item,
      budget,
      localId,
      method,
      checks,
      maxAge,
      feeAge,
      registered,
      until,
      reserve,
      x,
    ]);
  let x = { last: registered, spent: 0, done: false, memory: null },
    busy = false,
    stopped = false;
  if (saved !== undefined) {
    ok(exact(saved, "binding state") && saved.binding === bind(saved.state));
    x = structuredClone(saved.state);
    ok(
      exact(x, "done last memory spent") &&
        nat(x.last) &&
        x.last >= registered &&
        nat(x.spent) &&
        x.spent <= checks &&
        typeof x.done === "boolean",
    );
    const m = x.memory;
    if (m === null) ok(!x.spent && !x.done);
    else {
      ok(exact(m, "at end fee feeAt fingerprint marker rev unit"));
      ok(
        [m.at, m.end, m.marker, m.rev, m.feeAt].every(nat) &&
          m.rev > 0 &&
          m.rev <= 1e6 &&
          m.marker <= m.rev &&
          m.at > registered &&
          m.at <= x.last &&
          m.at < m.end,
      );
      ok(typeof m.fingerprint === "string" && /^[0-9a-f]{64}$/.test(m.fingerprint));
      ok(m.unit === null || (amount(m.unit) && m.unit > 0));
      ok(
        m.fee === null
          ? m.feeAt === 0
          : amount(m.fee) && m.feeAt >= registered && m.feeAt <= x.last && m.unit !== null,
      );
      if (x.done) ok(x.spent > 0 && m.unit !== null && m.fee !== null && m.unit + m.fee <= budget);
    }
  }
  const snapshot = () => ({ state: structuredClone(x), binding: bind(x) });
  const finished = () =>
    stopped || x.done || x.spent >= checks || x.last >= Math.min(until, x.memory?.end ?? until);
  async function accept({ text, offer, save, quote, report, signal, clock = Date.now }) {
    ok(
      !busy &&
        [save, quote, report, clock].every((f) => typeof f === "function") &&
        signal instanceof AbortSignal,
    );
    if (finished()) return "closed";
    busy = true;
    const time = () => {
      signal.throwIfAborted();
      const t = clock();
      ok(nat(t) && t >= x.last);
      x.last = t;
      return t;
    };
    try {
      const shared = editions.get(offer);
      if (offer !== undefined)
        ok(text === undefined && shared && shared.wire === format(method, rung));
      const [, , sc, rev, at, end, rows] =
        shared?.doc ?? (rung ? R.decode(text, rung) : S.decode(text, method));
      ok(sc.every((v, i) => v === market[i]));
      const old = x.memory,
        now = time();
      if (old && rev <= old.rev) {
        if (rev === old.rev) ok(old.fingerprint === (shared?.fingerprint ?? hash(text)));
        return "duplicate";
      }
      ok(at > registered && at <= now && (!old || (at > old.at && old.end === end)));
      const before = Math.min(until, end, at + maxAge);
      if (before - now <= reserve) return "late";
      const row = shared ? shared.byItem.get(item) : rows.find((r) => r[0] === item);
      ok(row);
      const prior = old && now - old.feeAt >= feeAge ? { ...old, fee: null } : old;
      const { check, unit, marker, fee } = rung
        ? R.decide(rung, row, rev, prior, budget)
        : S.decide(method, row, rev, prior, budget);
      const should = check && x.spent < checks;
      // If the process dies after charging, never silently recover a fee
      // that may have been contradicted by the lost response.
      x.memory = {
        at,
        end,
        rev,
        unit,
        marker,
        fee: should ? null : fee,
        feeAt: should || fee === null ? 0 : method === "full" ? at : old.feeAt,
        fingerprint: shared?.fingerprint ?? hash(text),
      };
      if (should) x.spent++;
      await save(snapshot(), signal);
      if (!should) return "held";
      const start = time();
      if (before - start <= reserve) return "late";
      const bounded = AbortSignal.any([signal, AbortSignal.timeout(before - start)]);
      const request = Object.freeze({ item, market: Object.freeze([...market]), rev, before });
      const receipt = await call(quote, request, bounded);
      const endRead = time();
      if (endRead >= before) return "late";
      ok(exact(receipt, "forRequest observedAt row") && receipt.forRequest === request);
      const { row: cart, observedAt } = receipt;
      ok(
        nat(observedAt) &&
          observedAt >= start &&
          observedAt <= endRead &&
          Array.isArray(cart) &&
          cart.length === 4 &&
          cart[0] === item,
      );
      const [, p, total, shipping] = cart;
      if (p === null) {
        ok(total === null && shipping === null);
        return "unavailable";
      }
      ok([p, total, shipping].every(amount) && p > 0 && total === p + shipping);
      if (
        p !== unit ||
        (method === "full" && shipping !== fee) ||
        (rung && !R.matches(rung, row, total))
      )
        return "changed";
      x.memory.fee = shipping;
      x.memory.feeAt = observedAt;
      x.done = total <= budget;
      await save(snapshot(), signal);
      if (!x.done) return "over";
      if (time() >= before) return "late";
      const notice = Object.freeze({ localId, item, rev, unit, total, shipping, before });
      return await call(
        async (n, s) => {
          if (time() >= before) return "late";
          await report(n, s);
          return "reported";
        },
        notice,
        bounded,
      );
    } catch (e) {
      stopped = true;
      throw e;
    } finally {
      busy = false;
    }
  }
  return Object.freeze({ accept, snapshot, finished });
}

// A single trusted host owns this group until every callback has settled.
// Validate configuration and restored state before starting any private job.
async function dispatch({ text, entries, parallel = 4 }) {
  ok(Array.isArray(entries) && entries.length > 0 && entries.length <= 2000);
  ok(Number.isInteger(parallel) && parallel >= 1 && parallel <= 32);
  const offer = prepare(text, entries[0].config.method);
  const { doc, byItem, wire } = editions.get(offer);
  const names = new Set();
  const jobs = Array.from(
    entries,
    ({ config, saved, save, quote, report, signal, clock = Date.now }) => {
      const agent = watch(config, saved);
      const { localId, method, market, item } = config;
      const rung = method.startsWith("rung-1/") ? R.parse(method) : null;
      ok(format(method, rung) === wire && market.every((v, i) => v === doc[2][i]));
      ok(byItem.has(item) && !names.has(localId.toLowerCase()));
      names.add(localId.toLowerCase());
      ok(
        signal instanceof AbortSignal &&
          [save, quote, report, clock].every((f) => typeof f === "function"),
      );
      return { agent, args: { offer, save, quote, report, signal, clock } };
    },
  );

  let next = 0;
  const outcomes = new Array(jobs.length);
  async function worker() {
    let turns = 0;
    while (next < jobs.length) {
      const i = next++;
      const { agent, args } = jobs[i];
      try {
        args.signal.throwIfAborted();
        outcomes[i] = await agent.accept(args);
      } catch {
        // No callback messages, private payloads or automatic retries.
        outcomes[i] = args.signal.aborted ? "aborted" : "failed";
      }
      if (++turns % 8 === 0 && next < jobs.length) await yieldTurn();
    }
  }
  await Promise.all(Array.from({ length: Math.min(parallel, jobs.length) }, worker));
  return outcomes;
}

module.exports = { watch, prepare, dispatch };
