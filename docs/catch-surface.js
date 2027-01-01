// Offline experiment. One live host per private, synchronous store and watch.
// A successful paint call says nothing about visibility. Observe pixels separately.
(function () {
  "use strict";
  const KEY = "offerwatch.surface.1";
  const WATCH = ["series", "sku", "cap", "stop"];
  const REQUEST = [
    "series",
    "sku",
    "cap",
    "observed",
    "sale",
    "firm",
    "consent",
    "ticket",
    "quote",
  ];
  const TICKET = [
    "status",
    "sent",
    "scheduled",
    "may_display",
    "total",
    "observed",
    "over_at",
  ];
  const CART = [
    "sku",
    "stock",
    "quantity",
    "currency",
    "unit",
    "fee",
    "total",
    "at",
    "end",
    "until",
  ];
  const positive = (n, max) => Number.isSafeInteger(n) && n > 0 && n <= max;
  const ms = (n) => positive(n, 9_999_999_999_999);
  const sec = (n) => positive(n, 9_999_999_999);
  const amount = (n) => positive(n, 999_999_999_999);
  const shape = (obj, fields) =>
    obj !== null &&
    typeof obj === "object" &&
    !Array.isArray(obj) &&
    Reflect.ownKeys(obj).length === fields.length &&
    fields.every((k) => {
      const prop = Object.getOwnPropertyDescriptor(obj, k);
      return prop?.enumerable && Object.hasOwn(prop, "value");
    });
  const valid = (w) =>
    shape(w, WATCH) &&
    typeof w.series === "string" &&
    /^[A-Za-z][A-Za-z0-9_.-]{0,47}$/.test(w.series) &&
    typeof w.sku === "string" &&
    /^[A-Za-z0-9][A-Za-z0-9_.-]{0,49}$/.test(w.sku) &&
    amount(w.cap) &&
    sec(w.stop);

  // Match the pilot checkout gate. The host supplies independent time, current
  // consent and one comparable cart. Observation times and stop use seconds.
  function check(r, w, now) {
    if (
      !valid(w) ||
      !shape(r, REQUEST) ||
      !ms(now) ||
      typeof r.consent !== "boolean" ||
      !sec(r.observed) ||
      !ms(r.sale) ||
      !ms(r.firm)
    )
      return "invalid";
    if (r.series !== w.series || r.sku !== w.sku || r.cap !== w.cap)
      return "changed";
    if (!r.consent) return "withdrawn";
    if (now >= w.stop * 1000) return "expired";
    const t = r.ticket,
      q = r.quote;
    if (t === null) return "empty";
    if (
      !shape(t, TICKET) ||
      t.status !== "review" ||
      t.sent !== false ||
      t.scheduled !== false ||
      t.may_display !== false ||
      !amount(t.total) ||
      t.total > w.cap ||
      t.observed !== r.observed ||
      !sec(t.over_at) ||
      t.over_at >= t.observed ||
      t.observed * 1000 > now ||
      now > (t.over_at + 10800) * 1000
    )
      return "invalid";
    if (
      !shape(q, CART) ||
      q.sku !== w.sku ||
      q.stock !== true ||
      q.quantity !== 1 ||
      q.currency !== "KRW" ||
      !amount(q.unit) ||
      !Number.isSafeInteger(q.fee) ||
      q.fee < 0 ||
      q.unit + q.fee !== t.total ||
      q.total !== t.total ||
      q.until !== r.sale ||
      !ms(q.at) ||
      !ms(q.end) ||
      q.at < t.observed * 1000 ||
      q.at > q.end ||
      q.end > now
    )
      return "cart";
    if (now - q.at >= 1600) return "stale";
    if (Math.min(w.stop * 1000, r.firm, r.sale) - now <= 3630) return "late";
    return "ready";
  }

  function save(store, state) {
    const raw = JSON.stringify(state);
    store.setItem(KEY, raw);
    if (store.getItem(KEY) !== raw) throw Error("hold");
  }

  // Binding is a separate opt-in step. Never bootstrap a lost record on retry.
  function bind(store, watch) {
    try {
      if (!valid(watch)) return "invalid";
      if (store.getItem(KEY) !== null) return "hold";
      save(store, { watch: { ...watch }, through: 0, seen: 0, at: 0 });
      return "bound";
    } catch {
      return "hold";
    }
  }

  function read(store) {
    const raw = store.getItem(KEY);
    if (typeof raw !== "string" || raw.length > 512) throw Error("hold");
    const s = JSON.parse(raw);
    if (JSON.stringify(s) !== raw) throw Error("hold");
    if (s === "withdrawn" || s === "expired") return s;
    if (
      !shape(s, ["watch", "through", "seen", "at"]) ||
      !valid(s.watch) ||
      !(s.at === 0 || ms(s.at)) ||
      s.at >= s.watch.stop * 1000 ||
      !(s.through === 0 || sec(s.through)) ||
      !(s.seen === 0 || sec(s.seen)) ||
      s.through > s.seen ||
      s.seen * 1000 > s.at
    )
      throw Error("hold");
    return s;
  }

  function create({ store, clock = Date.now, paint, schedule = setTimeout }) {
    let closed = null,
      active = null,
      latest = 0;
    function time(floor = 0) {
      const now = clock();
      if (!ms(now) || now < floor || now < latest) throw Error("hold");
      latest = now;
      return now;
    }
    function clear(status) {
      if (active) {
        active = null;
        try {
          paint(null);
        } catch {
          return "hold";
        }
      }
      return status;
    }
    function finish(status) {
      closed = "hold";
      try {
        save(store, status);
        closed = status;
      } catch {
        // Fail closed even if the requested tombstone could not be saved.
      }
      return clear(closed);
    }
    function present(request) {
      if (closed) return closed;
      try {
        const s = read(store);
        if (typeof s === "string") {
          closed = s;
          return clear(s);
        }
        const now = time(s.at);
        const status = check(request, s.watch, now);
        if (status === "expired" || status === "withdrawn")
          return finish(status);
        if (status === "changed" || status === "invalid") return status;
        if (request.observed * 1000 > now) return "invalid";
        const repeated =
          request.observed <= s.through || request.observed < s.seen;
        s.seen = Math.max(s.seen, request.observed);
        if (status === "ready" && !repeated) s.through = request.observed;
        s.at = now;
        save(store, s);
        if (status !== "ready") {
          if (
            request.observed >= s.through &&
            (status === "cart" || status === "empty")
          )
            return clear(status);
          return status;
        }
        if (repeated) {
          if (
            active &&
            request.observed === s.through &&
            request.ticket.total !== active.total
          )
            return clear("changed");
          return "duplicate";
        }

        // Consume before painting. A crash in this interval can lose one card.
        const start = time();
        const final = check(request, s.watch, start);
        if (final !== "ready") return clear(final);
        const card = { sku: s.watch.sku, total: request.ticket.total };
        const end = start + 3500;
        active = card;
        const expire = () => {
          if (active !== card) return;
          try {
            const left = end - time();
            if (left > 0) return schedule(expire, left);
          } catch {
            closed = "hold";
          }
          clear("dismissed");
        };
        schedule(expire, 3500);
        paint(card);
        return "shown";
      } catch {
        return clear("hold");
      }
    }
    return Object.freeze({
      present,
      dismiss: () => clear("dismissed"),
      withdraw: () => finish("withdrawn"),
      close: () => {
        closed = "closed";
        return clear(closed);
      },
    });
  }
  const api = Object.freeze({ bind, create, check });
  if (typeof module === "object" && module.exports) module.exports = api;
  else globalThis.OfferSurface = api;
})();
