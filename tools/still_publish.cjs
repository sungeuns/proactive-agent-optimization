"use strict";
// A single, approved, local replay. Keep both regions' full fee histories private.
const { replay } = require("./stamp_publish.cjs");
const Still = require("./still.cjs");

const warning =
  "역산 주의 · 단가, 총액 상한과 변경 판으로 배송료나 품절·가격 변경 시점을 추정할 수 있습니다.";
const help = `오프라인 재생 전용 · 마지막 관측 한 판만 표준 출력으로 보냅니다.
node tools/still_publish.cjs --allow-local special|default STORE EDITION START_MS UNTIL_MS FILE 1|2|all --accept-inference [--html]

FILE은 순서를 확인한 비회원 단품 가명 기록(patrol-1) 한 개입니다.
--allow-local은 이 자료와 한 구역의 로컬 재생을 승인합니다. 매장 접속·게시·알림은 없습니다.
STORE와 EDITION은 공개 가능한 별칭입니다. 대상·순서·구역·기간·묶음 변경 시 새 EDITION을 쓰세요.
START_MS는 첫 관측 시작, UNTIL_MS는 마지막 관측 종료보다 늦은 만료 시각입니다.
Unix 밀리초 단위이며 전체 기간은 24시간 이내입니다. 현재 시각으로 갱신하지 않습니다.
1은 상품별, 2는 앞에서 두 개씩, all은 전체 목록으로 마지막 변경 판을 계산합니다.
단가·적용 배송비·판매 가능 여부 중 하나라도 바뀌면 해당 묶음의 번호가 갱신됩니다.
출력은 원화 단가와 배송 포함 총액의 500원 단위 상한을 담은 JSON입니다. --html은 HTML입니다.
${warning}
--accept-inference는 역산 위험에 대한 동의입니다. 누락된 변경이나 현재 견적의 유효성은 확인할 수 없습니다.`;

function check(ok) {
  if (!ok) throw Error("재생 승인, 관측 범위와 변경 판을 확인하세요.");
}

function publish(args) {
  const format = args.length === 10 && args[9] === "--html" ? "html" : "json";
  check(
    args.length === (format === "html" ? 10 : 9) &&
      ["1", "2", "all"].includes(args[7]) &&
      args[8] === "--accept-inference",
  );
  const { state, frames, market, at, until } = replay(args.slice(0, 7));
  const last = frames.at(-1);
  const size = args[7] === "all" ? last.length : Number(args[7]);
  const text = Still.publish(state, size, format);

  // Independently find the start of each group's trailing run of equal raw
  // quotes. Comparing only the endpoints or the public ceilings misses edits.
  const changed = [];
  for (let i = 0; i < last.length; i += size) {
    const group = (frame) => JSON.stringify(frame.slice(i, i + size));
    const current = group(last);
    let rev = frames.length;
    while (rev > 1 && group(frames[rev - 2]) === current) rev--;
    changed.push(rev);
  }
  const items = last.map((pair, i) => {
    const sku = "P" + (i + 1);
    if (pair === null) return [sku, null, null];
    const [price, fee] = pair;
    return [sku, price, Math.ceil((price + fee) / 500) * 500];
  });
  const expected = ["still-1", market, frames.length, at, until, size, items, changed];
  check(JSON.stringify(Still.decode(text, format)) === JSON.stringify(expected));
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
      "재생 보류 · 승인, 입력 파일과 관측 범위를 확인하세요. 사용법은 --help로 확인하세요.",
    );
    process.exitCode = 1;
  }
}
