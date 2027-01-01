"use strict";
// Only one store, one price and one new visitor unit per simple SKU. Local demo.
const stock = (() => {
  const label = (x) =>
    typeof x === "string" && /^[A-Z][A-Z0-9-]{0,31}$/.test(x);
  function need(ok) {
    if (!ok) throw Error("review withheld");
  }
  function num(n) {
    need(typeof n === "string" && /^(0|[1-9][0-9]{0,9})$/.test(n));
    return Number(n);
  }
  function uint(n) {
    return Number.isSafeInteger(n) && n >= 0 && n < 1e10;
  }
  function list(s) {
    need(typeof s === "string" && s.length <= 2048);
    const keys = s.split(",");
    need(
      keys.length <= 64 &&
        keys.every(label) &&
        new Set(keys).size === keys.length,
    );
    return keys;
  }
  function policy(store, at, end) {
    need(label(store) && uint(at) && uint(end) && end > at);
  }
  function checkRows(rows) {
    need(Array.isArray(rows) && rows.length > 0 && rows.length <= 512);
    const seen = new Set();
    for (const r of rows) {
      need(Array.isArray(r) && r.length === 5);
      const [key, regular, price, shipping, ready] = r;
      need(
        label(key) &&
          !seen.has(key) &&
          [regular, price, shipping].every(uint) &&
          regular > 0 &&
          price > 0 &&
          typeof ready === "boolean",
      );
      seen.add(key);
    }
  }
  function publish(csv, store, at, end) {
    policy(store, at, end);
    need(
      typeof csv === "string" &&
        csv.length <= 65536 &&
        !/[^\x20-\x7e\r\n]/.test(csv),
    );
    const lines = csv.replaceAll("\r\n", "\n").replace(/\n$/, "").split("\n");
    need(lines.shift() === "sku,regular,price,shipping,on_hand,held");
    const rows = lines.map((line) => {
      const [key, ...cols] = line.split(",");
      need(cols.length === 5);
      const [reg, price, ship, onHand, held] = cols.map(num);
      need(held <= onHand);
      return [key, reg, price, ship, onHand > held];
    });
    checkRows(rows);
    return ["ow-demo-one-krw", store, at, end, rows];
  }
  function review(doc, shop, watch, now, cap, allow) {
    need(typeof allow === "boolean");
    if (!allow) return { status: "revoked" };
    need(
      Array.isArray(doc) && doc.length === 5 && doc[0] === "ow-demo-one-krw",
    );
    const [, store, at, end, rows] = doc;
    policy(store, at, end);
    checkRows(rows);
    need(store === shop && uint(now) && uint(cap) && at <= now);
    const keys = list(watch);
    if (now >= end - 1) return { status: "late" };
    if (now - at > 5) return { status: "refresh" };
    const choices = rows.filter(
      ([sku, reg, price, fee, ready]) =>
        keys.includes(sku) && reg > price && price + fee <= cap && ready,
    );
    choices.sort((a, b) => a[2] + a[3] - b[2] - b[3] || (a[0] < b[0] ? -1 : 1));
    if (!choices.length) return { status: "hold" };
    const [sku, , price, shipping] = choices[0];
    return { status: "check", sku, price, shipping, total: price + shipping };
  }
  function compare(doc, shop, watch, now, cap, allow, receipt) {
    const next = review(doc, shop, watch, now, cap, allow);
    if (next.status !== "check") return next;
    if (!Array.isArray(receipt) || receipt.length !== 9)
      return { status: "hold" };
    const [store, sku, ts, units, price, shipping, total, ccy, backorder] =
      receipt;
    if (
      store !== shop ||
      sku !== next.sku ||
      !uint(ts) ||
      ts < doc[2] ||
      ts > now ||
      units !== 1 ||
      price !== next.price ||
      shipping !== next.shipping ||
      total !== next.total ||
      ccy !== "KRW" ||
      backorder !== false
    )
      return { status: "hold" };
    return { ...next, status: "matched" };
  }
  return Object.freeze({ publish, review, compare, num });
})();
if (typeof module !== "undefined") {
  module.exports = stock;
  if (require.main === module) {
    try {
      const fs = require("node:fs"),
        raw = Buffer.alloc(65537);
      let n = 0;
      while (n < raw.length) {
        const len = fs.readSync(0, raw, n, raw.length - n, null);
        if (!len) break;
        n += len;
      }
      if (n === raw.length) throw Error();
      const s = raw.subarray(0, n).toString("utf8"),
        [cmd, shop, ...args] = process.argv.slice(2);
      if (cmd === "publish" && args.length === 2)
        console.log(
          JSON.stringify(stock.publish(s, shop, ...args.map(stock.num))),
        );
      else if (
        ["review", "compare"].includes(cmd) &&
        args.length === 4 &&
        ["allow", "deny"].includes(args[3])
      ) {
        const value = JSON.parse(s);
        if (JSON.stringify(value) !== s.replace(/\r?\n$/, "")) throw Error();
        const params = [
          shop,
          args[0],
          stock.num(args[1]),
          stock.num(args[2]),
          args[3] === "allow",
        ];
        let r;
        if (cmd === "review") r = stock.review(value, ...params);
        else {
          if (!Array.isArray(value) || value.length !== 2) throw Error();
          r = stock.compare(value[0], ...params, value[1]);
        }
        console.log(JSON.stringify({ ...r, sent: 0, orders: 0 }));
      } else throw Error();
    } catch {
      console.error("입력 오류로 검토를 보류했습니다.");
      process.exitCode = 2;
    }
  }
}
