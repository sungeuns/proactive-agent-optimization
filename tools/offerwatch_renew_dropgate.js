"use strict";
// Local single-seller state machine. A suspended version cannot be reopened by its predecessor.
(function dropGate(host) {
  const modes = [
    "price",
    "stock",
    "fast",
    "after",
    "early",
    "pause",
    "lag",
    "loss",
    "gap",
    "repair",
  ];
  function need(ok) {
    if (!ok) throw Error("hold");
  }
  function int(v, min = 0, max = Number.MAX_SAFE_INTEGER) {
    need(Number.isSafeInteger(v) && v >= min && v <= max);
    return v;
  }
  function initial(mode, cap, version) {
    need(modes.includes(mode));
    return {
      mode,
      cap: int(cap, 1, 119999),
      version: int(version),
      price: 120000,
      stock: 1,
      waiting: false,
      revoked: false,
      amount: null,
      until: 0,
      epoch: 0,
      attempt: 0,
    };
  }
  function hide(s) {
    s.epoch++;
    s.amount = null;
    s.until = 0;
  }
  function revoke(s) {
    hide(s);
    s.revoked = true;
  }
  function pause(s, v) {
    if (s.revoked || int(v) <= s.version) return;
    hide(s);
    s.version = v;
    s.waiting = true;
  }
  function commit(s, signal) {
    if (s.revoked) return false;
    const v = int(signal.version),
      price = int(signal.price, 95000, 120000),
      stock = int(signal.stock, 0, 1);
    if (v < s.version || (v === s.version && !s.waiting)) return false;
    if (s.mode === "stock" && s.price === price && s.stock === stock)
      return false;
    if ((s.mode === "price" || s.mode === "fast") && s.price === price)
      return false;
    s.version = v;
    s.waiting = false;
    s.price = price;
    s.stock = stock;
    hide(s);
    return true;
  }
  function begin(s) {
    if (
      s.revoked ||
      s.waiting ||
      s.price > s.cap ||
      (s.mode === "stock" && !s.stock)
    )
      return null;
    return { epoch: s.epoch, attempt: ++s.attempt, version: s.version };
  }
  function settle(s, ticket, q, now) {
    if (
      s.revoked ||
      s.waiting ||
      s.epoch !== ticket.epoch ||
      s.attempt !== ticket.attempt
    )
      return "superseded";
    if (
      q.version === null ||
      int(q.version) < s.version ||
      int(q.end, 1) > int(now, 1) ||
      now - q.end >= 1000
    ) {
      hide(s);
      return "uncertain";
    }
    if (q.amount === null || int(q.amount, 95000, 145000) > s.cap) {
      hide(s);
      return q.amount === null ? "empty" : "high";
    }
    s.amount = q.amount;
    s.until = q.end + 1000;
    return "show";
  }
  function view(s, now) {
    return !s.revoked &&
      !s.waiting &&
      int(now, 1) < s.until &&
      now >= s.until - 1000
      ? s.amount
      : null;
  }
  const api = {
    modes,
    initial,
    need,
    pause,
    commit,
    begin,
    settle,
    view,
    revoke,
  };
  if (typeof module === "object" && module.exports) module.exports = api;
  else host.OfferGate = api;
})(globalThis);
