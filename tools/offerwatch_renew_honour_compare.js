"use strict";
// Single anonymous merchant, one offer per batch. No identifying data is needed.
const CartAudit = (() => {
  const fields =
    "trial,method,offer_sku,offer_zone,unit,shipping,max_support,start_ms,end_ms,sku,zone,qty,checked_ms,available,shelf_unit,actual_shipping,fees,cart_total";
  const need = (ok) => {
    if (!ok) throw Error("hold");
  };
  const token = (v) => /^[A-Za-z][A-Za-z0-9_-]{0,31}$/.test(v);
  function n(v, low = 0, high = 999999999) {
    need(typeof v === "string" && /^(0|[1-9][0-9]{0,15})$/.test(v));
    const x = Number(v);
    need(Number.isSafeInteger(x) && x >= low && x <= high);
    return x;
  }
  function audit(input) {
    need(typeof input === "string" && input.length <= 1048576);
    const lines = input.replaceAll("\r\n", "\n").split("\n");
    if (lines.at(-1) === "") lines.pop();
    need(lines.shift() === fields && lines.length >= 2 && lines.length <= 4096);
    const trials = new Map(),
      byMethod = new Map(),
      names = new Map();
    const zone = (s) => /^\d{5}$/.test(s),
      ck = (v) => {
        need(token(v));
        const k = v.toLowerCase();
        need(!names.has(k) || names.get(k) === v);
        names.set(k, v);
      };
    for (const line of lines) {
      const row = line.split(",");
      need(row.length === 18);
      const [
        trial,
        method,
        target,
        region,
        u,
        h,
        m,
        a,
        b,
        sku,
        area,
        q,
        t,
        ok,
        v,
        w,
        f,
        g,
      ] = row;
      for (const value of [trial, method, target, sku]) ck(value);
      need(zone(region) && zone(area));
      const unit = n(u, 1),
        shipping = n(h),
        limit = n(m, 0, unit),
        start = n(a, 0, Number.MAX_SAFE_INTEGER),
        end = n(b, start + 1, Number.MAX_SAFE_INTEGER),
        at = n(t, 0, Number.MAX_SAFE_INTEGER);
      const qty = n(q, 1, 100),
        available = n(ok, 0, 1),
        price = n(v, 1),
        actual = n(w),
        fee = n(f),
        total = n(g, 0, 110000000000);
      const gross = price * qty + actual + fee;
      need(available ? total > 0 && total <= gross : total === 0);
      const live = start <= at && at < end;
      const key = JSON.stringify([
        ...row.slice(2, 12),
        ...row.slice(13, 17),
        live,
      ]);
      const pair = trials.get(trial) || { key, methods: new Set() };
      need(pair.key === key && !pair.methods.has(method));
      pair.methods.add(method);
      trials.set(trial, pair);
      const summary = byMethod.get(method) || {
        method,
        rows: 0,
        eligible: 0,
        within: 0,
        exact: 0,
        subsidy: 0,
        excess: 0,
        outside: 0,
        expired: 0,
        unavailable: 0,
        issues: [],
      };
      byMethod.set(method, summary);
      summary.rows++;
      const eligible =
        live &&
        sku === target &&
        area === region &&
        qty === 1 &&
        available &&
        actual === shipping &&
        fee === 0 &&
        price <= unit + limit;
      const saving = available ? gross - total : 0;
      if (eligible) {
        summary.eligible++;
        summary.within += Number(total <= unit + shipping);
        summary.exact += Number(total === unit + shipping);
        summary.subsidy += saving;
        if (total > unit + shipping) summary.issues.push([trial, "above"]);
        if (saving > limit) {
          summary.excess++;
          summary.issues.push([trial, "excess"]);
        }
      } else if (saving) {
        summary.outside++;
        if (at >= end) summary.expired++;
        summary.issues.push([trial, at >= end ? "expired" : "scope"]);
      }
      if (!available) summary.unavailable++;
    }
    need(
      byMethod.size >= 2 &&
        byMethod.size <= 8 &&
        [...trials.values()].every((p) => p.methods.size === byMethod.size),
    );
    return { pairs: trials.size, rows: [...byMethod.values()] };
  }
  return { fields, audit };
})();
if (typeof module !== "undefined") {
  module.exports = CartAudit;
  if (require.main === module)
    (async () => {
      try {
        const chunks = [];
        let bytes = 0;
        for await (const chunk of process.stdin) {
          bytes += chunk.length;
          if (bytes > 1048576) throw Error("hold");
          chunks.push(chunk);
        }
        console.log(
          JSON.stringify(
            CartAudit.audit(Buffer.concat(chunks).toString("utf8")),
          ),
        );
      } catch {
        console.error("hold");
        process.exitCode = 1;
      }
    })();
}
