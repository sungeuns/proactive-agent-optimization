"use strict";
const OfferCalendar = (() => {
  const clock =
    typeof module === "undefined" ? OfferClock : require("./catch-clock.js");
  const header = "day,sku,amount,promotion,start,end";
  const sample =
    header +
    "\n" +
    [
      "2026-05-01,A,19000,A0,2026-04-15,2026-05-02",
      "2026-05-01,B,12000,B0,2026-04-15,2026-05-02",
      "2026-05-01,C,31000,C0,2026-04-15,2026-05-02",
      "2026-05-01,D,17000,D0,2026-04-15,2026-05-02",
      "2026-05-02,A,14000,A1,2026-05-02,2026-05-08",
      "2026-05-02,B,12000,B1,2026-05-02,2026-05-03",
      "2026-05-02,C,28000,C0,2026-05-02,2026-05-04",
      "2026-05-03,A,14000,A1,2026-05-02,2026-05-10",
      "2026-05-03,C,28000,C0,2026-05-02,2026-05-04",
      "2026-05-03,D,17000,D1,2026-05-03,2026-05-05",
      "2026-05-04,A,14000,A1,2026-05-02,2026-05-10",
      "2026-05-04,D,17000,D1,2026-05-03,2026-05-05",
      "2026-05-05,A,14000,A1,2026-05-02,2026-05-10",
    ].join("\n") +
    "\n";
  function parse(csv) {
    if (typeof csv !== "string" || csv.length > 2000000)
      throw Error("2MB 이하 파일을 선택하세요.");
    const [head, ...lines] = csv
      .replace(/^\ufeff/, "")
      .replace(/\r\n/g, "\n")
      .replace(/\n$/, "")
      .split("\n");
    if (head !== header || !lines.length || lines.length > 20000)
      throw Error("예제와 같은 열 이름과 1~20,000개의 데이터 행이 필요합니다.");
    const days = [];
    for (const [i, line] of lines.entries()) {
      const fields = line.split(","),
        [day, sku, amount, id, start, end] = fields;
      if (fields.length !== 6)
        throw Error(i + 2 + "행의 열 개수를 확인하세요.");
      if (days.at(-1)?.[0] !== day) days.push([day, []]);
      if (line === day + ",,,,,") {
        if (days.at(-1)[1].length !== 0 || lines[i + 1]?.startsWith(day + ","))
          throw Error("행사가 없는 날짜는 한 줄만 남겨 주세요.");
        continue;
      }
      if (!/^[1-9]\d{0,14}$/.test(amount))
        throw Error(i + 2 + "행의 금액은 양의 정수여야 합니다.");
      days.at(-1)[1].push([sku, Number(amount), id, start, end]);
    }
    try {
      clock.validate(days);
    } catch {
      throw Error(
        "날짜순으로 두 날 이상을 입력하세요. 상품은 날짜마다 한 번, 시작일 이상 종료일 미만이어야 합니다.",
      );
    }
    return days;
  }
  function run(csv, limit, lower = false) {
    const days = parse(csv);
    const result = clock.evaluate(days, limit, {
      lower,
      trace: true,
      formats: true,
    });
    return {
      sent: false,
      orders: false,
      limit,
      lower,
      days: days.length,
      ...result,
    };
  }
  return Object.freeze({ sample, parse, run });
})();
if (typeof module !== "undefined") {
  module.exports = OfferCalendar;
  if (require.main === module) {
    try {
      const fs = require("node:fs");
      const [command = "demo", limit = "1", scope = "equal", ...extra] =
        process.argv.slice(2);
      if (
        !["demo", "csv", "sample"].includes(command) ||
        !/^[1-9][0-9]{0,3}$/.test(limit) ||
        !["equal", "lower"].includes(scope) ||
        extra.length
      )
        throw Error("demo | sample | csv [1..9999] [equal | lower]");
      if (command === "sample") process.stdout.write(OfferCalendar.sample);
      else {
        let text = OfferCalendar.sample;
        if (command === "csv") {
          const data = Buffer.alloc(2000001);
          let pos = 0;
          while (pos < data.length) {
            const n = fs.readSync(0, data, pos, data.length - pos);
            if (!n) break;
            pos += n;
          }
          if (pos === data.length) throw Error("2MB 이하 파일을 선택하세요.");
          text = data.toString("utf8", 0, pos);
        }
        console.log(
          JSON.stringify(
            OfferCalendar.run(text, Number(limit), scope === "lower"),
            null,
            2,
          ),
        );
      }
    } catch (e) {
      console.error(e.message);
      process.exitCode = 2;
    }
  }
}
