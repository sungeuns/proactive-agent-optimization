"use strict";
// One approved item on one trusted, replaceable publication. Suppression
// keeps the private budget available. A spent budget survives a host restart.
const { createHash } = require("node:crypto");
const { context } = require("./frontier.js");
const { group } = require("./refill.cjs");
const { call } = require("./rejoin_agent.cjs");
const { project } = require("./switch.cjs");
const check = (v) => {
  if (!v) throw Error("신청, 회차, 기한, 저장 상태와 단품 견적을 확인하세요.");
};
const tick = (v) => Number.isSafeInteger(v) && v >= 0 && !Object.is(v, -0);
const hash = (s) => createHash("sha256").update(s).digest("hex");
function agent(config, saved) {
  const {
    scope: sc,
    postcode,
    format,
    registeredAt,
    until,
    maxAge,
    reserve,
    approved,
    item,
    price,
    unitLimit,
    ceiling,
    maxShipping,
    localId,
  } = structuredClone(config);
  const scope = context(sc);
  check(
    approved === true &&
      ["price", "html", "json"].includes(format) &&
      typeof postcode === "string" &&
      /^\d{5}$/.test(postcode),
  );
  check(
    config.maxChecks === 1 &&
      until > registeredAt &&
      maxAge <= 86400000 &&
      tick(registeredAt + maxAge),
  );
  const grants = [
    {
      scope,
      registeredAt,
      until,
      maxAge,
      reserve,
      approved,
      item,
      price,
      unitLimit,
      ceiling,
      maxShipping,
      localId,
      format: "meter-1",
      registeredStep: 0,
      depth: 1,
      maxChecks: 1,
    },
  ];
  group(grants);
  const bind = (state) => hash(JSON.stringify(["switch-1", grants, postcode, format, state]));
  let state = [0, registeredAt, 0, registeredAt, "", false],
    busy = false,
    halted = false;
  if (saved !== undefined) {
    check(
      Array.isArray(saved?.state) &&
        saved.state.length === 6 &&
        saved.binding === bind(saved.state),
    );
    state = saved.state.slice();
    const [step, stamp, end, clock, fingerprint, spent] = state;
    check(
      [step, stamp, end, clock].every(tick) &&
        stamp >= registeredAt &&
        clock >= stamp &&
        typeof spent === "boolean",
    );
    check(
      step > 0
        ? stamp > registeredAt && end > stamp && /^[a-f0-9]{64}$/.test(fingerprint)
        : stamp === registeredAt && end === 0 && !spent && fingerprint === "",
    );
  }
  const checkpoint = () => ({ state: state.slice(), binding: bind(state) });
  const done = () =>
    halted || state[5] || state[3] >= until || (state[2] > 0 && state[3] >= state[2]);
  async function handle({ text, save, quote, report, signal, clock = Date.now }) {
    check(
      !busy &&
        [save, quote, report, clock].every((x) => typeof x === "function") &&
        signal instanceof AbortSignal,
    );
    if (done()) return;
    busy = true;
    const time = () => {
      signal.throwIfAborted();
      const t = clock();
      check(tick(t) && t >= state[3]);
      state[3] = t;
      return t;
    };
    try {
      const { step, at, end, rows } = project(text, format, postcode, scope);
      const now = time();
      if (step < state[0]) return;
      if (step === state[0]) {
        check(hash(text) === state[4]);
        return;
      }
      check(
        at > registeredAt &&
          at >= state[1] &&
          at <= now &&
          tick(at + maxAge) &&
          (!state[2] || state[2] === end),
      );
      const before = Math.min(end, until, at + maxAge);
      const row = rows.find(([s]) => s === item);
      let token, owner;
      if (
        row &&
        before - now > reserve &&
        Number(row[1]) <= Number(unitLimit) &&
        Number(row[2]) <= Number(ceiling) &&
        Number(row[2]) - Number(row[1]) <= Number(maxShipping)
      ) {
        owner = group(grants);
        const packet = JSON.stringify([
          "meter-1",
          Object.values(scope),
          0,
          step,
          at,
          end,
          1,
          [row],
        ]);
        [token] = owner.observe(packet, now);
        check(token && token.before === before);
      }
      state = [step, at, end, now, hash(text), Boolean(token)];
      await save(checkpoint());
      if (!token) return;
      const remaining = before - time();
      if (remaining <= reserve) return;
      const bound = AbortSignal.any([signal, AbortSignal.timeout(remaining)]);
      const request = Object.freeze({
        scope: Object.freeze({ ...scope }),
        postcode,
        item,
        step,
        before,
      });
      let started;
      const receipt = await call(
        (r, s) => {
          started = time();
          return before - started > reserve ? quote(r, s) : null;
        },
        request,
        bound,
      );
      const checked = time();
      if (!receipt || checked >= before) return;
      check(
        Object.keys(receipt).length === 4 &&
          Object.keys(receipt).sort().join(",") === "forRequest,observedAt,postcode,row" &&
          receipt.forRequest === request &&
          receipt.postcode === postcode,
      );
      const { row: actual, observedAt } = receipt;
      check(
        tick(observedAt) &&
          observedAt >= started &&
          observedAt <= checked &&
          Array.isArray(actual) &&
          actual.length === 4 &&
          actual[0] === item,
      );
      const [, unit, total, shipping] = actual;
      if (unit === null) {
        check(total === null && shipping === null);
        return;
      }
      const confirmed = owner.confirm(
        token,
        {
          ...scope,
          step,
          item,
          forTask: token,
          quantity: 1,
          available: true,
          price: unit,
          total,
          shipping,
          extra: shipping,
          observedAt,
        },
        checked,
      );
      if (confirmed) {
        const notice = Object.freeze({ localId, step, item, price: unit, total, shipping, before });
        await call((n, s) => (time() < before ? report(n, s) : undefined), notice, bound);
      }
    } catch (error) {
      halted = true;
      throw error;
    } finally {
      busy = false;
    }
  }
  return Object.freeze({ handle, done, checkpoint });
}
module.exports = { agent };
