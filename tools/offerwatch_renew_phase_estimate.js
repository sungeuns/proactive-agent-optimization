"use strict";
// Offline what-if. Each row starts at receipt of an already applicable
// board. Durations are attached to request positions, never to SKUs.
const PhaseEstimate = (() => {
  const plain =
    typeof module === "undefined"
      ? OfferPhase
      : require("./offerwatch_renew_phase.js");
  const split =
    typeof module === "undefined"
      ? OverlapPhase
      : require("./offerwatch_renew_phase_overlap.js");
  const header =
    "remaining_a_ms,remaining_b_ms,remaining_c_ms,cart_1_ms,cart_2_ms,cart_3_ms";
  function check(ok) {
    if (!ok) throw new TypeError("Check timing data");
  }
  function parse(text) {
    check(typeof text === "string" && text.length <= 128 * 1024);
    const rows = text
      .replace(/^\uFEFF/, "")
      .replaceAll("\r\n", "\n")
      .replace(/\n$/, "")
      .split("\n");
    check(rows.shift() === header && rows.length >= 1 && rows.length <= 2000);
    return rows.map((line) => {
      const parts = line.split(",");
      check(
        parts.length === 6 &&
          parts.every(
            (x) => /^[1-9][0-9]{0,6}$/.test(x) && Number(x) <= 3600000,
          ),
      );
      return parts.map(Number);
    });
  }
  function project(row, wait, overlap, known = true) {
    check(
      Array.isArray(row) &&
        row.length === 6 &&
        row.every((v) => Number.isSafeInteger(v) && v > 0 && v <= 3600000),
    );
    check(typeof overlap === "boolean" && typeof known === "boolean");
    const policy = overlap ? split : plain;
    const start = 10000000;
    const items = ["A", "B", "C"].map((sku, i) => ({
      sku,
      unit: 1,
      shipping: 0,
      due: known ? start + row[i] : null,
    }));
    const board = { series: "PLAN", rev: 1, items },
      terms = { allowed: true, cap: 1, skus: ["A", "B", "C"] };
    let round = policy.begin("PLAN", 1, start, wait);
    const events = [];
    while (!round.closed) {
      const t = round.next;
      const c = policy.claim(round, board, t, terms);
      if (!c.ticket) {
        check(c.status === "empty");
        break;
      }
      const { sku, rev } = c.ticket,
        due = start + row[terms.skus.indexOf(sku)];
      const reply = t + row[3 + events.length];
      const bill = {
        status: 201,
        sku,
        rev,
        series: "PLAN",
        zone: "63122",
        currency: "KRW",
        quantity: 1,
        fee: 0,
        unit: 1,
        shipping: 0,
        total: 1,
        started: t,
        finished: reply,
        until: due,
      };
      const decision = policy.complete(c.round, bill, reply, true, reply);
      const ok = decision.status === "candidate";
      events.push({
        sku,
        ask: t - start,
        reply: reply - start,
        due: due - start,
        status: decision.status,
      });
      round =
        ok && overlap
          ? policy.submitted(decision.round, reply)
          : decision.round;
    }
    return events;
  }
  function evaluate(rows, wait, overlap, known) {
    check(Array.isArray(rows) && rows.length >= 1 && rows.length <= 2000);
    let eligible = 3 * rows.length,
      checks = 0,
      possible = 0,
      late = 0,
      occupied = 0;
    for (const row of rows) {
      for (const e of project(row, wait, overlap, known)) {
        checks++;
        if (e.status === "candidate") possible++;
        else if (e.status === "occupied") occupied++;
        else {
          check(e.status === "late");
          late++;
        }
      }
    }
    return {
      eligible,
      checks,
      possible,
      late,
      occupied,
      skipped: eligible - checks,
    };
  }
  function compare(text, wait) {
    const rows = parse(text);
    return {
      scope: "synthetic timing only",
      wait,
      rounds: rows.length,
      fixed: evaluate(rows, 840, true, true),
      serial: evaluate(rows, wait, false, true),
      orderOnly: evaluate(rows, wait, true, false),
      early: evaluate(rows, wait, true, true),
    };
  }
  return { parse, header, project, evaluate, compare };
})();
if (typeof module !== "undefined") module.exports = PhaseEstimate;
