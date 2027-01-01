"use strict";

const WitnessFeed = (() => {
  const node = typeof module !== "undefined" && module.exports;
  const csv = node ? require("./twin.js") : Twin;
  const dates = node ? require("./launch.js") : Launch;
  const feed = node ? require("./lantern_latch_feed.js") : LatchFeed;
  const api = node
    ? require("./lantern_latch_pulse_gap_window_witness.cjs")
    : globalThis.OfferWatchWitness;

  function need(ok, message) {
    if (!ok) throw new Error(message);
  }

  // A file's modification time is unrelated to the quote's observation.
  function stamp({ name, text }) {
    const first = text.match(/^[^\r\n]*/)[0];
    const rows = csv.records(text, first.includes("\t") ? "\t" : ",");
    const header = rows.next().value;
    need(header, "빈 파일이 있습니다.");
    const pos = header.indexOf("observed_at");
    const named =
      /^(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})(\d{2})Z\.(?:csv|tsv)$/.exec(name);
    let at;
    if (named) {
      const [, yy, mm, dd, h, m, s] = named;
      at = dates.time(
        yy + "-" + mm + "-" + dd + "T" + h + ":" + m + ":" + s + "Z",
      );
    }
    need(
      pos >= 0 || named,
      "observed_at 열 또는 UTC 시각을 적은 파일 이름이 필요합니다.",
    );
    // Feed.read refuses scheduled sale prices without an explicit time column.
    if (pos >= 0) {
      for (const row of rows) {
        const value = dates.time(row[pos]);
        if (at === undefined) at = value;
        need(
          value === at,
          "한 장의 모든 관측 시각과 시각을 적은 파일 이름이 일치해야 합니다.",
        );
      }
    }
    need(Number.isSafeInteger(at), "시각을 확인할 상품이 없습니다.");
    // An omitted discount column can turn a continuous sale into a phantom return.
    const layout = ["sale_price", "sale_price_effective_date", "observed_at"]
      .map((key) => header.includes(key))
      .join(",");
    return { time: at, layout };
  }
  function inspect(files, now = Math.floor(Date.now() / 1000)) {
    need(
      Array.isArray(files) &&
        files.length >= 2 &&
        files.length <= feed.maxFiles,
      "가격표 2~33장을 선택하세요.",
    );
    let bytes = 0;
    const sheets = files
      .map((file, i) => {
        const { name, text } = file;
        need(
          typeof name === "string" &&
            typeof text === "string" &&
            text.length <= feed.limit,
          "파일 한 장은 최대 4 MiB입니다.",
        );
        const size = new TextEncoder().encode(text).length;
        bytes += size;
        need(
          size <= feed.limit && bytes <= 4 * feed.limit,
          "한 장당 4 MiB, 합계 16 MiB까지 지원합니다.",
        );
        try {
          const { time, layout } = stamp(file);
          need(
            Number.isSafeInteger(now) && time <= now,
            "아직 지나지 않은 시각입니다.",
          );
          return { time, text, layout };
        } catch (e) {
          throw new Error(
            i +
              1 +
              "번 파일 · " +
              (e.message === "time"
                ? "시각과 시간대를 확인하세요."
                : e.message),
          );
        }
      })
      .sort((a, b) => a.time - b.time);
    need(
      sheets.every((s) => s.layout === sheets[0].layout),
      "할인가·적용 기간·관측 시각 열의 유무가 서로 다릅니다. 원본 내보내기 설정을 확인하세요.",
    );
    const times = sheets.map((s) => s.time);
    need(
      new Set(times).size === times.length,
      "같은 시각의 가격표가 두 장 이상입니다.",
    );
    const valid = [],
      held = [];
    for (const p of feed.read(sheets.map((s) => s.text))) {
      const reason =
        p.reason || (p.fees.some((f) => f !== p.fees[0]) ? "fee" : "");
      if (reason) {
        held.push(
          reason === "fee" ? "배송비가 달라졌습니다." : feed.reasons[reason],
        );
        continue;
      }
      const totals = p.totals;
      const row = api.summarize(p.id, times, totals);
      valid.push({ row, totals });
    }
    valid.sort((a, b) => (a.row.id < b.row.id ? -1 : 1));
    return { times, valid, held };
  }
  function example() {
    const path = [
      ["030000", 99000, 105000, 99000],
      ["050000", 99000, 99000, 99000],
      ["061000", 102000, 99000, 99000],
      ["090000", 99000, 99000, 99000],
    ];
    return path.map(([time, ...prices]) => ({
      name: "20250101T" + time + "Z.csv",
      text:
        "id,price,shipping,availability\n" +
        prices
          .map(
            (p, i) =>
              ["BOOK", "MUG", "TEA"][i] +
              "," +
              (p - 3000) +
              " KRW,KR:::3000 KRW,in_stock\n",
          )
          .join(""),
    }));
  }
  return Object.freeze({ inspect, example });
})();
if (typeof module !== "undefined" && module.exports)
  module.exports = WitnessFeed;
