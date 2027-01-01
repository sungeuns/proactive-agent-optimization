/* Counterfactual one-shot displays on the same merchant observation clock. */
(function (root) {
  "use strict";
  const audit = typeof module === "object" ? require("./audit-core.js") : root.OfferAudit;
  const {parseRows, fail, object, positive, token, currency} = audit.input;
  const watchKeys = ["id", "sku", "currency", "ceiling", "intent", "until", "revoked_at", "windows", "checks"];
  const quoteKeys = ["sku", "currency", "total", "stock", "valid_until"];
  const seconds = n => Number.isSafeInteger(n) && n >= 0;
  const maxDelay = 86400;

  function quote(q) {
    return q === null || q === "unreadable" ||
      (object(q, quoteKeys) && token(q.sku) && currency(q.currency) &&
       (q.total === null || positive(q.total)) && typeof q.stock === "boolean" &&
       seconds(q.valid_until));
  }

  function validate(w, row, delay) {
    if (!object(w, watchKeys) || !token(w.id) || !token(w.sku) || !currency(w.currency) ||
        !positive(w.ceiling) || !positive(w.until) || !["watch", "interest", "browse"].includes(w.intent) ||
        !(w.revoked_at === null || seconds(w.revoked_at))) fail("row", row);
    if (w.windows !== null) {
      if (!Array.isArray(w.windows) || w.windows.length > 64) fail("windows", row);
      let end = 0;
      for (const interval of w.windows) {
        if (!object(interval, ["start", "end", "total"]) || !seconds(interval.start) ||
            interval.start < end || !positive(interval.end) || interval.end <= interval.start ||
            !positive(interval.total)) fail("windows", row);
        end = interval.end;
      }
    }
    if (!Array.isArray(w.checks) || !w.checks.length || w.checks.length > 64) fail("checks", row);
    let previous = -1;
    for (const c of w.checks) {
      if (!object(c, ["at", "before", "after"]) || !seconds(c.at) || c.at <= previous ||
          !seconds(c.at + delay) || !quote(c.before) || !quote(c.after)) fail("checks", row);
      previous = c.at;
    }
  }

  // The reader only sees one side, the local grant and public terms.
  function read(q, watch, at, display, stop) {
    if (q === "unreadable") return "unreadable";
    if (q.sku !== watch.sku || q.currency !== watch.currency) return "scope";
    if (!q.stock) return "stock";
    if (q.total === null) return "fees";
    if (q.total > watch.ceiling) return "high";
    if (at >= q.valid_until) return "expired";
    if (display >= stop) return "permission";
    if (display >= q.valid_until) return "queue";
    return "show";
  }

  function decide(grant, checks, side, delay, stop) {
    let last = {reason:"permission", check:null};
    // The common delay preserves check order even when two quotes are pending.
    for (const [i, observation] of checks.entries()) {
      const q = observation[side];
      if (q === null) return {reason:"missing", check:i+1};
      const at = observation.at;
      const reason = read(q, grant, at, at+delay, stop);
      if (reason === "show") return {reason, check:i+1, at, display:at+delay, total:q.total};
      last = {reason, check:i+1};
    }
    return last;
  }

  function grade(decision, windows) {
    const {reason, check} = decision;
    const result = {outcome:"unknown", reason, check, delay:null};
    if (windows === null) return {...result, reason:"ledger"};
    if (reason === "missing") return result;
    if (reason !== "show") return {...result, outcome:windows.length ? "miss" : "quiet"};
    const active = time => windows.find(w => w.start <= time && time < w.end);
    const current = active(decision.display);
    if (current?.total === decision.total) {
      return {...result, outcome:"hit", reason:"matched", delay:decision.display-windows[0].start};
    }
    const changed = active(decision.at)?.total === decision.total;
    return {...result, outcome:"invalid", reason:changed ? "changed" : "mismatch"};
  }

  function replay(rows, delay = 15) {
    if (!seconds(delay) || delay > maxDelay) fail("delay");
    if (!Array.isArray(rows) || !rows.length || rows.length > 1000) fail("shape");
    const counts = () => ({hit:0, timely:0, miss:0, invalid:0, quiet:0, unpairedInvalid:0});
    const report = {
      schema:"offerwatch-replay/1", delay, rows:rows.length, comparable:0, unknown:0,
      eligible:0, negative:0, controls:0, readsPerArm:0, missingChecks:0,
      before:counts(), after:counts(), gained:0, lost:0, invalidCreated:0, invalidFixed:0,
      details:[]
    };
    const ids = new Set();
    let negativeTested = false;
    for (const [i, watch] of rows.entries()) {
      const row = i+1;
      validate(watch, row, delay);
      if (ids.has(watch.id)) fail("duplicate", row);
      ids.add(watch.id);
      const {checks, windows, sku, currency, ceiling, intent, revoked_at, until} = watch;
      const stop = intent === "watch" ? Math.min(until, revoked_at ?? until) : 0;
      const scheduled = checks.filter(c => c.at < stop);
      report.readsPerArm += scheduled.length;
      report.missingChecks += scheduled.filter(c => c.before === null || c.after === null).length;
      const grant = {sku, currency, ceiling};
      const left = decide(grant, scheduled, "before", delay, stop);
      const right = decide(grant, scheduled, "after", delay, stop);
      const offers = windows === null ? null : windows.filter(w => w.start < stop && w.total <= ceiling);
      const before = grade(left, offers);
      const after = grade(right, offers);
      const eligible = offers === null ? null : offers.length > 0;
      const comparable = before.outcome !== "unknown" && after.outcome !== "unknown";
      report.details.push({row, eligible, comparable, before, after});
      if (!comparable) {
        report.unknown++;
        if (before.outcome === "invalid") report.before.unpairedInvalid++;
        if (after.outcome === "invalid") report.after.unpairedInvalid++;
        continue;
      }
      report.comparable++;
      if (eligible) report.eligible++;
      else if (!stop) report.controls++;
      else {
        report.negative++;
        negativeTested ||= scheduled.some(({at, after:q}) => q && q !== "unreadable" &&
          q.sku === sku && q.currency === currency && q.total !== null &&
          at+delay < Math.min(stop, q.valid_until));
      }
      for (const [side, result] of [["before", before], ["after", after]]) {
        const stats = report[side];
        stats[result.outcome]++;
        if (eligible && result.outcome === "invalid") stats.miss++;
        if (result.delay !== null && result.delay <= 900) stats.timely++;
      }
      if (after.outcome === "hit" && before.outcome !== "hit") report.gained++;
      if (before.outcome === "hit" && after.outcome !== "hit") report.lost++;
      if (after.outcome === "invalid" && before.outcome !== "invalid") report.invalidCreated++;
      if (before.outcome === "invalid" && after.outcome !== "invalid") report.invalidFixed++;
    }
    report.failures = [];
    if (report.unknown || report.missingChecks) report.failures.push("incomplete");
    if (!report.eligible) report.failures.push("no_positive");
    if (!negativeTested) report.failures.push("no_negative");
    if (report.after.miss) report.failures.push("miss");
    if (report.after.invalid || report.after.unpairedInvalid) report.failures.push("invalid");
    return report;
  }

  function examples() {
    const good = {sku:"Q", currency:"KRW", stock:true, total:690000, valid_until:300};
    const expensive = {...good, total:720000};
    const sale = {start:60, end:180, total:good.total};
    const watch = {
      sku:"Q", currency:"KRW", ceiling:700000, intent:"watch", until:300,
      revoked_at:null, windows:[sale]
    };
    function pair(id, before, after, extra = {}) {
      return {id, ...watch, checks:[{at:75, before, after}], ...extra};
    }
    return [
      pair("short-sale", good, {...good, valid_until:100}, {windows:[{...sale, end:100}]}),
      pair("new-layout", "unreadable", good),
      pair("fees", {...good, total:null}, good),
      pair("shipping", good, expensive, {windows:[{...sale, total:720000}]}),
      pair("stale-markup", good, expensive),
      pair("correction", good, good, {windows:[{...sale, end:84}]}),
      pair("cancelled", good, good, {revoked_at:90}),
      pair("interest", good, good, {intent:"interest"}),
      pair("missing", null, good),
      {...watch, id:"restock", windows:[{...sale, start:120}], checks:[
        {at:75, before:{...good, stock:false}, after:{...good, stock:false}},
        {at:135, before:expensive, after:good}
      ]}
    ];
  }
  const api = {replay, parse:raw => parseRows(raw, 5), sample:examples(), maxDelay, limit:audit.limit};
  if (typeof module === "object") module.exports = api;
  else root.OfferReplay = api;
})(globalThis);
