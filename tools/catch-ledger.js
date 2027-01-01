"use strict";
// Each batch represents one previous review and one later opportunity.
// Only the public mask enters the ranking functions. The remaining fields are audit labels.
const OfferLedger = (() => {
  const header =
    "batch,sku,was,now,from_before,from_now,until_before,until_now,code_before,code_now,description_changed,new_run,total_before,total_now";
  const signals = ["price", "terms", "words", "code", "blend", "full"];
  const labels = ["run", "total", "id", "joint", "disputed", "drop", "unknown"];
  const cap = 12_000_000;
  function need(ok, line = 0) {
    if (!ok)
      throw Error(
        line ? "잘못된 자료 · " + line + "행" : "비교 조건을 확인해 주세요.",
      );
  }
  function parse(input) {
    need(typeof input === "string" && input.length <= cap);
    const lines = input
      .replace(/^\uFEFF/, "")
      .replace(/\r\n/g, "\n")
      .replace(/\n$/, "")
      .split("\n");
    need(lines.length > 1 && lines.length <= 50001 && lines[0] === header, 1);
    const groups = new Map(),
      seen = new Set(),
      dates = new Map();
    function day(t, line) {
      if (!dates.has(t)) {
        const d = Date.parse(t);
        need(
          /^20\d\d-\d\d-\d\d$/.test(t) &&
            Number.isFinite(d) &&
            new Date(d).toISOString().slice(0, 10) === t,
          line,
        );
        dates.set(t, d / 86400000);
      }
      return dates.get(t);
    }
    for (let i = 1; i < lines.length; i++) {
      const fields = lines[i].split(","),
        line = i + 1;
      const [
        batch,
        sku,
        was,
        now,
        oldStart,
        start,
        oldEnd,
        end,
        before,
        after,
        changed,
        run,
        prior,
        total,
      ] = fields;
      need(
        fields.length === 14 &&
          [batch, sku, before, after].every((x) =>
            /^[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}$/.test(x),
          ),
        line,
      );
      need(
        [was, now].every(money) &&
          [prior, total].every((x) => x === "?" || money(x)),
        line,
      );
      need(["0", "1"].includes(changed) && ["0", "1", "?"].includes(run), line);
      const key = batch + "|" + sku;
      need(!seen.has(key), line);
      seen.add(key);
      if (!groups.has(batch))
        groups.set(batch, {
          rows: [],
          left: 0,
          right: 0,
          u: Infinity,
          v: Infinity,
        });
      const g = groups.get(batch);
      g.left = Math.max(g.left, day(oldStart, line));
      g.u = Math.min(g.u, day(oldEnd, line));
      g.right = Math.max(g.right, day(start, line));
      g.v = Math.min(g.v, day(end, line));
      need(g.left < g.u && g.right < g.v && g.left + 1 < g.v, line);
      const mask =
        32 * Number(changed) +
        16 * (before !== after) +
        8 * (oldStart !== start) +
        4 * (oldEnd !== end) +
        2 * (+now > +was) +
        (+now < +was);
      g.rows.push({
        batch,
        sku,
        line,
        mask,
        run: run === "?" ? null : +run,
        total: prior === "?" || total === "?" ? null : Number(+total < +prior),
        n: 1,
      });
    }
    return Array.from(groups.values(), (g) => ({ copies: 1, rows: g.rows }));
  }
  function money(x) {
    return /^[1-9][0-9]{0,12}$/.test(x);
  }
  function groups(hist) {
    return hist.map(([copies, counts]) => ({
      copies,
      rows: counts.map(([mask, n]) => ({ mask, n })),
    }));
  }
  function truth(row, label) {
    const k = row.mask;
    const code = Number(Boolean(k & 16)),
      start = Number(Boolean(k & 8));
    if (label === "id") return code;
    if (label === "joint") return code * start;
    if (label === "disputed") return start === code ? code : null;
    if (label === "drop") return k & 1;
    if (label === "unknown") return null;
    return row[label] ?? null;
  }
  function rank(mask, rule) {
    if (rule === "code") return mask & 16 ? 0 : 1;
    if (mask & 1) return 0;
    if (rule === "price") return mask & 2 ? 1 : 2;
    if ((rule === "blend" || rule === "full") && mask & 16) return 1;
    if (mask & 8) return 2;
    if (mask & 6) return 3;
    if ((rule === "full" || rule === "words") && mask & 32) return 4;
    return 5;
  }
  function weights(rows, rule, available) {
    const size = Array(6).fill(0);
    for (const { mask, n } of rows) size[rank(mask, rule)] += n;
    return size.map((n) => {
      const take = Math.min(n, available);
      available -= take;
      return [take, n || 1];
    });
  }
  function audit(
    batches,
    {
      label = "run",
      budget = 1,
      base = "terms",
      test = "blend",
      target = 1,
    } = {},
  ) {
    need(
      labels.includes(label) &&
        [1, 5, 25].includes(budget) &&
        signals.includes(base) &&
        signals.includes(test) &&
        [1, 10, 100].includes(target),
    );
    const out = {
      budget,
      base,
      test,
      target,
      label,
      batches: 0,
      items: 0,
      checks: 0,
      yes: 0,
      no: 0,
      unknown: 0,
      arms: {},
      min: 0,
      max: 0,
      needed: 0,
      half: 0,
      ninety: 0,
      shared: 0,
      uncertain: 0,
    };
    const review = [],
      sizes = new Map(),
      ratios = new Map();
    let bonus = 0;
    for (const name of signals) out.arms[name] = { min: 0, max: 0 };
    for (const { rows, copies } of batches) {
      const rates = {};
      for (const name of signals) rates[name] = weights(rows, name, budget);
      out.batches += copies;
      let population = 0;
      for (const row of rows) {
        const bit = truth(row, label);
        const { mask, n } = row,
          repeated = n * copies;
        population += n;
        out.items += repeated;
        out[bit === null ? "unknown" : bit === 1 ? "yes" : "no"] += repeated;
        for (const name of signals) {
          const [hits, total] = rates[name][rank(mask, name)];
          const value = (repeated * hits) / total;
          if (bit === 1) out.arms[name].min += value;
          if (bit !== 0) out.arms[name].max += value;
        }
        const [a, b] = rates[base][rank(mask, base)];
        const [c, d] = rates[test][rank(mask, test)];
        if (bit !== 0) {
          if (!a) bonus += (repeated * c) / d;
          else {
            const ratio = (b * c) / (a * d);
            ratios.set(ratio, (ratios.get(ratio) || 0) + (repeated * a) / b);
          }
        }
        // Subtract integer cross-products first so tied probabilities cancel exactly.
        const delta = (b * c - target * a * d) / (b * d);
        if (bit === 1) {
          out.min += repeated * delta;
          out.max += repeated * delta;
        }
        if (bit === null) {
          if (!delta) {
            out.shared += repeated;
            continue;
          }
          out.needed += repeated;
          const width = Math.abs(delta);
          out.uncertain += width * repeated;
          sizes.set(width, (sizes.get(width) || 0) + repeated);
          out.min += Math.min(0, delta) * repeated;
          out.max += Math.max(0, delta) * repeated;
          if (row.line)
            review.push({
              line: row.line,
              batch: row.batch,
              sku: row.sku,
              prior: a / b,
              after: c / d,
              delta,
            });
        }
      }
      out.checks += Math.min(population, budget) * copies;
    }
    const sorted = Array.from(sizes).sort((a, b) => b[0] - a[0]);
    function cost(fraction) {
      let left = out.uncertain * fraction,
        taken = 0;
      for (const [width, n] of sorted) {
        if (left <= width * n + 1e-10)
          return (
            taken + Math.max(0, Math.min(n, Math.ceil(left / width - 1e-9)))
          );
        taken += n;
        left -= n * width;
      }
      return taken;
    }
    out.half = cost(0.5);
    out.ninety = cost(0.9);
    // Relax all potentially relevant items, including known positives, to [0,1].
    // This optimistic ceiling is a necessary condition, never evidence of lift.
    const best = Array.from(ratios).sort((a, b) => b[0] - a[0]);
    out.maxRatio = bonus > 0 ? null : (best[0]?.[0] ?? 0);
    out.baseLimit = 0;
    for (const [r, p] of best) {
      if (bonus + (r - target) * p < 0) {
        out.baseLimit += bonus / (target - r);
        break;
      }
      bonus += (r - target) * p;
      out.baseLimit += p;
    }
    review.sort(
      (a, b) => Math.abs(b.delta) - Math.abs(a.delta) || a.line - b.line,
    );
    return { out, review };
  }
  function worklist(review) {
    return (
      [
        "line,batch,sku,baseline_probability,test_probability,weighted_difference",
        ...review.map((r) =>
          [
            r.line,
            r.batch,
            r.sku,
            ...[r.prior, r.after, r.delta].map((x) => x.toFixed(9)),
          ].join(","),
        ),
      ].join("\n") + "\n"
    );
  }
  // Local assistant integration. Input order is a caller-chosen tie breaker.
  function shortlist(input, rule, budget) {
    need(signals.includes(rule) && [1, 5, 25].includes(budget));
    return parse(input).map(({ rows }) => ({
      batch: rows[0].batch,
      check: rows
        .slice()
        .sort((a, b) => rank(a.mask, rule) - rank(b.mask, rule))
        .slice(0, budget)
        .map((r) => r.sku),
    }));
  }
  return {
    parse,
    audit,
    groups,
    signals,
    labels,
    header,
    cap,
    worklist,
    shortlist,
  };
})();
if (typeof module === "object" && module.exports) module.exports = OfferLedger;
