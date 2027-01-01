# Node.js 에이전트에서 로컬 할인 확인하기

Node.js 24와 같은 기기에서 운영자가 직접 시작한 [판매자 서버](../tools/rejoin_serve.cjs)를 사용한다. [클라이언트](../tools/rejoin_agent.cjs)는 한 번에 한 등록 상품을 관찰한다. 로그인 정보, 관심 상품과 개인 한도를 서버에 보내지 않는다. 상품과 금액이 두 한도에 맞으면 호스트가 제공한 장바구니 확인 함수를 부른다. 확인이 끝나고 닫힌 상태를 저장한 뒤에만 결과를 한 번 반환한다.

같은 기기에서 여러 상품을 구독하고 실패한 카트를 한 번 더 확인하려면 [묶어서 확인하기](refill.ko.md)를 참고하세요.

## 로컬 모의 매장으로 실행

프로젝트 또는 키트 최상위 폴더에서 아래 명령을 실행한다. 임시 포트를 열고 같은 기기에서만 접속한다. 예제의 승인과 장바구니 응답은 모의 자료다. 외부 요청과 결제를 하지 않으며 프로세스가 끝나면 예제의 메모리 저장값도 사라진다.

```sh
node <<'NODE'
const { feed, serve } = require("./tools/rejoin_serve.cjs");
const { run } = require("./tools/rejoin_agent.cjs");

async function demo() {
  const source = feed();
  const server = await serve({ source, port: 0, approved: true });
  const controller = new AbortController();
  try {
    const now = Date.now();
    const scope = { store: "shop", country: "KR", currency: "KRW", edition: "winter" };
    const config = {
      scope, format: "meter-1", approved: true, registeredStep: 0,
      registeredAt: now - 10000, item: "B0", localId: "demo",
      price: "110000", unitLimit: "97000", ceiling: "100000",
      depth: 2, reserve: 100, maxAge: 5000, until: now + 20000
    };
    source.publish({
      scope, step: 3, depth: 2, observedAt: now, validUntil: now + 5000,
      rows: [["B0", "97000", "100000"]]
    });
    let saved;
    const options = {
      config, port: Number(new URL(server.url).port),
      signal: controller.signal, timeoutMs: 5000, retries: 1,
      async save(checkpoint, signal) {
        signal.throwIfAborted();
        saved = structuredClone(checkpoint);
      },
      async quote(task, signal) {
        signal.throwIfAborted();
        // 미리 정한 단품 장바구니 영수증
        return {
          ...scope, forTask: task, step: task.step, item: "B0",
          quantity: 1, price: "97000", extra: "3000", total: "100000",
          available: true, observedAt: Date.now()
        };
      }
    };
    const task = await run(options);
    if (task && Date.now() < task.before) console.log(task.item, task.total);
    console.log(await run({ ...options, saved }));
  } finally {
    controller.abort();
    await server.close();
  }
}
demo().catch(error => { console.error(error); process.exitCode = 1; });
NODE
```

처음에는 `B0 100000`, 같은 저장값을 넣은 두 번째 실행에서는 `null`이 출력된다.

## 호스트가 담당할 일

- **동의와 등록**은 사용자별로 관리한다. `approved: true`는 사용자가 해당 상품, 발행판, 한도와 기한을 직접 승인했을 때만 준다. 매장의 등록 상품가와 등록 시각, 발행판, 깊이도 먼저 확인한다. 원화 금액은 정수 문자열이고 시각은 유닉스 밀리초다. `reserve`는 확인을 시작할 때 남겨야 하는 시간이고 `maxAge`는 관측 후 사용할 수 있는 최대 시간이다.
- **접속**에는 숫자 포트 1024~65535와 호출자가 소유한 `AbortSignal`이 필요하다. 주소는 `http://127.0.0.1:포트/offers`로 고정되며 리디렉션은 거부한다. 서버의 열림·유지·종료 프레임과 한 줄짜리 `meter-1` 자료만 읽는다. 끊기면 1초 뒤 다시 접속한다. 추가 접속 횟수 `retries`는 기본 2회로 0~5회 중 설정한다. `timeoutMs`는 기본 60초, 최대 하루다. 재시도와 호스트 대기를 포함해 이 시간과 등록 기한 중 먼저 오는 시각까지 실행한다. 중단할 때는 `controller.abort()`를 호출한다.
- **현재 장바구니**는 `quote(task, signal)`에서 별도로 확인한다. 실사용에서는 매장 발행 금액을 그대로 답으로 복사하지 않는다. 단품의 현재 상품가, 부가 금액, 총액, 수량, 재고와 확인 시각을 얻고 예제처럼 같은 작업 객체를 `forTask`에 연결한다. 기한 안에 [검사기](../tools/frontier_agent.cjs)를 통과한 작업만 반환한다. 화면에 보이기 직전에도 `task.before`와 취소 여부를 확인한다.
- **저장**에는 사용자별 전용 저장소를 쓰고 동시에 한 실행만 허용한다. 새 회차를 처리하면 장바구니 확인 전에 `save(checkpoint, signal)`을 호출한다. 수락하거나 서버가 종료하면 닫힌 상태도 저장한다. 쓰기가 안전하게 완료된 뒤에만 반환하고, 재실행할 때 같은 등록 설정과 최신 저장값을 `saved`로 넘긴다. 저장값을 잃거나 이전 버전으로 되돌리면 중복될 수 있다.
- **실패** 시 취소·시간 초과·연결 한도 초과·형식 위반·콜백 예외는 호출자에게 전달된다. 종료 신호, 이미 닫힌 등록 또는 시작 전 만료는 `null`을 반환한다. 저장 도중 표시 기한이 지나도 `null`이 될 수 있다. 호스트 함수는 신호를 확인하고 진행 중인 작업도 직접 중단해야 한다. 클라이언트가 기다리기를 끝내도 이미 시작된 쓰기나 요청을 되돌릴 수 없다.

## 신뢰 범위와 유실

운영자가 관리하는 단일 기기와 기본 Node.js 네트워크 환경을 전제한다. 환경 프록시 사용 설정은 거부한다. 별도 프록시, 교체한 전역 네트워크 처리기와 신뢰할 수 없는 로컬 프로세스가 있는 환경에서는 사용하지 않는다. 로컬 포트와 저장값의 지문만으로 서버나 사용자의 신원이 증명되지 않는다. 다른 로컬 계정도 공개 상품 목록에 접근할 수 있다.

재접속하면 현재 유효한 할인 자료부터 다시 받는다. 지난 회차나 이미 만료된 행은 재생하지 않는다. **수신 상태를 저장하고 카트 확인이 실패하거나 중단되면 같은 회차를 다시 확인하지 않는다.** 다음 회차에 가격이 그대로라면 매장도 새 신호를 보내지 않을 수 있다. 닫힘 저장과 호스트의 알림 표시는 따로 이루어져 그 사이 장애가 나면 알림이 표시되지 않을 수 있다. 처리 중에는 다음 서버 이벤트를 순서대로 기다리므로 종료 신호의 확인이 늦어질 수 있다. 즉시 동의 철회가 필요하면 호스트도 직접 취소하고 저장된 등록을 비활성화한다.
