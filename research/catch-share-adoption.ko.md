# 판매자가 가격 두 개를 공개할 때 비서는 무엇까지 판단할 수 있을까

2026년 12월 29일 · [가격표 실습](../docs/catch-cross.ko.html) · [판매자와 비서 연동 예제](../pilot/catch-cross.ko.md) · [호주 원자료 분석](catch-cross.ko.md) · [정기 조회 대조](catch-cross-poll.ko.md)

**개인 비서가 오랫동안 자리를 비운 뒤 지금 검토할 만한 가격인지 확인하는 데 먼저 쓴다.** 최근 3시간 최고가와 현재가가 같게 반복돼도 그사이 새로운 인하가 있었을 수 있다. 이미 알린 상품이라면 이전 알림과 같은 기회인지 따로 확인해야 한다.

## 판매자가 먼저 할 일

동일한 상품·옵션·수량·통화·배송 지역에서 공통 총액의 효력 시각과 판매 중단을 기록할 수 있는 상품 하나를 고른다. 최근 180분을 빠짐없이 확인한 경우에만 [별도 JSON 예시](../docs/catch-cross.ko.html#packet)를 만든다. 개인별 할인이나 배송비를 확정할 수 없으면 그 범위를 보류한다. 상품 편집 시각, 캐시 생성 시각, 가격 효력 시각을 구분한다.

| 접점 | 유지할 정보 | 시험할 방법 |
| --- | --- | --- |
| [Google Merchant Center](https://support.google.com/merchants/answer/6324471?hl=en) | `price`와 `sale_price`는 일반 판매가와 실제 할인가다. 판매 기간은 [별도의 일정 필드](https://support.google.com/merchants/answer/6324460?hl=en)로 알린다. | 기존 피드와 결제 가격의 일치를 유지한다. 180분 최고가를 정가·할인율 계산용 기준가로 대입하지 않는다. |
| [Schema.org AggregateOffer](https://schema.org/AggregateOffer) | [`highPrice`](https://schema.org/highPrice)는 여러 판매 제안 중 가장 높은 가격이다. | 한 상품의 시간별 최고가는 별도 응답에 둔다. 기존 상품 구조화 데이터의 가격을 바꾸지 않는다. |
| [WooCommerce Store API](https://developer.woocommerce.com/docs/apis/store-api/resources-endpoints/products/) | 상품별 `prices`와 `currency_minor_unit` 등을 확인한다. 실제 배송비 포함 총액은 별도 검산한다. | 먼저 파일로 비교한다. 효과가 있으면 [상품 응답 확장 방법](https://developer.woocommerce.com/docs/apis/store-api/extending-store-api/available-endpoints-to-extend/)에 따라 `ProductSchema::IDENTIFIER`의 `extensions` 아래 독립된 이름으로 응답을 담는 방안을 시험한다. |

이 표는 연동 제안이다. 각 채널이 이 요약을 자동 수집한다고 가정하지 않는다. 공개 응답에는 상점이 정한 상품 범위와 공통 시각, 구간과 금액을 넣는다. 고객의 한도, 알림 기록, 개인 계정이나 장바구니를 섞지 않는다. 배송비 조건이 바뀌거나 재고가 끊기면 이전 구간과 합산하지 않는다.

## 기존 추적기를 쓰는 비서 개발자

- [changedetection.io의 상품 가격 예제](https://changedetection.io/tutorial/decathlon-sport-how-monitor-prices-decathlon-price-tracker)는 상품의 구조화된 가격 정보를 골라 추적한다. 이 경로를 그대로 두고 별도 판독기를 비교한다. 공개 JSON 전체의 문자열 차이로 알림을 만들면 `through`라는 기준 시각이 바뀐 것만으로 매번 새 기록이 될 수 있다. 반대로 두 금액만 비교해도 아래와 같은 새 인하를 놓친다. 이는 단순 비교 규칙의 한계다. 해당 제품의 실제 오발송을 측정하지 않았다.
- [eBay의 공식 알림 목록](https://developer.ebay.com/develop/api/buy/notification_events)에는 일부 시장의 eBay Partner Network 파트너가 사용할 수 있는 `ITEM_PRICE_REVISION`이 있다. 문서상 호주 등 제외 지역이 있다. [재조회 안내](https://developer.ebay.com/develop/guides/buy/inventory-discovery-and-refresh-guide)는 `COMPACT`로 재고나 항목 수정 여부를 빠르게 점검할 수 있다고 설명한다. 이미 변경 신호와 최신 상태 조회를 쓸 수 있는 상점이라면 둘을 함께 쓰는 경로도 대조에 넣는다. 변경 신호가 손실 없이 도착해 총액 변동을 복원한다면 별도 최고가 요약의 추가 효용이 작을 수 있다. 아래 호주 표본은 eBay 거래와 무관하다.

## 같은 두 가격에서 새 인하와 중복이 갈렸다

[퀸즐랜드 일반 휘발유 공개 기록](https://www.data.qld.gov.au/dataset/fuel-price-reporting-2025)을 다시 분석했다. [기존 표본](catch-cross-plan.ko.md)의 1,603,601개 지점·시각에서 첫 조회 후 15분 또는 60분에 다시 확인했다. **첫 조회 때 이미 한 번 알렸고 한도 밖에 나갔다가 다시 들어오면 다시 알려 달라는 조건**을 가정했다. 두 번째 확인도 여전히 검토 대상인 경우에 한해 마지막 진입 시각을 비교했다. 이번 질문은 기존 결과를 본 뒤 추가했다. 같은 지점·시각이 여러 조건에 겹친다.

| 리터당 인하 폭 | 간격 | 첫 후보 | 두 번 모두 후보 | 같은 진입·두 값 그대로 | 같은 진입·값 변경 | 새 진입·두 값 그대로 | 새 진입·값 변경 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 2센트 | 15분 | 18,998 | 17,041 | 16,910 | 131 | 0 | 0 |
| 2센트 | 60분 | 18,998 | 11,824 | 11,529 | 294 | **1** | 0 |
| 등록가 | 15분 | 2,342 | 2,159 | 2,152 | 7 | 0 | 0 |
| 등록가 | 60분 | 2,342 | 1,503 | 1,471 | 32 | 0 | 0 |

2센트·60분 조건에서 두 값 중 하나라도 달라지면 다시 알리는 규칙은 **같은 진입 294건을 다시 선택하고 유일한 새 진입 1건은 놓친다.** 294건 중 84건은 현재가가 그대로인데 최고가만 달라졌다. 이번에는 가격이 더 내려가도 계속 한도 안에 머물렀다면 같은 진입으로 세었다. 인하 때마다 알리는 서비스라면 판단 기준도 달라진다. 실제 알림·배달·구매는 없었다.

### 공시에서 확인한 사례

지점 61477083, 2025년 현지 시각 UTC+10, 단위는 리터당 호주센트다. 5월 4일 12시에 159.9로 등록하고 한도를 157.9로 정했다. 5월 5일 10시 15분에 155.9로 내려왔다. 12시에 비서가 처음 확인했다. 12시 10분에는 159.9로 오르고 12시 30분에는 155.9로 다시 내렸다. 13시에 다시 본 **현재가 155.9와 최고가 159.9는 정오와 같다.** 정오 이후 두 번의 변경이 없었다고 가정해도 오후 1시 응답은 시각까지 완전히 같다.

아래는 [실제 판독기](../tools/catch-cross.js)를 사용하는 로컬 검산이다. 단위는 0.1호주센트, 시각은 2025년 1월 1일 00시 UTC부터 지난 분이다. 첫 행은 등록 시점의 유효 금액이다.

```sh
node <<'JS'
const assert = require("node:assert/strict")
const {publish, read} = require("./tools/catch-cross.js")
const sku = "QLD:61477083:Unleaded:AUD-milli-per-litre"
const first = [[177240, 1599], [178575, 1559]]
const second = [...first, [178690, 1599], [178710, 1559]]
const a = publish(sku, first, 178680)
const b = publish(sku, second, 178740)
const unchanged = publish(sku, first, 178740)
assert.deepEqual(b, unchanged)
for (const p of [a, b]) {
  const saved = JSON.stringify(p)
  assert.equal(read(JSON.parse(saved), sku, 177240, 1579, p.through), "review")
  console.log(saved)
}
assert.equal(read(a, sku, 177240, 1579, 178740), "refresh")
JS
```

## 도입 판단

첫 단계에서는 무발송으로 진행한다. 비서는 상품 범위·동의·한도별로 마지막 처리한 **진입**을 기기에 보관한다. 중복 여부가 불명확하면 [변경 이력과 진입 시각](catch-span.ko.md)을 검산하고 아직 구분할 수 없으면 보류해 별도 집계한다. 같은 분에 재발행한 기록으로 새 사건을 만들지 않는다.

- 판매자는 동일한 후보 정확도에서 원본 요청 수, 전송 바이트, 이력·캐시 유지 비용, 구매 불가능한 후보를 센다. 중간에 고객이 직접 조회할 수 있는 상품은 [복귀 3시간 전과 복귀 때 확인](catch-cross-poll.ko.md)도 대조한다.
- 비서는 새 진입 누락과 같은 진입의 중복을 나눠 센다. 재시작·철회·만료 뒤 표시와 틀린 총액은 따로 확인한다. 권한을 확보한 이후에만 사용자에게 기한 전 정확한 표시와 실제 확인 여부를 분리해 평가한다. 기존 방식보다 유효 후보가 늘지 않고 총비용도 줄지 않는 상품은 도입을 미룬다.

## 표 재현

[원본 확인 및 받기](catch-cross.ko.md) 후 저장소 루트에서 실행한다. 각 행의 마지막 숫자는 같은 진입에서 최고가만 달라진 횟수다. 원자료는 Queensland Treasury, Fuel price reporting 2025, State of Queensland, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)이며 변경 시각과 가격을 선별해 위 표와 사례로 가공했다. [신고에 허용되는 시간](https://www.treasury.qld.gov.au/policies-and-programs/fuel-in-queensland/report-your-fuel-prices/) 때문에 실제 매장 시각과 공시 시각은 다를 수 있다.

```sh
python3 -B - <<'PY'
from collections import Counter
from optional import catch_cross as c

sites = c.group()[1]["Unleaded"]
expected = c.read()["fuels"]["Unleaded"]
cells = {(k, d): [0] * 7 for k in (20, 0) for d in (15, 60)}
n = 0
for series in sites.values():
    rows = c.timeline(series, Counter())
    times = [t for t, _ in rows]
    for t in c.GRID:
        x = c.enroll(rows, times, t)
        if isinstance(x, str):
            continue
        n += 1
        if len(x) == 1:
            continue
        a = c.pack(x, t)["high"]
        for k in (20, 0):
            cap = x[0][1] - k
            if not a[0] <= cap < a[1]:
                continue
            e = c.target(x, cap, t)[0]
            assert t - 180 < e <= t
            for d in (15, 60):
                out = cells[k, d]
                out[0] += 1
                b = c.pack(x, t + d)["high"]
                if not b[0] <= cap < b[1]:
                    continue
                f = c.target(x, cap, t + d)[0]
                assert t + d - 180 < f <= t + d
                out[1] += 1
                out[2 + 2 * int(e != f) + int(a != b)] += 1
                out[6] += int(e == f and a != b and a[0] == b[0])
assert n == expected["stats"]["included"]
for (k, d), out in cells.items():
    assert out[0] == expected["grid"][str(k)]["0"]["eligible"]
    assert sum(out[2:6]) == out[1]
    print(k, d, *out)
PY
```
