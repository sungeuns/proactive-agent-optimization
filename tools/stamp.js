"use strict";
// Single approved edition. Public snapshots are complete replacements and can
// be consumed after any gap. The issuer retains its own private state.
const Stamp = (() => {
  const methods = ["price", "change", "bit", "gap", "item", "stamp", "json", "full"];
  const same = (x, y) => JSON.stringify(x) === JSON.stringify(y);
  const valid = (x) => {
    if (!x) throw Error("매장, 구역, 상품 순서, 회차와 유효 기간을 확인하세요.");
  };
  const tick = (x) => Number.isSafeInteger(x) && x >= 0 && !Object.is(x, -0);
  const money = (x) => tick(x) && x < 1e12;
  const key = (s) => typeof s === "string" && /^[A-Za-z0-9][A-Za-z0-9_.-]{0,99}$/.test(s);
  const width = (a) => Array.isArray(a) && a.length >= 1 && a.length <= 2000;
  const shape = (a, n) => Array.isArray(a) && a.length === n;
  const styles = {
    price: "P",
    change: "P",
    bit: "B",
    gap: "B",
    item: "I",
    stamp: "S",
    json: "S",
    full: "F",
  };
  function scope(value) {
    valid(shape(value, 4) && Array.from(value).every(key) && ["KRW", "USD"].includes(value[2]));
    return value.slice();
  }
  function unique(rows) {
    valid(width(rows));
    const keys = new Set();
    for (const row of rows) {
      valid(Array.isArray(row) && key(row[0]));
      keys.add(row[0].toLowerCase());
    }
    valid(keys.size === rows.length);
  }
  function head(value) {
    valid(shape(value, 7));
    const [v, kind, market, rev, at, until, rows] = value;
    valid(v === "stamp-1" && Object.values(styles).includes(kind));
    scope(market);
    valid(
      tick(rev) &&
        rev >= 1 &&
        rev <= 1e6 &&
        tick(at) &&
        tick(until) &&
        until > at &&
        until - at <= 86400000,
    );
    unique(rows);
    return { kind, market, rev, at, until, rows };
  }
  function publicRows(doc, method) {
    const { kind, rev, rows } = head(doc);
    valid(methods.includes(method) && styles[method] === kind);
    for (const row of rows) {
      const [, unit, x, b] = row;
      valid(shape(row, { P: 2, B: 3, I: 4, S: 3, F: 3 }[kind]));
      valid(unit === null || (money(unit) && unit > 0));
      if (kind === "S" || kind === "I") valid(tick(x) && x >= 1 && x <= rev);
      if (kind === "B" || kind === "I") {
        const dirty = kind === "B" ? x : b;
        valid(dirty === 0 || dirty === 1);
        if (rev === 1) valid(dirty === 1);
        if (kind === "I" && dirty) valid(x === rev);
      }
      if (kind === "F") valid(unit === null ? x === null : money(x) && money(unit + x));
    }
  }
  const columns = {
    P: "Item Price",
    B: "Item Price Dirty",
    I: "Item Price LastChange Dirty",
    S: "Item Price LastFeeChange",
    F: "Item Price Shipping",
  };
  function encode(doc, method) {
    publicRows(doc, method);
    const [v, kind, sc, n, at, end, rows] = doc;
    const text =
      method === "json"
        ? JSON.stringify(doc)
        : "<pre>" +
          [
            [v, kind, ...sc, n, at, end].join(" "),
            columns[kind],
            ...rows.map(
              ([id, ...a]) => id + " " + a.map((x) => (x === null ? "-" : String(x))).join(" "),
            ),
          ].join("<br>") +
          "</pre>";
    valid(text.length <= 400000);
    return text;
  }
  function decode(text, method) {
    valid(
      typeof text === "string" &&
        text.length > 0 &&
        text.length <= 400000 &&
        methods.includes(method),
    );
    let doc;
    if (method === "json") {
      try {
        doc = JSON.parse(text);
      } catch {
        valid(false);
      }
    } else {
      valid(text.startsWith("<pre>") && text.endsWith("</pre>"));
      const [header, title, ...lines] = text.slice(5, -6).split("<br>");
      valid(width(lines));
      const [v, kind, store, edition, currency, zone, r, t, e] = header.split(" ");
      valid(kind === styles[method] && title === columns[kind]);
      doc = [
        v,
        kind,
        [store, edition, currency, zone],
        Number(r),
        Number(t),
        Number(e),
        lines.map((line) => {
          const [id, ...values] = line.split(" ");
          return [id, ...values.map((x) => (x === "-" ? null : Number(x)))];
        }),
      ];
    }
    valid(encode(doc, method) === text);
    return doc;
  }
  function stateOf(s) {
    const { rows, rev, kind } = head(s);
    valid(kind === "I");
    for (const r of rows) {
      valid(shape(r, 5));
      const [, p, f, last, changed] = r;
      valid(p === null ? f === null : money(p) && p > 0 && money(f) && money(p + f));
      valid(tick(last) && tick(changed) && last >= 1 && last <= changed && changed <= rev);
    }
  }
  function next(previous, { market, at, until, rows, approved }) {
    valid(approved === true);
    unique(rows);
    if (previous !== null) {
      stateOf(previous);
      valid(
        same(market, previous[2]) &&
          at > previous[4] &&
          until === previous[5] &&
          previous[6].length === rows.length,
      );
    }
    const rev = (previous?.[3] ?? 0) + 1;
    const entries = rows.map((r, i) => {
      valid(shape(r, 3));
      const [id, p, f] = r,
        prior = previous?.[6][i];
      valid(!prior || id === prior[0]);
      const feeChanged = !prior || prior[2] !== f;
      const changed = feeChanged || prior[1] !== p;
      return [id, p, f, feeChanged ? rev : prior[3], changed ? rev : prior[4]];
    });
    const state = ["stamp-1", "I", scope(market), rev, at, until, entries];
    stateOf(state);
    return state;
  }
  function pack(state, method) {
    stateOf(state);
    const [v, , market, rev, at, until, rows] = state;
    valid(methods.includes(method));
    const style = styles[method];
    const publicData = rows.map(([id, p, f, last, edit]) => {
      const dirty = Number(last === rev);
      const rest = { P: [], B: [dirty], I: [edit, dirty], S: [last], F: [f] }[style];
      return [id, p, ...rest];
    });
    return encode([v, style, market, rev, at, until, publicData], method);
  }

  // Memory is private to one authorized item. A missing or unavailable row
  // invalidates the cached quote. Unknown fees never count as free shipping.
  function decide(method, row, rev, prior, budget) {
    const [, p, x, b] = row;
    const seen = prior?.rev ?? 0,
      gap = seen > 0 && rev > seen + 1;
    valid(methods.includes(method) && tick(rev) && rev > seen && money(budget) && budget > 0);
    let fee = prior?.fee ?? null;
    let marker = 0;
    if (method === "stamp" || method === "json" || method === "item") {
      marker = x;
      valid(x >= (prior?.marker ?? 0));
      if (prior && x <= seen) {
        valid(x === prior.marker);
        if (method === "item") valid(prior.unit === p);
        valid((prior.unit === null) === (p === null));
      }
      if (method === "item") {
        if (gap ? x > seen : b === 1) fee = null;
      } else if (x > seen) fee = null;
    } else if (method === "bit" || method === "gap") {
      if (x === 1 || (gap && method === "gap")) fee = null;
    } else fee = method === "full" ? x : null;
    if (p === null) fee = null;
    const check =
      p !== null &&
      p <= budget &&
      (method !== "change" || p !== prior?.unit) &&
      (fee === null || p + fee <= budget);
    return { rev, marker, unit: p, fee, check };
  }
  return Object.freeze({
    methods: Object.freeze(methods),
    key,
    scope,
    encode,
    decode,
    next,
    pack,
    decide,
  });
})();
if (typeof module !== "undefined") module.exports = Stamp;
