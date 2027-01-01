"use strict";
// Strict, offline exercise for fixed store and variant identifiers, KRW, one unit.
const branches = (() => {
  const need = (v) => {
    if (!v) throw new Error("입력 형식이나 가격판 순서를 확인하세요.");
  };
  const id = (v) =>
    typeof v === "string" && /^[A-Z0-9][A-Z0-9_-]{0,31}$/.test(v);
  const amount = (v) => Number.isSafeInteger(v) && v >= 1 && v <= 9999999999;
  const natural = (v) => {
    need(typeof v === "string" && /^[1-9]\d{0,9}$/.test(v));
    return Number(v);
  };
  function publish(csv) {
    need(typeof csv === "string" && csv.length > 0 && csv.length <= 262144);
    const lines = csv.replace(/\r\n/g, "\n").replace(/\n$/, "").split("\n");
    need(
      lines.shift() === "issue,store,sku,state,krw" &&
        lines.length > 0 &&
        lines.length <= 4096,
    );
    const stock = new Map();
    let last = 0;
    for (const line of lines) {
      const parts = line.split(",");
      need(parts.length === 5);
      const [seq, store, sku, state, value] = parts;
      const issue = natural(seq),
        krw = natural(value);
      need(
        issue >= last &&
          issue <= last + 1 &&
          id(store) &&
          id(sku) &&
          ["sale", "regular"].includes(state),
      );
      last = issue;
      const key = store + "/" + sku;
      const prev = stock.get(key);
      need(!prev || prev.issue < issue);
      const continuous = prev && prev.issue + 1 === issue;
      const proof =
        state === "regular" ? [issue, krw] : continuous ? prev.proof : null;
      stock.set(key, { issue, store, sku, state, krw, proof });
    }
    return {
      version: 1,
      issue: last,
      rows: [...stock.keys()]
        .sort()
        .map((k) => stock.get(k))
        .filter((x) => x.issue === last)
        .map((r) => [r.store, r.sku, r.state, r.krw, r.proof]),
    };
  }
  function review(doc, store, sku, after, limit, consent) {
    need(typeof consent === "boolean");
    if (!consent) return "revoked";
    need(id(store) && id(sku) && amount(after) && amount(limit));
    need(
      doc &&
        Object.getPrototypeOf(doc) === Object.prototype &&
        Object.keys(doc).sort().join(",") === "issue,rows,version" &&
        doc.version === 1 &&
        amount(doc.issue) &&
        doc.issue <= 4096 &&
        Array.isArray(doc.rows) &&
        doc.rows.length >= 1 &&
        doc.rows.length <= 4096,
    );
    let found,
      prev = "";
    for (const r of doc.rows) {
      need(Array.isArray(r) && r.length === 5);
      const [s, k, state, krw, proof] = r;
      const label = s + "/" + k;
      need(
        id(s) &&
          id(k) &&
          label > prev &&
          ["regular", "sale"].includes(state) &&
          amount(krw),
      );
      if (proof !== null)
        need(
          Array.isArray(proof) &&
            proof.length === 2 &&
            proof.every(amount) &&
            proof[0] <= doc.issue,
        );
      if (state === "regular")
        need(proof && proof[0] === doc.issue && proof[1] === krw);
      else need(!proof || proof[0] < doc.issue);
      prev = label;
      if (s === store && k === sku) found = r;
    }
    if (after >= doc.issue) return "old";
    if (!found) return "missing";
    const [, , state, price, proof] = found;
    if (state !== "sale") return "regular";
    if (price > limit) return "over";
    if (!proof || proof[0] <= after) return "unknown";
    return price < proof[1] ? "quote" : "unchanged";
  }
  return Object.freeze({ publish, review, natural });
})();
if (typeof module !== "undefined") {
  module.exports = branches;
  if (require.main === module) {
    try {
      const fs = require("node:fs");
      const parts = process.argv.slice(2);
      const raw = Buffer.alloc(262145);
      let n = 0;
      while (n < raw.length) {
        const len = fs.readSync(0, raw, n, raw.length - n, null);
        if (!len) break;
        n += len;
      }
      if (n === raw.length) throw Error();
      const text = raw.subarray(0, n).toString("utf8");
      if (parts.length === 1 && parts[0] === "publish")
        console.log(JSON.stringify(branches.publish(text)));
      else if (
        parts.length === 6 &&
        parts[0] === "review" &&
        ["allow", "deny"].includes(parts[5])
      ) {
        const doc = JSON.parse(text);
        if (text.trim() !== JSON.stringify(doc)) throw Error();
        const status = branches.review(
          doc,
          parts[1],
          parts[2],
          branches.natural(parts[3]),
          branches.natural(parts[4]),
          parts[5] === "allow",
        );
        console.log(JSON.stringify({ status, sent: 0, orders: 0 }));
      } else throw Error();
    } catch {
      console.error("입력 오류로 검토를 보류했습니다.");
      process.exitCode = 2;
    }
  }
}
