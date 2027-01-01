/* Offline research adapter. Explicitly approved alternatives, one episode per registration.
   A price observation is never a floor for a user with private discounts. */
"use strict";
const Rival = (() => {
  const need = (x) => {
    if (!x) throw new TypeError("Unconfirmed group");
  };
  const natural = (n) => Number.isSafeInteger(n) && n > 0 && n < 8e15;
  const price = (n) => natural(n) && n <= 1e9;
  const pair = (a) => Array.isArray(a) && a.length === 2;
  const enrolled = ["A", "B"];
  // Each public interval certifies an amount throughout [from,to).
  // Missing intervals prove nothing. Intersection is computed only on device.
  function overlap(panels, cap, after, minMs = 100, skew = 0) {
    need(
      Array.isArray(panels) &&
        panels.length >= 2 &&
        panels.length <= 32 &&
        price(cap) &&
        natural(after) &&
        natural(minMs) &&
        Number.isSafeInteger(skew) &&
        skew >= 0 &&
        skew <= 86400000,
    );
    let common = null;
    for (const panel of panels) {
      need(Array.isArray(panel) && panel.length <= 512);
      let prev = 0;
      const runs = [];
      for (const row of panel) {
        need(Array.isArray(row) && row.length === 3);
        const [from, to, amount] = row;
        need(
          natural(from) &&
            natural(to) &&
            to > from &&
            from >= prev &&
            price(amount),
        );
        prev = to;
        if (amount <= cap) continue;
        if (runs.length && runs.at(-1)[1] === from) runs.at(-1)[1] = to;
        else runs.push([from, to]);
      }
      const narrowed = runs
        .map(([l, r]) => [Math.max(after, l + skew), r - skew])
        .filter(([l, r]) => r - l >= minMs);
      if (common === null) {
        common = narrowed;
        continue;
      }
      const both = [];
      let i = 0,
        j = 0;
      while (i < common.length && j < narrowed.length) {
        const [a, b] = common[i],
          [c, d] = narrowed[j];
        const l = Math.max(a, c),
          r = Math.min(b, d);
        if (r - l >= minMs) both.push([l, r]);
        if (b <= d) i++;
        if (d <= b) j++;
      }
      common = both;
    }
    return common;
  }
  // Exact, controlled seller templates only. Strings are read as data.
  function parse(text, format, core) {
    need(typeof text === "string" && text.length <= 150000);
    const parts =
      format === "html" ? text.split("<!--store-->") : JSON.parse(text);
    need(pair(parts));
    return parts.map((raw, j) => {
      const shop = enrolled[j],
        sku = "OW-" + shop;
      const current = core.read(
        format === "html" ? raw : JSON.stringify(raw),
        sku,
        format,
      );
      let proof;
      if (format === "html") {
        const rows = raw.split('<table data-ow="periods"><tbody>');
        need(rows.length === 2 && rows[1].endsWith("</tbody></table>"));
        const nums = rows[1]
          .slice(0, -16)
          .split("</tr>")
          .slice(0, -1)
          .map((r) => r.slice(8, -5).split("</td><td>").map(Number));
        const rebuilt = nums
          .map(
            (xs) =>
              "<tr>" + xs.map((n) => "<td>" + n + "</td>").join("") + "</tr>",
          )
          .join("");
        need(rows[1] === rebuilt + "</tbody></table>" && nums.length);
        const [tag, freight, peak, stamp] = nums.shift();
        need(tag === j + 1);
        proof = [shop, freight, peak, stamp, ...nums];
      } else {
        proof = raw["https://offerwatch.invalid/periods"]?.["@value"];
        need(raw["https://offerwatch.invalid/periods"]?.["@type"] === "@json");
      }
      need(Array.isArray(proof) && proof[0] === shop && proof.length >= 4);
      const [, shipping, peak, stamp, ...periods] = proof;
      need(
        price(shipping) &&
          Number.isSafeInteger(peak) &&
          peak >= 0 &&
          peak <= 1e9 &&
          natural(stamp),
      );
      return { ...current, shop, shipping, peak, stamp, periods };
    });
  }
  function decide(local, offers, quotes, now) {
    const { rev, cap, after, allowed, seen, skew = 0 } = local;
    need(typeof allowed === "boolean" && typeof seen === "boolean");
    if (!allowed || seen) return { status: "silent" };
    need(
      natural(rev) &&
        price(cap) &&
        natural(after) &&
        natural(now) &&
        now > after &&
        pair(offers) &&
        pair(quotes),
    );
    let best = null;
    for (let i = 0; i < 2; ++i) {
      const p = offers[i],
        q = quotes[i],
        shop = enrolled[i];
      need(
        p.shop === shop &&
          p.sku === "OW-" + shop &&
          price(p.unit) &&
          price(p.shipping) &&
          price(p.unit + p.shipping) &&
          p.stamp === rev &&
          natural(p.due) &&
          p.due === offers[0].due,
      );
      need(Array.isArray(p.periods) && p.periods.every((r) => r[1] <= now));
      need(
        q.rev === rev &&
          q.shop === p.shop &&
          q.sku === p.sku &&
          q.currency === "KRW" &&
          q.quantity === 1 &&
          q.zone === "04524" &&
          q.until === p.due &&
          q.status === 201 &&
          q.unit === p.unit &&
          q.shipping === p.shipping &&
          q.fee === 0 &&
          q.total === p.unit + p.shipping,
      );
      if (!best || q.total < best.total) best = q;
    }
    const periods = overlap(
      offers.map((p) => p.periods),
      cap,
      after,
      100,
      skew,
    );
    if (best.total > cap || !periods.length) return { status: "silent" };
    if (now + 1400 >= best.until) return { status: "late" };
    return {
      status: "candidate",
      shop: best.shop,
      total: best.total,
      until: best.until,
      window: periods[0],
    };
  }
  return { overlap, parse, decide };
})();
if (typeof module === "object" && module.exports) module.exports = Rival;
