"use strict";
const BankReplay = (() => {
  const bank =
    typeof module !== "undefined"
      ? require(
          require("node:fs").existsSync(
            require("node:path").join(__dirname, "offerwatch_renew_bank.js"),
          )
            ? "./offerwatch_renew_bank.js"
            : "../../tools/offerwatch_renew_bank.js",
        )
      : OfferBank;
  function check(x) {
    if (!x) throw Error("Invalid daily data");
  }
  function parse(csv, limit) {
    check(
      typeof csv === "string" &&
        csv.length < 900000 &&
        Number.isInteger(limit) &&
        limit > 0 &&
        limit <= 1e12,
    );
    const lines = csv.replaceAll("\r\n", "\n").replace(/\n$/, "").split("\n");
    check(lines.shift() === "day,sku,total,cart" && lines.length <= 32768);
    const days = [],
      items = [];
    for (const line of lines) {
      const fields = line.split(",");
      const [d, sku, total, cart] = fields;
      check(
        fields.length === 4 &&
          /^[A-Za-z0-9][A-Za-z0-9_-]{0,47}$/.test(sku) &&
          [d, total, cart].every(
            (x) => /^(0|[1-9][0-9]{0,12})$/.test(x) && Number(x) <= 1e12,
          ),
      );
      const n = Number(d);
      check(
        n > 0 &&
          n <= 366 &&
          n >= days.length &&
          n <= days.length + 1 &&
          Number(total) > 0,
      );
      if (n === days.length + 1) days.push([]);
      const rows = days[n - 1];
      if (n === 1) {
        check(!items.includes(sku) && items.length < 256);
        items.push(sku);
      }
      check(items[rows.length] === sku);
      rows.push([sku, Number(total), Number(cart)]);
    }
    check(days.length >= 7 && days.every((r) => r.length === items.length));
    return { items, days, limit };
  }
  function replay(csv, mode, format = "json", limit = 100000) {
    const { items, days } = parse(csv, limit);
    const shop = "Pilot",
      zone = "63122",
      currency = "KRW";
    const cfg = {
      shop,
      zone,
      currency,
      items,
      mode,
      limit,
      days: days.length,
      consent: true,
    };
    let s = bank.start(cfg);
    const high = items.map(() => false),
      episode = items.map(() => 0),
      hit = items.map(() => 0),
      last = items.map(() => limit);
    const timeline = [];
    let found = 0,
      repeats = 0,
      mismatch = 0,
      refused = 0,
      bytes = 0,
      miss = 0;
    for (const [i, row] of days.entries()) {
      const day = i + 1;
      const pairs = row
        .map(([sku, price], j) => [sku, last[j], price])
        .filter(([, before, price]) => before > price);
      const text = bank.encode(
        { shop, zone, currency, day, rows: pairs },
        format,
      );
      bytes += text.length;
      const r = bank.step(s, day, text);
      const bills = r.requests.map((a) => {
        const total = row[items.indexOf(a.sku)][2];
        return { ...a, total, available: total > 0 };
      });
      const f = bank.finish(r.state, day, bills);
      s = f.state;
      // The receiver can only see its paid responses. The audit below uses a separate daily cart ledger.
      const marks = [];
      for (const [j, [sku, price, cart]] of row.entries()) {
        last[j] = price;
        const newEpisode = cart > 0 && cart <= limit && high[j];
        if (newEpisode) episode[j]++;
        if (cart > 0) high[j] = cart > limit;
        const action = r.events.find((e) => e.sku === sku)?.status;
        const check = f.review.find((e) => e.sku === sku)?.status;
        let result = check || action;
        if (check === "candidate") {
          if (episode[j] > hit[j]) {
            hit[j] = episode[j];
            found++;
            result = "hit";
          } else {
            repeats++;
            result = "repeat";
          }
        } else if (check === "mismatch") mismatch++;
        else if (check === "unavailable") refused++;
        if (!result && newEpisode) result = "silent";
        if (result === "empty") miss++;
        if (result)
          marks.push({ sku, price, cart, action, result, newEpisode });
      }
      timeline.push({
        day,
        marks,
        checks: bills.length,
        offers: pairs.length,
        balance: bank.balance(s),
        spent: s.spent,
        grants: s.grants,
        found,
        text,
      });
    }
    return {
      cfg,
      timeline,
      episodes: episode.reduce((a, b) => a + b, 0),
      checks: s.spent,
      found,
      refused,
      repeats,
      mismatch,
      grants: s.grants,
      bytes,
      empty: miss,
    };
  }
  return { parse, replay };
})();
if (typeof module !== "undefined") module.exports = BankReplay;
