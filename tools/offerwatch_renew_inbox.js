"use strict";
// No storage and no transport. The caller selects one trusted shop and one KRW context.
const offerWatchInbox = ((api, reader) => {
  const ok = (value) => {
    if (!value) throw Error("자료의 형식과 시각을 확인하세요.");
  };
  const validKey = (k) =>
    typeof k === "string" && /^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/.test(k);
  const natural = (n, max) => Number.isSafeInteger(n) && n >= 1 && n <= max;
  const time = (n) => natural(n, 4102444800000);
  const money = (n) => natural(n, 99999999999);
  const csv = (raw, head) => {
    ok(typeof raw === "string" && raw.length > 0 && raw.length <= 524288);
    const [header, ...lines] = raw
      .replace(/^\ufeff/, "")
      .replace(/\r\n/g, "\n")
      .replace(/\n$/, "")
      .split("\n");
    ok(header === head && lines.length > 0 && lines.length <= 10000);
    const count = head.split(",").length;
    return lines.map((line) => {
      const [k, ...cells] = line.split(",");
      ok(
        validKey(k) &&
          cells.length === count - 1 &&
          cells.every((x) => /^(0|[1-9]\d{0,12})$/.test(x)),
      );
      return [k, ...cells.map(Number)];
    });
  };
  function publish(raw, end, pending = []) {
    const batches = new Map();
    for (const [k, a, b, list, unit] of csv(
      raw,
      "sku,from_ms,to_ms,regular,unit",
    )) {
      ok(
        time(a) &&
          time(b) &&
          a <= b &&
          money(unit) &&
          money(list) &&
          unit <= list,
      );
      if (!batches.has(a)) batches.set(a, { b, t: new Map() });
      const batch = batches.get(a);
      ok(batch.b === b && !batch.t.has(k));
      batch.t.set(k, [unit, list]);
    }
    const ordered = Array.from(batches.keys()).sort((x, y) => x - y);
    ok(ordered.length >= 2);
    const keys = Array.from(batches.get(ordered[0]).t.keys()).sort();
    ok(keys.length <= 100);
    const last = new Map(),
      records = [];
    let revision = 0;
    for (const when of ordered) {
      const { b, t } = batches.get(when);
      ok(revision < when && keys.length === t.size);
      revision = b;
      for (const k of keys) {
        ok(t.has(k));
        const [unit, list] = t.get(k);
        if (unit === list) last.set(k, [when, list]);
        else if (when === ordered.at(-1))
          records.push([k, unit, end, ...(last.get(k) || [0, 0])]);
      }
    }
    ok(time(end) && revision < end && records.length > 0);
    const full = ["obs1", revision, end, [], records];
    api.rows(full, revision);
    ok(Array.isArray(pending) && pending.length <= records.length);
    const waiting = new Set(pending);
    const page = [
      "obs1",
      revision,
      end,
      pending.slice(),
      records.map((r) =>
        waiting.has(r[0]) ? [...r.slice(0, 3), 0, 0] : r.slice(),
      ),
    ];
    api.rows(page, revision);
    const patch = pending.length
      ? [
          "amend1",
          revision,
          end,
          pending.map((k) => {
            const r = records.find((x) => x[0] === k);
            return [k, r[3], r[4]];
          }),
        ]
      : null;
    if (patch)
      ok(
        JSON.stringify(api.merge(page, patch, revision)) ===
          JSON.stringify(full),
      );
    return { page, patch };
  }
  function review(sheet, patch, privateCsv, at, limit, consent) {
    ok(consent === true && time(at) && natural(limit, 5));
    const complete = patch === null ? sheet : api.merge(sheet, patch, at);
    const table = api.screen(complete, [], at);
    const waiting = new Set(complete[3]);
    const watches = new Map(),
      local = new Map();
    for (const [k, since, cap, alert] of csv(
      privateCsv,
      "sku,since_ms,cap_krw,last_alert_ms",
    )) {
      ok(
        !watches.has(k) &&
          time(since) &&
          since < at &&
          money(cap) &&
          (alert === 0 || (time(alert) && alert >= since && alert < at)),
      );
      watches.set(k, [Math.max(since, alert), cap]);
      local.set(k, [since, cap, alert]);
    }
    ok(watches.size <= 100);
    const available = new Map(table.map((row) => [row[0], row]));
    const eligible = reader
      .choose(table, watches, at, limit, consent)
      .map((r) => r.name);
    const decisions = [];
    for (const [k, [since, cap, alert]] of local) {
      const row = available.get(k);
      const why = !row
        ? "absent"
        : waiting.has(k)
          ? "waiting"
          : !row[3]
            ? "unknown"
            : row[3] <= since
              ? "early"
              : row[3] <= alert
                ? "duplicate"
                : row[1] >= row[4]
                  ? "price"
                  : row[1] > cap
                    ? "budget"
                    : eligible.includes(k)
                      ? "verify"
                      : "limit";
      decisions.push([k, why, row?.[1] ?? null]);
    }
    return {
      check: eligible,
      decisions,
      revision: sheet[1],
      until: sheet[2],
      sent: 0,
      orders: 0,
    };
  }
  return { publish, review };
})(
  typeof module === "object"
    ? require("./offerwatch_renew_saves.js")
    : offerWatchSaves,
  typeof module === "object"
    ? require("./offerwatch_renew_wake.js")
    : offerWatchWake,
);
if (typeof module === "object" && module.exports)
  module.exports = offerWatchInbox;
