// Experimental single-owner card for a surviving document. A DOM insertion is
// observable by the host but does not establish when the browser painted it.
(function () {
  "use strict";
  const common = typeof module === "object" && module.exports;
  const surface = common
    ? require("./catch-surface.js")
    : globalThis.OfferSurface;
  const receipts = new WeakMap();
  const bound = new WeakSet();

  function current(slot) {
    if (slot.childNodes.length !== 1) return null;
    const state = receipts.get(slot.firstChild);
    return state?.slot === slot ? state : null;
  }

  function blank(slot) {
    const marker = slot.ownerDocument.createElement("span");
    marker.hidden = true;
    return marker;
  }

  function swap(slot, node, state) {
    const old = slot.firstChild;
    receipts.set(node, state);
    try {
      slot.replaceChildren(node);
    } finally {
      // If insertion threw before the switch, the old node is authoritative.
      if (slot.firstChild !== node) receipts.delete(node);
      else if (old) receipts.delete(old);
    }
  }

  function bind(slot, watch) {
    try {
      if (
        bound.has(slot) ||
        slot.childNodes.length !== 0 ||
        slot.localName !== "section"
      )
        return "hold";
      // Reuse the exact watch validation without writing a second receipt.
      let raw = null;
      const status = surface.bind(
        {
          getItem: () => raw,
          setItem: (_, value) => {
            raw = value;
          },
        },
        watch,
      );
      if (status !== "bound") return status;
      swap(slot, blank(slot), {
        slot,
        watch: { ...watch },
        at: 0,
        seen: 0,
        through: 0,
        total: null,
      });
      bound.add(slot);
      return "bound";
    } catch {
      return "hold";
    }
  }

  function create({ slot, clock = Date.now, build, schedule = setTimeout }) {
    let closed = false;
    function time(state) {
      const now = clock();
      if (
        !Number.isSafeInteger(now) ||
        now <= 0 ||
        now > 9_999_999_999_999 ||
        now < state.at
      )
        throw Error("hold");
      state.at = now;
      return now;
    }
    function clear(status) {
      try {
        const s = current(slot);
        if (!s) return "hold";
        if (s.ended) return s.ended;
        if (status === "withdrawn" || status === "expired")
          swap(slot, blank(slot), { slot, ended: status });
        else if (s.total !== null)
          swap(slot, blank(slot), { ...s, total: null });
        return status;
      } catch {
        return "hold";
      }
    }
    function present(packet) {
      if (closed) return "closed";
      try {
        const s = current(slot);
        if (!s || !slot.isConnected) return "hold";
        if (s.ended) return s.ended;
        const now = time(s);
        const status = surface.check(packet, s.watch, now);
        if (status === "expired" || status === "withdrawn")
          return clear(status);
        if (status === "changed" || status === "invalid") return status;
        if (packet.observed * 1000 > now) return "invalid";
        if (packet.observed < s.seen) return "duplicate";
        // Remember superseding information without consuming this candidate.
        s.seen = packet.observed;
        if (status !== "ready")
          return status === "cart" ||
            status === "empty" ||
            packet.observed > s.through
            ? clear(status)
            : status;
        const total = packet.ticket.total;
        if (packet.observed <= s.through)
          return s.total !== null && total !== s.total
            ? clear("changed")
            : "duplicate";

        const node = build({ sku: s.watch.sku, total });
        const doc = slot.ownerDocument;
        if (
          !(node instanceof doc.defaultView.HTMLParagraphElement) ||
          node.ownerDocument !== doc ||
          node.parentNode !== null ||
          node.childElementCount ||
          node.hidden ||
          !node.textContent.trim() ||
          receipts.has(node)
        )
          return "hold";
        const end = time(s) + 3500;
        function expire() {
          if (slot.firstChild !== node) return;
          try {
            const left = end - time(current(slot));
            if (left > 0) return schedule(expire, left);
          } catch {
            clear("hold");
            return;
          }
          clear("dismissed");
        }
        schedule(expire, 3500);
        if (closed || !slot.isConnected || current(slot) !== s) return "hold";
        const final = surface.check(packet, s.watch, time(s));
        if (final !== "ready") return clear(final);
        // Only the newly mounted paragraph carries the consumption watermark.
        swap(slot, node, { ...s, through: packet.observed, total });
        return "shown";
      } catch {
        return clear("hold");
      }
    }
    return Object.freeze({
      present,
      dismiss: () => (closed ? "closed" : clear("dismissed")),
      withdraw: () => (closed ? "closed" : clear("withdrawn")),
      close: () => {
        if (!closed) clear("closed");
        closed = true;
        return "closed";
      },
    });
  }
  const api = Object.freeze({ bind, create });
  if (common) module.exports = api;
  else globalThis.OfferMount = api;
})();
