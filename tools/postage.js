"use strict";

// Single-country one-unit preview. Reject ambiguous files and never treat an
// unrecognised rate as proof of free delivery. No customer data leaves this process.
const Postage = (() => {
  const browser = typeof module === "undefined";
  const shop = browser ? Twin : require("./twin.js");
  const deadlines = browser ? WindowCap : require("./windowcap.js");
  const budget = browser ? Patience : require("./patience.js");
  const check = (ok) => {
    if (!ok) throw new Error("배송 국가와 상품 파일의 열·통화·확인 시각을 확인하세요.");
  };
  const folded = (s) =>
    s
      .normalize("NFKC")
      .replace(/\p{Cf}/gu, "")
      .trim()
      .toLowerCase();
  const letters = (s) => folded(s).replace(/[^a-z]/g, "");
  const validID = (id) =>
    id.length > 0 && id.length <= 50 && id === id.trim() && !/[\p{C}\ufffd]/u.test(id);

  // Only the default four subfields, or the explicitly named country and price.
  function columns(head) {
    check(
      head &&
        head.length <= 256 &&
        new Set(head).size === head.length &&
        head.every((h) => h.length && h === h.trim() && !/[\p{C}\ufffd]/u.test(h)),
    );
    const required = ["id", "availability", "price"];
    const controls = [
      ...required,
      "sale_price",
      "sale_price_effective_date",
      "disclosure_date",
      "content_language",
      "feed_label",
      "shipping_label",
      "pickup_method",
      "promotion_id",
      "loyalty_program",
      "availability_date",
    ];
    const protectedKeys = new Map(controls.map((k) => [letters(k), k]));
    const names = head.map((h) => {
      const key = letters(h);
      if (/^(shipping|freeshippingthreshold)/.test(key) && key !== "shippinglabel") {
        if (h === "shipping" || /^shipping ?\(country:region:service:price\)$/.test(h))
          return "shipping";
        if (/^shipping ?\(country:price\)$/.test(h)) return "short";
        if (
          h === "free_shipping_threshold" ||
          /^free_shipping_threshold ?\(country:price_threshold\)$/.test(h)
        )
          return "threshold";
        // Ordinary merchant attributes that do not set a shipping amount.
        check(
          ["shipping_weight", "shipping_height", "shipping_width", "shipping_length"].includes(h),
        );
      }
      if (
        /^(loyaltyprogram|pickupmethod|promotionid|availabilitydate|shippinglabel|disclosuredate)/.test(
          key,
        )
      )
        check(protectedKeys.get(key) === h);
      if (protectedKeys.has(key)) check(protectedKeys.get(key) === h);
      return "field/" + h;
    });
    check(new Set(names).size === names.length);
    check(Number(names.includes("shipping")) + Number(names.includes("short")) === 1);
    check(required.every((k) => head.includes(k)));
    check(head.includes("sale_price") === head.includes("sale_price_effective_date"));
    return names;
  }
  function money(raw, currency, zero = false) {
    const m = /^(0|[1-9]\d{0,14})(?:\.(\d{1,2}))? ([A-Z]{3})$/.exec(raw);
    check(m && m[3] === currency);
    const fraction = (m[2] || "").padEnd(2, "0");
    const whole = currency === "KRW" || currency === "JPY";
    check((!whole || fraction === "00") && (zero || m[1] !== "0" || fraction !== "00"));
    return m[1] + (whole ? "" : "." + fraction);
  }
  function rate(shipping, threshold, short, country, currency, price) {
    const parts = shipping.split(":");
    check(
      parts[0] === country &&
        (short
          ? parts.length === 2
          : parts.length === 4 &&
            parts[1] === "" &&
            !/[\p{C},|;]/u.test(parts[2]) &&
            parts[2] === parts[2].trim()),
    );
    const paid = money(parts.at(-1), currency, true);
    const minor = (s) => BigInt(s.replace(".", ""));
    let waived = minor(paid) === 0n;
    if (threshold) {
      const fields = threshold.split(":");
      check(fields.length === 2 && fields[0] === country);
      const minimum = money(fields[1], currency, true);
      if (minor(price) >= minor(minimum)) waived = true;
    }
    return {
      minFee: waived ? money("0 " + currency, currency, true) : paid,
      basis: waived ? "free" : "flat",
    };
  }
  function join(before, after, currency, config) {
    const { country, feed, kind, at, confirmed } = config;
    check(
      confirmed === true &&
        typeof country === "string" &&
        /^[A-Z]{2}$/.test(country) &&
        Number.isSafeInteger(at) &&
        at >= 0 &&
        ["csv", "tsv"].includes(kind),
    );
    check(
      typeof feed === "string" &&
        feed.length <= 4194304 &&
        new TextEncoder().encode(feed).length <= 4194304,
    );
    const records = shop.records(feed, kind === "csv" ? "," : "\t");
    const head = records.next().value,
      names = columns(head);
    const timed = head.includes("sale_price");
    const windows = timed ? deadlines.windows(feed, kind, currency, at) : null;
    const unique = new Map(),
      scopes = new Set();
    const short = names.includes("short");
    let count = 0;
    for (const cells of records) {
      check(++count <= 2000 && cells.length === head.length);
      const get = (k) => cells[head.indexOf(k)] ?? "";
      scopes.add(JSON.stringify([get("feed_label"), get("content_language")]));
      const id = get("id"),
        key = folded(id);
      if (unique.has(key)) {
        unique.set(key, null);
        continue;
      }
      unique.set(key, null);
      if (
        !validID(id) ||
        !["in_stock", "in stock"].includes(get("availability")) ||
        get("disclosure_date") ||
        get("shipping_label") ||
        get("promotion_id") ||
        get("pickup_method") ||
        get("availability_date") ||
        get("loyalty_program")
      )
        continue;
      try {
        const link = windows?.get(id);
        if (timed && !link) continue;
        const regular = timed ? money(get("price"), currency) : null;
        const price = money(get(timed ? "sale_price" : "price"), currency);
        const cost = rate(
          cells[names.indexOf(short ? "short" : "shipping")],
          cells[names.indexOf("threshold")] ?? "",
          short,
          country,
          currency,
          price,
        );
        unique.set(key, [id, { price, regular, ...cost }]);
      } catch {
        // This row cannot suppress a price-qualified check.
      }
    }
    check(scopes.size === 1);
    return shop.compare(
      before,
      after,
      currency,
      windows,
      new Map([...unique.values()].filter(Boolean)),
    );
  }
  function preview(before, after, currency, config) {
    const { approved, ceiling } = config;
    const bound = budget.rule(currency, { ceiling });
    const result = budget.preview(before, after, currency, { approved, ceiling });
    const rows = new Map(join(before, after, currency, config).costs.map((r) => [r.before, r]));
    for (const row of result.rows) {
      const detail = rows.get(row.before);
      row.basis = detail?.basis ?? (row.to === null ? "other" : "unknown");
      row.minFee = detail?.minFee ?? bound.minFee;
      if (!detail) continue;
      row.minimum = bound.minimumAt(row.to, row.minFee);
      if (row.kind === "recheck" && !bound.permitsAt(row.to, row.minFee)) {
        row.kind = "over";
        result.recheck--;
        result.over++;
      }
    }
    return result;
  }
  // A shop-wide delivery rule. No approved rows or shopper fields as inputs.
  function build(current, currency, config) {
    const { country, fee, threshold = "", confirmed } = config;
    check(confirmed === true && typeof country === "string" && /^[A-Z]{2}$/.test(country));
    check(typeof fee === "string" && typeof threshold === "string");
    const amount = money(fee + " " + currency, currency, true);
    const minimum = threshold ? money(threshold + " " + currency, currency) : null;
    const { products, total, reasons } = shop.merchant(current, currency, confirmed);
    const included = products.length;
    check(included <= 2000);
    const shipping = country + ":::" + amount + " " + currency;
    const waive = minimum ? country + ":" + minimum + " " + currency : "";
    const lines = [
      "id\tprice\tavailability\tshipping" + (minimum ? "\tfree_shipping_threshold" : ""),
    ];
    let free = 0;
    for (const [sku, price] of products) {
      const terms = rate(shipping, waive, false, country, currency, price);
      if (terms.basis === "free") free++;
      lines.push(
        sku +
          "\t" +
          price +
          " " +
          currency +
          "\tin_stock\t" +
          shipping +
          (minimum ? "\t" + waive : ""),
      );
    }
    return {
      text: included ? lines.join("\n") + "\n" : "",
      total,
      included,
      excluded: total - included,
      reasons,
      free,
    };
  }
  return Object.freeze({ preview, join, build });
})();
if (typeof module !== "undefined") module.exports = Postage;
