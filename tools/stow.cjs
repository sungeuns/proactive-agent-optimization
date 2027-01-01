"use strict";
// Local simulation of one trusted storefront's guest, single-unit delivery quotes.
// A decision is never an authority to access a cart, publish a watch or notify a user.
(() => {
  const max = 10000;
  const maxBytes = 2000000;
  const natural = (x) => Number.isSafeInteger(x) && x >= 0 && !Object.is(x, -0);
  const money = (x) => natural(x) && x < 1e12;
  const sku = (x) => typeof x === "string" && /^[A-Z0-9][A-Z0-9._-]{0,47}$/.test(x);
  const scope = (v) =>
    typeof v.issuer === "string" &&
    /^[a-z][a-z0-9-]{0,47}$/.test(v.issuer) &&
    typeof v.zone === "string" &&
    /^[0-9]{5}$/.test(v.zone) &&
    natural(v.revision) &&
    v.revision > 0;
  function check(ok) {
    if (!ok) throw Error("상점, 기준가, 등록 조건과 묶음 크기를 확인하세요.");
  }

  function fields(v, names) {
    return (
      v !== null &&
      typeof v === "object" &&
      !Array.isArray(v) &&
      Reflect.ownKeys(v).length === names.length &&
      names.every((k) => {
        const d = Object.getOwnPropertyDescriptor(v, k);
        return d && d.enumerable && Object.hasOwn(d, "value");
      })
    );
  }

  function list(rows) {
    if (
      !Array.isArray(rows) ||
      rows.length > max ||
      Reflect.ownKeys(rows).length !== rows.length + 1
    )
      return false;
    for (let i = 0; i < rows.length; i++) {
      const d = Object.getOwnPropertyDescriptor(rows, String(i));
      if (!d || !d.enumerable || !Object.hasOwn(d, "value")) return false;
    }
    return true;
  }

  function validate(requests, width) {
    check(Number.isInteger(width) && width >= 1 && width <= max && list(requests));
    const seen = new Set();
    for (const q of requests) {
      check(
        fields(q, ["sku", "approved", "anchor", "cap"]) &&
          sku(q.sku) &&
          !seen.has(q.sku) &&
          typeof q.approved === "boolean" &&
          (q.anchor === null || money(q.anchor)) &&
          money(q.cap),
      );
      seen.add(q.sku);
    }
  }

  // All rows are bound to one snapshot. A bad row or duplicate invalidates this revision.
  function index(v) {
    if (!(
      fields(v, [
        "issuer",
        "zone",
        "currency",
        "revision",
        "from",
        "until",
        "kind",
        "quantity",
        "items",
      ]) &&
      scope(v) &&
      v.currency === "KRW" &&
      natural(v.from) &&
      natural(v.until) &&
      v.from < v.until &&
      v.kind === "solo" &&
      v.quantity === 1 &&
      list(v.items)
    ))
      return null;
    const result = new Map();
    for (const row of v.items) {
      if (!(
        fields(row, ["sku", "unit", "shipping", "fees", "total", "stock"]) &&
        sku(row.sku) &&
        !result.has(row.sku) &&
        typeof row.stock === "boolean" &&
        money(row.unit) &&
        money(row.shipping) &&
        money(row.fees) &&
        money(row.total) &&
        row.unit + row.shipping + row.fees === row.total
      ))
        return null;
      result.set(row.sku, row);
    }
    return result;
  }

  function plan(snapshot, context, requests, width = 16) {
    validate(requests, width);
    check(
      fields(context, ["issuer", "zone", "revision", "now"]) &&
        scope(context) &&
        natural(context.now),
    );
    const prices = index(snapshot);
    const current =
      prices &&
      snapshot.issuer === context.issuer &&
      snapshot.zone === context.zone &&
      snapshot.revision === context.revision &&
      snapshot.from <= context.now &&
      context.now < snapshot.until;
    const result = { watch: [], now: [], fallback: [], denied: [] };
    for (const q of requests) {
      if (!q.approved) {
        result.denied.push(q.sku);
        continue;
      }
      const row = current && prices.get(q.sku);
      let decision = "fallback";
      if (row && row.stock && q.anchor !== null && q.cap < q.anchor) {
        // Even a current match needs separate permission and a fresh buyer check.
        if (row.total <= q.cap) decision = "now";
        else if (row.total === q.anchor) decision = "watch";
      }
      result[decision].push(q.sku);
    }
    return result;
  }

  // Keep the requested order and batch boundaries independent of the private outcome.
  function groups(requests, width = 16) {
    validate(requests, width);
    const output = [];
    for (const q of requests) {
      if (!q.approved) continue;
      if (!output.length || output[output.length - 1].length === width) output.push([]);
      output[output.length - 1].push(q.sku);
    }
    return output;
  }

  // Literal ASCII values only. The schema excludes whitespace inside string fields.
  function readPublic(text) {
    try {
      check(typeof text === "string" && text.length <= maxBytes);
      const v = JSON.parse(text);
      check(index(v) && JSON.stringify(v) === text.replace(/[ \r\n\t]+/g, ""));
      return v;
    } catch {
      throw Error("공개 가격표의 형식과 금액을 확인하세요.");
    }
  }

  const api = Object.freeze({ plan, groups, readPublic });
  if (typeof module === "undefined" || !module.exports) {
    globalThis.OfferWatchStow = api;
    return;
  }
  module.exports = api;
  if (require.main !== module) return;

  function fileInput(file) {
    const fs = require("node:fs");
    const stat = fs.lstatSync(file);
    check(stat.isFile() && stat.size > 0 && stat.size <= maxBytes);
    const { O_RDONLY, O_NOFOLLOW, O_NONBLOCK } = fs.constants;
    const fd = fs.openSync(file, O_RDONLY | O_NOFOLLOW | O_NONBLOCK);
    try {
      const opened = fs.fstatSync(fd);
      check(opened.isFile() && opened.dev === stat.dev && opened.ino === stat.ino);
      const data = Buffer.alloc(stat.size + 1);
      check(fs.readSync(fd, data, 0, data.length, 0) === stat.size);
      return readPublic(
        new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(
          data.subarray(0, stat.size),
        ),
      );
    } finally {
      fs.closeSync(fd);
    }
  }

  const args = process.argv.slice(2);
  try {
    if (!args.length) {
      const snapshot = {
        issuer: "lab",
        zone: "63122",
        currency: "KRW",
        revision: 1,
        from: 100,
        until: 200,
        kind: "solo",
        quantity: 1,
        items: [
          { sku: "X00", unit: 9700, shipping: 301, fees: 0, total: 10001, stock: true },
          { sku: "X01", unit: 9701, shipping: 298, fees: 1, total: 10000, stock: true },
        ],
      };
      const context = { issuer: "lab", zone: "63122", revision: 1, now: 150 };
      const requests = [0, 1, 2, 3].map((i) => ({
        sku: "X0" + i,
        approved: i !== 3,
        anchor: 10001 + i,
        cap: 10000,
      }));
      console.log(
        JSON.stringify({ local: plan(snapshot, context, requests), public: groups(requests, 2) }),
      );
    } else if (args.length === 1 && args[0] === "--help") {
      console.log(
        "node tools/stow.cjs --allow-local examples/stow/public.json\n승인된 공개 가격표 형식만 검사합니다. 전송과 저장은 없습니다.",
      );
    } else {
      const [allow, file] = args;
      check(args.length === 2 && allow === "--allow-local" && file && !file.startsWith("-"));
      const snapshot = fileInput(file);
      console.log(
        JSON.stringify({
          rows: snapshot.items.length,
          inStock: snapshot.items.filter((x) => x.stock).length,
        }),
      );
    }
  } catch {
    console.error("가격표 검사 보류 · 로컬 파일 사용 승인과 형식을 확인하세요.");
    process.exitCode = 1;
  }
})();
