/* A local marketplace can precompute evidence for a fixed public roster and duration.
   Never use this summary for a different snapshot, roster or private checkout terms. */
"use strict";
const RivalWindows = (() => {
  const review =
    typeof module === "object" && module.exports
      ? require("./offerwatch_renew_rival_audit.js")
      : RivalReview;
  const valid = (x, limit = 1e15 - 1) =>
    Number.isSafeInteger(x) && x > 0 && x <= limit;
  const need = (ok) => {
    if (!ok)
      throw new TypeError(
        "가격 요약의 판매자, 시각, 금액 또는 조건이 일치하지 않습니다.",
      );
  };
  // The queries advance monotonically. Price minima must never bridge missing records.
  function tracker(rows) {
    const groups = [];
    for (let i = 0; i < rows.length; i++)
      groups.push(i && rows[i - 1][1] === rows[i][0] ? groups[i - 1] : i);
    const queue = [];
    let left = 0,
      next = 0,
      head = 0;
    return (a, b) => {
      while (left < rows.length && rows[left][1] <= a) left++;
      while (next < rows.length && rows[next][0] < b) {
        while (queue.length > head && rows[queue.at(-1)][2] >= rows[next][2])
          queue.pop();
        queue.push(next++);
      }
      while (head < queue.length && queue[head] < left) head++;
      if (
        left >= next ||
        groups[left] !== groups[next - 1] ||
        rows[left][0] > a ||
        rows[next - 1][1] < b
      )
        return 0;
      return rows[queue[head]][2];
    };
  }
  function publish(csv, { approved, end, minimum, skew }) {
    need(
      valid(end) &&
        valid(minimum) &&
        valid(skew + 1, 86400001) &&
        Number.isSafeInteger(skew),
    );
    const { panels } = review.read(csv, approved);
    const now = panels.map(
      (rows) => rows.find(([l, r]) => l + skew <= end && end < r - skew)?.[2],
    );
    if (now.includes(undefined)) return null;
    const ends = new Set([end]);
    for (const rows of panels)
      for (const [, r] of rows)
        if (r - skew <= end && r - skew > minimum) ends.add(r - skew);
    const readers = panels.map(tracker),
      peaks = [];
    const best = Math.min(...now);
    for (const t of [...ends].sort((a, b) => a - b)) {
      const amount = Math.min(
        ...readers.map((read) => read(t - minimum - skew, t + skew)),
      );
      if (amount <= best) continue;
      while (peaks.length && peaks.at(-1)[1] <= amount) peaks.pop();
      peaks.push([t, amount]);
    }
    return { approved, end, minimum, skew, now, peaks };
  }
  // An eligible registration and present-day quote are local prerequisites.
  function qualifies(
    doc,
    { approved, start, end, minimum, skew, cap },
    previous,
    now,
  ) {
    need(
      doc &&
        doc.approved === approved &&
        doc.end === end &&
        doc.minimum === minimum &&
        doc.skew === skew &&
        valid(start) &&
        valid(end) &&
        start < end &&
        valid(minimum) &&
        Number.isSafeInteger(skew) &&
        skew >= 0 &&
        skew <= 86400000 &&
        valid(cap, 1e9) &&
        valid(previous, 1e9) &&
        typeof approved === "string" &&
        Array.isArray(now) &&
        now.length >= 2 &&
        now.length <= 16 &&
        now.length === review.roster(approved).pairs.length &&
        Array.isArray(doc.now) &&
        doc.now.length === now.length &&
        Array.from(now).every((v, i) => valid(v, 1e9) && doc.now[i] === v) &&
        Array.isArray(doc.peaks) &&
        doc.peaks.length <= 8193,
    );
    const best = Math.min(...now);
    let last = minimum,
      top = 1e9 + 1,
      found = false;
    for (const row of doc.peaks) {
      need(Array.isArray(row) && row.length === 2);
      const [t, amount] = row;
      need(
        valid(t, end) &&
          t > last &&
          valid(amount, 1e9) &&
          amount < top &&
          amount > best,
      );
      if (t - minimum >= start && amount > cap) found = true;
      last = t;
      top = amount;
    }
    return previous <= cap && best <= cap && found;
  }
  return { publish, qualifies };
})();
if (typeof module === "object" && module.exports) module.exports = RivalWindows;
