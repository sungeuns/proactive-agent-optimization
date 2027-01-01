// Browser companion to downloads/offerwatch_rate.py. Tests compare both implementations.
"use strict";
(() => {
  const maxBytes = 2 * 1024 * 1024;
  const header =
    "watch,reads,step,limit_krw,unit_krw,shipping_krw,verified_total_krw";
  const sample = [
    header,
    "sample1,2,0,100000,111000,0,111000",
    "sample1,2,1,100000,97500,4000,101500",
    "sample1,2,2,100000,97500,2500,100000",
    "sample2,1,0,100000,111000,0,111000",
    "sample2,1,1,100000,97500,2500,100000",
    "sample3,1,0,100000,111000,0,111000",
    "sample3,1,1,100000,97500,2500,102200",
    "",
  ].join("\n");

  function need(ok) {
    if (!ok) throw new Error("Invalid price history");
  }

  function parse(bytes) {
    need(bytes instanceof Uint8Array && bytes.byteLength <= maxBytes);
    const text = new TextDecoder("utf-8", { fatal: true }).decode(bytes);
    const lines = text
      .replaceAll("\r\n", "\n")
      .replace(/\n$/, "")
      .split("\n", 10002);
    need(lines.length >= 3 && lines.length <= 10001 && lines[0] === header);
    const watches = new Map();
    for (const line of lines.slice(1)) {
      // A 40-character code and six 12-digit amounts with six separators.
      need(line.length <= 118);
      const [code, ...cells] = line.split(",");
      need(/^[a-zA-Z0-9][a-zA-Z0-9_-]{0,39}$/.test(code) && cells.length === 6);
      need(cells.every((x) => /^(0|[1-9][0-9]{0,11})$/.test(x)));
      const [reads, step, limit, unit, shipping, total] = cells.map(Number);
      need(
        (reads === 1 || reads === 2) &&
          step <= reads &&
          limit > 0 &&
          unit > 0 &&
          total >= unit,
      );
      if (!watches.has(code)) watches.set(code, { reads, limit, history: [] });
      const item = watches.get(code);
      need(
        item.reads === reads &&
          item.limit === limit &&
          item.history.length === step,
      );
      need(step !== 0 || total > limit);
      item.history.push({ unit, shipping, total });
    }
    for (const row of watches.values())
      need(row.history.length === row.reads + 1);
    return watches;
  }

  function analyze(bytes) {
    const watches = parse(bytes);
    // Each rule only sees the enrollment and observations available so far.
    // The comparison with a known end is deliberately given the last step.
    // Quoted shipping models a version. A change drops the enrollment
    // surcharge estimate, leaving the unit price as the minimum possible total.
    const versionFee = ({ version, enrollmentShipping, gap }) =>
      version === enrollmentShipping ? gap : 0;
    const rules = {
      first: {},
      registered_gap: { fee: ({ gap }) => gap },
      reserve: { fee: ({ gap, i }) => (i === 1 ? gap : 0) },
      second: { fee: ({ i }) => (i === 1 ? Infinity : 0) },
      last_known: { fee: ({ i, reads }) => (i === reads ? 0 : Infinity) },
      current: { fee: ({ row }) => row.shipping },
      one_read_old: { fee: ({ prior }) => prior.shipping },
      one_won_high: { fee: ({ row }) => row.shipping + 1 },
      retry: { retry: "always" },
      unit_cache: { retry: "unit" },
      version_once: { fee: versionFee },
      version_retry: { fee: versionFee, retry: "always" },
      version: { fee: versionFee, retry: "version" },
      version_lag: { fee: versionFee, retry: "version", lag: true },
    };
    const comparisons = {
      current_vs_first: ["current", "first"],
      registered_gap_vs_first: ["registered_gap", "first"],
      current_vs_registered_gap: ["current", "registered_gap"],
    };
    const paired = {},
      policies = {};
    for (const key of Object.keys(comparisons))
      paired[key] = { gained: 0, lost: 0 };
    for (const key of Object.keys(rules))
      policies[key] = { eligible: 0, checks: 0, hits: 0, first_hit: 0 };
    let mismatches = 0;
    for (const { history, reads, limit } of watches.values()) {
      const gap = history[0].total - history[0].unit;
      const enrollmentShipping = history[0].shipping;
      const eligible = history.findIndex(
        (row, i) => i > 0 && row.total <= limit,
      );
      for (const row of history.slice(1))
        if (row.unit + row.shipping !== row.total) mismatches++;
      const hits = new Set();
      for (const [key, rule] of Object.entries(rules)) {
        const counts = policies[key];
        if (eligible > 0) counts.eligible++;
        let failed;
        for (let i = 1; i <= reads; i++) {
          const row = history[i];
          const prior = history[i - 1];
          const version = rule.lag ? prior.shipping : row.shipping;
          const fee =
            rule.fee?.({
              row,
              prior,
              gap,
              i,
              reads,
              version,
              enrollmentShipping,
            }) ?? 0;
          if (row.unit + fee > limit) continue;
          if (
            failed?.unit === row.unit &&
            (rule.retry === "unit" ||
              (rule.retry === "version" && failed.version === version))
          )
            continue;
          counts.checks++;
          if (row.total <= limit) {
            hits.add(key);
            counts.hits++;
            if (eligible === i) counts.first_hit++;
            break;
          }
          if (!rule.retry) break;
          failed = { unit: row.unit, version };
        }
      }
      for (const [name, [left, right]] of Object.entries(comparisons)) {
        if (hits.has(left) !== hits.has(right))
          paired[name][hits.has(left) ? "gained" : "lost"]++;
      }
    }
    return {
      scope: "offline cart selection only",
      watches: watches.size,
      eligible: policies.first.eligible,
      quote_mismatches: mismatches,
      ...paired,
      policies,
    };
  }

  // Published counts only, separate from the user's CSV and its JSON export.
  // [post-enrollment cart checks, first opportunities caught] per rule.
  const revisions = {
    1: {
      watches: 757584,
      eligible: 13113,
      retry: [867186, 13113],
      version: [18287, 13113],
      version_lag: [15142, 11947],
    },
    2: {
      watches: 119341,
      eligible: 1817,
      retry: [70371, 1817],
      version: [2284, 1817],
      version_lag: [2020, 1737],
    },
    woo: {
      watches: 24,
      eligible: 18,
      retry: [36, 18],
      version: [32, 18],
      version_lag: [26, 12],
    },
  };
  const api = Object.freeze({ sample, maxBytes, analyze, revisions });
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else window.OfferRate = api;
})();
