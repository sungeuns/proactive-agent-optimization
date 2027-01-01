"use strict";
// One product. Cap approval is supplied by the host, never inferred from a date.
const Honour = ((codec) => {
  const need = (test) => {
    if (!test) throw Error("hold");
  };
  const whole = (n, min = 1) => Number.isSafeInteger(n) && n >= min;
  function permit(tag, scope, at) {
    need(Array.isArray(tag) && tag.length === 8);
    const [kind, sku, qty, unit, shipping, limit, start, end] = tag;
    need(
      kind === "C" &&
        sku === scope.sku &&
        qty === 1 &&
        whole(unit) &&
        whole(shipping, 0) &&
        whole(limit) &&
        limit <= unit &&
        whole(start) &&
        whole(end) &&
        start <= at &&
        at < end &&
        end - start <= 120000,
    );
    return Object.freeze({ sku, unit, shipping, limit, start, end });
  }
  function open(body, html, scope, host) {
    let last = 0,
      closed = false;
    function clock() {
      const at = host.now();
      if (!whole(at) || at < last) {
        closed = true;
        throw Error("clock");
      }
      last = at;
      return at;
    }
    const at = clock();
    need(
      typeof body === "string" &&
        body.length <= 16384 &&
        typeof html === "boolean" &&
        host.publicTerms === true,
    );
    let tag = null;
    if (html) {
      const i = body.lastIndexOf("<tr><td>C</td>");
      if (i >= 0) {
        const raw = body.slice(i);
        const cells = raw.slice(8, -18).split("</td><td>");
        tag = cells.map((v, i) => (i <= 1 ? v : Number(v)));
        need(
          raw ===
            "<tr>" +
              tag.map((x) => "<td>" + x + "</td>").join("") +
              "</tr></table>",
        );
        body = body.slice(0, i) + "</table>";
      }
    } else {
      const d = JSON.parse(body);
      need(Array.isArray(d) && JSON.stringify(d) === body);
      if (d.at(-1)?.[0] === "C") {
        tag = d.pop();
        body = JSON.stringify(d);
      }
    }
    const p = codec.parse(body, html, scope, at),
      [type, shop, zone, revision, issued, until] = p.head;
    need(type === "OfferWatch1" && p.prices.size === 1 && p.bills.size === 1);
    const query = Object.freeze({
      shop,
      sku: scope.sku,
      zone,
      revision,
      quantity: 1,
    });
    const quote = codec.match(p, p, query, at);
    const current = p.csv.trimEnd().split("\n").at(-1).split(",");
    need(
      quote.status === 201 &&
        current[7] === "1" &&
        Number(current[5]) + Number(current[6]) === quote.total,
    );
    const approval = host.approval;
    if (!tag && host.linked === true) tag = approval?.terms;
    let cap = null;
    if (tag !== null) {
      need(
        approval &&
          Object.keys(query).every((k) => approval[k] === query[k]) &&
          JSON.stringify(approval.terms) === JSON.stringify(tag),
      );
      cap = permit(tag, scope, at);
      need(
        issued >= cap.start &&
          cap.unit === Number(current[5]) &&
          cap.shipping === Number(current[6]),
      );
    }
    const end = Math.min(until, cap?.end ?? until);
    const view = Object.freeze({
      ...query,
      through: end,
      ceiling: quote.total,
      route: cap ? "cap" : "base",
    });
    function close() {
      closed = true;
    }
    function allowed(reserve = 0) {
      try {
        const t = clock();
        if (
          closed ||
          !whole(reserve, 0) ||
          t + reserve >= end ||
          host.allowed(view) !== true
        ) {
          closed = true;
          return false;
        }
        return !closed;
      } catch {
        close();
        return false;
      }
    }
    function check(bill) {
      const ok =
        allowed() &&
        bill &&
        bill.route === view.route &&
        bill.currency === "KRW" &&
        bill.status === 201 &&
        Object.keys(query).every((k) => bill[k] === query[k]) &&
        whole(bill.total) &&
        bill.total <= view.ceiling &&
        whole(bill.checked) &&
        issued <= bill.checked &&
        bill.checked <= last &&
        bill.checked < end;
      if (!ok) close();
      return !!ok;
    }
    return { csv: p.csv, view, allowed, check, close };
  }
  return { open };
})(
  typeof module === "undefined"
    ? Crossing
    : require("./offerwatch_renew_crossing.js"),
);
if (typeof module !== "undefined") module.exports = Honour;
