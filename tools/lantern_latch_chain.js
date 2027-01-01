"use strict";

// Local single-product seller journal. One overlapping export is the handoff
// between sessions. The digest identifies file bytes, never authenticates a site.
const LatchChain = (() => {
  const ensure = (ok) => {
    if (!ok)
      throw new Error(
        "저장한 판매자 파일과 상품 ID, 첫 원본 파일 및 시각을 확인하세요.",
      );
  };
  const whole = (n) => Number.isSafeInteger(n) && n > 0 && n < 1e12;
  const validHash = (s) => typeof s === "string" && /^[0-9a-f]{64}$/.test(s);
  async function fingerprint(text) {
    const data = new TextEncoder().encode(text);
    const hash = await globalThis.crypto.subtle.digest("SHA-256", data);
    return Array.from(new Uint8Array(hash), (n) =>
      n.toString(16).padStart(2, "0"),
    ).join("");
  }
  function board(sku, series, seq, points) {
    return {
      first: Math.max(1, seq - 32),
      item: 1,
      peaks: [["00000", "99999", points]],
      seq,
      series,
      sku,
    };
  }
  function first(row) {
    ensure(row && !row.reason);
    return JSON.stringify(
      board(row.id, JSON.parse(row.publicJson).series, 1, [[1, row.totals[0]]]),
    );
  }
  function pack(doc, hash, time) {
    ensure(validHash(hash) && whole(time));
    return JSON.stringify({ version: 1, hash, time, doc });
  }
  function dated(row) {
    return (
      row &&
      !row.reason &&
      row.stamps.length >= 2 &&
      row.stamps.every((v, i) => whole(v) && (!i || v > row.stamps[i - 1]))
    );
  }
  function start(row, lastHash) {
    ensure(dated(row));
    return pack(JSON.parse(row.publicJson), lastHash, row.stamps.at(-1));
  }
  function extend(raw, row, firstHash, lastHash) {
    ensure(
      dated(row) &&
        typeof raw === "string" &&
        raw.length <= 4096 &&
        validHash(firstHash) &&
        firstHash !== lastHash,
    );
    let previous;
    try {
      previous = JSON.parse(raw);
    } catch {
      ensure(false);
    }
    const d = previous?.doc;
    ensure(
      d &&
        d.sku === row.id &&
        previous.hash === firstHash &&
        previous.time === row.stamps[0],
    );
    ensure(
      typeof d.series === "string" &&
        /^[A-Za-z][A-Za-z0-9_.-]{0,47}$/.test(d.series),
    );
    let seq = d.seq;
    ensure(whole(seq) && seq >= 2 && whole(seq + row.totals.length - 1));
    const stack = d.peaks?.[0]?.[2];
    ensure(Array.isArray(stack) && stack.length > 0 && stack.length <= 33);
    let index = Math.max(0, seq - 33),
      high = 1e12;
    for (const pair of stack) {
      ensure(Array.isArray(pair) && pair.length === 2);
      const [n, total] = pair;
      ensure(whole(n) && n > index && n <= seq && whole(total) && total < high);
      index = n;
      high = total;
    }
    ensure(index === seq && high === row.totals[0]);
    ensure(
      raw ===
        pack(board(row.id, d.series, seq, stack), firstHash, row.stamps[0]),
    );
    for (const total of row.totals.slice(1)) {
      seq++;
      while (stack.length && stack.at(-1)[1] <= total) stack.pop();
      while (stack.length && stack[0][0] < seq - 32) stack.shift();
      stack.push([seq, total]);
    }
    const updated = board(row.id, d.series, seq, stack);
    return {
      seq,
      publicJson: JSON.stringify(updated),
      seller: start({ ...row, publicJson: JSON.stringify(updated) }, lastHash),
    };
  }
  return Object.freeze({ fingerprint, first, dated, start, extend });
})();
if (typeof module !== "undefined" && module.exports)
  module.exports = LatchChain;
