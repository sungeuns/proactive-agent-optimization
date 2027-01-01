"use strict";
// Offline rehearsal. The public projection never receives caps, claims or identities.
// The private audit may look at later prices only to evaluate earlier decisions.
const OfferWatchWindow = ((display) => {
  const TERMS = "item,rev,at_ms,sale_end_ms,firm_until_ms";
  const headers = [...display.headers.slice(0, 2), TERMS];
  const LIMIT = display.LIMIT,
    MAX = 999999999999;
  const OFF = { sent: false, scheduled: false, may_display: false };
  function need(cond) {
    if (!cond) throw new Error("hold");
  }
  function num(token, zero = false) {
    need(typeof token === "string" && /^(0|[1-9][0-9]{0,11})$/.test(token));
    const v = Number(token);
    need(zero || v > 0);
    return v;
  }
  function lines(text, idx) {
    need(typeof text === "string" && text.length <= LIMIT);
    const value = text.replace(/^\uFEFF/, "").replaceAll("\r\n", "\n");
    need(/^[\x20-\x7e\n]+$/.test(value));
    const rows = value.split("\n");
    if (rows.at(-1) === "") rows.pop();
    const expected = headers[idx],
      width = expected.split(",").length;
    need(rows.length <= 150001 && rows.shift() === expected);
    return rows.map((row) => {
      need(row.length < 180);
      const v = row.split(",");
      need(v.length === width);
      return v;
    });
  }
  function choose(at, sale, firm, margin = 130, minimum = 420) {
    need(
      [at, sale, firm, margin, minimum].every(
        (n) => Number.isSafeInteger(n) && n >= 0,
      ),
    );
    need([1, 420, 3000].includes(minimum));
    const left = Math.min(sale, firm) - at - margin;
    return left > 3500 ? 3500 : left > 570 && minimum <= 420 ? 570 : 0;
  }
  function pricePaths(prices) {
    const books = new Map();
    for (const [item, ordinal, stamp, total, stock] of lines(prices, 1)) {
      need(/^[A-Z][A-Z0-9_]{0,31}$/.test(item));
      if (!books.has(item)) books.set(item, []);
      const path = books.get(item);
      const t = num(stamp, true);
      need(books.size <= 2000 && num(ordinal) === path.length + 1);
      need(
        (path.length ? t > path.at(-1).t : t === 0) &&
          (stock === "0" || stock === "1"),
      );
      path.push({ t, total: num(total), stock: stock === "1" });
    }
    need(books.size);
    return books;
  }
  function indexAt(path, t) {
    let l = 0,
      r = path.length;
    while (l < r) {
      const m = (l + r) >>> 1;
      if (path[m].t <= t) l = m + 1;
      else r = m;
    }
    return l - 1;
  }
  // A synthetic public quote at t. The catalog exists at t=0. Never postpone a
  // stock loss or infer an enforceable commitment from a real merchant's log.
  function project(requests, t, lead, horizon) {
    need(
      Number.isSafeInteger(t) &&
        t >= 0 &&
        Number.isSafeInteger(horizon) &&
        horizon > t &&
        horizon <= MAX,
    );
    need([1, 4, 5, 10, 30, 60].includes(lead));
    const delay = lead * 1000,
      items = [];
    for (const [item, path] of pricePaths(requests)) {
      const seen = indexAt(path, t);
      for (let i = 0; i <= seen; i++) need(path[i].stock);
      const active = Math.max(0, indexAt(path, t - delay));
      const next = active < seen ? path[active + 1].t : t;
      const until = Math.min(next + delay, horizon);
      need(until > t && until <= t + delay);
      items.push({
        item,
        rev: active + 1,
        total_krw: path[active].total,
        firm_until_ms: until,
      });
    }
    return {
      status: "simulation",
      v: 1,
      at_ms: t,
      lead_seconds: lead,
      items,
      ...OFF,
    };
  }
  function audit(watches, prices, terms, margin = 130, minimum = 420) {
    need(
      Number.isSafeInteger(margin) &&
        margin >= 0 &&
        margin <= 60000 &&
        [1, 420, 3000].includes(minimum),
    );
    const base = display.compare(
      watches,
      prices,
      display.headers[2] + "\n",
      minimum,
    );
    const paths = pricePaths(prices);
    let horizon,
      count = 0;
    const entries = [];
    for (const [item, limit, end, withdraw] of lines(watches, 0)) {
      horizon = Number(end);
      const path = paths.get(item),
        cap = Number(limit),
        cancel = withdraw === "" ? Infinity : Number(withdraw);
      let active = null;
      for (let i = 0; i < path.length; i++) {
        const p = path[i],
          prev = path[i - 1];
        if (!p.stock || p.total > cap || p.t >= cancel) {
          active = null;
        } else if (p.t < horizon && prev?.stock && prev.total > cap) {
          active = { cancel };
          entries.push(active);
        }
        p.entry = active;
      }
      let changed = Infinity;
      for (let i = path.length - 1; i >= 0; i--) {
        const p = path[i],
          after = path[i + 1];
        if (after && (p.total !== after.total || p.stock !== after.stock))
          changed = after.t;
        p.changed = changed;
      }
    }
    need(entries.length === base.episodes);
    const status = {
      honored: 0,
      broken: 0,
      incomplete: 0,
      absent: 0,
      expired: 0,
    };
    const observations = new Map();
    let unmatched = 0,
      stale_read = 0,
      repeats = 0;
    for (const [item, revision, stamp, end, firm] of lines(terms, 2)) {
      const path = paths.get(item),
        rev = num(revision),
        t = num(stamp, true);
      const sale = num(end),
        until = firm === "" ? 0 : num(firm);
      need(path && rev <= path.length && t < horizon);
      const q = path[rev - 1],
        j = indexAt(path, t);
      need(q.t <= t);
      const key = item + "," + revision + "," + stamp;
      const termsAtRead = end + "," + firm;
      need(!observations.has(key) || observations.get(key) === termsAtRead);
      observations.set(key, termsAtRead);
      count++;
      if (j !== rev - 1) {
        stale_read++;
        continue;
      }
      if (!q.entry || t >= q.entry.cancel) {
        unmatched++;
        continue;
      }
      const e = q.entry;
      // Evaluate the earliest supplied decision per reentry, independent of file order.
      if (e.row) {
        repeats++;
        if (t >= e.row.t) continue;
      }
      e.row = { q, t, sale, until };
    }
    const empty = () => ({
      long: 0,
      short: 0,
      hold: 0,
      fit: 0,
      overrun: 0,
      incomplete: 0,
    });
    const A = empty(),
      B = empty();
    let reviewed = 0;
    for (const e of entries) {
      if (!e.row) continue;
      reviewed++;
      const { q, t, sale, until } = e.row;
      if (!until) status.absent++;
      else if (until <= t) status.expired++;
      else if (q.changed < until) status.broken++;
      else if (until > horizon) status.incomplete++;
      else status.honored++;
      for (const out of [A, B]) {
        const ms = choose(t, sale, out === A ? sale : until, margin, minimum);
        if (!ms) {
          out.hold++;
          continue;
        }
        out[ms === 3500 ? "long" : "short"]++;
        const stop = t + ms + margin;
        if (stop > Math.min(q.changed, e.cancel, sale)) out.overrun++;
        else if (stop > horizon) out.incomplete++;
        else out.fit++;
      }
    }
    need(reviewed + unmatched + stale_read + repeats === count);
    return {
      status: "retrospective",
      v: 1,
      margin_ms: margin,
      minimum_ms: minimum,
      episodes: entries.length,
      rows: count,
      reviewed,
      without_check: entries.length - reviewed,
      unmatched,
      stale_read,
      repeats,
      commitments: status,
      arms: { A, B },
      ...OFF,
    };
  }
  return Object.freeze({
    headers: Object.freeze(headers),
    LIMIT,
    project,
    choose,
    audit,
  });
})(
  typeof module !== "undefined" && module.exports
    ? require(
        require("node:path").basename(__filename) === "OfferWatch-Window.cjs"
          ? "./OfferWatch-Display.cjs"
          : "./lantern_latch_pulse_gap_display.cjs",
      )
    : OfferWatchDisplay,
);

if (typeof module !== "undefined" && module.exports) {
  module.exports = OfferWatchWindow;
  if (require.main === module) {
    const fs = require("node:fs");
    function read(file) {
      const fd = fs.openSync(file, "r");
      try {
        const st = fs.fstatSync(fd);
        if (!st.isFile() || st.size < 1 || st.size > OfferWatchWindow.LIMIT)
          throw Error();
        const buf = Buffer.alloc(st.size);
        let offset = 0;
        while (offset < buf.length) {
          const n = fs.readSync(fd, buf, offset, buf.length - offset, null);
          if (!n) throw Error();
          offset += n;
        }
        if (fs.readSync(fd, Buffer.alloc(1), 0, 1, null)) throw Error();
        return buf.toString("utf8");
      } finally {
        fs.closeSync(fd);
      }
    }
    function integer(v) {
      if (!/^(0|[1-9][0-9]{0,11})$/.test(v)) throw Error();
      return Number(v);
    }
    try {
      const [op, ...args] = process.argv.slice(2);
      if (op === "--help" && !args.length) {
        process.stdout.write(
          "node OfferWatch-Window.cjs project requests.csv AT_MS LEAD_SECONDS HORIZON_MS\nnode OfferWatch-Window.cjs audit watch.csv prices.csv terms.csv [MARGIN_MS] [1|420|3000]\n",
        );
      } else {
        let result;
        if (op === "project" && args.length === 4)
          result = OfferWatchWindow.project(
            read(args[0]),
            ...args.slice(1).map(integer),
          );
        else if (op === "audit" && args.length >= 3 && args.length <= 5)
          result = OfferWatchWindow.audit(
            ...args.slice(0, 3).map(read),
            ...args.slice(3).map(integer),
          );
        else throw Error();
        process.stdout.write(JSON.stringify(result) + "\n");
      }
    } catch {
      process.stdout.write(
        '{"status":"hold","sent":false,"may_display":false,"scheduled":false}\n',
      );
      process.exitCode = 2;
    }
  }
}
