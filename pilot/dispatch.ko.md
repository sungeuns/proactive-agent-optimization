# 공지 한 장으로 여러 관심 상품 확인하기

Node.js 24.19에서 시험했습니다. 압축을 푼 폴더에서 아래 명령을 실행하세요. 패키지 설치와 계정이 필요 없습니다. 어떤 명령도 외부에 공지를 게시하거나 실제 주문을 넣지 않습니다.

~~~sh
node tools/dispatch_demo.cjs
~~~

모의 관심 등록 6개 중 한 건이 철회되고 기기가 두 번째 공지를 놓칩니다. 세 번째 공지에서 단품 총액을 확인합니다. 저장할 때마다 가상 시계가 0.4초씩 흐르는 예입니다. 2.2초가 남으면 등록 순서로는 9,999원만, 배송 포함 상한이 예산 안인 상품부터 확인하면 9,999원과 12,000원을 안내합니다. 6초면 두 방식 모두 같은 금액을 안내합니다. 이 시간은 기기 성능 측정값이 아닙니다.

## 판매자와 에이전트를 연결하는 첫 실습

셸에서 다음 두 줄을 한 번에 실행하면 합성 관측 기록이 판매자의 상품 공지로 바뀌고 에이전트의 재생 도구로 넘어갑니다.

~~~sh
node tools/rung_publish.cjs --allow-local special shop event 1800000000000 1800000060000 examples/dispatch/observations.json 500 --accept-inference |
  node tools/dispatch_demo.cjs profile --allow-local 128 10000
~~~

실습 파일에는 승인한 지역의 단품 4개가 있습니다. 마지막 회차는 단가와 배송비를 합쳐 500원 단위로 올린 값이 10,000원, 12,000원, 10,500원, 품절입니다. 에이전트가 예산 1만 원으로 128건을 순환 배정하면 32건이 확인 후보입니다. 첫 상품의 실제 총액은 9,999원입니다. **상한을 결제 금액으로 표시하지 마세요.** 한도를 9,999원으로 바꾸면 보수적으로 판단해 이 상품도 놓치고 후보는 0건이 됩니다. 10,500원에서는 64건입니다.

판매자 도구의 `--help`가 언급하는 `patrol_capture.cjs`는 전체 프로젝트에서 시험 매장을 읽는 선택 도구입니다. 소형 ZIP만으로는 동봉한 `examples/dispatch/observations.json`처럼 미리 얻은 자료를 사용하세요. 입력은 공백 없는 JSON의 `["patrol-1",회차들]`입니다. 2~288회차, 매번 같은 순서로 1~100개 상품을 담습니다. 각 회차는 `[시작,종료,상품들]`이며 첫 시작 0부터 밀리초로 적습니다. 다음 시작은 직전 종료보다 늦어야 합니다. 상품은 `[단가,예외 지역 배송비,기본 지역 배송비]` 또는 품절이면 `null`입니다. 도구는 마지막 회차의 공지만 출력합니다.

판매자 쪽 경고는 표준 오류에만 나옵니다. 단가·상한·과거 자료를 조합하면 배송료가 드러날 수 있습니다. 이 실습의 승인 옵션과 시각은 예시입니다. 실제 자료는 공개를 승인한 범위와 원래 조회 시작·만료 시각을 확인한 경우에만 사용하세요. 등록 예산이나 고객 주소는 공개 파일에 넣지 마세요.

이미 가지고 있는 총액 상한 JSON 한 장으로도 시험할 수 있습니다. 아래는 같은 예시 공지입니다.

~~~sh
node tools/dispatch_demo.cjs profile --allow-local 128 10000 < examples/dispatch/offer.json
~~~

- 출처가 확인된 `rung-1`의 기본 `T` JSON으로 40만 바이트 이내입니다. 숫자 두 개는 가상 등록 수 1~2,000과 한도입니다. 통화별 최소 단위인 원 또는 미국 센트를 사용합니다. 실제 사용자 한도나 인증 정보는 인수로 입력하지 마세요.
- 공지 날짜에 맞춰 로컬로 재생합니다. 담긴 상품에 가상 등록을 앞에서부터 순환 배정합니다. 조회 후보에는 금액 없는 응답을 넣습니다. 공지 검사와 판단, 메모리 저장을 비교하고 카트 비용, 디스크, 사용자의 실제 알림 도달은 측정하지 않습니다.
- 두 방식 모두 전체를 공동 처리합니다. 등록 순서가 더 빠를 수 있습니다. 우선 처리 방식은 순위를 계산하려고 공지를 한 번 더 검증합니다. 목적은 마감 전의 첫 표시를 앞당기는 것입니다.

## 기존 호스트에서 사용하는 방법

같은 판매자·행사·통화·배송 구역에 대해 인증된 원문 하나를 사용합니다. `tools/stamp_agent.cjs`는 호스트의 요청에만 반응하며 구독을 만들거나 주기적으로 동작하지 않습니다. 갱신 수신과 현재 동의의 확인은 호스트가 맡습니다.

~~~js
const { dispatch } = require("./tools/stamp_agent.cjs")
const { readyFirst } = require("./tools/dispatch_first.cjs")

async function receive(text, grants, priority = false, clock = Date.now) {
  const entries = grants.map(g => ({
    config: g.config,
    clock,
    saved: g.lastCheckpoint,
    signal: g.signal,
    save: (value, stop) => g.commit(value, stop),
    async quote(request, stop) {
      const reply = await g.freshCart(request, stop)
      return { forRequest: request, row: reply.row, observedAt: reply.at }
    },
    report: (notice, stop) => g.showIfStillApproved(notice, stop),
  }))
  return (priority ? readyFirst : dispatch)({ text, entries, parallel: 4 })
}
~~~

`grants`는 이미 승인한 로컬 등록입니다. 다음은 예시 파일의 첫 상품에 해당하는 `config`입니다.

~~~json
{"approved":true,"localId":"watch1","market":["shop","event","KRW","special"],"item":"P1","budget":10000,"method":"rung-1/totalJSON/500","checks":1,"registered":1799999999999,"until":1800000060000,"maxAge":30000,"feeAge":30000,"reserve":80}
~~~

**동봉 파일에 한해 실습 시계를 사용하세요.** 위 설정과 함수는 예시 시각에만 맞습니다. 실제 시계와 달라서 `failed` 또는 `late`가 나올 수 있습니다. 아래 코드를 예시 함수와 같은 파일에 넣고 앞의 JSON을 `config`로 선언합니다. 받은 공지의 시각을 현재 시각으로 간주하지 마세요. 운영 환경에서는 네 번째 인수를 생략하고 신뢰하는 현재 시각과 실제 등록을 사용합니다.

~~~js
const text = require("node:fs").readFileSync("examples/dispatch/offer.json", "utf8")
const exampleTime = () => 1800000008010
const trainee = {
  config, signal: new AbortController().signal,
  commit(value) { this.lastCheckpoint = value },
  freshCart() { return { row: ["P1", 9700, 9999, 299], at: exampleTime() } },
  showIfStillApproved(n, stop) {
    if (!stop.aborted && this.config.approved && exampleTime() < n.before)
      console.log(n.total)
  },
}
async function replay() {
  console.log(await receive(text, [trainee], true, exampleTime))
  console.log(await receive(text, [trainee], true, exampleTime))
}
replay().catch(console.error)
~~~

이 예제의 메모리 저장은 실습에서만 사용합니다. 출력은 차례로 `9999`, `[ 'reported' ]`, `[ 'closed' ]`입니다.

- `registered`는 실제 동의 시각, `until`은 등록 종료 시각입니다. 단위는 Unix 밀리초입니다. 등록 길이는 최대 24시간입니다. `maxAge`는 판매자 관측의 수명, `reserve`는 확인에 필요한 최소 여유입니다. `feeAge`는 기존 배송비 기록이 있는 방식과 공통인 설정입니다. 한 번만 조회하는 이 예시에서는 예전 배송비를 사용하지 않습니다.
- `lastCheckpoint`는 처음에는 `undefined`, 다음에는 해당 등록의 마지막 저장값 전체입니다. 등록별 저장소를 분리하세요. 한 등록에는 작성자 하나만 두며 같은 등록을 중첩 호출하지 마세요. 조회 직전 사용 횟수와 확인 직후 결과를 각각 안전하게 기록한 뒤 반환하세요. 완료 저장과 실제 화면 표시 사이에 중단되면 알림이 누락될 수 있습니다.
- 등록별 `AbortSignal`을 넣고 승인 철회 시 즉시 취소하세요. 이미 시작한 처리의 설정 객체를 고치는 것만으로 취소되지 않습니다. 카트와 화면 처리기는 취소, 최신 승인, 기한, 동일 상품과 배송 조건을 다시 확인해야 합니다. 조회 콜백이 취소를 무시하면 작업이 계속될 수 있습니다.
- 새 카트는 한 상품의 `[상품 별칭, 단가, 총액, 배송비]`와 관측 시각을 제공합니다. 품절은 별칭 뒤의 세 금액을 모두 `null`로 둡니다. 주문과 결제는 없습니다. 실제 금액이 공개 범위와 일치할 때만 현재 기한 안에 표시하고 종료 전에 지우세요. 재고 확보나 장바구니 상태를 다른 등록과 공유하지 마세요.
- 한 번에 1~2,000건, 동시 처리 1~32개입니다. 16개를 동시에 실행하면 실제 카트 요청도 최대 16개가 될 수 있습니다. 매장 허용량을 기준으로 제한하세요. 서로 다른 조건이나 손상된 초기 기록은 그룹 시작 전에 거절합니다. 실행 도중의 실패는 해당 등록만 `failed`, 취소는 `aborted`입니다. 응답 순서는 입력 순서입니다. `reported`는 콜백 반환이며 실제 화면이나 열람 성공의 증거가 아닙니다.
- `readyFirst`는 기본 총액 상한 HTML 또는 JSON에서만 사용합니다. 합계가 예산 안인 후보를 먼저 처리하고 같은 그룹은 입력 순서를 유지합니다. 선착순, 희소 재고, 순서 보장이 필요한 환경에서는 사용하지 마세요. 일반 처리에는 `dispatch`가 충분합니다.
- 직접 스케줄러를 운영한다면 `prepare(text, method)`의 반환값을 같은 프로세스의 `watch(config, saved).accept({offer, save, quote, report, signal})`에 전달할 수 있습니다. 준비한 객체는 저장하거나 다른 프로세스로 복사할 수 없습니다. 원문과 함께 넘기지 마세요.

## 보류 저장 실험

`tools/dispatch_holds.cjs`의 `newHolds(db)`는 단독 작성자와 새 실습 DB의 `states(k TEXT PRIMARY KEY, record TEXT NOT NULL)`를 가정합니다. 등록별 첫 보류 상태에만 `await queue(key, snapshot, signal)`을 사용합니다. 같은 차례의 최대 32건을 SQLite 트랜잭션 하나로 저장합니다. 트랜잭션을 시작하기 직전에 각 등록의 취소 신호를 확인합니다. 같은 키가 이미 있으면 묶음이 실패합니다. 이전 기록이 있거나 카트를 확인하는 경우 별도의 개별 저장을 사용하세요. 예외 발생 시 마지막 커밋 상태부터 확인하고 자동으로 재조회하지 마세요.

~~~sh
node tests/dispatch.test.cjs
node tests/dispatch-demo.test.cjs
~~~

이 실습에는 외부 매장 인증, 개인 정보 저장소 구성, 백그라운드 수신 서비스 또는 운영체제 알림 채널이 포함되어 있지 않습니다.
