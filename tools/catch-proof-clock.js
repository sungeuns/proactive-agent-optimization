"use strict";

// One option, fixed currency (minor units) and continuous availability.
// The test clock is in whole minutes. The store has an authoritative price
// change log. No customer ceiling is passed to publish().
const ProofClock = (() => {
  const modes = ["file", "changed", "previous", "delta"];
  function check(test) {
    if (!test) throw Error("가격 변경 이력과 조회 순서를 확인하세요.");
  }
  function rows(input) {
    check(Array.isArray(input) && input.length > 0 && input.length <= 10000);
    let time = -1,
      amount;
    for (const row of input) {
      check(Array.isArray(row) && row.length === 2);
      const [at, price] = row;
      check(
        Number.isSafeInteger(at) &&
          at > time &&
          Number.isSafeInteger(price) &&
          price > 0 &&
          price !== amount,
      );
      time = at;
      amount = price;
    }
  }
  function publish(changes, visits) {
    rows(changes);
    check(Array.isArray(visits) && visits.length >= 2 && visits.length <= 1000);
    check(changes[0][0] <= visits[0]);
    const out = { file: [], changed: [], previous: [], delta: [] };
    let end = -1,
      prior = -1;
    for (const now of visits) {
      check(Number.isSafeInteger(now) && now > prior);
      const start = end + 1;
      while (end + 1 < changes.length && changes[end + 1][0] <= now) end++;
      check(prior >= 0 || end === 0);
      const [since, amount] = changes[end];
      out.file.push([now, amount]);
      out.changed.push([now, amount, since]);
      out.previous.push(
        end
          ? [now, amount, since, changes[end - 1][1], changes[end - 1][0]]
          : [now, amount, since],
      );
      out.delta.push([
        now,
        changes.slice(start, end + 1).map(([at, price]) => [price, at]),
      ]);
      prior = now;
    }
    return out;
  }
  // Replay only a trusted stream emitted by the simulation above. Each arm
  // has its own transcript. The device resolves overlaps and keeps its cap.
  function read(mode, packets, cap, limit) {
    check(
      modes.includes(mode) &&
        Array.isArray(packets) &&
        packets.length >= 2 &&
        packets.length <= 1000,
    );
    check(
      Number.isSafeInteger(cap) &&
        cap > 0 &&
        Number.isSafeInteger(limit) &&
        limit > 0,
    );
    let now = -1;
    const log = new Map();
    for (const msg of packets) {
      check(Array.isArray(msg) && Number.isSafeInteger(msg[0]) && msg[0] > now);
      const prior = now;
      now = msg[0];
      const add = (price, at) => {
        check(
          Number.isSafeInteger(price) &&
            price > 0 &&
            Number.isSafeInteger(at) &&
            at >= 0 &&
            at <= now,
        );
        check(!log.has(at) || log.get(at) === price);
        log.set(at, price);
      };
      if (mode === "delta") {
        check(
          msg.length === 2 &&
            Array.isArray(msg[1]) &&
            (prior !== -1 || msg[1].length === 1),
        );
        let t = prior;
        for (const pair of msg[1]) {
          check(Array.isArray(pair) && pair.length === 2 && pair[1] > t);
          add(...pair);
          t = pair[1];
        }
      } else if (mode === "file") {
        check(msg.length === 2);
        add(msg[1], now);
      } else {
        check(
          msg.length === 3 ||
            (mode === "previous" && msg.length === 5 && msg[4] < msg[2]),
        );
        if (msg.length === 5) add(msg[3], msg[4]);
        add(msg[1], msg[2]);
      }
    }
    let crossed = null,
      over = false;
    for (const [at, price] of [...log].sort(([a], [b]) => a - b)) {
      if (price > cap) crossed = null;
      else if (over) crossed = at;
      over = price > cap;
    }
    return { crossed, recent: crossed !== null && now - crossed < limit };
  }
  return Object.freeze({ publish, read, modes: Object.freeze(modes) });
})();
if (typeof module !== "undefined" && module.exports)
  module.exports = ProofClock;
