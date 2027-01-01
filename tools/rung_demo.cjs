"use strict";
// Controlled demo: no application state, addresses, credentials or external IO.
const S = require("./stamp.js"),
  R = require("./rung.js");
const { policy, restart, temporary } = require("./stamp_run.cjs");
const assert = require("node:assert/strict");
async function demo() {
  const temp = temporary(),
    start = Date.now(),
    end = start + 30000;
  const market = ["shop", "day", "KRW", "special"];
  const frames = [301, 300, 299];
  let state = null;
  const states = [];
  for (let i = 0; i < 3; i++) {
    state = S.next(state, {
      approved: true,
      market,
      at: start - 10 + i,
      until: end,
      rows: [["Cup", 9700, frames[i]]],
    });
    states.push(state);
  }
  const list = [
    ["price", "단가 즉시"],
    ["totalJSON", "총액 상한"],
    ["belowJSON", "1원 아래"],
    ["pairedJSON", "둘 다 적용"],
  ];
  const result = [];
  try {
    for (const budget of [9999, 10000]) {
      for (const [mode, label] of list) {
        const opt = R.spec(mode, 500);
        const dir = temp.allocate(),
          config = { ...policy(R.method(mode, 500), "Cup", start - 10, end), budget, checks: 1 };
        let checks = 0,
          notice = null;
        async function host(type, data) {
          if (type === "quote") {
            assert.equal(++checks, 1);
            const f = frames[data.rev - 1];
            return { row: ["Cup", 9700, 9700 + f, f], at: Date.now() };
          }
          assert.equal(notice, null);
          notice = data.total;
          return true;
        }
        const docs = states.map((s) => R.pack(s, opt));
        await restart(dir, config, docs[0], true, host);
        await restart(dir, config, docs[2], false, host);
        assert.equal((await restart(dir, config, docs[2], false, host)).events.length, 0);
        const success =
          mode === "pairedJSON" ||
          (mode === "totalJSON" && budget === 10000) ||
          mode === "belowJSON";
        assert.equal(notice, success ? 9999 : null);
        result.push({ budget, mode, label, checks, notice });
      }
    }
    return result;
  } finally {
    temp.close();
  }
}
module.exports = { demo };
if (require.main === module) {
  if (process.argv.length !== 2) {
    console.error("node tools/rung_demo.cjs");
    process.exitCode = 1;
  } else
    demo()
      .then((rows) => {
        console.log("기기당 첫 카트 한 번 · 2회차 누락 · 3회차 두 번 수신 · 모의 자료");
        console.log("단가 9,700원 · 배송료 301 → 300 → 299원");
        for (const r of rows)
          console.log(
            r.budget.toLocaleString("ko-KR") +
              "원 한도 · " +
              r.label +
              " · 조회 " +
              r.checks +
              "회 · " +
              (r.notice === null
                ? "표시 없음"
                : r.notice.toLocaleString("ko-KR") + "원 한 번 보고"),
          );
        console.log("중복 0회 · 두 지점을 함께 쓰면 정배수 총액이 드러납니다.");
      })
      .catch((e) => {
        console.error(e);
        process.exitCode = 1;
      });
}
