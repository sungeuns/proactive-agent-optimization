"use strict";
// Audit paired receipts on a local device. No upload, user IDs, clock inference or page execution.
const ReceiptAudit = (() => {
  const conditions = "event,previous_krw,offer_krw,cart_krw,allowed,until_ms";
  const observations = "event,arm,state,amount,first_ms,last_ms";
  const need = (v, m) => {
    if (!v) throw Error(m || "record");
  };
  function lines(raw, header) {
    need(typeof raw === "string" && raw.length <= 1e6, "size");
    if (!raw.trim() && header === observations) return [];
    const a = raw
      .replace(/^\uFEFF/, "")
      .replaceAll("\r\n", "\n")
      .replace(/\n$/, "")
      .split("\n");
    need(a.shift() === header, "header");
    need(a.length <= 10000, "size");
    return a.map((line) => {
      const cells = line.split(",");
      need(
        cells.length === 6 && /^[a-zA-Z0-9][a-zA-Z0-9_-]{0,35}$/.test(cells[0]),
        "columns",
      );
      return cells;
    });
  }
  function value(k, zero = true) {
    need(
      typeof k === "string" &&
        /^(0|[1-9][0-9]{0,11})$/.test(k) &&
        (zero || k !== "0"),
      "number",
    );
    return Number(k);
  }
  function judge(list, row) {
    const outcome = {
      unknown: false,
      shown: false,
      match: false,
      wrong: false,
      stale: false,
      duplicate: false,
      unwanted: false,
    };
    if (!list.length || list[0].state === "unknown")
      return { ...outcome, unknown: true };
    if (list[0].state === "blank") return outcome;
    outcome.shown = true;
    outcome.duplicate = list.length > 1;
    outcome.wrong = list.some(
      (it) => it.price !== row.offer || it.price !== row.cart,
    );
    outcome.stale = list.some((it) => it.last >= row.until);
    outcome.unwanted = !row.target;
    outcome.match =
      row.target &&
      !outcome.duplicate &&
      !outcome.wrong &&
      !outcome.stale &&
      list[0].last - list[0].first >= 1000;
    return outcome;
  }
  function audit(shop, receipts, limit) {
    need(Number.isSafeInteger(limit) && limit > 0 && limit < 1e12, "limit");
    const events = new Map();
    for (const [id, old, p, c, yes, ms] of lines(shop, conditions)) {
      need(!events.has(id), "duplicate");
      need(yes === "0" || yes === "1", "consent");
      const prev = value(old),
        offer = value(p, false),
        cart = value(c),
        until = value(ms, false);
      const reason =
        yes === "0"
          ? "revoked"
          : !cart
            ? "refused"
            : cart !== offer
              ? "changed"
              : offer > limit
                ? "above"
                : !prev
                  ? "unavailable"
                  : prev <= limit
                    ? "same"
                    : "eligible";
      events.set(id, {
        id,
        prev,
        offer,
        cart,
        until,
        reason,
        target: reason === "eligible",
        A: [],
        B: [],
      });
    }
    need(events.size, "empty");
    for (const [id, arm, state, amount, from, to] of lines(
      receipts,
      observations,
    )) {
      need(events.has(id) && (arm === "A" || arm === "B"), "join");
      const list = events.get(id)[arm];
      need(["blank", "unknown", "shown"].includes(state), "status");
      need(
        !list.length || (state === "shown" && list[0].state === "shown"),
        "conflict",
      );
      if (state === "shown") {
        const price = value(amount, false),
          first = value(from),
          last = value(to);
        need(last >= first, "time");
        list.push({ state, price, first, last });
      } else {
        need(amount === "" && from === "" && to === "", "status");
        list.push({ state });
      }
    }
    const totals = {
      events: events.size,
      eligible: 0,
      both: 0,
      onlyA: 0,
      onlyB: 0,
      neither: 0,
      unknown: 0,
      controls: 0,
    };
    const byArm = {};
    for (const k of ["A", "B"])
      byArm[k] = {
        match: 0,
        unknown: 0,
        unknownTarget: 0,
        unwanted: 0,
        revoked: 0,
        wrong: 0,
        stale: 0,
        duplicate: 0,
      };
    const detail = [];
    for (const row of events.values()) {
      const a = judge(row.A, row),
        b = judge(row.B, row);
      const outcome = !row.target
        ? "controls"
        : a.unknown || b.unknown
          ? "unknown"
          : a.match
            ? b.match
              ? "both"
              : "onlyA"
            : b.match
              ? "onlyB"
              : "neither";
      totals[outcome]++;
      totals.eligible += Number(row.target);
      for (const [key, x] of [
        ["A", a],
        ["B", b],
      ]) {
        for (const label of [
          "match",
          "unknown",
          "unwanted",
          "wrong",
          "stale",
          "duplicate",
        ])
          byArm[key][label] += Number(x[label]);
        byArm[key].unknownTarget += Number(row.target && x.unknown);
        byArm[key].revoked += Number(row.reason === "revoked" && x.shown);
      }
      detail.push({ event: row.id, reason: row.reason, outcome, A: a, B: b });
    }
    return { totals, byArm, detail };
  }
  return { audit, conditions, observations };
})();
if (typeof module !== "undefined") module.exports = ReceiptAudit;
