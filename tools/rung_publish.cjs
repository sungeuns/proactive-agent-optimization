"use strict";
// Render a complete local replay only. No upload or customer interaction.
const { replay } = require("./stamp_publish.cjs");
const Rung = require("./rung.js");
const warning =
  "역산 주의 · 단가와 총액 상한, 반복 기록에서 배송비 범위나 정확한 요금을 알아낼 수 있습니다.";
const help = `오프라인 재생 전용 · 최신 회차 한 건만 출력합니다.
node tools/rung_publish.cjs --allow-local special|default STORE EDITION START_MS UNTIL_MS FILE 100|500|1000 --accept-inference [--below|--paired] [--html]

FILE은 patrol_capture.cjs watch에서 얻은 신뢰할 수 있는 가명 기록 한 개입니다.
--allow-local은 로컬 재생을 승인합니다. STORE와 EDITION에는 공개 가능한 별칭을 쓰세요.
START_MS는 첫 조회 시작, UNTIL_MS는 마지막 조회 종료보다 늦은 만료 시각입니다.
Unix 밀리초 단위로 입력하며 전체 기간은 24시간 이내입니다. 현재 시각으로 바꾸지 않습니다.
상품은 확인한 배열 순서대로 P1, P2, …입니다. 매장, 순서, 구역, 기간, 올림 단위가 달라지면 새 EDITION을 쓰세요.
원화 단가와 배송 포함 총액을 선택한 단위로 올린 상한을 JSON으로 출력합니다. --html은 HTML을 출력합니다.
기본은 눈금의 배수, --below는 그보다 1원 낮은 지점으로 올립니다.
--paired는 두 지점 중 가까운 상한을 써서 정배수 총액은 그대로 드러납니다.
상한은 구매 금액을 확정하지 않습니다. 표시 전에 새 카트로 실제 금액을 확인하세요.
${warning}
--accept-inference는 이 위험에 대한 명시적 동의입니다. 이 명령은 매장에 접속하거나 결과를 게시하지 않습니다.`;

function check(ok) {
  if (!ok) throw Error("재생 승인, 올림 단위와 역산 위험 동의를 확인하세요.");
}
function publish(args) {
  const html = args.at(-1) === "--html";
  const length = args.length - Number(html);
  const style = length === 10 ? args[9] : "";
  check(
    (length === 9 || (length === 10 && ["--below", "--paired"].includes(style))) &&
      args[8] === "--accept-inference" &&
      ["100", "500", "1000"].includes(args[7]),
  );
  const step = Number(args[7]);
  const name = style ? style.slice(2) + (html ? "" : "JSON") : html ? "totalSafe" : "totalJSON";
  const opt = Rung.spec(name, step);
  const { state, frames, market, at, until } = replay(args.slice(0, 7));
  const text = Rung.pack(state, opt);
  // Verify both the public layout and the upper endpoint independently
  // against the original projection, including exact multiples and stockouts.
  const expected = frames.at(-1).map((pair, j) => {
    const id = "P" + (j + 1);
    if (!pair) return [id, null, null];
    const [price, fee] = pair;
    const total = price + fee;
    const plain = Math.ceil(total / step) * step;
    const shifted = (Math.floor(total / step) + 1) * step - 1;
    const ceiling =
      style === "--paired" ? Math.min(plain, shifted) : style === "--below" ? shifted : plain;
    check(ceiling - step < total && total <= ceiling);
    return [id, price, ceiling];
  });
  const doc = [
    "rung-1",
    style === "--paired" ? "B" : style === "--below" ? "N" : "T",
    market,
    frames.length,
    at,
    until,
    expected,
    step,
  ];
  check(JSON.stringify(Rung.decode(text, opt)) === JSON.stringify(doc));
  return text;
}
module.exports = { publish };
if (require.main === module) {
  const args = process.argv.slice(2);
  try {
    if (args.length === 1 && args[0] === "--help") console.log(help);
    else {
      const text = publish(args);
      console.error(warning);
      process.stdout.write(text);
    }
  } catch {
    console.error(warning);
    console.error(
      "재생 보류 · 입력과 --allow-local, --accept-inference를 확인하세요. 사용법은 --help로 확인하세요.",
    );
    process.exitCode = 1;
  }
}
