# 배송 포함 단품가를 한 요청으로 확인하기

상품 5개를 따로 살 때의 금액을 한 번에 물어봅니다. **카트는 5개 모두 독립적**입니다. 합산하면 무료배송이 되는 상품도 각 상품 하나만 담았을 때의 배송비로 판단합니다.

## 기록된 카트로 시작하기

Node.js 24에서 키트 최상위 폴더를 열고 한 줄을 실행하세요. 추가 패키지나 매장 계정은 필요 없습니다.

~~~sh
node tools/tray_demo.cjs --allow-local
node tools/tray_demo.cjs --allow-local --json
~~~

첫 명령은 카트 요청 5회와 1회의 전송량을 비교합니다. 두 경우 모두 단품 카트 5개를 확인하고 같은 금액을 출력합니다. 두 번째는 요청별 기록까지 JSON으로 보여줍니다. 임시 포트는 이 기기에서만 열립니다. 주문·결제·외부 알림은 없습니다.

[묶음 크기별 비용](../docs/tray.ko.html)과 [첫 결과가 표시되는 시간](../docs/tray-display.ko.html)을 함께 비교하세요. 묶음이 크면 첫 결과도 해당 묶음의 마지막 카트를 기다립니다.

## 판매자가 확인할 조건

- [매장 등록과 그룹 수신기 설정](refill.ko.md)에 따라 공개 공지 포트와 승인 목록을 준비하세요. 판매자의 조회 허용과 사용자의 관심 상품별 동의가 모두 필요합니다.
- 한국 전역 한 배송 구역, 정액 배송과 최소 금액 이상 무료배송, 원화 정수 가격의 공개 실물 단품만 대상으로 합니다. 회원가·쿠폰·세금·추가 요금·옵션·예약 주문은 제외하세요.
- 매장과 에이전트를 신뢰하는 한 기기에서만 시험하세요. 카트 요청은 같은 Node.js 프로세스의 `127.0.0.1` 임시 포트로만 오갑니다. 포트 공개·전달이나 프록시는 피하세요. 카트 요청에 개인 한도와 계정 정보는 없지만 **함께 조회한 SKU와 시점**은 조회 측에 드러납니다. 요청 본문과 관심 목록을 로그에 남기지 마세요.

## 개발자가 연결할 코드

[카트 연결 모듈](../tools/tray.cjs)을 [그룹 수신기](../tools/refill_agent.cjs)에 넘기는 예입니다. 앱이 같은 매장·등록판의 승인 항목 `grants` 1~100개와 공개 공지 포트 `port`를 제공합니다. 매장 조회와 상품별 동의를 확인한 경우에만 `approved: true`를 넘기세요. 데모 밖에서는 **실제 매장 카트를 읽는 함수** `readGuestCarts`를 직접 연결해야 합니다.

~~~js
const { open } = require("./tools/tray.cjs");
const { run } = require("./tools/refill_agent.cjs");

async function watchGroup({ port, grants, approved, saved, signal, readGuestCarts, save, show }) {
  signal.throwIfAborted();
  const tray = await open({
    scope: grants[0].scope, items: grants.map(g => g.item),
    approved, read: readGuestCarts
  });
  try {
    await run({
      port, grants, saved, signal, save,
      quoteMany: tray.quoteMany, batchSize: 25, firstBatchSize: 5,
      async report(task, cancel) {
        cancel.throwIfAborted();
        if (Date.now() < task.before) await show(task, cancel);
      }
    });
  } finally {
    await tray.close();
  }
}
~~~

같은 관측에서 마감과 여유 시간(`reserve`)이 같은 후보 25개라면 먼저 5개를 확인해 보고한 뒤 나머지 20개를 확인합니다. `batchSize`는 1~100이며 기본값은 25입니다. `firstBatchSize`는 1부터 `batchSize`까지이고 생략하면 둘이 같습니다. 묶음은 순차 처리하며 `quote`와 함께 설정할 수 없습니다.

1. **조회** 시 `readGuestCarts(skus, signal)`은 묶음당 한 번 호출됩니다. 매번 각 SKU를 빈 비회원 카트에 하나씩 담고 별도 세션에서 재고와 실제 금액을 확인하세요. 예를 들어 `["A0","A1"]`에 `[["A0","97000","100000"],["A1",null,null]]`을 반환합니다. 순서와 개수를 유지하고 상품가·배송 포함 총액은 0으로 시작하지 않는 양의 정수 원 문자열로 씁니다. 품절·확인 실패는 그 행의 두 금액을 모두 `null`로 둡니다. 행 누락이나 순서 오류는 묶음 전체를 무효화하며 예외로 실행이 끝날 수 있습니다.
2. **저장** 시 첫 요청 전에 해당 관측의 모든 대상에서 확인 기회를 한 번씩 차감합니다. 아직 보내지 않은 묶음도 포함하며 중단돼도 돌려주지 않습니다. `save(checkpoint, signal)`은 단일 실행 전용 비공개 저장소에 원자적으로 기록한 뒤 반환하세요. 재시작 시 같은 순서·설정과 최신 `saved`를 복원합니다. 남은 기회가 있어야 이후 관측에서 다시 확인할 수 있습니다.
3. **중지** 시 동의를 비활성화하고 앱의 `AbortController`를 취소하세요. 모든 콜백은 취소 신호를 따르고 `show`는 표시 직전 동의와 기한을 다시 확인해야 합니다. 성공 상태를 저장한 뒤 표시하므로 그 사이 종료되면 알림을 놓칠 수 있습니다. 이미 표시한 알림은 회수되지 않습니다.
