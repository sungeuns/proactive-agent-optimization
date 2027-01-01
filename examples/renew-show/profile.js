"use strict";
// Seller-side, descriptive only. The current campaign may already be over.
function inspectOffer(raw) {
  function need(ok) {
    if (!ok) throw new Error("CSV");
  }
  need(raw.length > 0 && raw.length <= 4194304 && !/[^ -~\r\n]/.test(raw));
  const [head, ...lines] = raw
    .replaceAll("\r\n", "\n")
    .replace(/\n$/, "")
    .split("\n");
  need(
    head ===
      "shop,sku,zone,revision,observed_ms,unit_krw,shipping_krw,available,until_ms" &&
      lines.length >= 2 &&
      lines.length <= 20000,
  );
  let scope, prev;
  const rows = lines.map((line) => {
    const f = line.split(",");
    need(
      f.length === 9 &&
        f
          .slice(0, 2)
          .every((k) => /^[A-Za-z0-9][A-Za-z0-9._-]{0,47}$/.test(k)) &&
        /^[0-9]{5}$/.test(f[2]),
    );
    scope ??= f.slice(0, 3).join(",");
    need(
      f.slice(0, 3).join(",") === scope &&
        f.slice(3).every((x) => /^(0|[1-9][0-9]{0,15})$/.test(x)),
    );
    const [r, t, u, s, a, e] = f.slice(3).map(Number);
    need(
      r > 0 &&
        Number.isSafeInteger(r) &&
        t > 0 &&
        e > t &&
        e < 4102444800000 &&
        u > 0 &&
        u < 1e10 &&
        s < 1e10 &&
        a <= 1,
    );
    need(!prev || (r > prev.r && r - prev.r <= t - prev.t));
    prev = { r, t, total: u + s, a };
    return prev;
  });
  const first = rows[0],
    last = rows.at(-1);
  const out = {
    rows: rows.length,
    missing: last.r - first.r + 1 - rows.length,
  };
  if (!first.a || !last.a) return { ...out, status: "unavailable" };
  const minimum = Math.max(first.total, last.total);
  let top;
  for (const item of rows.slice(1, -1))
    if (item.a && item.total > minimum && (!top || item.total > top.total))
      top = item;
  return top
    ? {
        ...out,
        status: "observed",
        minimum,
        maximum: top.total - 1,
        revision: top.r,
      }
    : { ...out, status: out.missing ? "incomplete" : "none_observed" };
}
if (typeof module !== "undefined") module.exports = inspectOffer;
