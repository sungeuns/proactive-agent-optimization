"use strict";
// Offline replays of the ShelfStart KRW profile. No network, sender or checkout.
const Encore = (() => {
  const header =
    "shop,sku,zone,revision,observed_ms,unit_krw,shipping_krw,available,until_ms";
  const token = (s) =>
    typeof s === "string" && /^[0-9A-Za-z][a-zA-Z0-9._-]{0,47}$/.test(s);
  const int = (n, lo = 1, hi = 9999999999) =>
    Number.isSafeInteger(n) && lo <= n && n <= hi;
  const check = (ok) => {
    if (!ok) throw Error("hold");
  };
  const decimal = (x) => {
    check(/^(0|[1-9]\d{0,12})$/.test(x));
    return Number(x);
  };
  function lines(raw, head) {
    check(
      typeof raw === "string" &&
        raw.length <= 4194304 &&
        /^[\x20-\x7E\r\n]+$/.test(raw),
    );
    const [h, ...rows] = raw
      .replaceAll("\r\n", "\n")
      .replace(/\n$/, "")
      .split("\n");
    check(head === h && rows.length >= 1 && rows.length <= 20000);
    return rows;
  }
  function time(t, end) {
    return (
      int(t, 1, 4102444799999) &&
      int(end, t + 1001, Math.min(t + 30000, 4102444799999))
    );
  }
  function series(raw) {
    const items = new Map(),
      names = new Set();
    let shop, zone;
    for (const line of lines(raw, header)) {
      const parts = line.split(","),
        [s, sku, z] = parts;
      shop ??= s;
      zone ??= z;
      check(
        parts.length === 9 &&
          token(shop) &&
          token(sku) &&
          /^\d{5}$/.test(zone) &&
          s === shop &&
          z === zone,
      );
      const [r, t, u, f, a, e] = parts.slice(3).map(decimal);
      if (!items.has(sku)) {
        check(!names.has(sku.toLowerCase()) && names.size < 128);
        names.add(sku.toLowerCase());
        items.set(sku, []);
      }
      const rows = items.get(sku);
      check(
        r === rows.length + 1 &&
          t > (rows.at(-1)?.t || 0) &&
          time(t, e) &&
          int(u) &&
          int(f, 0) &&
          int(a, 0, 1),
      );
      rows.push({ r, t, u, f, a, e, total: u + f });
    }
    const rounds = items.values().next().value.length;
    for (const rows of items.values()) check(rows.length === rounds);
    return { shop, zone, items, rounds };
  }
  // Only windows ending before the current quote can establish a return.
  function peaks(rows, k, round, kind) {
    let max = rows[round - 1].total;
    const out = [];
    if (kind === "now" || !rows[round - 1].a) return out;
    for (let i = round - k - 1; i >= 0; i--) {
      if (
        (kind === "last" && i < round - 2) ||
        (kind === "lastPair" && i < round - 3)
      )
        break;
      const first = rows[i],
        last = rows[i + k - 1];
      const min = Math.min(first.total, last.total);
      if (first.a && last.a && min > max) {
        out.push([i + 1, min]);
        max = min;
      }
    }
    return out;
  }
  function windows(rows, k, list, pack) {
    for (let i = 0; i < list.length;) {
      const [start, value] = list[i];
      if (pack && i + 2 < list.length) {
        const step = start - list[i + 1][0],
          gain = list[i + 1][1] - value;
        let j = i + 2;
        while (
          j < list.length &&
          list[j][0] === start - step * (j - i) &&
          list[j][1] === value + gain * (j - i)
        )
          j++;
        if (j - i >= 3) {
          rows.push(["R", k, start, value, j - i, step, gain]);
          i = j;
          continue;
        }
      }
      rows.push(["W", k, start, value]);
      i++;
    }
  }
  function publish(s, round = s.rounds, kind = "both") {
    check(
      int(round, 1, s.rounds) &&
        ["now", "last", "lastPair", "both", "plain", "runs"].includes(kind),
    );
    const rows = [["Encore1", s.shop, s.zone, round]];
    for (const sku of Array.from(s.items.keys()).sort()) {
      const seq = s.items.get(sku),
        { t, u, f, a, e } = seq[round - 1];
      rows.push(["P", sku, t, u, f, a, e, seq[0].t]);
      for (const k of [1, 2]) {
        const list = peaks(seq, k, round, kind),
          choices = [];
        windows(choices, k, list, kind === "both" || kind === "runs");
        if (kind === "both" && list.length >= 3) {
          const offsets = [],
            gains = [];
          let prev = round,
            price = u + f;
          for (const [r, v] of list) {
            offsets.push(prev - r);
            gains.push(v - price);
            prev = r;
            price = v;
          }
          const delta = ["D", k, offsets.join("."), gains.join(".")];
          if (JSON.stringify([delta]).length < JSON.stringify(choices).length) {
            rows.push(delta);
            continue;
          }
        }
        for (const row of choices) rows.push(row);
      }
    }
    return rows;
  }
  function serialize(d, html = false) {
    return html
      ? "<table>" +
          d
            .map(
              (r) =>
                "<tr>" + r.map((x) => "<td>" + x + "</td>").join("") + "</tr>",
            )
            .join("") +
          "</table>"
      : JSON.stringify(d);
  }
  function read(raw) {
    check(
      typeof raw === "string" &&
        raw.length <= 8388608 &&
        /^[\x20-\x7e]+$/.test(raw),
    );
    const html = raw.startsWith("<table>");
    // Read only the canonical inert table. Never load seller markup into a DOM.
    const d = html
      ? raw
          .slice(15, -18)
          .split("</td></tr><tr><td>")
          .map((line, i) => {
            const c = line.split("</td><td>");
            return c.map((v, j) =>
              j < (i === 0 ? 3 : c[0] === "P" ? 2 : 1) ||
              (c[0] === "D" && j >= 2)
                ? v
                : decimal(v),
            );
          })
      : JSON.parse(raw);
    check(
      Array.isArray(d) &&
        d.length >= 2 &&
        d.length <= 40001 &&
        d.every((r) => Array.isArray(r) && r.length <= 8) &&
        serialize(d, html) === raw,
    );
    const [[tag, shop, zone, round], ...body] = d;
    check(
      d[0].length === 4 &&
        tag === "Encore1" &&
        token(shop) &&
        typeof zone === "string" &&
        /^\d{5}$/.test(zone) &&
        int(round, 1, 20000),
    );
    const items = new Map(),
      names = new Set();
    let prev = "",
      p,
      level;
    for (const row of body) {
      const [type, key, t, u, f, a, e, origin] = row;
      if (type === "P") {
        check(
          token(key) &&
            (names.size + 1) * round <= 20000 &&
            prev < key &&
            !names.has(key.toLowerCase()) &&
            names.size < 128,
        );
        check(
          row.length === 8 &&
            int(origin, 1, t - round + 1) &&
            (round > 1 || origin === t) &&
            int(u) &&
            int(f, 0) &&
            int(a, 0, 1) &&
            time(t, e),
        );
        names.add(key.toLowerCase());
        prev = key;
        level = 1;
        p = { t, origin, u, f, total: u + f, a, e, w: [null, [], []] };
        items.set(key, p);
      } else if (type === "D") {
        check(
          p?.a &&
            row.length === 4 &&
            int(key, level, 2) &&
            !p.w[key].length &&
            typeof t === "string" &&
            typeof u === "string" &&
            t.length <= round * 6 &&
            u.length <= round * 12,
        );
        const back = t.split("."),
          rise = u.split(".");
        check(back.length === rise.length && int(back.length, 3, round - key));
        let start = round,
          value = p.total;
        for (let j = 0; j < back.length; j++) {
          const step = decimal(back[j]),
            gain = decimal(rise[j]);
          check(
            int(step, j ? 1 : key, start - 1) &&
              int(gain, 1, 19999999998 - value),
          );
          start -= step;
          value += gain;
          p.w[key].push([start, value]);
        }
        level = key + 1;
      } else {
        check(
          ((type === "W" && row.length === 4) ||
            (type === "R" &&
              row.length === 7 &&
              int(f, 3, round) &&
              int(a, 1, round) &&
              int(e, 1, 19999999998) &&
              t - (f - 1) * a >= 1 &&
              u + (f - 1) * e <= 19999999998)) &&
            p?.a &&
            int(key, level, 2) &&
            int(t, 1, round - key),
        );
        const last = p.w[key].at(-1);
        check(
          t < (last?.[0] ?? round) &&
            int(u, (last?.[1] ?? p.total) + 1, 19999999998),
        );
        level = key;
        p.w[key].push([t, u]);
        if (type === "R")
          for (let j = 1; j < f; j++) p.w[key].push([t - j * a, u + j * e]);
      }
    }
    // A claimed pair requires an equal or stronger one-row witness at its end or later.
    for (const p of items.values()) {
      let i = 0;
      for (const [start, minimum] of p.w[2]) {
        while (i < p.w[1].length && p.w[1][i][1] < minimum) i++;
        check(i < p.w[1].length && p.w[1][i][0] > start);
      }
    }
    return { shop, zone, round, items };
  }
  function remember(packet, limits) {
    const seen = new Set(),
      shown = [];
    for (const line of lines(limits, "sku,budget_krw")) {
      const bits = line.split(","),
        [sku, price] = bits,
        cap = decimal(price);
      const p = packet.items.get(sku);
      check(
        bits.length === 2 &&
          int(cap, 1, 99999999999) &&
          p?.a &&
          p.total <= cap &&
          !seen.has(sku),
      );
      shown.push([sku, cap, packet.round, p.t, p.total, p.origin]);
      seen.add(sku);
    }
    return ["LocalSeen1", packet.shop, packet.zone, shown];
  }
  function review(packet, book) {
    check(
      Array.isArray(book) &&
        book.length === 4 &&
        book[0] === "LocalSeen1" &&
        book[1] === packet.shop &&
        book[2] === packet.zone,
    );
    const seen = new Set();
    check(Array.isArray(book[3]) && int(book[3].length, 1, 128));
    return book[3].map((row) => {
      check(Array.isArray(row) && row.length === 6);
      const [sku, cap, r, t, total, origin] = row,
        p = packet.items.get(sku);
      check(
        token(sku) &&
          !seen.has(sku) &&
          int(cap, 1, 99999999999) &&
          int(total, 1, Math.min(cap, 19999999998)) &&
          int(r, 1, packet.round) &&
          int(t, 1, 4102444799999) &&
          int(origin, 1, t - r + 1) &&
          (r > 1 || origin === t),
      );
      seen.add(sku);
      if (!p) return { sku, status: "absent", one: null, two: null };
      // A public witness can contradict a locally confirmed earlier quote.
      check(p.w[1].every(([start, x]) => start !== r || x === total));
      check(
        p.w[2].every(([start, x]) => start > r || start + 1 < r || x <= total),
      );
      check(
        p.origin === origin &&
          (r === packet.round
            ? p.t === t && p.total === total && p.a
            : p.t - t >= packet.round - r),
      );
      const status = !p.a ? "unavailable" : p.total > cap ? "over" : "within";
      const witness = (k) =>
        status === "within"
          ? (p.w[k].find(([start, x]) => start > r && x > cap) ?? null)
          : null;
      return { sku, status, total: p.total, one: witness(1), two: witness(2) };
    });
  }
  function confirm(packet, book, sku, k) {
    const result = review(packet, book).find((x) => x.sku === sku);
    check(int(k, 1, 2) && result?.[k === 1 ? "one" : "two"]);
    const p = packet.items.get(sku);
    return [
      ...book.slice(0, 3),
      book[3].map((row) =>
        row[0] === sku
          ? [sku, row[1], packet.round, p.t, p.total, p.origin]
          : row,
      ),
    ];
  }
  return {
    header,
    series,
    publish,
    serialize,
    read,
    remember,
    review,
    confirm,
  };
})();
if (typeof module !== "undefined") module.exports = Encore;
