"use strict";
// Audit historical candidate selection only. An inferred amount cannot authorize an alert.
(() => {
  const common = typeof module !== "undefined" && !!module.exports;
  const gauge = common ? require("./gauge.cjs") : globalThis.Gauge;

  function counters() {
    return {
      probes: 0,
      fallback: 0,
      checks: 0,
      saved: 0,
      fallbacks: 0,
      disagreements: 0,
      mismatches: 0,
      entriesFound: 0,
      entriesMissed: 0,
      falseEntries: 0,
      entryRate: null,
    };
  }

  // The only way to read a current total during selection is a charged quote.
  function estimate(mode, ids, initial, turn, read, stats) {
    const checked = new Map();
    function quote(i) {
      if (!checked.has(i)) checked.set(i, read(i));
      return checked.get(i);
    }
    const lead = ids[0];
    const delta = quote(lead) - initial[lead];
    if (mode === "api") ids.forEach(quote);
    if (mode === "guard" && ids.length > 1) {
      quote(ids[1 + ((turn - 1) % (ids.length - 1))]);
    }
    stats.probes += checked.size;
    const differs = [...checked].some(([i, value]) => value - initial[i] !== delta);
    if (differs) stats.disagreements++;
    const projected = (i) => initial[i] + delta;
    if (
      checked.size < ids.length &&
      (differs || ids.some((i) => projected(i) < 0 || projected(i) >= 1e12))
    ) {
      stats.fallbacks++;
      stats.fallback += ids.length - checked.size;
      ids.forEach(quote);
    }
    return ids.map((i) => checked.get(i) ?? projected(i));
  }

  function evaluate(raw, budget, exceptions) {
    // Gauge validates the complete input including integer syntax and duplicate keys.
    const { frames, zones, items, cases, entries } = gauge.analyze(raw, budget);
    const data = JSON.parse(raw).frames;
    const baseline = zones * items;
    const full = baseline + cases;
    const policies = { one: counters(), guard: counters(), api: counters() };
    let groups = 0;
    for (let z = 0; z < zones; z++) {
      const initial = data[0][z].map((row) => row[0]);
      for (let t = 1; t < frames; t++) {
        const now = data[t][z];
        const cells = new Map();
        now.forEach((row, i) => {
          if (!cells.has(row[2])) cells.set(row[2], []);
          cells.get(row[2]).push(i);
        });
        groups += cells.size;
        for (const ids of cells.values()) {
          for (const [mode, stats] of Object.entries(policies)) {
            const totals = estimate(mode, ids, initial, t, (i) => now[i][0], stats);
            ids.forEach((i, k) => {
              const truth = now[i][0];
              if (totals[k] !== truth) {
                stats.mismatches++;
                if (mode === "guard" && exceptions) {
                  const issue =
                    initial[i] > budget && truth <= budget && totals[k] > budget
                      ? "missed"
                      : initial[i] > budget && truth > budget && totals[k] <= budget
                        ? "false"
                        : "amount";
                  exceptions.push([
                    t + 1,
                    z + 1,
                    i + 1,
                    now[i][2],
                    ids[0] + 1,
                    ids[1 + ((t - 1) % (ids.length - 1))] + 1,
                    issue,
                  ]);
                }
              }
              if (initial[i] <= budget) return;
              if (totals[k] <= budget) {
                if (truth <= budget) stats.entriesFound++;
                else stats.falseEntries++;
              }
            });
          }
        }
      }
    }
    for (const p of Object.values(policies)) {
      p.checks = baseline + p.probes + p.fallback;
      p.saved = full - p.checks;
      p.entriesMissed = entries - p.entriesFound;
      if (entries) p.entryRate = p.entriesFound / entries;
    }
    const divergent = policies.api.disagreements;
    return {
      budget,
      frames,
      zones,
      items,
      cases,
      entries,
      baseline,
      full,
      groups,
      divergent,
      policies,
    };
  }

  function audit(raw, budget) {
    return evaluate(raw, budget, null);
  }
  function inspect(raw, budget) {
    const rows = [];
    const report = evaluate(raw, budget, rows);
    return {
      report,
      exceptions: {
        columns: ["round", "zone", "item", "shipping_class", "primary", "second", "reason"],
        rows,
      },
    };
  }
  const api = Object.freeze({ audit, inspect });
  if (!common) {
    globalThis.Basis = api;
    return;
  }
  module.exports = api;
  if (require.main !== module) return;

  function check(ok) {
    if (!ok) throw Error("분석 보류");
  }

  function read(file) {
    const fs = require("node:fs");
    const before = fs.lstatSync(file);
    check(before.isFile() && before.size > 0 && before.size <= 8000000);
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
      console.log(`node tools/basis.cjs --allow-local examples/gauge/woocommerce.json 10000
승인된 시험 기록 한 파일(JSON 또는 CSV)과 가상 한도(원)를 지정하세요.
첫 회차 전수 확인과 이후 배송 등급별 표본의 조회 수, 누락과 오류를 비교합니다.
기록만 로컬에서 분석합니다. 실제 안내 전에는 각 상품의 새 카트가 필요합니다.`);
    } else {
      const [allow, file, budget] = args;
      check(args.length === 3 && allow === "--allow-local" && file && !file.startsWith("-"));
      check(/^(0|[1-9][0-9]{0,11})$/.test(budget));
      const raw = read(file);
      const json = file.toLowerCase().endsWith(".csv") ? gauge.fromCSV(raw) : raw;
      console.log(JSON.stringify(audit(json, Number(budget)), null, 2));
    }
  } catch {
    console.error(
      "분석 보류 · 로컬 파일 사용 승인과 입력 형식, 정수 한도를 확인하세요. 사용법은 --help를 참조하세요.",
    );
    process.exitCode = 1;
  }
})();
