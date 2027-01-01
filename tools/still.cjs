"use strict";
// Offline pilot. The trusted host owns an immutable sale scope, the current
// seller head, a single-writer log and the buyer's current consent. Never give
// a seller the private grant, pending quote, or the buyer's queue.
const S = require("./stamp.js");
const R = require("./rung.js");
const opt = R.spec("totalJSON", 500);
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const tick = (x) => Number.isSafeInteger(x) && x >= 0 && !Object.is(x, -0);
const money = (x) => tick(x) && x < 1e12;
function check(ok) {
  if (!ok) throw Error("상품 범위, 승인, 관측 순서와 비회원 카트 기록을 확인하세요.");
}
function encode(doc, format) {
  check(["json", "html"].includes(format) && Array.isArray(doc) && doc.length === 8);
  const [name, market, rev, at, until, size, items, changed] = doc;
  check(
    name === "still-1" &&
      tick(size) &&
      size >= 1 &&
      size <= 2000 &&
      Array.isArray(items) &&
      Array.isArray(changed),
  );
  // Stamp validates the complete market, timestamps and ordered identifiers.
  S.encode(
    [
      "stamp-1",
      "P",
      market,
      rev,
      at,
      until,
      items.map((r) => {
        check(Array.isArray(r) && r.length === 3);
        const [sku, unit, cap] = r;
        if (unit === null) check(cap === null);
        else R.interval("T", 500, unit, cap);
        return [sku, unit];
      }),
    ],
    "price",
  );
  check(market[2] === "KRW" && changed.length === Math.ceil(items.length / size));
  for (const v of changed) check(tick(v) && v >= 1 && v <= rev);
  if (format === "json") return JSON.stringify(doc);
  const title = [name, ...market, rev, at, until, size].join(" ");
  const rows = items.map(([sku, p, u]) =>
    [sku, p ?? "-", u ?? "-"].map((x) => "<td>" + x + "</td>").join(""),
  );
  return (
    "<table><caption>" +
    title +
    "</caption><tr><th>Item</th><th>Price</th><th>DeliveredUpper</th></tr>" +
    rows.map((r) => "<tr>" + r + "</tr>").join("") +
    "</table><p>LastChange " +
    changed.join(" ") +
    "</p>"
  );
}
function publish(state, size, format) {
  const [, , market, rev, at, until, items] = R.decode(R.pack(state, opt), opt);
  check(tick(size) && size >= 1 && size <= 2000);
  const changed = [];
  for (let i = 0; i < items.length; i += size) {
    changed.push(Math.max(...state[6].slice(i, i + size).map((r) => r[4])));
  }
  return encode(["still-1", market, rev, at, until, size, items, changed], format);
}
function decode(text, format) {
  check(typeof text === "string" && text.length > 0 && text.length <= 500000);
  let doc;
  if (format === "json") doc = JSON.parse(text);
  else {
    const [top, tail] = text.split("</table><p>LastChange ");
    check(tail && top.startsWith("<table><caption>"));
    const [head, table] = top.slice("<table><caption>".length).split("</caption>");
    const [name, a, b, c, d, r, t, e, size] = head.split(" ");
    const rows = table
      .split("<tr>")
      .slice(2)
      .map((s) => {
        const [sku, p, u] = s.slice(4, -10).split("</td><td>");
        return [sku, p === "-" ? null : Number(p), u === "-" ? null : Number(u)];
      });
    doc = [
      name,
      [a, b, c, d],
      Number(r),
      Number(t),
      Number(e),
      Number(size),
      rows,
      tail.slice(0, -4).split(" ").map(Number),
    ];
  }
  check(encode(doc, format) === text);
  return doc;
}
function policy(g) {
  check(
    g && g.approved === true && S.key(g.grant) && S.key(g.item) && money(g.budget) && g.budget > 0,
  );
  check(
    tick(g.at) && tick(g.until) && g.at < g.until && tick(g.keep) && g.keep <= 60000 && g.keep > 0,
  );
  return [S.scope(g.market), g.grant, g.item, g.budget, g.at, g.until, g.keep];
}
function book(text, format) {
  const [, market, rev, at, end, size, items, changed] = decode(text, format);
  const index = new Map(items.map(([id], i) => [id, i]));
  return { market, rev, at, end, size, items, changed, index };
}
function slot(doc, g) {
  const ix = doc.index.get(g.item);
  check(same(doc.market, g.market) && ix !== undefined && g.at <= doc.at);
  return { row: doc.items[ix], change: doc.changed[Math.floor(ix / doc.size)] };
}
function checkQuote(grant, doc, quote, checked) {
  const old = slot(doc, grant);
  check(Array.isArray(quote) && quote.length === 4);
  const [sku, unit, total, fee] = quote;
  check(
    sku === grant.item &&
      unit === old.row[1] &&
      money(unit) &&
      money(total) &&
      money(fee) &&
      unit + fee === total,
  );
  check(
    total <= grant.budget &&
      R.matches(opt, old.row, total) &&
      tick(checked) &&
      checked >= doc.at &&
      checked < Math.min(grant.until, doc.end),
  );
  return old.change;
}
function keep({ grant, text, format, quote, checked }) {
  const binding = policy(grant);
  checkQuote(grant, book(text, format), quote, checked);
  return { binding, format, text, quote: quote.slice(), checked };
}
function continuity(before, after, identical, head, complete) {
  if (complete !== true || head !== after.rev || before.rev > after.rev) return "unverified";
  if (before.rev === after.rev) return identical ? null : "unverified";
  if (after.at <= before.at) return "unverified";
  if (
    before.size !== after.size ||
    before.end !== after.end ||
    before.items.length !== after.items.length ||
    before.items.some(([id], i) => after.items[i][0] !== id)
  )
    return "replaced";
  for (let i = 0; i < after.changed.length; i++) {
    const marker = after.changed[i];
    if (marker <= before.rev) {
      if (before.changed[i] !== marker) return "unverified";
      const start = i * after.size,
        end = Math.min(start + after.size, after.items.length);
      for (let j = start; j < end; j++) {
        if (before.items[j][1] !== after.items[j][1] || before.items[j][2] !== after.items[j][2])
          return "unverified";
      }
    }
  }
  return null;
}
// One pair of trusted public documents only. All consent and receipt checks
// stay private to the corresponding registration. No output callbacks here.
// A decision is not a durable claim. Persist a unique claim *before* display.
function reviewBatch({ entries, current, head, now, complete }) {
  check(Array.isArray(entries) && entries.length > 0 && entries.length <= 2000);
  let pair;
  return Array.from(entries, ({ grant, saved }) => {
    if (grant?.approved !== true) return "revoked";
    if (!same(saved.binding, policy(grant))) return "replaced";
    const { text, format, quote, checked } = saved;
    if (!pair) {
      const before = book(text, format);
      const after = current === text ? before : book(current, format);
      pair = {
        text,
        format,
        before,
        after,
        reason: continuity(before, after, text === current, head, complete),
      };
    }
    check(pair.text === text && pair.format === format);
    const { before, after, reason } = pair;
    const marker = checkQuote(grant, before, quote, checked);
    const active = slot(after, grant);
    check(tick(now) && now >= checked && after.at <= now);
    if (now >= Math.min(grant.until, before.end, checked + grant.keep)) return "expired";
    if (reason) return reason;
    if (before.rev !== after.rev && after.at < checked) return "unverified";
    if (marker !== active.change) return "changed";
    return "ready";
  });
}
function review({ grant, saved, ...input }) {
  return reviewBatch({ ...input, entries: [{ grant, saved }] })[0];
}
module.exports = { publish, decode, keep, review, reviewBatch };
