"use strict";
// Work with positions in a trusted local archive. The checkout trace is kept
// separate from the public document used to select the single attempt.
const RungStudy = (() => {
  const P = typeof Patrol !== "undefined" ? Patrol : require("./patrol.cjs");
  const S = typeof Stamp !== "undefined" ? Stamp : require("./stamp.js");
  const R = typeof Rung !== "undefined" ? Rung : require("./rung.js");
  const ok = (x) => {
    if (!x) throw Error("입력 회차와 한도, 요금 구역을 확인하세요.");
  };
  function build(frames, g, unit = "KRW") {
    P.series(frames);
    const n = frames[0].length;
    const known = frames[0].flatMap((_, i) =>
      frames.some((t) => t[i] === "?" || t[i]?.[1] === null) ? [] : [i],
    );
    const steps = frames.length;
    const market = S.scope(["shop", "series", unit, "one"]);
    const modes = g > 1 ? [...R.modes, "below", "paired"] : R.modes;
    const options = Object.fromEntries(modes.map((k) => [k, R.spec(k, g)]));
    const docs = [];
    const tracks = known.map((i) => frames.map((f) => f[i] && [...f[i]]));
    let state = null;
    if (known.length)
      for (let t = 0; t < steps; t++) {
        state = S.next(state, {
          approved: true,
          market,
          at: t + 1,
          until: steps + 1,
          rows: known.map((i, j) => ["P" + (i + 1), ...(tracks[j][t] ?? [null, null])]),
        });
        const cache = new Map();
        const set = {};
        for (const k of modes) {
          const opt = options[k],
            key = opt.original ?? (opt.json ? "json" : opt.kind);
          if (!cache.has(key)) {
            const text = R.pack(state, opt);
            cache.set(key, R.decode(text, opt)[6]);
          }
          set[k] = cache.get(key);
        }
        docs.push(set);
      }
    return { n, known, steps, tracks, docs, options, g };
  }
  function visible(steps, pattern) {
    ok(["all", "miss", "alternate", "sparse"].includes(pattern));
    return Array.from({ length: steps }, (_, i) => i).filter(
      (i) =>
        pattern === "all" ||
        (pattern === "miss" ? i !== 1 : i % (pattern === "alternate" ? 2 : 4) === 0),
    );
  }
  function compare(bundle, seen, budget) {
    const { n, known, steps, tracks, docs, options, g } = bundle;
    ok(Number.isSafeInteger(budget) && budget > 0 && budget < 1e12);
    ok(Array.isArray(seen) && seen.length <= steps);
    for (const [k, i] of seen.entries())
      ok(Number.isInteger(i) && i > (seen[k - 1] ?? -1) && i < steps);
    const policies = Object.fromEntries(
      R.modes.map((k) => [
        k,
        { checks: 0, timely: 0, found: 0, spentEarly: 0, over: 0, allChecks: 0, ever: 0 },
      ]),
    );
    const disclosure = { offers: 0, single: 0, withHistory: 0 };
    const totals = {
      n,
      known: known.length,
      steps,
      visible: seen.length,
      firsts: 0,
      reachable: 0,
      atOpen: 0,
      policies,
      disclosure,
    };
    const records = [];
    for (const [j, track] of tracks.entries()) {
      const eligible = (q) => q !== null && q[0] + q[1] <= budget;
      const open = track.findIndex(eligible);
      let end = open;
      if (open >= 0) {
        totals.firsts++;
        while (end < steps && eligible(track[end])) end++;
      }
      const first = seen.find((t) => t >= open && t < end) ?? -1;
      if (first >= 0) {
        totals.reachable++;
        if (first === open) totals.atOpen++;
      }
      // Test an observer who can link runs of unchanged fees independently.
      // The last fee revision is never a field of the total ceiling document.
      let mark = -1,
        low,
        high;
      for (const t of seen) {
        if (!track[t]) continue;
        const [, p, u] = docs[t].totalSafe[j];
        const [a, b] = R.interval("T", g, p, u);
        const feeMark = docs[t].move[j][2];
        if (mark !== feeMark) {
          low = 0;
          high = Infinity;
          mark = feeMark;
        }
        low = Math.max(low, a - p);
        high = Math.min(high, b - p);
        ok(low <= track[t][1] && high >= track[t][1]);
        disclosure.offers++;
        if (a === b) disclosure.single++;
        if (low === high) disclosure.withHistory++;
      }
      const attempts = {};
      for (const k of R.modes) {
        let prior = null,
          taken = -1;
        const c = policies[k],
          opt = options[k];
        for (const t of seen) {
          const row = docs[t][k][j];
          prior = R.decide(opt, row, t + 1, prior, budget);
          if (!prior.check) continue;
          const q = track[t];
          ok(q && R.matches(opt, row, q[0] + q[1]));
          taken = t;
          c.allChecks++;
          if (eligible(q)) c.ever++;
          if (open < 0 || t < end) {
            c.checks++;
            if (!eligible(q)) {
              c.over++;
              if (first >= 0) c.spentEarly++;
            } else {
              c.found++;
              if (t === first) c.timely++;
            }
          }
          break;
        }
        attempts[k] = taken;
      }
      records.push({ index: known[j], open, end, first, attempts });
    }
    ok(policies.full.timely === totals.reachable);
    for (const k of ["feeSafe", "totalSafe", "totalJSON", "full", "free"])
      ok(policies[k].over === 0);
    ok(JSON.stringify(policies.totalSafe) === JSON.stringify(policies.totalJSON));
    if (budget % g === 0)
      for (const k of ["totalSafe", "totalPossible"])
        ok(JSON.stringify(policies[k]) === JSON.stringify(policies.full));
    return { totals, records };
  }
  function edges(bundle, seen, budget) {
    const { docs, g, known, options, steps, tracks } = bundle;
    ok(g > 1 && Number.isSafeInteger(budget) && budget > 0 && budget < 1e12);
    ok(
      Array.isArray(seen) &&
        seen.every((t, i) => Number.isInteger(t) && t > (seen[i - 1] ?? -1) && t < steps),
    );
    const policies = {},
      single = {};
    for (const [ending, k] of [
      ["00", "totalSafe"],
      ["99", "below"],
      ["both", "paired"],
    ]) {
      const v = (policies[ending] = { timely: 0, found: 0, checks: 0 });
      single[ending] = 0;
      const opt = options[k];
      for (let j = 0; j < known.length; j++) {
        const track = tracks[j];
        const hit = (q) => q && q[0] + q[1] <= budget;
        const start = track.findIndex(hit);
        let end = start;
        while (end >= 0 && end < steps && hit(track[end])) end++;
        let first = -1,
          taken = -1;
        for (const t of seen) {
          const row = docs[t][k][j];
          if (row[1] === null) continue;
          const [a, b] = R.interval(opt.kind, g, row[1], row[2]);
          if (a === b) single[ending]++;
          if (t >= start && t < end && first < 0) first = t;
          if (taken === -1 && R.decide(opt, row, t + 1, null, budget).check) {
            ok(hit(track[t]) && R.matches(opt, row, track[t][0] + track[t][1]));
            taken = t;
          }
        }
        if (taken >= 0 && taken < end) {
          v.checks++;
          v.found++;
          if (first === taken) v.timely++;
        }
      }
    }
    return { policies, single };
  }
  return Object.freeze({ build, visible, compare, edges });
})();
if (typeof module !== "undefined") module.exports = RungStudy;
