"use strict";
// A device can skip isolated observations. A seller need not know who
// registered at which price, or which observations were missed.
const PriceWindow = (() => {
  const shop = typeof module === "undefined" ? Twin : require("./twin.js");
  const money = (typeof module === "undefined" ? Patience : require("./patience.js")).money;
  const check = (ok) => {
    if (!ok) throw Error("같은 매장의 시간순 가격표, 단일 옵션과 통화, 승인 범위를 확인하세요.");
  };
  const identifier = (s) => typeof s === "string" && /^[a-zA-Z0-9][a-zA-Z0-9._-]{0,49}$/.test(s);
  function prices(raw, currency) {
    const { parse, print } = money(currency);
    check(Array.isArray(raw) && raw.length <= 50000);
    const index = new Map(),
      keys = new Set();
    for (const row of raw) {
      check(Array.isArray(row) && row.length === 2);
      const [key, price] = row;
      check(identifier(key) && !keys.has(key.toLowerCase()));
      keys.add(key.toLowerCase());
      const amount = parse(price);
      check(amount > 0n && print(amount) === price);
      index.set(key, amount);
    }
    return index;
  }
  function select(series, currency) {
    check(Array.isArray(series) && series.length >= 2 && series.length <= 32);
    const high = new Map();
    for (let i = 0; i < series.length - 1; i++)
      for (const [id, amount] of prices(series[i], currency))
        if (!high.has(id) || high.get(id) < amount) high.set(id, amount);
    const last = prices(series.at(-1), currency);
    return series
      .at(-1)
      .filter(([id]) => high.has(id) && last.get(id) < high.get(id))
      .map((r) => r.slice());
  }
  // Fail publication on identity drift. The browser audit may separately
  // count held rows and shows only totals so a seller can correct the file.
  function shopify(files, currency, confirmed, summary = false) {
    check(confirmed === true && Array.isArray(files) && files.length >= 2 && files.length <= 32);
    const { parse } = money(currency);
    const known = new Map(),
      conflict = new Set(),
      prior = new Map(),
      series = [];
    let total = 0,
      size = 0,
      eligible = 0,
      lower = 0,
      repeat = 0;
    for (const [i, file] of files.entries()) {
      check(typeof file === "string");
      size += new TextEncoder().encode(file).length;
      check(size <= 64 * 1024 * 1024);
      const view = shop.localSnapshot(file, currency, true);
      const today = i === files.length - 1;
      if (today) total = view.total;
      const list = [];
      for (const [id, price, identity] of view.products) {
        const name = id.toLowerCase();
        if (!known.has(name)) known.set(name, { id, identity });
        const first = known.get(name);
        if (first.id !== id || first.identity !== identity) conflict.add(name);
        const amount = parse(price);
        if (today && prior.has(id) && !conflict.has(name)) {
          eligible++;
          const { max, last, step } = prior.get(id);
          if (amount < max) {
            lower++;
            if (step !== i - 1 || amount >= last) repeat++;
          }
        }
        const old = prior.get(id)?.max;
        prior.set(id, { max: old && old > amount ? old : amount, last: amount, step: i });
        list.push([id, price]);
      }
      series.push(list);
    }
    if (summary) return { total, eligible, lower, repeat, held: total - eligible };
    check(!conflict.size);
    return series;
  }
  function audit(files, currency, confirmed) {
    check(Array.isArray(files) && files.length === 3);
    return shopify(files, currency, confirmed, true);
  }
  function demo({ wake = 2, ceiling = "100000" } = {}) {
    const all = ["110000", "98000", "98000", "97000", "110000"];
    const cap = money("KRW").parse(ceiling);
    check(Number.isInteger(wake) && wake >= 1 && wake <= 4 && cap > 0n && cap < 110000n);
    const series = all.slice(0, wake + 1).map((p) => [["LAMP", p]]);
    const choose = (s) => {
      const p = select(s, "KRW")[0]?.[1];
      return p && BigInt(p) <= cap ? p : null;
    };
    return { prices: all, previous: choose(series.slice(-2)), current: choose(series) };
  }
  // At "anchor" this agent either had no offer or a public price above its
  // ceiling. A rejected or missing private quote cannot establish that fact.
  function since(series, currency, anchor) {
    check(Array.isArray(series) && series.length >= 2 && series.length <= 32);
    check(Number.isInteger(anchor) && anchor >= 0 && anchor < series.length - 1);
    for (let i = anchor + 1; i < series.length - 1; i++) prices(series[i], currency);
    const base = prices(series[anchor], currency);
    const current = prices(series.at(-1), currency);
    const covered = select([...series.slice(0, anchor + 1), series.at(-1)], currency);
    return covered.filter(([id]) => !base.has(id) || current.get(id) < base.get(id));
  }
  function retry({ prior = "fee" } = {}) {
    check(["fee", "miss", "quiet", "unknown", "done"].includes(prior));
    const yesterday = prior === "quiet" ? "102000" : "98000";
    const fee = ["miss", "unknown"].includes(prior) ? null : prior === "done" ? "2000" : "3000";
    const series = ["110000", yesterday, "98000"].map((p) => [["LAMP", p]]);
    let before = "retry";
    if (prior === "miss") before = "unseen";
    else if (BigInt(yesterday) > 100000n) before = "quiet";
    else if (fee !== null && BigInt(yesterday) + BigInt(fee) <= 100000n) before = "closed";
    const anchor = before === "closed" ? null : before === "quiet" ? 1 : 0;
    const included = (i) => anchor !== null && since(series, "KRW", i).length === 1;
    return {
      prior,
      yesterday,
      fee,
      before,
      anchor,
      naive: included(prior === "miss" ? 0 : 1),
      recheck: included(anchor),
      total: "100000",
    };
  }
  return Object.freeze({ select, prices, shopify, audit, demo, since, retry });
})();
if (typeof module !== "undefined") module.exports = PriceWindow;
