"use strict";

// One trusted, continuously available offer with a fixed delivered-price scope.
// Use the same integer minute clock and smallest price unit at both ends.
// This module cannot verify feed integrity, consent or actual availability.
const OfferWatchCross = (() => {
  const fail = () => {
    throw new Error("Invalid price window");
  };
  const check = (x) => {
    if (!x) fail();
  };
  const num = (x, lo = 0, hi = 1e12) =>
    check(Number.isSafeInteger(x) && x >= lo && x <= hi);
  const price = (p) => num(p, -1e12);
  function scopeKey(s) {
    check(typeof s === "string" && /^[a-zA-Z0-9_.:-]{1,96}$/.test(s));
  }
  function validate(rows, through) {
    num(through);
    check(Array.isArray(rows) && rows.length > 0 && rows.length <= 50000);
    let prev = -1;
    for (const row of rows) {
      check(Array.isArray(row) && row.length === 2);
      const [at, p] = row;
      num(at, 0, through);
      price(p);
      check(at > prev);
      prev = at;
    }
  }
  function publish(scope, rows, through, minutes = 180) {
    scopeKey(scope);
    validate(rows, through);
    num(minutes, 1, 525600);
    const left = through - minutes;
    check(rows[0][0] <= left);
    const total = rows[rows.length - 1][1];
    let high = total;
    for (let j = rows.length - 1; j >= 0; j--) {
      high = Math.max(high, rows[j][1]);
      if (rows[j][0] <= left) break;
    }
    return { v: 1, scope, through, minutes, total, high };
  }
  function read(packet, scope, registered, limit, now, minutes = 180) {
    scopeKey(scope);
    num(registered);
    price(limit);
    num(now);
    num(minutes, 1, 525600);
    check(registered <= now);
    check(
      packet !== null && typeof packet === "object" && !Array.isArray(packet),
    );
    check(
      Object.keys(packet).sort().join(",") ===
        "high,minutes,scope,through,total,v",
    );
    const { through, total, high } = packet;
    check(
      packet.v === 1 && packet.scope === scope && packet.minutes === minutes,
    );
    num(through, 0, now);
    price(total);
    price(high);
    check(high >= total);
    if (through !== now) return "refresh";
    if (registered > now - minutes) return "history";
    return total <= limit && limit < high ? "review" : "quiet";
  }
  // A deliberately small, two-column CSV with no customer data. Minute 0 is
  // registration. No implicit currency conversion, interpolation or sorting.
  function csv(text, through) {
    check(typeof text === "string" && text.length <= 1000000);
    const lines = text
      .replace(/^\uFEFF/, "")
      .replaceAll("\r\n", "\n")
      .replace(/\n$/, "")
      .split("\n");
    check(
      lines.length >= 2 &&
        lines.length <= 50001 &&
        lines.shift() === "minute,total",
    );
    const rows = lines.map((line) => {
      check(/^(0|[1-9][0-9]*),(0|-?[1-9][0-9]*)$/.test(line));
      return line.split(",").map(Number);
    });
    validate(rows, through);
    check(rows[0][0] === 0);
    return rows;
  }
  // The seller emits one exact, visible fragment. Read it from an existing DOM.
  function html(packet) {
    const { scope, through, minutes, total, high } = packet;
    read(packet, scope, 0, total, through, minutes);
    return (
      '<dl data-window="1" data-scope="' +
      scope +
      '" data-minute="' +
      through +
      '"><dt>현재가</dt><dd>' +
      total +
      "</dd><dt><span>" +
      minutes +
      "</span>분 최고가</dt><dd>" +
      high +
      "</dd></dl>"
    );
  }
  function fromElement(el) {
    check(el?.tagName === "DL" && el.children.length === 4);
    const packet = {
      v: 1,
      scope: el.getAttribute("data-scope"),
      through: Number(el.getAttribute("data-minute")),
      minutes: Number(el.children[2].firstElementChild?.textContent),
      total: Number(el.children[1].textContent),
      high: Number(el.children[3].textContent),
    };
    check(html(packet) === el.outerHTML);
    return packet;
  }
  return Object.freeze({ publish, read, csv, html, fromElement });
})();
if (typeof module !== "undefined") module.exports = OfferWatchCross;
