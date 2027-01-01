"use strict";
// Local pilot. Seller and agent share the approved scope and public breakpoints.
// Authenticating the issuer, current head and securing durable claims belong to the host.
const key = (x) => typeof x === "string" && /^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/.test(x);
const nat = (x) => Number.isSafeInteger(x) && x >= 0 && !Object.is(x, -0);
const won = (x) => nat(x) && x < 1e12;
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
function check(v) {
  if (!v) throw Error("승인 범위, 공지, 카트와 시간을 확인하세요.");
}
function policy(p) {
  check(p && Array.isArray(p.scope) && p.scope.length === 3 && Array.from(p.scope).every(key));
  const a = p.caps;
  check(Array.isArray(a) && a.length > 0 && a.length <= 16);
  for (let i = 0; i < a.length; i++) check(won(a[i]) && a[i] > (a[i - 1] ?? 0));
  return [p.scope.slice(), a.slice()];
}
function encode(doc) {
  check(Array.isArray(doc) && doc.length === 7);
  const [version, scope, caps, rev, at, end, rows] = doc;
  policy({ scope, caps });
  check(
    version === "gauge-krw-1" &&
      nat(rev) &&
      rev > 0 &&
      nat(at) &&
      nat(end) &&
      at < end &&
      end - at <= 86400000,
  );
  check(Array.isArray(rows) && rows.length > 0 && rows.length <= 2000);
  const ids = new Set();
  for (const r of rows) {
    check(Array.isArray(r) && r.length === 2 && key(r[0]) && !ids.has(r[0].toLowerCase()));
    ids.add(r[0].toLowerCase());
    check(r[1] === null || (nat(r[1]) && r[1] <= caps.length));
  }
  return JSON.stringify(doc);
}
function index(caps, total) {
  const i = caps.findIndex((n) => total <= n);
  return i < 0 ? caps.length : i;
}
function publish(p, { rev, at, end, rows }) {
  check(
    p.approved === true &&
      p.allowInference === true &&
      Array.isArray(rows) &&
      rows.length >= 1 &&
      rows.length <= 2000,
  );
  const [scope, caps] = policy(p);
  const values = Array.from(rows, (r) => {
    check(Array.isArray(r) && r.length === 2 && (r[1] === null || won(r[1])));
    return [r[0], r[1] === null ? null : index(caps, r[1])];
  });
  return encode(["gauge-krw-1", scope, caps, rev, at, end, values]);
}
function binding(grant) {
  const [scope, caps] = policy(grant);
  check(
    key(grant.id) &&
      key(grant.item) &&
      won(grant.budget) &&
      nat(grant.from) &&
      nat(grant.until) &&
      grant.until > grant.from,
  );
  return [scope, caps, grant.id, grant.item, grant.budget, grant.from, grant.until];
}
function enroll(grant) {
  check(grant?.approved === true);
  const initial = binding(grant);
  let used = false,
    ended = false,
    latest = 0,
    copy;
  function active(current, now) {
    if (ended) return false;
    if (
      current?.approved !== true ||
      !same(initial, binding(current)) ||
      !nat(now) ||
      now < initial[5] ||
      now >= initial[6]
    ) {
      ended = true;
      return false;
    }
    return true;
  }
  // Call only for a new, trusted scope. A null result means no cart request.
  return function reserve({ text, head, now, current }) {
    if (used || !active(current, now)) return null;
    check(typeof text === "string" && text.length <= 200000);
    const doc = JSON.parse(text);
    check(encode(doc) === text);
    const [, scope, caps, rev, at, end, rows] = doc;
    if (
      rev !== head ||
      rev < latest ||
      !same(scope, initial[0]) ||
      !same(caps, initial[1]) ||
      at < initial[5] ||
      now < at ||
      now >= end
    )
      return null;
    check(latest !== rev || copy === text);
    latest = rev;
    copy = text;
    const ix = rows.find((row) => row[0] === initial[3])?.[1];
    if (ix == null || ix >= caps.length || caps[ix] > initial[4]) return null;
    used = true;
    // A transport failure consumes the one attempt. A receipt is never transferable.
    let finished = false;
    return function confirm({ current, now: seen, head: authoritative, cart }) {
      if (finished) return null;
      finished = true;
      if (!active(current, seen) || seen < now || seen >= end || authoritative !== rev) return null;
      if (
        !cart ||
        !same(cart.scope, scope) ||
        cart.rev !== rev ||
        cart.item !== initial[3] ||
        cart.available !== true ||
        !nat(cart.checked) ||
        cart.checked < now ||
        cart.checked > seen ||
        !won(cart.total) ||
        cart.total > initial[4] ||
        index(caps, cart.total) !== ix
      )
        return null;
      return cart.total;
    };
  };
}
module.exports = Object.freeze({ publish, enroll });
