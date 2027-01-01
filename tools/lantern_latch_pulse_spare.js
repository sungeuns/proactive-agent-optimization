"use strict";

// Local replay only. Optional visits assume separate permission. The reference
// upper bound can see the future, but the online schedules never consult it.
const SpareLab = (() => {
  const node = typeof module !== "undefined" && module.exports;
  const tail = node ? require("./lantern_latch_pulse_tail.js") : TailLab;
  const primary = [7, 17, 18, 22, 25];
  const ticks = Array.from({ length: 20 }, (_, i) => i + 6);
  const optional = ticks.filter((t) => !primary.includes(t));

  function check(ok, message = "가격표 25장에 같은 상품 10개가 필요합니다.") {
    if (!ok) throw new Error(message);
  }

  function limits(rows) {
    check(Array.isArray(rows) && rows.length === 25);
    for (const row of rows) {
      check(Array.isArray(row) && row.length === 10);
      for (const v of row) {
        check(
          Number.isSafeInteger(v) && v > 0 && v < 1e12,
          "상품별 배송비 포함 총액을 확인하세요.",
        );
      }
    }
    const caps = rows[0].map((value) => Math.floor((value * 95) / 100));
    check(
      caps.every(Boolean),
      "첫 총액의 95%를 원 단위로 내림한 값이 1원 이상이어야 합니다.",
    );
    return caps;
  }

  function fromTexts(texts) {
    check(Array.isArray(texts) && texts.length === 25);
    for (const text of texts) {
      check(
        typeof text === "string" && !/[\0\uFFFD]/u.test(text),
        "UTF-8 파일을 확인하세요.",
      );
    }
    // Tail verifies complete snapshots and stable product identities before
    // sorting by observed_at, then orders totals by case-sensitive SKU.
    const rows = tail.fromTexts(texts);
    limits(rows);
    return rows;
  }

  function validateModel(model, budget) {
    const message = "학습 자료를 확인하세요.";
    check(model && Array.isArray(model.fixed), message);
    const plan = model.fixed[budget];
    check(Array.isArray(plan) && plan.length === budget, message);
    let last = 0;
    for (const t of plan) {
      check(optional.includes(t) && t > last, message);
      last = t;
    }
    for (const [table, width] of [
      [model.risks, 3],
      [model.thresholds, 16],
    ]) {
      check(Array.isArray(table) && table.length === optional.length, message);
      for (const row of table) {
        check(Array.isArray(row) && row.length === width, message);
        for (const value of row)
          check(Number.isFinite(value) && value >= 0, message);
      }
    }
  }

  function choose(model, t, left, row, caps, hits) {
    const i = optional.indexOf(t);
    let sum = 0,
      correction = 0;
    for (const j of hits) {
      const band = Math.min(2, Math.floor(((caps[j] - row[j]) * 20) / caps[j]));
      const value = model.risks[i][band];
      const next = sum + value;
      correction += sum >= value ? sum - next + value : value - next + sum;
      sum = next;
    }
    const score = sum + correction;
    const cut = model.thresholds[i][left];
    return (
      score >= cut ||
      Math.abs(score - cut) <= Math.max(1e-14, 1e-12 * Math.max(score, cut))
    );
  }

  function trace(arm, rows, caps, model, budget, blocked) {
    if (arm === "primary") return [];
    if (arm === "fixed") return [...model.fixed[budget]];
    if (arm === "spread") {
      return Array.from(
        { length: budget },
        (_, i) =>
          optional[Math.floor(((2 * i + 1) * optional.length) / (2 * budget))],
      );
    }
    const trials = [];
    let again = false;
    for (const t of ticks) {
      if (trials.length === budget) break;
      if (primary.includes(t)) {
        again = false;
        continue;
      }
      const prev = rows[t - 2],
        row = rows[t - 1];
      const hits = [];
      for (let i = 0; i < caps.length; i++) {
        if (row[i] <= caps[i] && caps[i] < prev[i]) hits.push(i);
      }
      let take = hits.length > 0;
      if (arm === "bell") take = row.some((v, i) => v < prev[i]);
      if (arm === "learned" && take) {
        take = choose(model, t, budget - trials.length, row, caps, hits);
      }
      if (take || (arm === "retry" && again)) {
        trials.push(t);
        // A failed retry gets another chance only with a fresh crossing.
        again = hits.length > 0 && blocked.has(t);
      }
    }
    return trials;
  }

  function intervals(rows, caps) {
    const result = [];
    for (const start of ticks) {
      caps.forEach((cap, i) => {
        if (rows[start - 2][i] <= cap || rows[start - 1][i] > cap) return;
        let end = start + 1;
        while (end <= 25 && rows[end - 1][i] <= cap) end++;
        result.push({ start, end });
      });
    }
    return result;
  }

  function score(episodes, trials, blocked) {
    const arrived = trials.filter((t) => !blocked.has(t));
    const visits = primary.concat(arrived).sort((a, b) => a - b);
    let found = 0,
      early = 0,
      delay = 0;
    for (const { start, end } of episodes) {
      const t = visits.find((u) => start <= u && u < end);
      if (t === undefined) continue;
      found++;
      if (t === start) early++;
      delay += t - start;
    }
    return {
      found,
      missed: episodes.length - found,
      early,
      delay_sum: delay,
      attempts: trials.length,
      failures: trials.length - arrived.length,
      trials,
    };
  }

  function upper(episodes, budget, blocked) {
    const missed = episodes.filter(
      ({ start, end }) => !primary.some((t) => start <= t && t < end),
    );
    const slots = [0, ...optional.filter((t) => !blocked.has(t))];
    // If an interval is still open at t but began by the previous check p,
    // p already covered it. Track only the last successful optional slot.
    const gain = slots.map((t, j) =>
      slots
        .slice(0, j)
        .map(
          (p) =>
            missed.filter(
              ({ start, end }) => p < start && start <= t && t < end,
            ).length,
        ),
    );
    let best = slots.map(() => 0);
    for (let k = 0; k < budget; k++) {
      best = gain.map((options) =>
        Math.max(0, ...options.map((n, i) => best[i] + n)),
      );
    }
    return episodes.length - missed.length + Math.max(...best);
  }

  function replayInputs(rows, model, budget, blocked) {
    const caps = limits(rows);
    check(
      Number.isInteger(budget) && budget >= 0 && budget <= optional.length,
      "추가 확인 횟수는 0~15 사이의 정수여야 합니다.",
    );
    const error = "예약된 시점을 제외한 추가 확인 번호만 한 번씩 지정하세요.";
    check(Array.isArray(blocked) || blocked instanceof Set, error);
    const unavailable = new Set();
    for (const t of blocked) {
      check(optional.includes(t) && !unavailable.has(t), error);
      unavailable.add(t);
    }
    validateModel(model, budget);
    return { caps, unavailable, episodes: intervals(rows, caps) };
  }

  function compare(rows, model, budget = 4, blocked = []) {
    const { caps, unavailable, episodes } = replayInputs(
      rows,
      model,
      budget,
      blocked,
    );
    const arms = {};
    for (const name of [
      "primary",
      "spread",
      "fixed",
      "bell",
      "first",
      "learned",
      "retry",
    ]) {
      const trials = trace(name, rows, caps, model, budget, unavailable);
      arms[name] = score(episodes, trials, unavailable);
    }
    return {
      episodes: episodes.length,
      primary_found: arms.primary.found,
      oracle_found: upper(episodes, budget, unavailable),
      arms,
    };
  }

  function signals(rows, model, budget = 4, blocked = [], missing = []) {
    const { caps, unavailable, episodes } = replayInputs(
      rows,
      model,
      budget,
      blocked,
    );
    const error = "누락된 신호는 6~25번 사이에서 한 번씩만 지정하세요.";
    check(Array.isArray(missing), error);
    const lost = new Set();
    for (const t of missing) {
      check(ticks.includes(t) && !lost.has(t), error);
      lost.add(t);
    }
    const result = {};
    for (const kind of ["current", "pair", "union"]) {
      let last = rows[4];
      const trials = [];
      for (const t of ticks) {
        if (trials.length === budget) break;
        if (lost.has(t)) continue;
        const now = rows[t - 1];
        const ref = kind === "current" ? last : rows[t - 2];
        const hits = [];
        for (const [i, cap] of caps.entries()) {
          if (
            now[i] <= cap &&
            (ref[i] > cap || (kind === "union" && last[i] > cap))
          ) {
            hits.push(i);
          }
        }
        if (
          !primary.includes(t) &&
          hits.length &&
          choose(model, t, budget - trials.length, now, caps, hits)
        ) {
          trials.push(t);
        }
        // Signal receipt and actual visits are independent. Primary visits
        // still succeed during a signal outage, but do not replace a signal.
        last = now;
      }
      result[kind] = score(episodes, trials, unavailable);
    }
    return result;
  }

  return Object.freeze({ compare, fromTexts, signals });
})();

if (typeof module !== "undefined" && module.exports) module.exports = SpareLab;
