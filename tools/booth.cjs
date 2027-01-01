"use strict";
// Local callback receiver model, not a network endpoint. The host authenticates
// the issuer and binds a unique enrollment ID before calling these methods.
const number = (n) => Number.isSafeInteger(n) && n >= 0 && !Object.is(n, -0);
const money = (n) => number(n) && n <= 1e12;
const label = (x) =>
  typeof x === "string" && /^[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}$/.test(x);
function check(ok) {
  if (!ok) throw Error("잘못된 등록, 상품 조건 또는 표시 확인입니다.");
}
function fields(row, keys) {
  check(
    row &&
      Object.getPrototypeOf(row) === Object.prototype &&
      Object.keys(row).length === keys.length &&
      keys.every((k) => Object.hasOwn(row, k)),
  );
}
function identity(row) {
  check(
    label(row.id) && label(row.sku) && label(row.scope) && number(row.until),
  );
}
function enroll(db, grant) {
  check(db.isTransaction === false);
  fields(grant, ["id", "scope", "sku", "budget", "from", "until", "approved"]);
  identity(grant);
  const { id, scope, sku, budget, from, until, approved } = grant;
  check(approved === true && money(budget) && number(from) && from < until);
  db.exec(`CREATE TABLE IF NOT EXISTS booth (
    id TEXT PRIMARY KEY, scope TEXT NOT NULL, sku TEXT NOT NULL, budget INTEGER NOT NULL,
    starts INTEGER NOT NULL, expires INTEGER NOT NULL,
    seen INTEGER NOT NULL DEFAULT 0, spent INTEGER NOT NULL DEFAULT 0,
    displayed INTEGER NOT NULL DEFAULT 0, revoked INTEGER NOT NULL DEFAULT 0
  ) STRICT`);
  db.prepare(
    "INSERT INTO booth(id,scope,sku,budget,starts,expires) VALUES(?,?,?,?,?,?)",
  ).run(id, scope, sku, budget, from, until);
}
function revoke(db, id) {
  check(db.isTransaction === false);
  check(label(id));
  check(
    db.prepare("UPDATE booth SET revoked=1 WHERE id=?").run(id).changes === 1,
  );
}
async function receive(db, offer, { now, quote, present }) {
  check(db.isTransaction === false);
  fields(offer, [
    "id",
    "scope",
    "sku",
    "rev",
    "at",
    "until",
    "unit",
    "ship",
    "fee",
    "total",
  ]);
  identity(offer);
  const { id, scope, sku, rev, at, until, unit, ship, fee, total } = offer;
  check(
    number(at) &&
      at < until &&
      number(rev) &&
      rev > 0 &&
      [unit, ship, fee, total].every(money) &&
      unit + ship + fee === total,
  );
  const read = () =>
    db
      .prepare("SELECT * FROM booth WHERE id=? AND scope=? AND sku=?")
      .get(id, scope, sku);
  const row = read();
  check(row);
  const stop = () => {
    check(db.isTransaction === false);
    const r = read();
    return { stop: !!(r.displayed || r.revoked) };
  };
  const t = now(),
    end = Math.min(until, row.expires);
  check(db.isTransaction === false && number(t));
  if (row.displayed || row.revoked || row.spent || rev <= row.seen)
    return stop();
  if (at < row.starts || t < at || t >= end) return { stop: false };
  const take = total <= row.budget && t + 500 < end;
  // Reserve before entering asynchronous work. A failed quote also consumes
  // this one-check grant. An interrupted display is never silently retried.
  const res = db
    .prepare(
      `UPDATE booth SET seen=?,spent=?
    WHERE id=? AND seen<? AND revoked=0 AND displayed=0 AND spent=0`,
    )
    .run(rev, Number(take), id, rev);
  if (!take || res.changes !== 1) return stop();
  const actual = await quote(Object.freeze({ scope, sku }));
  const first = now();
  check(db.isTransaction === false && number(first) && first >= t);
  if (first + 500 >= end || read().revoked) return stop();
  if (
    !Array.isArray(actual) ||
    actual.length !== 3 ||
    ![0, 1, 2].every((i) => money(actual[i])) ||
    actual[0] !== ship ||
    actual[1] !== fee ||
    actual[2] !== total
  )
    return stop();
  const live = () => {
    const n = now();
    return number(n) && n >= first && n < end && !read().revoked;
  };
  if (!live()) return stop();
  // A trusted host must observe a continuous, unobscured display and
  // remove it on revocation or expiration. The clock check alone is insufficient.
  const confirmed = await present(Object.freeze({ sku, total, end }), live);
  const finish = now();
  check(db.isTransaction === false && number(finish) && finish >= first);
  if (confirmed === true && finish - first >= 500 && finish < end)
    db.prepare(
      "UPDATE booth SET displayed=? WHERE id=? AND seen=? AND spent=1 AND revoked=0 AND displayed=0",
    ).run(rev, id, rev);
  return stop();
}
module.exports = Object.freeze({ enroll, revoke, receive });
