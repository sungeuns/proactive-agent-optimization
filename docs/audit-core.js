/* Same offline quote checks for the browser and Node. */
(function (root) {
  "use strict";
  const limit = 1048576;
  const issues = ["unobserved","truth","variant","currency","total_missing","amount",
    "stock","expired","version","validity"];
  const rowKeys = ["id","at","sku","currency","ceiling","checkout","before","after"];
  const quoteKeys = ["sku","currency","total","stock","version","valid_until"];
  const object = (v, keys) => v !== null && typeof v === "object" &&
    Object.getPrototypeOf(v) === Object.prototype && Object.keys(v).length === keys.length &&
    keys.every(k => Object.hasOwn(v, k));
  const positive = v => Number.isSafeInteger(v) && v > 0;
  const token = v => typeof v === "string" && /^[A-Za-z0-9_.-]{1,64}$/.test(v) &&
    v !== "." && v !== "..";
  const currency = v => typeof v === "string" && /^[A-Z]{3}$/.test(v);
  const quote = q => q === null || (object(q, quoteKeys) && token(q.sku) &&
    currency(q.currency) && (positive(q.total) || q.total === null) &&
    typeof q.stock === "boolean" && positive(q.version) && positive(q.valid_until));

  function fail(code, row = null) {
    throw Object.assign(new Error("Invalid audit input"), {code, row});
  }
  function parseRows(raw, maxDepth, decimalFields) {
    if (typeof raw !== "string") fail("json");
    if (raw.length > limit || new TextEncoder().encode(raw).byteLength > limit) fail("size");
    let data;
    try { data = JSON.parse(raw); } catch { fail("json"); }
    // Refuse ambiguous duplicate keys and fractions rounded to integer by JSON.parse.
    const stack = [];
    const exact = [];
    let index = 1, depth = 0, field = null, offset = 0;
    for (const m of raw.matchAll(/"(?:[^"\\]|\\.)*"\s*:?|[{}\[\],]|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?/g)) {
      const s = m[0];
      const decimal = decimalFields?.has(field);
      field = null;
      if (s === "[") depth++;
      else if (s === "]") depth--;
      else if (s === "{") stack.push(new Set());
      else if (s === "}") stack.pop();
      else if (s === "," && depth === 1 && !stack.length) index++;
      else if (s.endsWith(":")) {
        const key = JSON.parse(s.slice(0,-1)), top = stack[stack.length-1];
        if (top.has(key)) fail("row", index);
        top.add(key);
        field = key;
      } else if (decimal && /^\d{1,16}\.\d{1,2}$/.test(s)) {
        // Keep the original digits for the Product reader. All other parsers
        // still require integer minor units, including the replay scorer.
        exact.push(raw.slice(offset,m.index), '"', s, '"');
        offset = m.index+s.length;
      } else if (/^-?\d/.test(s) && (!/^\d+$/.test(s) || !Number.isSafeInteger(Number(s)))) fail("row", index);
      if (depth + stack.length > maxDepth) fail("shape");
    }
    if (!exact.length) return data;
    exact.push(raw.slice(offset));
    return JSON.parse(exact.join(""));
  }

  function observation(r, q, eligible) {
    if (!q) return {outcome:"unknown", issues:["unobserved"]};
    const c = r.checkout, flags = [];
    if (!c || c.total === null || c.sku !== r.sku || c.currency !== r.currency ||
        c.valid_until <= r.at) flags.push("truth");
    if (q.sku !== r.sku) flags.push("variant");
    if (q.currency !== r.currency) flags.push("currency");
    if (q.total === null) flags.push("total_missing");
    else if (c && c.total !== null && c.currency === q.currency && c.sku === q.sku &&
        c.total !== q.total) flags.push("amount");
    if (c && c.stock !== q.stock) flags.push("stock");
    if (q.valid_until <= r.at) flags.push("expired");
    if (c && c.version !== q.version) flags.push("version");
    if (c && c.valid_until !== q.valid_until) flags.push("validity");
    // The hypothetical assistant sees only the candidate and the local watch.
    // Grade that proposal against the separate checkout record.
    const proposes = q.sku === r.sku && q.currency === r.currency && q.total !== null &&
      q.total <= r.ceiling && q.stock && q.valid_until > r.at;
    let outcome = "unknown";
    if (eligible !== null) {
      if (proposes) outcome = eligible && q.total === c.total ? "hit" : "invalid";
      else outcome = eligible ? "miss" : "quiet";
    } else if (!flags.length) flags.push("unobserved");
    return {outcome, issues:flags};
  }

  function audit(rows) {
    if (!Array.isArray(rows) || !rows.length || rows.length > 1000) fail("shape");
    const ids = new Set();
    const blank = () => ({hit:0, miss:0, invalid:0, quiet:0, exact:0});
    const report = {schema:"pao-quote-audit/1", rows:rows.length, comparable:0, eligible:0,
      negative:0, unknown:0, before:blank(), after:blank(), gained:0, lost:0,
      invalidCreated:0, invalidFixed:0, details:[]};
    for (let i=0; i<rows.length; i++) {
      const r = rows[i], row = i+1;
      if (!object(r, rowKeys) || !token(r.id) || !positive(r.at) || !token(r.sku) ||
          !currency(r.currency) || !positive(r.ceiling) || !quote(r.checkout) ||
          !quote(r.before) || !quote(r.after)) fail("row", row);
      if (ids.has(r.id)) fail("duplicate", row);
      ids.add(r.id);
      const c = r.checkout;
      const known = !!(c && r.before && r.after && c.sku === r.sku && c.currency === r.currency &&
        c.total !== null && c.valid_until > r.at);
      const eligible = known ? c.stock && c.total <= r.ceiling : null;
      const before = observation(r, r.before, eligible);
      const after = observation(r, r.after, eligible);
      report.details.push({row, eligible, before, after});
      if (!known) { report.unknown++; continue; }
      report.comparable++;
      if (eligible) report.eligible++; else report.negative++;
      for (const [key, detail] of [["before",before],["after",after]]) {
        const s = report[key];
        s[detail.outcome]++;
        if (eligible && detail.outcome === "invalid") s.miss++;
        if (!detail.issues.length) s.exact++;
      }
      if (after.outcome === "hit" && before.outcome !== "hit") report.gained++;
      if (before.outcome === "hit" && after.outcome !== "hit") report.lost++;
      if (after.outcome === "invalid" && before.outcome !== "invalid") report.invalidCreated++;
      if (before.outcome === "invalid" && after.outcome !== "invalid") report.invalidFixed++;
    }
    return report;
  }

  function examples() {
    const at = 1800000000;
    const current = {sku:"Q", currency:"KRW", total:690000, stock:true, version:4, valid_until:at+300};
    function entry(id, truth, old, updated = {}) {
      const checkout = {...current, ...truth};
      return {id, at, sku:"Q", currency:"KRW", ceiling:700000, checkout,
        before:old === null ? null : {...checkout,...old},
        after:updated === null ? null : {...checkout,...updated}};
    }
    return [
      entry("fee-hidden", {}, {total:null}),
      entry("surcharge", {total:710000}, {total:680000}),
      entry("adjacent-size", {}, {sku:"S"}),
      entry("sold-out", {stock:false}, {stock:true,version:3}),
      entry("exclusive-end", {}, {valid_until:at}),
      entry("other-currency", {}, {currency:"USD"}),
      entry("unfixed-rollback", {total:840000}, {total:590000,version:3}, {total:590000,version:3}),
      entry("new-regression", {}, {}, {stock:false}),
      entry("same-total", {}, {version:3}),
      entry("missing-evidence", {}, null),
      entry("above-budget", {total:760000}, {}),
      entry("at-budget", {total:700000}, {})
    ];
  }
  const api = {
    sample:examples(), parse:raw => parseRows(raw, 3), audit, limit, issues:Object.freeze(issues),
    input:{parseRows, fail, object, positive, token, currency}
  };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.OfferAudit = api;
})(globalThis);
