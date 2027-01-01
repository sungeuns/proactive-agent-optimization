# 카트를 한 번만 확인할 수 있다면

[한 번 확인](../docs/patrol.ko.html#rung)에서 한도를 10,000원과 9,999원으로 바꿔 보세요. 판매자는 배송 포함 총액을 정해진 단위로 올려 공개합니다. 에이전트는 그 상한이 개인 한도 안에 들어올 때 한 번만 카트를 확인합니다. **사용자에게 보여 주는 금액은 새 카트에서 확인한 실제 총액입니다.**

자체 자료는 **내 파일**에서 열고 **한 번만 확인할 때** 섹션에서 비교합니다. **한 번 확인 JSON 저장**은 비교 결과를 보관하는 기능입니다. 판매자 공지 생성은 아래 명령을 사용하세요.

## 재시작 실습

ZIP을 풀고 최상위 폴더에서 Node.js 24로 실행합니다. 인터넷과 매장 계정 없이 모의 카트를 사용합니다.

~~~sh
node tools/rung_demo.cjs
~~~

단가는 9,700원, 배송비는 301 → 300 → 299원입니다. 첫 수신에 단가만 보고 조회하면 10,001원으로 기회를 소진합니다. 기기는 두 번째 회차를 놓치고 재시작해 세 번째 공지를 두 번 받습니다. 500원 단위 기본 상한은 10,000원이므로 한도가 10,000원이면 9,999원을 한 번 보고하고 한도가 9,999원이면 조회하지 않습니다. **1원 아래**와 **둘 다 적용**은 이 예시에서 두 한도 모두 9,999원을 한 번씩 보고합니다. 중복 보고는 없습니다.

## 판매자용 최신 공지 만들기

[기록 만들기](patrol.ko.md)의 WooCommerce `watch` 기록 한 개를 사용합니다. 아래의 매장·행사 별칭, 첫 조회 시작 시각, 만료 시각과 파일명은 예시입니다. 시각은 Unix 밀리초이며 만료는 마지막 조회 종료보다 늦고 첫 조회 시작부터 24시간 이내여야 합니다. 시작 시각을 모르면 현재 시각으로 대신하지 마세요.

~~~sh
node tools/rung_publish.cjs --help
node tools/rung_publish.cjs --allow-local special shop winter 1800000000000 1800003600000 observations.json 500 --accept-inference
~~~

`special`은 예외 지역, `default`는 기본 지역입니다. 상품은 승인한 배열 순서대로 `P1`, `P2` 등으로 표시합니다. 단위는 100·500·1,000원 중 선택합니다. `--accept-inference` 뒤에 아래 옵션 중 하나를 붙이고 HTML이면 마지막에 `--html`을 추가합니다. 표준 출력에는 최신 공지 한 건, 표준 오류에는 역산 위험 경고가 나옵니다. 로컬 재생만 수행하며 외부에 게시하지 않습니다.

| 옵션 | 실제 총액 9,999원 / 10,000원일 때 500원 단위 상한 | JSON 방식 | HTML 방식 |
| --- | --- | --- | --- |
| 기본 | 10,000 / 10,000 | `totalJSON` | `totalSafe` |
| `--below` | 9,999 / 10,499 | `belowJSON` | `below` |
| `--paired` | 9,999 / 10,000 | `pairedJSON` | `paired` |

기본은 단위의 배수, `--below`는 배수보다 1원 낮은 지점까지 올립니다. `--paired`는 두 상한 중 작은 값을 씁니다. **이때 상한이 배수이면 실제 총액과 배송비가 드러납니다.** 예컨대 단가 9,700원과 상한 10,000원으로 배송비 300원을 알 수 있습니다. 한 방식만 써도 단가와 상한이 같으면 무료배송임을 알 수 있고, 반복 기록이나 여러 방식을 결합하면 추론 범위가 좁아집니다. 이 위험을 검토한 경우에만 `--accept-inference`를 사용하세요.

도입 전 같은 기록에서 목표 한도와 그 전후 1원, 중간 수신 누락을 함께 시험하세요. 처음 한도 안에 들어온 뒤 다시 벗어나기 전까지 제때 확인한 수와 너무 일찍 조회를 소진한 수를 비교합니다. 배수 한도에는 기본, 배수 직전 한도에는 `--below`가 맞습니다. 예를 들어 정확히 1만 원에 끝나는 행사라면 `--below`의 10,499원 상한은 1만 원 한도에서 기회를 놓칩니다. 두 한도가 모두 중요하고 정확한 요금 노출을 허용할 때만 `--paired`를 고려하세요. 상품 순서·구역·기간·단위·방식을 바꾸면 새 행사 별칭을 사용하세요.

## 에이전트에서 연결하기

다음은 기본 JSON과 첫 상품을 처리하는 예시입니다. 호출 앱이 동의받은 등록 정보 `reg`, 출처를 확인한 최신 공지 원문 `text`, 비공개 저장소와 카트·표시 함수를 제공합니다.

~~~js
const Rung = require("./tools/rung.js")
const { watch } = require("./tools/stamp_agent.cjs")

async function receive({ reg, text, saved, save, cart, report, signal }) {
  const config = {
    approved: reg.approved, localId: reg.localId,
    market: ["shop", "winter", "KRW", "special"], item: "P1",
    method: Rung.method("totalJSON", 500), checks: 1, budget: reg.budget,
    registered: reg.registered, until: reg.until,
    maxAge: 30000, feeAge: 30000, reserve: 80
  }
  return watch(config, saved).accept({
    text, save, report, signal,
    async quote(request, stop) {
      const { row, observedAt } = await cart(request, stop)
      return { forRequest: request, row, observedAt }
    }
  })
}
~~~

- `reg`에는 고정된 등록 번호, 한도와 등록·만료 시각을 둡니다. 등록 이후 관측한 공지만 사용하세요. 예시의 시간 단위는 밀리초입니다. `signal`에는 `AbortSignal`을 전달합니다.
- 처음에는 `saved`를 `undefined`로 두고 이후에는 `save`가 마지막으로 저장한 전체 값을 복원합니다. 같은 등록을 동시에 처리하지 마세요. 조회 직전에 사용 횟수를 저장하므로 실패하거나 예산을 넘겨도 다시 조회하지 않습니다.
- `cart`는 사용자가 허용한 배송지와 상품의 새 단품 견적을 조회하고 `row`에 `[request.item, 단가, 총액, 배송비]`를 정수 원화로, `observedAt`에 실제 확인 시각을 반환합니다. 취소와 `request.before`를 지키고 주문하지 마세요.
- `report`는 표시 직전에 동의와 `notice.before`를 재확인하고 `notice.total`만 금액으로 표시합니다. 완료 저장 후 앱이 중단되면 보고가 누락될 수 있습니다. 로컬 보고 성공만으로 사람이 읽었는지 알 수 없습니다.
