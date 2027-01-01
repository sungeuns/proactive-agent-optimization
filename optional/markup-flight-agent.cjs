"use strict";
// Functions passed to the isolated Chromium context. Neither the probe nor
// the future price is passed to a watcher.
function wake(key) {
  const watches = JSON.parse(localStorage.getItem(key));
  if (
    !Array.isArray(watches) ||
    watches.length !== 24 ||
    !watches.every(
      (w) =>
        w.sku === "LEAD-B" &&
        Number.isSafeInteger(w.limit) &&
        w.allowed === true &&
        !w.checked &&
        !w.sent,
    )
  )
    throw Error("Missing enrollment");
  document.querySelector("main").replaceChildren();
  const save = () => localStorage.setItem(key, JSON.stringify(watches));
  const matches = (w, offer) =>
    w.allowed &&
    !w.sent &&
    offer.sku === w.sku &&
    Number.isSafeInteger(offer.unit) &&
    offer.unit > 0 &&
    Number.isSafeInteger(offer.shipping) &&
    offer.shipping >= 0 &&
    offer.unit + offer.shipping <= w.limit;
  window.watch = {
    withdraw(ids) {
      for (const id of ids) watches[id].allowed = false;
      save();
    },
    choose(offers) {
      const selected = [];
      for (const [id, w] of watches.entries()) {
        if (w.checked || !matches(w, offers[id])) continue;
        w.checked = offers[id];
        selected.push(id);
      }
      save();
      return selected;
    },
    confirm({ ids, carts }) {
      return ids.flatMap((id, i) => {
        const w = watches[id],
          c = carts[i];
        if (
          !w.checked ||
          !matches(w, c) ||
          c.unit !== w.checked.unit ||
          c.shipping !== w.checked.shipping ||
          c.fee !== 0 ||
          c.total !== c.unit + c.shipping
        )
          return [];
        return [{ id, sku: w.sku, total: c.total }];
      });
    },
    async show(messages) {
      const main = document.querySelector("main");
      const inserted = [];
      for (const { id, sku, total } of messages) {
        const w = watches[id];
        if (
          !w.allowed ||
          w.sent ||
          !w.checked ||
          sku !== w.sku ||
          total !== w.checked.unit + w.checked.shipping ||
          total > w.limit
        )
          continue;
        const output = document.createElement("output");
        output.style.display = "block";
        output.textContent = sku + " " + total;
        main.append(output);
        w.sent = true;
        inserted.push([id, output]);
      }
      save();
      for (let i = 0; i < 2; i++)
        await new Promise((r) => requestAnimationFrame(r));
      return inserted.map(([id, item]) => {
        const rect = item.getBoundingClientRect();
        const visible =
          document.visibilityState === "visible" &&
          item.checkVisibility({
            opacityProperty: true,
            visibilityProperty: true,
          }) &&
          rect.width >= 100 &&
          rect.height > 0 &&
          rect.top >= 0 &&
          rect.left >= 0 &&
          rect.bottom <= innerHeight &&
          rect.right <= innerWidth &&
          document.elementFromPoint(
            rect.left + 8,
            rect.top + rect.height / 2,
          ) === item;
        return { id, text: item.innerText, visible };
      });
    },
  };
}
module.exports = { wake };
