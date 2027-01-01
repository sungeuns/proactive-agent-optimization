/* Local retrospective review. Only explicitly mapped shops and stable delivered totals. */
"use strict";
const RivalReview = (() => {
  const engine =
    typeof module === "object" && module.exports
      ? require("./offerwatch_renew_rival.js")
      : Rival;
  const header = "store,sku,from_ms,until_ms,total_krw";
  function need(ok, msg = "열 이름과 시간, 정수 금액을 확인하세요.") {
    if (!ok) throw new TypeError(msg);
  }
  function roster(approved) {
    need(typeof approved === "string" && approved.length <= 1200);
    const pairs = approved.split(",");
    need(
      pairs.length >= 2 &&
        pairs.length <= 16 &&
        pairs.every((x) =>
          /^[A-Za-z0-9][A-Za-z0-9_-]{0,23}:[A-Za-z0-9][A-Za-z0-9_-]{0,31}$/.test(
            x,
          ),
        ),
      "승인 목록에 매장과 상품 코드 2~16쌍을 넣어주세요.",
    );
    const names = pairs.map((k) => k.split(":")[0]);
    need(
      new Set(names).size === names.length,
      "매장 하나에 상품 하나씩만 지정하세요.",
    );
    return { pairs, names };
  }
  function read(csv, approved) {
    const { pairs, names } = roster(approved);
    const panels = pairs.map(() => []);
    need(typeof csv === "string" && csv.length <= 1e6);
    const lines = csv
      .replace(/^\ufeff/, "")
      .replace(/\r\n/g, "\n")
      .replace(/\n$/, "")
      .split("\n");
    need(lines.shift() === header && lines.length > 0 && lines.length <= 8192);
    for (const [idx, line] of lines.entries()) {
      const cols = line.split(","),
        [store, sku, ...fields] = cols;
      const j = names.indexOf(store);
      need(
        j >= 0 && pairs[j] === store + ":" + sku,
        idx + 2 + "행이 승인 목록과 다릅니다.",
      );
      need(
        cols.length === 5 && fields.every((f) => /^[1-9][0-9]{0,14}$/.test(f)),
        idx + 2 + "행의 정수를 확인하세요.",
      );
      const [l, r, amount] = fields.map(Number);
      const group = panels[j];
      need(
        l < r &&
          amount <= 1e9 &&
          group.length < 512 &&
          (!group.length || group.at(-1)[1] <= l),
        idx + 2 + "행의 시간이 겹치거나 순서와 범위를 벗어납니다.",
      );
      group.push([l, r, amount]);
    }
    return { panels, names };
  }
  const valid = (x, limit) => Number.isSafeInteger(x) && x >= 1 && x <= limit;
  function compare(csv, { approved, cap, start, end, minimum, skew, mode }) {
    need(
      valid(cap, 1e9) &&
        valid(start, 1e15 - 1) &&
        valid(end, 1e15 - 1) &&
        start < end &&
        valid(minimum, 1e15 - 1) &&
        Number.isSafeInteger(skew) &&
        skew >= 0 &&
        skew <= 86400000 &&
        ["return", "better", "either"].includes(mode),
      "한도, 등록·확인 시각, 최소 간격과 시차를 확인하세요.",
    );
    const { panels, names } = read(csv, approved);
    const snapshot = (t) =>
      panels.map(
        (rows) =>
          rows.find(([l, r]) => l + skew <= t && t < r - skew)?.[2] ?? null,
      );
    const was = snapshot(start),
      now = snapshot(end);
    const windows = engine
      .overlap(panels, cap, start, minimum, skew)
      .map(([a, b]) => [a, Math.min(b, end)])
      .filter(([a, b]) => b - a >= minimum);
    // If even one store is proved affordable, the group could not be out then.
    const cheap = panels
      .flatMap((rows) =>
        rows
          .filter((x) => x[2] <= cap)
          .map(([a, b]) => [
            Math.max(start, a + skew),
            Math.min(end, b - skew),
          ]),
      )
      .filter(([a, b]) => a < b)
      .sort((a, b) => a[0] - b[0]);
    let possible = false,
      tail = start;
    for (const [l, r] of cheap) {
      if (l - tail >= minimum) possible = true;
      tail = Math.max(tail, r);
    }
    if (end - tail >= minimum) possible = true;
    let best = null,
      previous = null,
      store = null;
    if (!was.includes(null)) previous = Math.min(...was);
    if (!now.includes(null)) {
      best = Math.min(...now);
      store = names[now.indexOf(best)];
    }
    const eligible =
      previous !== null && previous <= cap && best !== null && best <= cap;
    const returned = eligible && windows.length > 0;
    const improved = eligible && best < previous;
    const status =
      previous === null || best === null
        ? "missing"
        : previous > cap
          ? "notEnrolled"
          : best > cap
            ? "over"
            : (mode !== "better" && returned) || (mode !== "return" && improved)
              ? "candidate"
              : mode !== "better" && possible
                ? "unproved"
                : "quiet";
    const result = {
      status,
      returned,
      improved,
      windows,
      previous,
      best,
      store,
    };
    return { rows: panels, names, was, now, result };
  }
  return { read, compare, header, roster };
})();
if (typeof module === "object" && module.exports) module.exports = RivalReview;
