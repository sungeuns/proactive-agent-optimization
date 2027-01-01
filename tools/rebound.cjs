"use strict";
// Historical local replay. A single series represents one item and one
// fixed cohort. Its owner must identify distinct revisions before replay.
(() => {
  const maxTicks = 100000;
  const maxBytes = 2000000;
  const nat = (x) => Number.isSafeInteger(x) && x >= 0 && !Object.is(x, -0);
  const money = (x) => nat(x) && x < 1e12;
  function check(ok) {
    if (!ok) throw Error("금액, 공지 기준 수, 회차 범위와 파일 형식을 확인하세요.");
  }

  function schedule(totals, k) {
    check(Array.isArray(totals) && totals.length <= maxTicks);
    check(Number.isInteger(k) && k >= 1 && k <= 64);
    const low = [],
      sent = [];
    for (let i = 0; i < totals.length; i++) {
      const value = totals[i];
      if (value === null) continue;
      check(money(value));
      // Only the smallest k observations can affect a future decision.
      // If the kth observation ties this total, it already counts against k.
      if (low.length === k && value >= low[k - 1]) continue;
      sent.push(i);
      let j = low.length;
      while (j > 0 && low[j - 1] > value) j--;
      low.splice(j, 0, value);
      if (low.length > k) low.pop();
    }
    return sent;
  }

  // This hypothetical client has a fixed private budget and may be offline
  // for one or more inclusive ranges. Shared publishing continues after a hit.
  function simulate(totals, k, budget, blackouts = []) {
    const sent = schedule(totals, k);
    check(money(budget) && Array.isArray(blackouts) && blackouts.length <= maxTicks);
    const changes = new Int32Array(totals.length + 1);
    for (const range of blackouts) {
      check(Array.isArray(range) && range.length === 2);
      const [from, through] = range;
      check(nat(from) && nat(through) && from <= through && through < totals.length);
      changes[from]++;
      changes[through + 1]--;
    }
    const eligible = [],
      received = [];
    let asleep = 0,
      first = null,
      cursor = 0;
    for (let i = 0; i < totals.length; i++) {
      asleep += changes[i];
      const ok = totals[i] !== null && totals[i] <= budget;
      if (ok) eligible.push(i);
      if (sent[cursor] !== i) continue;
      cursor++;
      if (asleep) continue;
      received.push(i);
      if (ok && first === null) first = i;
    }
    return { sent, eligible, received, first };
  }

  const api = Object.freeze({ schedule, simulate });
  if (typeof module === "undefined" || !module.exports) {
    globalThis.Rebound = api;
    return;
  }
  module.exports = api;
  if (require.main !== module) return;

  function read(file) {
    const fs = require("node:fs");
    const before = fs.lstatSync(file);
    check(before.isFile() && before.size > 0 && before.size <= maxBytes);
    const { O_RDONLY, O_NOFOLLOW, O_NONBLOCK } = fs.constants;
    const fd = fs.openSync(file, O_RDONLY | O_NOFOLLOW | O_NONBLOCK);
    try {
      const current = fs.fstatSync(fd);
      check(current.isFile() && current.dev === before.dev && current.ino === before.ino);
      const data = Buffer.alloc(before.size + 1);
      check(fs.readSync(fd, data, 0, data.length, 0) === before.size);
      const text = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(
        data.subarray(0, before.size),
      );
      const doc = JSON.parse(text);
      // Enforce one literal field, with no duplicate keys, decimals or exponents.
      check(doc && Object.hasOwn(doc, "totals") && Array.isArray(doc.totals) && doc.totals.length);
      check(JSON.stringify({ totals: doc.totals }) === text.replace(/[ \t\r\n]+/g, ""));
      return doc.totals;
    } finally {
      fs.closeSync(fd);
    }
  }

  const args = process.argv.slice(2);
  try {
    if (args.length === 0) {
      const prices = [10001, 9999, null, 10000, 10000, 10002, 9999];
      for (const k of [1, 2, 3]) {
        const { sent, first } = simulate(prices, k, 10000, [[1, 2]]);
        const hit = first === null ? "없음" : String(first);
        console.log(
          "기준",
          k,
          "· 공지",
          sent.length + "건 · 예산 이내 첫 수신 위치",
          hit,
          "(0부터)",
        );
      }
    } else if (args.length === 1 && args[0] === "--help") {
      console.log(
        "node tools/rebound.cjs --allow-local examples/rebound/prices.json 2\n승인한 로컬 파일과 기준 수(1~64)를 지정하세요. 출력 위치는 0부터 시작합니다. 전송과 저장은 없습니다.",
      );
    } else {
      const [allow, file, depth] = args;
      check(args.length === 3 && allow === "--allow-local" && file && !file.startsWith("-"));
      check(/^[1-9][0-9]?$/.test(depth) && +depth <= 64);
      const totals = read(file);
      console.log(
        JSON.stringify({ depth: +depth, ticks: totals.length, sent: schedule(totals, +depth) }),
      );
    }
  } catch {
    console.error(
      "분석 보류 · 로컬 파일 사용 승인과 입력 형식을 확인하세요. 사용법은 --help로 확인하세요.",
    );
    process.exitCode = 1;
  }
})();
