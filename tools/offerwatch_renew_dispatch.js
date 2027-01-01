"use strict";
// Offline pilot. Generate requests only. The caller owns final consent and display.
const Dispatch = (() => {
  const need = (ok) => {
    if (!ok) throw Error("unverified input");
  };
  const natural = (n) => Number.isSafeInteger(n) && n > 0;
  const name = (s) => typeof s === "string" && /^[A-Za-z0-9_-]{1,32}$/.test(s);
  function instant(s) {
    need(
      typeof s === "string" &&
        /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(Z|[+-]\d\d:\d\d)$/.test(s),
    );
    const t = Date.parse(s);
    need(
      natural(t) &&
        new Date(s.slice(0, 19) + "Z").toISOString().slice(0, 19) ===
          s.slice(0, 19),
    );
    return t;
  }
  // These two readers are deliberately limited to the measured, trusted demo store.
  function read(raw, sku, format) {
    need(
      typeof raw === "string" && raw.length < 20000 && /^OW-[ABC]$/.test(sku),
    );
    let unit,
      due = null;
    if (format === "html") {
      need(
        raw.includes(
          '<h1 class="product_title entry-title">Demo ' +
            sku.slice(-1) +
            "</h1>",
        ) && raw.includes('<p class="stock in-stock">1 in stock</p>'),
      );
      const marked = Array.from(
        raw.matchAll(/<ins aria-hidden="true">([^]*?)<\/ins>/g),
      );
      const spoken = Array.from(
        raw.matchAll(/Current price is: &#8361;([0-9,]+)\./g),
      );
      need(marked.length === 1 && spoken.length === 1);
      unit = Number(spoken[0][1].replaceAll(",", ""));
      need(
        unit.toLocaleString("en-US") === spoken[0][1] &&
          marked[0][1].includes("&#8361;</span>" + spoken[0][1] + "</bdi>"),
      );
      if (raw.includes("<time")) {
        const matches = Array.from(
          raw.matchAll(/<time datetime="([^"]+)">([^<]+)<\/time>/g),
        );
        need(
          matches.length === 1 &&
            matches[0][1] === matches[0][2] &&
            raw.split("<time").length === 2,
        );
        due = instant(matches[0][1]);
      }
    } else {
      need(format === "json");
      const product = JSON.parse(raw);
      need(
        product.sku === sku &&
          product["@type"] === "Product" &&
          product.offers?.length === 1,
      );
      const offer = product.offers[0];
      need(
        offer["@type"] === "Offer" &&
          offer.priceCurrency === "KRW" &&
          offer.availability === "https://schema.org/InStock",
      );
      unit = Number(offer.price);
      need(String(unit) === offer.price);
      if (Object.hasOwn(offer, "validThrough"))
        due = instant(offer.validThrough);
    }
    need(natural(unit));
    return { sku, unit, due };
  }
  function begin(series) {
    need(name(series));
    return { series, rev: 0, tried: [] };
  }
  function choose(state, board, now, local) {
    need(
      name(state.series) &&
        board.series === state.series &&
        natural(board.rev) &&
        natural(now) &&
        natural(local.cap),
    );
    need(
      typeof local.allowed === "boolean" &&
        Array.isArray(board.items) &&
        board.items.length <= 128,
    );
    if (board.rev <= state.rev) return { state, status: "repeat" };
    const next = {
      series: state.series,
      rev: board.rev,
      tried: [...state.tried],
    };
    if (!local.allowed) return { state: next, status: "off" };
    const seen = new Set(),
      options = [];
    for (const x of board.items) {
      need(
        name(x.sku) &&
          !seen.has(x.sku) &&
          natural(x.unit) &&
          Number.isSafeInteger(x.shipping) &&
          x.shipping >= 0 &&
          natural(x.unit + x.shipping),
      );
      need(x.due === null || natural(x.due));
      seen.add(x.sku);
      if (
        !local.skus.includes(x.sku) ||
        next.tried.includes(x.sku) ||
        x.unit + x.shipping > local.cap
      )
        continue;
      if (x.due !== null && x.due <= now + 1400) continue;
      options.push(x);
    }
    if (!options.length) return { state: next, status: "empty" };
    const x = options.sort(
      (a, b) => (a.due ?? Infinity) - (b.due ?? Infinity),
    )[0];
    next.tried.push(x.sku);
    const ticket = {
      series: state.series,
      rev: board.rev,
      sku: x.sku,
      unit: x.unit,
      shipping: x.shipping,
      due: x.due,
      asked: now,
    };
    return { state: next, status: "check", ticket };
  }
  function gate(ticket, bill, now, allowed) {
    need(natural(now) && typeof allowed === "boolean");
    if (!allowed) return "off";
    if (
      !bill ||
      bill.status !== 201 ||
      bill.sku !== ticket.sku ||
      bill.series !== ticket.series ||
      bill.rev !== ticket.rev ||
      bill.zone !== "63122" ||
      bill.currency !== "KRW" ||
      bill.quantity !== 1 ||
      !natural(bill.finished) ||
      !natural(bill.started) ||
      bill.started < ticket.asked ||
      bill.finished < bill.started ||
      bill.finished > now ||
      !natural(bill.until) ||
      (ticket.due !== null && ticket.due !== bill.until) ||
      bill.fee !== 0 ||
      bill.shipping !== ticket.shipping ||
      bill.unit !== ticket.unit ||
      bill.total !== ticket.unit + ticket.shipping
    )
      return "reject";
    return now + 1400 >= bill.until ? "late" : "candidate";
  }
  return { instant, read, begin, choose, gate };
})();
if (typeof module !== "undefined") module.exports = Dispatch;
