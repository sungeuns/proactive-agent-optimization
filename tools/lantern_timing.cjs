"use strict";
// Trusted scheduler input. This only schedules the next check, never a display.
const B = require("./bookmark.cjs");
const tag =
  /^<span data-label="([A-Z][A-Z0-9_-]{2,31})" data-check="([0-9a-f]{32})" data-read="([1-9][0-9]{9})" data-until="([1-9][0-9]{9})" data-expires="([1-9][0-9]{9}|none)" data-last="(yes|no|unknown)">offer<\/span>$/;
const time = (v) => Number.isSafeInteger(v) && v >= 1e9 && v < 1e10;
function guard(b) {
  if (!b) throw Error("unsupported timing");
}
function decode(s, keys) {
  // Reject decimal and exponent spellings before JSON number conversion.
  guard(
    typeof s === "string" &&
      !/[.eE]/.test(
        s.replace(/"(?:[^"\\]|\\.)*"/g, "").replace(/true|false/g, ""),
      ),
  );
  const x = B.parse(s);
  guard(
    x &&
      Object.getPrototypeOf(x) === Object.prototype &&
      Object.keys(x).length === keys.length &&
      keys.every((k) => Object.hasOwn(x, k)),
  );
  return x;
}
function timing(fmt, body) {
  guard(typeof body === "string");
  if (fmt === "json")
    return decode(body, ["label", "check", "read", "until", "expires", "last"]);
  guard(fmt === "html");
  const [, label, check, read, until, expires, last] = tag.exec(body);
  return {
    label,
    check,
    read: +read,
    until: +until,
    expires: expires === "none" ? null : +expires,
    last: last === "unknown" ? null : last === "yes",
  };
}
function run(raw) {
  try {
    if (Buffer.isBuffer(raw))
      raw = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(
        raw,
      );
    guard(typeof raw === "string" && Buffer.byteLength(raw) <= 8192);
    const q = decode(raw, [
      "now",
      "at",
      "lead",
      "early",
      "limited",
      "label",
      "check",
      "format",
      "body",
    ]);
    const { now, at, lead, early, limited, label, check } = q;
    guard(
      time(now) &&
        time(at) &&
        at >= now &&
        at - now <= 86400 &&
        Number.isInteger(lead) &&
        lead >= 1 &&
        lead <= 3600,
    );
    guard(
      typeof early === "boolean" &&
        typeof limited === "boolean" &&
        typeof label === "string" &&
        /^[A-Z][A-Z0-9_-]{2,31}$/.test(label) &&
        typeof check === "string" &&
        /^[a-f0-9]{32}$/.test(check),
    );
    const row = timing(q.format, q.body);
    const { read, until, expires, last } = row;
    guard(
      row.label === label &&
        row.check === check &&
        time(read) &&
        time(until) &&
        read <= now &&
        now < until &&
        until - read <= 10,
    );
    guard(expires === null || (time(expires) && expires > now));
    guard(last === null || typeof last === "boolean");
    const advance =
      early &&
      ((expires !== null && expires <= at + lead) ||
        (limited && last === true));
    return { state: at === now || advance ? "now" : "later" };
  } catch {
    return { state: "hold" };
  }
}
module.exports = Object.freeze({ run });
if (require.main === module)
  (async () => {
    let result = { state: "hold" };
    try {
      guard(process.argv.length === 2);
      const data = [];
      let size = 0;
      for await (const piece of process.stdin) {
        guard((size += piece.length) <= 8192);
        data.push(piece);
      }
      result = run(Buffer.concat(data));
    } catch {}
    console.log(JSON.stringify(result));
  })();
