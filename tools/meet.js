"use strict";
// A store discloses only a calendar, never the subscriber's spending limit.
const Meet = (() => {
  const W = typeof module === "undefined" ? When : require("./when.js");
  const check = (ok) => {
    if (!ok) throw Error("매장, 일정, 배송 우대 구간, 시각 또는 동의를 확인하세요.");
  };
  const tick = (n) => Number.isSafeInteger(n) && n >= 0;
  function periods(list) {
    check(Array.isArray(list) && list.length > 0 && list.length <= 128);
    let end = -1;
    for (const pair of list) {
      check(Array.isArray(pair) && pair.length === 2);
      const [a, b] = pair;
      check(tick(a) && tick(b) && end <= a && a < b);
      end = b;
    }
  }
  function plan({ slots, budget, windows, benefits, reserve = 0 }) {
    periods(benefits);
    const sale = W.plan({ slots, budget, windows, reserve, preferStarts: true });
    const eligible = slots.filter((t) => benefits.some(([a, b]) => a <= t && t < b - reserve));
    if (!eligible.length)
      return { times: [], covered: [], reachable: 0, gap: 0, skipped: sale.reachable };
    // Filtering retains order. The remaining slots within each sale are
    // contiguous in this list, even when shipping has several separate windows.
    const snapped = windows.map(([id, a, b]) => {
      const first = eligible.find((t) => t >= a && t < b - reserve);
      return [id, first ?? a, b];
    });
    const selected = W.plan({
      slots: eligible,
      budget: Math.min(budget, eligible.length),
      windows: snapped,
      reserve,
      preferStarts: true,
    });
    return { ...selected, skipped: sale.reachable - selected.reachable };
  }
  function publish({ notice, benefits, approved }) {
    check(approved === true && typeof notice === "string" && notice.length <= 524288);
    const data = JSON.parse(notice);
    check(W.publish({ ...data, approved: true }) === notice);
    periods(benefits);
    check(benefits.every(([a, b]) => a > data.created && b <= data.created + 60 * 86400));
    return JSON.stringify({ v: "meet-1", schedule: data, benefits });
  }
  function review(text, settings) {
    check(typeof text === "string" && text.length <= 550000 && settings.approved === true);
    const data = JSON.parse(text),
      notice = JSON.stringify(data.schedule);
    check(text === publish({ notice, benefits: data.benefits, approved: true }));
    const sale = W.review(notice, { ...settings, preferStarts: true });
    const own = new Set(settings.items);
    const windows = data.schedule.windows.filter(([id]) => own.has(id));
    const combined = plan({ ...settings, windows, benefits: data.benefits });
    return { combined, sale, steps: combined.times.map((t) => settings.slots.indexOf(t) + 1) };
  }
  return Object.freeze({ plan, publish, review });
})();
if (typeof module !== "undefined") module.exports = Meet;
