# 여러 상품을 함께 보고 실패한 카트만 다시 확인하기

한 기기에서 같은 매장의 상품을 한 연결로 감시하는 로컬 실험입니다. 상품가와 배송 포함 총액이 모두 한도 안에 들면 새 비회원 단품 카트를 확인합니다. 주문이나 결제 기능은 없습니다.

[오프라인 비교 화면](../docs/refill.ko.html)에서 기기의 접속 일정, 상품별 확인 실패와 연결 비용을 비교할 수 있습니다.

같은 시점의 여러 상품을 하나의 카트 확인 요청으로 보내려면 [단품을 묶어서 확인하기](tray.ko.md)를 참고하세요.

## 매장 계정 없이 실행하기

Node.js 24에서 키트 최상위 폴더를 열고 다음 중 한 줄을 실행하세요. 추가 패키지는 필요 없습니다. [데모](../tools/refill_demo.cjs)는 세 조건별로 이 기기의 임시 포트를 열고 기록된 카트 응답을 재생한 뒤 종료합니다. 두 번째 명령은 개발자용 JSON을 출력합니다.

~~~sh
node tools/refill_demo.cjs --allow-local
node tools/refill_demo.cjs --allow-local --json
~~~

첫 회차에 A0 응답을 누락하고 A2 응답을 원래 요청과 다르게 연결합니다. A1과 A3는 정상이고 A4는 한도를 넘습니다. 다음 회차에도 같은 할인이 유효합니다.

| 상품별 조회 한도와 복구 방식 | 연결 개설 | 카트 확인 | 확인된 후보 |
|---|---:|---:|---|
| 1회 | 1회 | 4회 | A1, A3 |
| 2회, 필요할 때 재접속 | 2회 | 6회 | A1, A3, 이후 A0, A2 |
| 2회, 같은 연결에서 한 번 반복 | 1회 | 6회 | A1, A3, 이후 A0, A2 |

후보 수는 수신기가 보고한 건수입니다. JSON 바이트는 공지 본문만 셉니다. 실제 알림 도달률이나 전체 통신 비용은 이 데모로 알 수 없습니다.

## 판매자가 준비할 일

1. [시험 매장 등록과 서버 실행](rejoin.ko.md)에 따라 국내 원화 비회원 단품을 새 전용 폴더에 `--rejoin --approve`로 등록하세요. `rejoin_serve.cjs`를 시작하고 관측 간격마다 `meter_watch.cjs poll`을 실행하세요. 두 번째 확인에는 새 매장 관측이 필요합니다.
2. 개발자에게 승인한 포트, 매장·등록판 코드, 0회차의 등록 시각·상품별 SKU와 상품가, 발행 설정 `depth`를 신뢰할 수 있는 경로로 전달하세요. 등록 시각은 **0회차** `status`의 `validUntil`에서 조회 간격을 밀리초로 환산해 뺀 값입니다. 매장 등록 승인과 개인별 알림 동의는 따로 관리합니다.
3. 공개 상품 목록은 같은 기기의 다른 사용자도 읽을 수 있습니다. 서버 인증이 없는 실험이므로 신뢰하는 단일 기기에서만 실행하고 포트 전달·외부 공개·환경 프록시를 피하세요.

## 개발자가 연결할 일

[그룹 수신기](../tools/refill_agent.cjs)는 `recovery: "reopen"`이 기본입니다. `/offers`를 구독하고 확인 실패 후 남은 한도가 있으면 이전 관측 만료 시 한 번 다시 연결합니다. 실패 시점이 재접속 시각에 드러날 수 있습니다. `"repeat"`는 `/twice`에서 판매자가 다음 관측에도 할인 중인 상품을 한 번 더 보냅니다. 실패가 없어도 반복 공지가 생길 수 있습니다. 첫 공지가 늦어 반복 공지에서 처음 카트를 확인했다가 실패하면 남은 기회를 위해 다시 연결합니다. 개인 한도와 관심 목록은 기기에서 대조하며 별도 카트 요청은 매장에 상품을 드러낼 수 있습니다.

아래는 앱에 넣는 예입니다. 앱이 승인 목록과 비공개 저장소, 취소 신호, 새 카트 조회와 표시 함수를 제공합니다. `readCart`는 확인한 매장 범위와 실제 영수증을 반환하며 금액은 정수 원입니다.

~~~js
const { run } = require("./tools/refill_agent.cjs");

function monitor({ port, grants, saved, signal, readCart, save, show }) {
  return run({
    port, grants, saved, signal, save, recovery: "reopen",
    concurrency: 1, retries: 2, timeoutMs: 900000,
    async quote(task, cancel) {
      cancel.throwIfAborted();
      const c = await readCart(task, cancel);
      cancel.throwIfAborted();
      if (!c || c.status !== "ready" || c.count !== 1 || c.currency !== "KRW" ||
          !Number.isSafeInteger(c.total) || !Number.isSafeInteger(c.shipping) ||
          c.tax !== 0 || c.discount !== 0 || c.coupon_applied !== false) return null;
      return {
        ...c.scope, item: c.sku, step: task.step, forTask: task,
        quantity: c.count, observedAt: c.observedAt, available: true,
        price: String(c.total - c.shipping), extra: String(c.shipping),
        total: String(c.total)
      };
    },
    async report(task, cancel) {
      cancel.throwIfAborted();
      if (Date.now() < task.before) await show(task, cancel);
    }
  });
}
~~~

- **등록**은 [데모의 `grants` 예시](../tools/refill_demo.cjs)를 참고하세요. 같은 매장·등록판·등록 시각·깊이로 1~100개를 묶습니다. 각 `item`과 `localId`는 고유해야 합니다. 사용자가 직접 승인한 상품만 `approved: true`로 설정합니다. 원화 한도는 정수 문자열이며 시각·기간은 밀리초입니다. `maxChecks`는 상품별 총 1회 또는 2회입니다. `retries`는 연결 끊김에 대한 재시도 횟수입니다.
- **확인**은 승인된 상품 1개의 새 카트에서 수량·재고·가격·배송비와 확인 시각을 읽습니다. 응답을 원래 작업 객체에만 연결하세요. 일시적 실패는 `null`을 반환합니다. 콜백 예외는 실행을 끝낼 수 있습니다. 후보는 `report`로만 전달합니다.
- **저장**은 조회 전 횟수를 차감하고 성공 시 보고 전에 완료 상태를 남깁니다. `save(checkpoint, signal)`는 전용 저장소에 안전하게 쓰기를 마친 뒤 반환하세요. 한 번에 한 실행만 허용하고 재시작 시 같은 순서·설정의 승인 목록과 최신 `saved`를 복원하세요. 중단되면 이미 차감한 기회나 보고가 유실될 수 있고 과거 상태를 복원하면 중복될 수 있습니다.
- **중지**할 때는 판매자의 예약 실행을 해제하고 `meter_watch.cjs stop`을 실행하세요. 개인 동의 철회 시 앱에서 등록을 비활성화하고 신호를 만든 `controller.abort()`를 호출하세요. 각 콜백도 진행 중인 작업을 취소하고 표시 직전에 동의와 기한을 다시 확인해야 합니다.
