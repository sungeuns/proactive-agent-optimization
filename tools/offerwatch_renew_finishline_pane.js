"use strict";
// For a trusted top-level, foreground page. Rendering is not proof of receipt.
const FinishPane = (() => {
  const mounted = new WeakMap();
  function open(root, plan, host) {
    mounted.get(root)?.close();
    const rows = FinishLine.requestList(plan);
    if (rows.length > 8)
      throw Error("Choose at most eight checks for one pane");
    const live = new Set(),
      cancelled = new Set(),
      places = new Map();
    let closed = false,
      frame = null,
      timer = null,
      last = 0;
    const doc = root.ownerDocument;
    const win = doc.defaultView;
    if (
      win !== win.top ||
      doc.visibilityState !== "visible" ||
      !root.isConnected
    )
      throw Error("Use a visible top-level page");
    root.replaceChildren();
    for (const row of rows) {
      const slot = doc.createElement("div");
      slot.style.cssText =
        "min-height:2.5rem;line-height:2.5rem;font-variant-numeric:tabular-nums;white-space:nowrap";
      slot.setAttribute("role", "listitem");
      slot.setAttribute("aria-hidden", "true");
      root.append(slot);
      places.set(row.sku, slot);
    }
    function revoke(sku) {
      cancelled.add(sku);
      live.delete(sku);
      const slot = places.get(sku);
      if (slot) {
        slot.replaceChildren();
        slot.setAttribute("aria-hidden", "true");
      }
    }
    function close() {
      if (closed) return;
      closed = true;
      live.clear();
      win.cancelAnimationFrame(frame);
      win.clearTimeout(timer);
      win.removeEventListener("pagehide", close);
      doc.removeEventListener("visibilitychange", close);
      root.replaceChildren();
      mounted.delete(root);
    }
    function clock() {
      const now = host.now();
      if (!Number.isSafeInteger(now) || now <= 0 || now < last) {
        close();
        throw Error("clock");
      }
      last = now;
      return now;
    }
    function valid(row) {
      if (closed || cancelled.has(row.sku)) return false;
      try {
        if (
          root.isConnected &&
          doc.visibilityState === "visible" &&
          host.allowed(row) === true &&
          clock() < row.until &&
          !closed
        )
          return true;
      } catch {
        close();
      }
      revoke(row.sku);
      return false;
    }
    function sample() {
      if (closed) return;
      for (const row of rows) valid(row);
      if (closed || cancelled.size === rows.length) {
        close();
        return;
      }
      frame = win.requestAnimationFrame(sample);
    }
    function expire() {
      if (closed) return;
      let now;
      try {
        now = clock();
      } catch {
        return;
      }
      let until = Infinity;
      for (const row of rows) {
        if (row.until <= now) revoke(row.sku);
        if (!cancelled.has(row.sku)) until = Math.min(until, row.until);
      }
      if (until === Infinity) {
        close();
        return;
      }
      timer = win.setTimeout(expire, Math.min(30000, Math.max(1, until - now)));
    }
    function show(row) {
      if (!valid(row) || live.has(row.sku)) return false;
      const slot = places.get(row.sku);
      slot.textContent =
        row.sku + " · " + row.total.toLocaleString("ko-KR") + "원";
      slot.removeAttribute("aria-hidden");
      const box = slot.getBoundingClientRect();
      if (
        slot.scrollWidth > slot.clientWidth ||
        box.width <= 0 ||
        box.height <= 0 ||
        box.top < 0 ||
        box.left < 0 ||
        box.bottom > win.innerHeight ||
        box.right > win.innerWidth ||
        !slot.checkVisibility({
          opacityProperty: true,
          visibilityProperty: true,
        }) ||
        doc.elementFromPoint(box.left + 4, box.top + 4) !== slot
      ) {
        revoke(row.sku);
        return false;
      }
      live.add(row.sku);
      return true;
    }
    const controller = { close, revoke, visible: () => [...live] };
    mounted.set(root, controller);
    win.addEventListener("pagehide", close);
    doc.addEventListener("visibilitychange", close);
    expire();
    sample();
    controller.finished = FinishLine.run(plan, {
      now: clock,
      allowed: valid,
      cart: host.cart.bind(host),
      show,
    }).catch((e) => {
      close();
      throw e;
    });
    return controller;
  }
  return { open };
})();
