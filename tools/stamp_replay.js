"use strict";
// Offline analysis of a bounded, trusted seller archive. Results are
// counterfactual choices over the observed states, not actual notices.
const StampReplay = (() => {
  const S = typeof Stamp !== "undefined" ? Stamp : require("./stamp.js");
  const valid = (x) => {
    if (!x) throw Error("금액, 신청 순서와 수신 회차를 확인하세요.");
  };
  const money = (x) => Number.isSafeInteger(x) && !Object.is(x, -0) && x >= 0 && x < 1e12;
  function build(frames, currency = "KRW") {
    valid(Array.isArray(frames) && frames.length >= 2 && frames.length <= 288);
    const n = frames[0]?.length;
    valid(n > 0 && n <= 2000 && frames.length * n <= 64000);
    const eligible = Array(n).fill(true);
    for (const row of frames) {
      valid(Array.isArray(row) && row.length === n);
      for (const [i, q] of row.entries()) {
        if (q === null) continue;
        if (q === "?") {
          eligible[i] = false;
          continue;
        }
        valid(Array.isArray(q) && q.length === 2 && money(q[0]) && q[0] > 0);
        if (q[1] === null) eligible[i] = false;
        else valid(money(q[1]) && money(q[0] + q[1]));
      }
    }
    const known = eligible.flatMap((ok, i) => (ok ? [i] : []));
    if (!known.length) return { n, known, steps: frames.length };
    const data = known.map((i) => frames.map((r) => (r[i] === null ? null : [...r[i]])));
    const docs = [],
      sizes = [];
    let prev = null;
    // Relative clocks and row numbers avoid carrying seller identifiers.
    for (let t = 0; t < frames.length; t++) {
      const rows = known.map((index, i) => ["P" + (index + 1), ...(data[i][t] ?? [null, null])]);
      const state = S.next(prev, {
        approved: true,
        market: ["shop", "trial", currency, "one"],
        at: t + 1,
        until: frames.length + 1,
        rows,
      });
      const pairs = S.methods.map((m) => {
        const raw = S.pack(state, m);
        return [m, S.decode(raw, m)[6], raw.length];
      });
      docs.push(Object.fromEntries(pairs.map(([k, v]) => [k, v])));
      sizes.push(Object.fromEntries(pairs.map(([k, , n]) => [k, n])));
      prev = state;
    }
    return { n, known, steps: frames.length, docs, sizes, data };
  }
  function compare(bundle, visible, budget, limit = bundle.steps) {
    const { n, known, steps, docs, sizes, data } = bundle;
    valid(Number.isSafeInteger(limit) && limit > 0 && limit <= steps);
    valid(Array.isArray(visible) && visible.length <= steps && money(budget) && budget > 0);
    for (const [j, i] of visible.entries())
      valid(Number.isSafeInteger(i) && i > (visible[j - 1] ?? -1) && i < steps);
    const policies = Object.fromEntries(
      S.methods.map((method) => [
        method,
        {
          timely: 0,
          found: 0,
          checks: 0,
          ever: 0,
          allChecks: 0,
          bytes: known.length ? visible.reduce((s, t) => s + sizes[t][method], 0) : 0,
        },
      ]),
    );
    const totals = {
      n,
      known: known.length,
      steps,
      visible: visible.length,
      firsts: 0,
      reachable: 0,
      atOpen: 0,
      policies,
    };
    const records = [];
    for (const [i, index] of known.entries()) {
      const track = data[i];
      const open = track.findIndex((x) => x && x[0] + x[1] <= budget);
      let end = open;
      if (open >= 0) {
        totals.firsts++;
        while (end < steps && track[end] && track[end][0] + track[end][1] <= budget) end++;
      }
      const first = visible.find((t) => t >= open && t < end) ?? -1;
      if (first >= 0) {
        totals.reachable++;
        if (open === first) totals.atOpen++;
      }
      const record = { index, open, end, first, decisions: {} };
      for (const method of S.methods) {
        const counts = policies[method],
          stepsChecked = [];
        let state = null,
          detected = -1;
        for (const t of visible) {
          if (stepsChecked.length === limit) break;
          const d = S.decide(method, docs[t][method][i], t + 1, state, budget);
          state = d;
          if (!d.check) continue;
          counts.allChecks++;
          if (open < 0 || t < end) counts.checks++;
          stepsChecked.push(t);
          const [p, f] = track[t];
          state.fee = f;
          if (p + f <= budget) {
            detected = t;
            break;
          }
        }
        if (detected >= 0) {
          counts.ever++;
          if (detected < end) counts.found++;
          if (detected === first) counts.timely++;
        }
        record.decisions[method] = { detected, stepsChecked };
      }
      records.push(record);
    }
    for (const k of limit >= visible.length
      ? ["price", "gap", "stamp", "json", "item", "full"]
      : ["full"])
      valid(policies[k].timely === totals.reachable);
    return { totals, records };
  }
  return Object.freeze({ build, compare });
})();
if (typeof module !== "undefined") module.exports = StampReplay;
