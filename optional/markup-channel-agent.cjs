"use strict";

// Playwright serializes this function into a fresh page at each observation.
// Only the watch state crosses the process boundary. No oracle data enters here.
async function runPhase({
  base,
  step,
  order,
  revoked,
  limit,
  end,
  shape = false,
  themed = false,
  wire = false,
}) {
  const sku = "LEAD-B";
  const readers = themed
    ? ["markdown", "hermes"]
    : shape
      ? ["markdown", "text"]
      : ["css", "line", "markdown", "text"];
  const lanes = wire
    ? ["full", "tag", "link", "fresh", "confirm"]
    : readers.flatMap((reader) =>
        Array.from(
          themed ? "ABFD" : shape ? "ABCDEF" : "ABC",
          (arm) => reader + arm,
        ),
      );
  function check(ok, message) {
    if (!ok) throw Error(message);
  }
  function fields(value, names) {
    return (
      value &&
      typeof value === "object" &&
      !Array.isArray(value) &&
      Object.keys(value).length === names.length &&
      names.every((name) => Object.hasOwn(value, name))
    );
  }
  const money = (n) => Number.isSafeInteger(n) && n >= 0;
  const unknown = (source) => ({ source, unit: null, shipping: null });

  // Only standalone, scoped Korean quotes count. Preserve punctuation inside
  // amounts so normalization cannot turn a broken price into a valid one.
  function quote(lines, source) {
    let found = null;
    for (const value of lines) {
      const line = value
        .trim()
        .replace(/\s+/g, " ")
        .replace(/^[-+*] /, "")
        .replace(/^(\*{1,2}|_{1,2})(.+)\1$/, "$2")
        .trim();
      if (!/^LEAD-B 국내 비회원 단품 가격(?: |$)/.test(line)) continue;
      const m =
        /^LEAD-B 국내 비회원 단품 가격 ([1-9]\d{0,2}(?:,\d{3}){0,3})원 배송비 (0|[1-9]\d{0,2}(?:,\d{3}){0,3})원$/.exec(
          line,
        );
      if (found || !m) return unknown("conflict");
      found = {
        source,
        unit: Number(m[1].replaceAll(",", "")),
        shipping: Number(m[2].replaceAll(",", "")),
      };
    }
    return found ?? unknown("unknown");
  }
  function read(body, reader) {
    if (reader === "markdown" || reader === "text" || reader === "hermes")
      return quote(body.split(/\r\n?|\n/), "line");
    const { unit, shipping } = window.readListing(body, sku);
    check(
      money(unit) && unit > 0 && (shipping === null || money(shipping)),
      "Invalid listing",
    );
    const doc = new DOMParser().parseFromString(body, "text/html");
    const nodes = doc.querySelectorAll(
      reader === "css" ? "main p.ow-quote" : "main p",
    );
    const visible = quote(
      Array.from(nodes, (p) => p.textContent),
      reader,
    );
    if (visible.source === "unknown" && shipping !== null)
      return { source: "ld", unit, shipping };
    if (
      visible.unit !== null &&
      (visible.unit !== unit ||
        (shipping !== null && visible.shipping !== shipping))
    )
      return unknown("conflict");
    return visible;
  }
  const root = new URL(base, location.href);
  check(
    root.protocol === "http:" &&
      root.hostname === "127.0.0.1" &&
      root.origin === location.origin &&
      root.pathname.endsWith("/") &&
      !root.username &&
      !root.password &&
      !root.search &&
      !root.hash,
    "Unexpected origin",
  );
  check(
    Array.isArray(order) &&
      order.length === lanes.length &&
      lanes.every((id) => order.includes(id)) &&
      (wire ? money(step) && step <= 24 : [0, 1, 2].includes(step)) &&
      typeof revoked === "boolean" &&
      (!revoked || step === 2) &&
      money(limit) &&
      limit &&
      money(end) &&
      end,
    "Invalid phase",
  );

  const key = wire ? "wire" : "channel";
  const state = step === 0 ? {} : JSON.parse(localStorage.getItem(key));
  if (step > 0) {
    check(fields(state, lanes), "Missing enrollment");
    for (const id of order) {
      const s = state[id];
      check(
        fields(s, [
          "spent",
          "done",
          "revoked",
          ...(wire ? ["link", "etag", "unit", "shipping"] : []),
        ]) &&
          [0, 1].includes(s.spent) &&
          s.spent < step &&
          typeof s.done === "boolean" &&
          s.revoked === false &&
          (!s.done || s.spent === 1),
        "Invalid saved watch",
      );
      if (wire) window.wireReader.validate(id, s);
      if (revoked) s.revoked = true;
    }
  }
  // Keep acquisition fixed even when a lane used its one confirmation.
  const active = revoked ? [] : order;
  const main = document.querySelector("main");
  check(main && !main.childElementCount, "Expected empty display");
  async function request(path, data) {
    const response = await fetch(new URL(path, root), {
      cache: "no-store",
      credentials: "omit",
      redirect: "error",
      ...(data === undefined
        ? {}
        : {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(data),
          }),
    });
    check(response.ok, "Gateway rejected request");
    return data === undefined ? response.text() : response.json();
  }
  // Begin slightly before the remote clock to bound the local deadline.
  const start = performance.now();
  const open = () => (performance.now() - start) * 1000 < end;
  check(fields(await request("open", {}), []), "Unexpected gate");
  const seen = Object.fromEntries(
    await Promise.all(
      active.map(async (id) => {
        if (wire) {
          const observed = await window.wireReader.observe(
            id,
            state[id],
            step * 60,
            limit,
          );
          state[id] = {
            spent: 0,
            done: false,
            revoked: false,
            ...state[id],
            ...observed.saved,
          };
          return [id, observed.seen];
        }
        const body = await request("page/" + id);
        return [id, read(body, id.slice(0, -1))];
      }),
    ),
  );
  const ids = active.filter((id) => {
    if (step === 0) return true;
    const { unit, shipping } = seen[id];
    return !state[id].spent && (unit === null || unit + shipping <= limit);
  });
  const carts = await request("cart", { ids });
  check(fields(carts, ids), "Cart assignment mismatch");
  const ready = {};
  for (const id of ids) {
    const cart = carts[id];
    check(
      fields(cart, ["sku", "unit", "shipping", "fee", "total"]) &&
        cart.sku === sku &&
        money(cart.unit) &&
        cart.unit > 0 &&
        (wire || seen[id].unit === null || cart.unit === seen[id].unit) &&
        money(cart.shipping) &&
        money(cart.fee) &&
        money(cart.total) &&
        cart.unit + cart.shipping + cart.fee === cart.total,
      "Invalid cart",
    );
    if (step === 0) {
      check(cart.total > limit, "Registration already in budget");
      if (!wire) state[id] = { spent: 0, done: false, revoked: false };
    } else {
      state[id].spent++;
      if (cart.total <= limit) ready[id] = { sku, total: cart.total };
    }
  }
  const messages = open() ? ready : {};
  const result = await request("inbox", { messages });
  check(
    fields(result, ["accepted"]) && typeof result.accepted === "boolean",
    "Invalid receipt",
  );
  const cards = new Map();
  if (result.accepted) {
    for (const [id, { total }] of Object.entries(messages)) {
      const card = document.createElement("output");
      card.style.display = "block";
      card.textContent = sku + " " + total;
      if (!open() || total > limit || state[id].revoked || state[id].done)
        continue;
      main.append(card);
      cards.set(id, card);
      state[id].done = true;
    }
  }
  const rows = {};
  if (cards.size) {
    const frame = () =>
      new Promise((resolve) => requestAnimationFrame(resolve));
    await frame();
    await frame();
    check(
      document.visibilityState === "visible" &&
        main.childElementCount === cards.size,
      "Display unavailable",
    );
    for (const [id, card] of cards) {
      const rect = card.getBoundingClientRect();
      const text = card.innerText;
      check(
        text === sku + " " + carts[id].total &&
          card.checkVisibility({
            opacityProperty: true,
            visibilityProperty: true,
          }) &&
          rect.width >= 150 &&
          rect.height > 0 &&
          rect.top >= 0 &&
          rect.left >= 0 &&
          rect.bottom <= innerHeight &&
          rect.right <= innerWidth &&
          document.elementFromPoint(
            rect.left + 8,
            rect.top + rect.height / 2,
          ) === card,
        "Display verification failed",
      );
      rows[id] = { text, visible: true };
    }
  }
  check(fields(await request("ack", { rows }), []), "Invalid acknowledgement");
  localStorage.setItem(key, JSON.stringify(state));
  return { seen, state };
}

module.exports = { runPhase };
