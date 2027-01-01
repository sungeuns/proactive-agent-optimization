"use strict";

// Playwright serializes this function into a fresh page at each observation.
// Only the watch state crosses the process boundary. No oracle data enters here.
async function runPhase({ base, step, order, revoked, limit, end }) {
  const sku = "LEAD-B";
  const lanes = [
    "plain",
    "native",
    "rate",
    "text",
    "retry",
    "unit",
    "shipping",
    "terms",
    "lag",
  ];
  const budget = (id) => (lanes.indexOf(id) < 4 ? 1 : 2);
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
  const versioned = (id) => ["shipping", "terms", "lag"].includes(id);
  function labelOK(id, label) {
    if (!versioned(id)) return label === null;
    return (
      typeof label === "string" &&
      (id === "shipping" ? /^v[0-9a-f]{16}$/ : /^a[0-9a-f]{16}$/).test(label)
    );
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
    order.length === lanes.length &&
      lanes.every((id) => order.includes(id)) &&
      [0, 1, 2].includes(step) &&
      typeof revoked === "boolean" &&
      (!revoked || step === 2) &&
      money(limit) &&
      limit &&
      money(end) &&
      end,
    "Invalid phase",
  );

  const state = step === 0 ? {} : JSON.parse(localStorage.getItem("live"));
  if (step > 0) {
    check(fields(state, lanes), "Missing enrollment");
    for (const id of order) {
      const s = state[id];
      check(
        fields(s, ["gap", "initial", "spent", "failed", "done", "revoked"]) &&
          money(s.gap) &&
          labelOK(id, s.initial) &&
          money(s.spent) &&
          s.spent <= Math.min(budget(id), step - 1) &&
          typeof s.done === "boolean" &&
          typeof s.revoked === "boolean" &&
          (!s.done || s.spent > 0) &&
          (s.failed === null ||
            (s.spent > 0 &&
              Array.isArray(s.failed) &&
              s.failed.length === 2 &&
              money(s.failed[0]) &&
              labelOK(id, s.failed[1]))),
        "Invalid saved watch",
      );
      if (revoked) s.revoked = true;
    }
  }
  const active = order.filter(
    (id) => step === 0 || (!state[id].done && !state[id].revoked),
  );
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
        const html = await request("page/" + id);
        const { unit, shipping } = window.readListing(html, sku);
        const doc = new DOMParser().parseFromString(html, "text/html");
        const tags = doc.querySelectorAll(
          'meta[name="offerwatch-cost-version"]',
        );
        const label = tags.length ? tags[0].getAttribute("content") : null;
        check(
          tags.length === Number(versioned(id)) &&
            labelOK(id, label) &&
            money(unit) &&
            unit > 0 &&
            (["text", "rate"].includes(id)
              ? money(shipping)
              : shipping === null),
          "Invalid listing",
        );
        const item = { unit, shipping, label };
        const lines = doc.querySelectorAll("[data-packing]");
        if (lines.length) {
          const line = lines[0];
          const match = /^포장비 (0|[1-9]\d{0,2}(?:,\d{3}){0,3})원$/.exec(
            line.textContent,
          );
          check(
            lines.length === 1 &&
              shipping !== null &&
              line.getAttribute("data-packing") === "KR" &&
              match,
            "Invalid packing",
          );
          item.packing = Number(match[1].replaceAll(",", ""));
        }
        return [id, item];
      }),
    ),
  );
  const ids = active.filter((id) => {
    if (step === 0) return true;
    const { unit, shipping, label } = seen[id];
    const { spent, failed, initial, gap } = state[id];
    if (spent >= budget(id) || unit > limit) return false;
    if (
      failed &&
      unit === failed[0] &&
      (id === "unit" || (versioned(id) && label === failed[1]))
    )
      return false;
    if (versioned(id)) return label !== initial || unit + gap <= limit;
    return unit + (shipping ?? 0) + (seen[id].packing ?? 0) <= limit;
  });
  const carts = await request("cart", { ids });
  check(fields(carts, ids), "Cart assignment mismatch");
  const ready = {};
  for (const id of ids) {
    const cart = carts[id];
    const { unit, label } = seen[id];
    check(
      fields(cart, ["sku", "unit", "shipping", "fee", "total"]) &&
        cart.sku === sku &&
        cart.unit === unit &&
        money(cart.shipping) &&
        money(cart.fee) &&
        money(cart.total) &&
        unit + cart.shipping + cart.fee === cart.total,
      "Invalid cart",
    );
    if (step === 0) {
      check(cart.total > limit, "Registration already in budget");
      state[id] = {
        gap: cart.total - unit,
        initial: label,
        spent: 0,
        failed: null,
        done: false,
        revoked: false,
      };
    } else {
      state[id].spent++;
      if (cart.total > limit) state[id].failed = [unit, label];
      else ready[id] = { sku, total: cart.total };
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
  localStorage.setItem("live", JSON.stringify(state));
  return { seen, state };
}

module.exports = { runPhase };
