"use strict";
// Repeat a primary candidate on its next observed step if still discounted.
// Carrying an old row requires an explicit fresh equality check by the seller.
// Each connection owns its previous *decoded* file, never the user's limits.
const { createHash } = require("node:crypto");
const R = require("./rejoin.cjs"),
  F = require("./frontier.js");
const digest = (s) => createHash("sha256").update(s).digest("base64url");
const check = (x) => {
  if (!x) throw Error("같은 연결의 직전 공지와 범위, 순서를 확인하세요.");
};
function parse(file) {
  check(typeof file === "string" && file.length <= 16384);
  const data = JSON.parse(file);
  const [, [store, country, currency, edition], registeredStep, step, observedAt, validUntil, depth] =
    data;
  F.readMeter(file, {
    scope: { store, country, currency, edition },
    registeredStep,
    step,
    observedAt,
    validUntil,
    depth,
    approved: true,
  });
  return data;
}
function pack(previous, file) {
  if (file === null) return null;
  const b = parse(file);
  if (previous === null) return file;
  const a = parse(previous);
  check(
    JSON.stringify(a[1]) === JSON.stringify(b[1]) && a[6] === b[6] && b[3] > a[3] && b[4] >= a[5],
  );
  if (b[3] !== a[3] + 1) return file;
  const index = new Map(a[7].map((x, i) => [x[0], i]));
  const parts = b[7].map((row) => {
    const i = index.get(row[0]);
    if (i === undefined) return row;
    const old = a[7][i];
    return row[1] === old[1] && row[2] === old[2] ? i : row;
  });
  const same = parts.length === a[7].length && parts.every((x, i) => x === i);
  const text = JSON.stringify(["next-1", b[3], b[4], b[5], digest(previous), same ? null : parts]);
  return text.length < file.length ? text : file;
}
function unpack(previous, text) {
  check(typeof text === "string" && text.length <= 16384);
  const d = JSON.parse(text);
  if (d[0] === "meter-1") {
    pack(previous, text);
    return text;
  }
  check(
    Array.isArray(d) && d.length === 6 && d[0] === "next-1" && previous && d[4] === digest(previous),
  );
  const base = parse(previous);
  const parts = d[5];
  check(parts === null || (Array.isArray(parts) && parts.length <= 100));
  const rows =
    parts === null
      ? base[7]
      : parts.map((x) => {
          if (Array.isArray(x)) return x;
          check(Number.isInteger(x) && x >= 0 && x < base[7].length);
          return base[7][x];
        });
  const file = JSON.stringify(["meter-1", base[1], 0, d[1], d[2], d[3], base[6], rows]);
  check(pack(previous, file) === text);
  return file;
}
function sender() {
  let previous = null,
    primary = new Set();
  return function emit(view, normal) {
    const regular = normal ? parse(normal)[7] : [];
    const now = new Set(regular.map((x) => x[0]));
    const rows = view.rows.filter((x) => now.has(x[0]) || primary.has(x[0]));
    const file = R.select(null, { ...view, rows });
    const message = pack(previous, file);
    primary = now;
    previous = file;
    return message;
  };
}
module.exports = { sender, pack, unpack };
