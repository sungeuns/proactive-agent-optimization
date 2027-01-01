"use strict";
// Offline, aggregate-only replay. No decision here authorizes a quote or a message.
(() => {
  const limit = 8000000;
  const invalid = "입력 형식, 권역·상품 수, 배송 등급과 정수 금액을 확인하세요.";
  const money = (x) => Number.isSafeInteger(x) && x >= 0 && x < 1e12 && !Object.is(x, -0);

  function check(ok) {
    if (!ok) throw Error(invalid);
  }

  function parse(raw) {
    check(typeof raw === "string" && raw.length > 0 && raw.length <= limit);
    let doc;
    try {
      doc = JSON.parse(raw);
    } catch {
      // Syntax errors can include private input excerpts. Never return those.
      throw Error(invalid);
    }
    check(doc && Object.keys(doc).length === 1 && Object.hasOwn(doc, "frames"));
    const frames = doc.frames;
    check(Array.isArray(frames) && frames.length >= 2 && frames.length <= 100);
    check(Array.isArray(frames[0]) && Array.isArray(frames[0][0]));
    const zones = frames[0].length;
    const items = frames[0][0].length;
    check(zones >= 1 && zones <= 8 && items >= 1 && items <= 100);
    for (const frame of frames) {
      check(Array.isArray(frame) && frame.length === zones);
      for (const zone of frame) {
        check(Array.isArray(zone) && zone.length === items);
        for (const row of zone) {
          check(Array.isArray(row) && row.length === 3 && row.every(money) && row[2] < 100);
        }
      }
    }
    // Keep only literal, nonnegative integers. Reject duplicate keys, exponents
    // and decimals which JSON.parse could silently coerce to a valid integer.
    check(JSON.stringify(doc) === raw.replace(/[ \t\n\r]+/g, ""));
    return frames;
  }

  // A deliberately narrow CSV format. No text fields or spreadsheet formulas.
  const header = "round,zone,item,actual_krw,estimate_krw,shipping_class";
  function fromCSV(text) {
    check(typeof text === "string" && text.length > 0 && text.length <= limit);
    const lines = text
      .replace(/^\uFEFF/, "")
      .replace(/\r\n/g, "\n")
      .replace(/\n$/, "")
      .split("\n", 80002);
    check(lines.length >= 3 && lines.length <= 80001);
    const cells = (line) => {
      check(line.length > 0 && line.length <= 160);
      const fields = line.split(",");
      check(fields.length === 6);
      return fields.map((s) => (s.startsWith('"') && s.endsWith('"') ? s.slice(1, -1) : s));
    };
    check(cells(lines[0]).join(",") === header);
    const frames = [];
    let lastZone = 0,
      lastItem = 0;
    for (let n = 1; n < lines.length; n++) {
      const values = cells(lines[n]);
      check(values.every((s) => /^(?:0|[1-9][0-9]{0,11})$/.test(s)));
      const [t, z, i, actual, estimate, group] = values.map(Number);
      check(t > 0 && t <= 100 && z > 0 && z <= 8 && i > 0 && i <= 100 && group < 100);
      const slots = ((frames[t - 1] ??= [])[z - 1] ??= []);
      check(slots[i - 1] === undefined);
      slots[i - 1] = [actual, estimate, group];
      lastZone = Math.max(lastZone, z);
      lastItem = Math.max(lastItem, i);
    }
    check(frames.length >= 2 && frames.length * lastZone * lastItem === lines.length - 1);
    return JSON.stringify({ frames });
  }
  function toCSV(raw) {
    const lines = [header];
    parse(raw).forEach((frame, t) =>
      frame.forEach((zone, z) =>
        zone.forEach((v, i) => lines.push([t + 1, z + 1, i + 1, ...v].join(","))),
      ),
    );
    return lines.join("\r\n") + "\r\n";
  }

  function counter() {
    return {
      probes: 0,
      flagged: 0,
      found: 0,
      missed: 0,
      extra: 0,
      entriesFound: 0,
      entriesMissed: 0,
      entryRate: null,
    };
  }

  function tally(c, flagged, changed, entered) {
    if (flagged) {
      c.flagged++;
      if (changed) c.found++;
      else c.extra++;
      if (entered) c.entriesFound++;
    } else {
      if (changed) c.missed++;
      if (entered) c.entriesMissed++;
    }
  }

  function analyze(raw, budget) {
    if (!money(budget)) throw Error("비교 한도는 0~999999999999 사이의 정수 원으로 입력하세요.");
    const frames = parse(raw);
    const baseline = frames[0];
    const zones = baseline.length;
    const items = baseline[0].length;
    const cases = (frames.length - 1) * zones * items;
    const policies = { one: counter(), byClass: counter(), sweep: counter(), api: counter() };
    let changes = 0,
      entries = 0,
      methodMismatches = 0,
      baselineMismatches = 0;
    for (const [z, before] of baseline.entries()) {
      for (const [reference, method] of before) {
        if (reference !== method) baselineMismatches++;
      }
      // Each later scenario is compared to the same first reference snapshot.
      for (let t = 1; t < frames.length; t++) {
        const now = frames[t][z];
        const single = now[0][0] !== before[0][0];
        const seen = new Set();
        let sampledChange = false;
        for (const [i, [reference, , group]] of now.entries()) {
          if (seen.has(group)) continue;
          seen.add(group);
          if (reference !== before[i][0]) sampledChange = true;
        }
        policies.one.probes++;
        policies.byClass.probes += seen.size;
        policies.sweep.probes += items;
        policies.api.probes += items;
        for (const [i, [reference, method]] of now.entries()) {
          const original = before[i][0];
          const changed = reference !== original;
          const entered = original > budget && reference <= budget;
          if (changed) changes++;
          if (entered) entries++;
          if (reference !== method) methodMismatches++;
          tally(policies.one, single, changed, entered);
          tally(policies.byClass, sampledChange, changed, entered);
          tally(policies.sweep, method !== original, changed, entered);
          tally(policies.api, changed, changed, entered);
        }
      }
    }
    for (const p of Object.values(policies)) {
      if (entries) p.entryRate = p.entriesFound / entries;
    }
    return {
      budget,
      frames: frames.length,
      zones,
      items,
      cases,
      changes,
      entries,
      methodMismatches,
      baselineMismatches,
      policies,
    };
  }

  const api = Object.freeze({ analyze, fromCSV, toCSV });
  if (typeof module === "undefined" || !module.exports) {
    globalThis.Gauge = api;
    return;
  }
  module.exports = api;
  if (require.main !== module) return;

  const help = `node tools/gauge.cjs --allow-local examples/gauge/quotes.json 10000
승인된 비회원 단품 시험 기록 한 파일(JSON 또는 CSV)과 가상 한도(원)를 지정하세요.
--allow-local은 로컬 분석만 허용합니다. 매장 접속, 게시, 알림은 없습니다.
첫 회차를 기준으로 이후 각 회차의 변경과 한도 진입을 비교합니다.
출력은 추가 확인 후보에 대한 집계입니다. 확인하지 않은 금액은 표시를 보류하세요.`;

  function read(file) {
    const fs = require("node:fs");
    const before = fs.lstatSync(file);
    check(before.isFile() && before.size > 0 && before.size <= limit);
    const { O_RDONLY, O_NOFOLLOW, O_NONBLOCK } = fs.constants;
    const fd = fs.openSync(file, O_RDONLY | O_NOFOLLOW | O_NONBLOCK);
    try {
      const current = fs.fstatSync(fd);
      check(current.isFile() && current.dev === before.dev && current.ino === before.ino);
      const data = Buffer.alloc(before.size + 1);
      check(fs.readSync(fd, data, 0, data.length, 0) === before.size);
      return new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(
        data.subarray(0, before.size),
      );
    } finally {
      fs.closeSync(fd);
    }
  }

  const args = process.argv.slice(2);
  try {
    if (args.length === 1 && args[0] === "--help") {
      console.log(help);
    } else {
      const [allow, file, budget] = args;
      check(args.length === 3 && allow === "--allow-local" && file && !file.startsWith("-"));
      check(/^(0|[1-9][0-9]{0,11})$/.test(budget));
      const content = read(file);
      const report = analyze(
        file.toLowerCase().endsWith(".csv") ? fromCSV(content) : content,
        Number(budget),
      );
      console.log(JSON.stringify(report, null, 2));
    }
  } catch {
    console.error(
      "분석 보류 · 승인, 입력 파일과 비교 한도를 확인하세요. 사용법은 --help로 확인하세요.",
    );
    process.exitCode = 1;
  }
})();
