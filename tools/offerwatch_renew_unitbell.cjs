"use strict";
// The public seller cannot authorize any account to receive a restock alert.
const underlying = require("./bell.cjs");
const pending = new WeakMap();
const sizes = new WeakMap();
const simulate = false;
async function listen(options) {
  const { onTrigger, onStop, watches, format = "html" } = options;
  if (
    !["html", "json"].includes(format) ||
    typeof onTrigger !== "function" ||
    typeof onStop !== "function" ||
    !Array.isArray(watches) ||
    watches.length !== 1
  )
    throw Error("One private account and one public SKU required");
  const enabled = watches[0].returns === true;
  const qty = watches[0].qty;
  if (!Number.isInteger(qty) || qty < 1 || qty > 99)
    throw Error("Set a private quantity");
  const mode = [format, qty, enabled, simulate && options.optimistic === true];
  let stopped = false,
    owner;
  const handle = await underlying.listen({
    ...options,
    mode,
    onTrigger(h, batch) {
      if (stopped) return;
      sizes.set(h, qty);
      for (const [, e] of batch.stops)
        if (pending.get(h)?.entry === e) pending.delete(h);
      for (const [slot, e, reason] of batch.wakes) {
        if (
          slot !== 0 ||
          !Number.isSafeInteger(e) ||
          !(reason === "price" || (enabled && reason === "return"))
        )
          throw Error("Invalid private event");
        pending.set(h, { entry: e, reason });
      }
      return onTrigger(h, batch);
    },
    onStop() {
      stopped = true;
      if (owner) pending.delete(owner);
      onStop();
    },
  });
  owner = handle;
  return handle;
}
async function review(h, slot, entry, options) {
  const event = pending.get(h);
  if (!event || slot !== 0 || entry !== event.entry)
    return { state: "hold", display: "none" };
  function current(sku) {
    const prefs = options.current(sku);
    if (
      event !== pending.get(h) ||
      !prefs ||
      prefs.repeat !== true ||
      prefs.qty !== sizes.get(h) ||
      (event.reason !== "price" && prefs.returns !== true)
    )
      return null;
    return prefs;
  }
  return underlying.review(h, slot, entry, {
    ...options,
    current,
    onDisplay: (req, offer) =>
      options.onDisplay(
        req,
        Object.freeze({ ...offer, reason: event.reason, qty: sizes.get(h) }),
      ),
  });
}
module.exports = { listen, review, openAccount: underlying.openAccount };
