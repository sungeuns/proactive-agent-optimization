"use strict";
// Offline one-shop experiment. A revision identifies one immutable public price
// sheet. The merchant must serialize revisions and authenticate the whole sheet.
const offerWatchSaves = (() => {
  const ok = (x) => {
    if (!x) throw Error("hold");
  };
  const int = (n) => Number.isSafeInteger(n) && n > 0;
  const money = (n) => int(n) && n < 1e11;
  const tuple = (a, n) => Array.isArray(a) && a.length === n;
  const code = (s) => typeof s === "string" && /^[A-Za-z0-9_.-]{1,64}$/.test(s);
  function record(at, stamp, prior) {
    ok(
      (stamp === 0 && prior === 0) ||
        (int(stamp) && stamp <= at && money(prior)),
    );
  }
  function rows(sheet, at) {
    ok(int(at) && tuple(sheet, 5));
    const [tag, rev, end, pending, items] = sheet;
    ok(tag === "obs1" && int(rev) && rev <= at && int(end) && at < end);
    ok(
      Array.isArray(items) &&
        items.length > 0 &&
        items.length <= 100 &&
        Array.isArray(pending) &&
        pending.length <= items.length,
    );
    const seen = new Set();
    for (const row of items) {
      ok(tuple(row, 5));
      const [sku, unit, deadline, stamp, regular] = row;
      ok(
        code(sku) &&
          !seen.has(sku) &&
          money(unit) &&
          int(deadline) &&
          deadline >= end,
      );
      record(rev, stamp, regular);
      seen.add(sku);
    }
    for (const k of pending) ok(seen.delete(k));
    return items;
  }
  function merge(sheet, patch, at) {
    const base = rows(sheet, at),
      [, rev, end, pending] = sheet;
    ok(
      pending.length > 0 &&
        tuple(patch, 4) &&
        patch[0] === "amend1" &&
        patch[1] === rev &&
        patch[2] === end,
    );
    const changes = patch[3];
    ok(tuple(changes, pending.length));
    const table = new Map();
    for (let i = 0; i < changes.length; i++) {
      const row = changes[i];
      ok(tuple(row, 3) && row[0] === pending[i]);
      record(rev, row[1], row[2]);
      table.set(row[0], row.slice(1));
    }
    const items = base.map((row) => {
      const p = table.get(row[0]);
      if (!p) return row.slice();
      ok(p[0] > row[3] || (p[0] === row[3] && p[1] === row[4]));
      return [...row.slice(0, 3), ...p];
    });
    return ["obs1", rev, end, [], items];
  }
  function reload(sheet, full, at) {
    const base = rows(sheet, at),
      updated = rows(full, at);
    ok(
      full[1] === sheet[1] &&
        full[2] === sheet[2] &&
        !full[3].length &&
        base.length === updated.length,
    );
    let map = new Map(updated.map((r) => [r[0], r.slice()]));
    const alt = merge(
      sheet,
      [
        "amend1",
        sheet[1],
        sheet[2],
        sheet[3].map((k) => {
          ok(map.has(k));
          return [k, ...map.get(k).slice(3)];
        }),
      ],
      at,
    );
    ok(JSON.stringify(alt) === JSON.stringify(full));
    return alt;
  }
  function screen(sheet, receipts, at, kind = "after") {
    const entries = rows(sheet, at),
      pending = new Set(sheet[3]);
    ok(
      Array.isArray(receipts) &&
        ["after", "once", "all", "price"].includes(kind),
    );
    const last = new Map();
    for (const r of receipts) {
      if (r == null || r.state === "hold") continue;
      ok(
        r.state === "registered" &&
          int(r.accepted) &&
          r.accepted <= at &&
          Array.isArray(r.items) &&
          r.items.length >= 1 &&
          r.items.length <= 5,
      );
      const unique = new Set();
      for (const item of r.items) {
        ok(
          tuple(item, 3) &&
            code(item[0]) &&
            !unique.has(item[0]) &&
            money(item[1]) &&
            int(item[2]) &&
            r.accepted < item[2],
        );
        unique.add(item[0]);
        last.set(item[0], Math.max(r.accepted, last.get(item[0]) || 0));
      }
    }
    return entries.map(([sku, unit, , stamp, regular]) => {
      const core = [sku, unit, sheet[2]];
      if (kind === "price") return [...core, null, null];
      if (
        pending.has(sku) ||
        (kind === "once" && last.has(sku)) ||
        (kind === "after" && stamp <= (last.get(sku) || 0))
      )
        return [...core, 0, 0];
      return [...core, stamp, regular];
    });
  }
  return { rows, merge, reload, screen };
})();
if (typeof module === "object" && module.exports)
  module.exports = offerWatchSaves;
