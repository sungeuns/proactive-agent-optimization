"use strict";
// Small, scoped offline lab grammar. No DOM insertion, URLs, user identities or budgets.
const Crossing = (() => {
  function must(ok) {
    if (!ok) throw Error("hold");
  }
  const token = (s) =>
    typeof s === "string" && /^[A-Za-z0-9][A-Za-z0-9._-]{0,47}$/.test(s);
  const n = (x, min = 1, max = Number.MAX_SAFE_INTEGER) =>
    Number.isSafeInteger(x) && x >= min && x <= max;
  const header =
    "shop,sku,zone,revision,observed_ms,unit_krw,shipping_krw,available,until_ms\n";
  function serialize(table, html) {
    if (!html) return JSON.stringify(table);
    return (
      "<table>" +
      table
        .map(
          (r) => "<tr>" + r.map((x) => "<td>" + x + "</td>").join("") + "</tr>",
        )
        .join("") +
      "</table>"
    );
  }
  function read(text, html) {
    must(
      typeof text === "string" &&
        text.length <= 262144 &&
        typeof html === "boolean",
    );
    if (!html) {
      const d = JSON.parse(text);
      must(
        Array.isArray(d) &&
          d.length >= 2 &&
          d.length <= 385 &&
          d.every((r) => Array.isArray(r) && r.length <= 9),
      );
      must(JSON.stringify(d) === text);
      return d;
    }
    // Accept only our generated table grammar. No browser HTML parsing of external content.
    must(
      text.startsWith("<table><tr><td>") && text.endsWith("</td></tr></table>"),
    );
    const raw = text.slice(15, -18).split("</td></tr><tr><td>");
    must(raw.length >= 2 && raw.length <= 385);
    const d = raw.map((line, i) => {
      const fields = line.split("</td><td>");
      must(fields.length <= 9);
      return fields.map((v, j) => (j < (i === 0 ? 3 : 2) ? v : Number(v)));
    });
    must(serialize(d, true) === text);
    return d;
  }
  function parse(text, html, scope, now) {
    const [head, ...body] = read(text, html);
    const [type, shop, zone, rev, issued, end] = head;
    must(
      n(now) &&
        head.length === 6 &&
        type === "OfferWatch1" &&
        token(shop) &&
        shop === scope.shop &&
        typeof zone === "string" &&
        /^\d{5}$/.test(zone) &&
        zone === scope.zone &&
        n(rev) &&
        n(issued) &&
        n(end) &&
        issued <= now &&
        now < end &&
        end - issued <= 25000,
    );
    const prices = new Map(),
      bills = new Map(),
      aliases = new Map();
    let csv = header;
    for (const row of body) {
      const [kind, sku, a, b, c, d, e, g] = row;
      must(token(sku));
      const label = sku.toLowerCase();
      must(!aliases.has(label) || aliases.get(label) === sku);
      aliases.set(label, sku);
      if (kind === "P") {
        must(
          row.length === 8 &&
            n(a, 1, rev) &&
            n(b, 1, issued) &&
            n(c, 1, 9999999999) &&
            n(d, 0, 9999999999) &&
            n(e, 0, 1) &&
            n(g, b + 1, b + 30000),
        );
        const last = prices.get(sku);
        must(!last || (last[0] < a && last[1] < b));
        if (a === rev) must(b === issued && g >= end);
        prices.set(sku, [a, b]);
        csv += [shop, sku, zone, a, b, c, d, e, g].join(",") + "\n";
      } else {
        must(
          kind === "Q" &&
            row.length === 5 &&
            !bills.has(sku) &&
            n(c, issued, now) &&
            ((a === 201 && n(b, 1, 99999999999)) || (a === 400 && b === 0)),
        );
        bills.set(sku, {
          shop,
          zone,
          revision: rev,
          sku,
          status: a,
          total: b,
          checked: c,
          quantity: 1,
          currency: "KRW",
        });
      }
    }
    must(
      aliases.size <= 128 && [...prices.values()].every((x) => x[0] === rev),
    );
    if (prices.size && bills.size)
      must(
        prices.size === bills.size &&
          [...bills.keys()].every((k) => prices.has(k)),
      );
    return { head, prices, bills, csv };
  }
  function keyOf(packet) {
    return JSON.stringify(packet.head);
  }
  function follow(stored, packet) {
    const h = packet.head;
    if (stored !== null) {
      const prev = JSON.parse(stored);
      must(prev.length === 6 && h.slice(0, 3).every((v, i) => v === prev[i]));
      must((h[3] > prev[3] && h[4] > prev[4]) || keyOf(packet) === stored);
    }
    return keyOf(packet);
  }
  function match(price, receipts, request, now) {
    must(
      n(now) &&
        keyOf(price) === keyOf(receipts) &&
        price.prices.has(request.sku),
    );
    const bill = receipts.bills.get(request.sku);
    must(
      bill &&
        bill.checked <= now &&
        now < price.head[5] &&
        ["shop", "zone", "revision", "sku", "quantity"].every(
          (k) => request[k] === bill[k],
        ),
    );
    return { ...bill };
  }
  return { parse, match, follow, keyOf };
})();
if (typeof module !== "undefined") module.exports = Crossing;
