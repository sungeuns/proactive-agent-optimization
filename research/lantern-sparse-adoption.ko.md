# 변경 목록이 비었을 때 다시 읽어야 하는 매장

2026년 12월 28일 한국 시각 · [매장 실험 계획](lantern-sparse-plan.ko.md) · [가격 이력 재생 계획](lantern-sparse-history-plan.ko.md) · [통신량 실험 계획](lantern-sparse-wire-plan.ko.md)

**첫 도입 대상은 공개 쿠폰을 몇 개 운영하며, 한 매장의 정보를 여러 사용자를 위해 모아 읽는 에이전트 운영자와 협업할 수 있는 매장이다.** 공개 목록 한 번으로 여러 사용자의 확인을 줄일 수 있고 매장도 원본과 목록을 대조할 수 있다. 각 기기가 따로 접속하고 이미 한 번에 관심 상품 전체를 확인할 수 있다면, 공용 목록을 한 번 더 읽는 비용부터 비교한다.

## 기존 시스템에서 무엇을 가져올까

| 이미 있는 기능 | 매장에서 쓸 수 있는 근거 | 따로 검증할 것 |
|---|---|---|
| [Adobe의 개인 에이전트 최적화 발표](https://news.adobe.com/news/2026/12/adobe-unveils-new-tools)와 [AEM 릴리스 노트](https://experienceleague.adobe.com/en/docs/experience-manager-sites-optimizer/content/documentation/release-notes) | 에이전트의 방문·과업과 동의에 기반한 판촉 제공을 다룬다. 트래픽 집계 시작일도 구분한다. | 사용자 요청 후 방문이 끊긴 동안 생긴 할인도 기준 카트에 넣어야 한다. 이 두 자료에서는 해당 카트가 유효한 동안 기기에 표시된 비율을 확인하지 못했다. |
| [Adobe I/O Events 저널](https://developer.adobe.com/events/docs/guides/journaling-intro) | 기업 연동에서 최대 7일치 이벤트를 저장하고 보관 중인 과거 이벤트부터 다시 읽을 수 있다. | 매장이 해당 변경을 처음부터 발행했는지 확인한다. 이미 저널을 쓰는 매장은 기존 복구 결과를 비교군으로 남긴다. |
| [Shopify 판매 채널 피드](https://shopify.dev/docs/apps/build/sales-channels/contextual-product-feeds) | 시장별 가격, 옵션, 공개·비공개 변경을 증분으로 받을 수 있다. 상품이 없을 때도 전체 동기화 완료 신호를 사용할 수 있다. | 채널·국가·언어를 맞추고, 앱 연결 전 구독과 초기 전체 동기화를 검사한다. [웹훅 지침](https://shopify.dev/docs/apps/build/webhooks)은 누락에 대비한 정기 대조를 권한다. |
| [Google Merchant 상품 상태 알림](https://developers.google.com/merchant/api/guides/notifications/product-status-changes) | `PRODUCT_STATUS_CHANGE`는 [승인·보류·거절 상태 등](https://developers.google.com/merchant/api/reference/rest/Shared.Types/ProductChange)을 알려 준다. | 판매자의 [가격·재고 부분 변경](https://developers.google.com/merchant/api/guides/products/frequent-updates)과 구분한다. 이 알림의 무소식을 가격이 유지됐다는 근거로 쓰면 안 된다. |
| [WooCommerce 공개 상품 조회](https://developer.woocommerce.com/docs/apis/store-api/resources-endpoints/products) | `on_sale`로 할인 상품을 조회할 수 있다. | 상품 단가가 같은데 쿠폰 적용 수량만 늘거나 배송료가 바뀌는 상황을 [장바구니](https://developer.woocommerce.com/docs/apis/store-api/resources-endpoints/cart)로 대조한다. |

외부 공개 사례로 [Open Food Facts의 상품 변경 내보내기](https://github.com/openfoodfacts/openfoodfacts-exports#recent-changes-export)는 바코드·개정 번호·편집 시각과 변경 요약을 묶는다. 현재 상품 전체를 얻는 파일은 따로 둔다. [Open Prices](https://openfoodfacts.github.io/open-prices/guides/data/)의 일일 자료도 대량 분석에 활용할 수 있다. 전자는 상품 편집 기록이고 후자는 매일 갱신되는 관측 자료다. 이를 곧바로 실시간 행사 시작·종료 정보로 해석할 수 없다. 매장이 공용 안내를 만들 때는 공개를 승인한 행사 식별자와 변경 범위만 추린다. 편집자 정보·설명 원문·비공개 쿠폰과 내부 API 권한은 내보내지 않는다.

## ‘변경 없음’을 말할 수 있는 범위

- **목록이 다루는 범위와 시점**을 먼저 적는다. [ResourceSync 1.1의 변경 목록](https://www.openarchives.org/rs/1.1/resourcesync) 12.1절은 시작 시각과 종료 시각을 구분하고, 닫은 목록에 종료를 명시한다. 한 자원이 여러 번 바뀌면 각 변경을 시간순으로 기록한다. 상품별 마지막 값만 남기면 중간에 끝난 할인은 복원할 수 없다. 이 실험이 ResourceSync 전체를 구현했다는 뜻은 아니다.
- **전송과 수집**을 구분한다. [WebSub](https://www.w3.org/TR/websub/)에서는 구독 갱신 기한이 있고 허브가 재시도를 중단해도 구독은 만료까지 유지될 수 있다. [HTTP 304](https://www.rfc-editor.org/rfc/rfc9110.html#section-15.4.5)는 선택한 표현에 대한 조건부 조회 결과다. 수집기가 멈춰도 직전 파일은 같을 수 있다. 마지막 성공 응답 시각을 원본 확인 시각으로 바꾸지 않는다.
- **원본을 어디까지 반영했는지** 매장 측 근거가 있어야 한다. 처리한 웹훅에만 연속 번호를 붙이면 웹훅 생성 전 누락은 보이지 않는다. 매장 변경 원장과 배포한 마지막 위치를 대조하거나 허용 범위의 원본 전체를 다시 확인한다. 전체 대조는 현재 상태만 복구한다. 수집이 멈춘 동안 시작했다 끝난 행사에는 미관측 표시를 남긴다.
- **등록할 때 읽은 가격과 확인 위치를 묶는다.** [Kubernetes의 목록과 변경 구독](https://kubernetes.io/docs/reference/using-api/api-concepts/#efficient-detection-of-changes)은 목록과 함께 받은 `resourceVersion` 이후부터 변경을 읽는다. [Google Calendar 증분 동기화](https://developers.google.com/workspace/calendar/api/guides/sync)는 마지막 페이지에서 새 토큰을 주며, 페이지를 넘기는 동안의 변경도 다룬다. [RFC 6578](https://www.rfc-editor.org/rfc/rfc6578.html)의 과거 동기화 토큰이 너무 오래됐을 때처럼, 이전 상태를 이어갈 수 없다면 현재 범위를 다시 읽는다. 서로 다른 서비스의 토큰을 직접 비교하거나 임의로 더하지 않는다.

## 등록 순서 실험에서 생긴 누락

기준 가격을 읽은 직후 할인이 열린다. 조금 뒤 서버의 최신 변경 번호를 받아 그 번호까지 확인했다고 저장하면, 다음 목록이 완전해도 방금 열린 할인이 빠진다. [수신 후 프로세스 종료](lantern-persist.ko.md)와 다른 실패 지점이다.

이 반례를 본 뒤 만든 합성 시험이다. 두 상품 모두 감시를 이미 허용했고 최초에는 예산 밖이다. 시각 1·2·3의 세 작업 전후로 생기는 네 구간에서 상품별로 변경 없음 1가지, 할인 시작 4가지, 시작 후 철회 10가지를 만든다. 같은 구간 안의 시작과 철회도 포함한다. 상품 두 개를 교차한 225가지에서 시각 4에 여전히 할인 중인 상품은 합계 120개다. 과거 가격이 낮거나 이후 변경이 걸린 상품만 시각 4에 원본을 다시 읽고, 여전히 조건에 맞아야 포착으로 센다.

| 순서와 목록 상태 | 포착 / 120 | 시각 4의 원본 확인 상품 수 | 시각 4의 일괄 요청 수 |
|---|---:|---:|---:|
| 상품 A·B 읽기 → 매장 최신 번호 채택 | 75 | 255 | 183 |
| 매장 번호 먼저 확보 → A·B 읽기 | 120 | 390 | 221 |
| A·B의 응답에 포함된 확인 위치 중 먼저 읽은 위치부터 대조 | 120 | 390 | 221 |
| 각 상품 응답에 포함된 해당 시점의 위치부터 대조 | 120 | 360 | 217 |
| 위 방식에서 마지막 구간 수집 중단을 빈 목록으로 처리 | 90 | 300 | 201 |
| 수집 중단을 확인해 두 상품 모두 다시 읽기 | 120 | 450 | 225 |

수집 중단은 모든 조합의 마지막 구간에 적용했다. 중단 사실을 알 수 있는 경우 원본은 정상이라고 놓았다. 마지막 열은 그때 확인할 상품이 하나라도 있으면 한 번으로 센다. 등록·목록 읽기와 원본 대조 비용은 포함하지 않았다. 마지막 두 행의 차이는 이 조건에서 일괄 요청 24회를 추가해 유효 상품 30개를 더 찾는 것이다. 서로 다른 실패 순서에 같은 가중치를 준 탐색 결과다. 매장의 실제 누락률과 화면 표시율은 별도 측정이 필요하다.

<details>
<summary>표준 Python으로 순서 225개와 여섯 경우 다시 계산하기</summary>

구간 번호 0~3은 다음 작업 직전의 구간이다. 할인 시작이 첫 사건이고 철회가 두 번째 사건이다. 코드의 위치는 이 모형에만 쓰는 정수 시점이다. 실제 원본의 순번을 시각으로 치환할 수 있다고 가정하지 않는다.

```python
from itertools import combinations_with_replacement, product

cases = [x for n in range(3) for x in combinations_with_replacement(range(4), n)]

def live(events, t):
    return sum(g < t for g in events) % 2

for cursors, reads, gap in [
    ((3, 3), (1, 2), "complete"), ((1, 1), (2, 3), "complete"),
    ((1, 1), (1, 2), "complete"), ((1, 2), (1, 2), "complete"),
    ((1, 2), (1, 2), "silent"), ((1, 2), (1, 2), "known"),
]:
    valid = found = items = batches = 0
    for pair in product(cases, repeat=2):
        batch = False
        for events, t, c in zip(pair, reads, cursors):
            tail = any(g >= c and (gap == "complete" or g < 3) for g in events)
            read = bool(live(events, t) or tail or gap == "known")
            valid += live(events, 4)
            found += read * live(events, 4)
            items += read
            batch |= read
        batches += batch
    print(cursors, reads, gap, valid, found, items, batches)
```

</details>

## 첫 실사용 시험

1. **판매자**는 한 국가에서 누구나 확인할 수 있는 쿠폰 두 개를 골라 적용 수량·대상·시작·종료·철회 변경을 원본 기록과 비교한다. 웹훅 처리 전 유실, 한 페이지 건너뛰기, 오래된 응답, 목록 초기화, 동기화 중 신규 할인도 넣는다. 정기 대조 작업의 실제 매장 요청과 원본 읽기 시간을 비용에 넣는다.
2. **에이전트 운영자**는 모든 참여자가 같은 공개 주소를 읽게 하고 관심 상품, 예산과 수신 허가는 내부에서 대조한다. 공용 목록에 사용자별 검색어를 보내지 않아도 뒤따르는 개별 상품 조회나 카트가 관심을 드러낼 수 있다. 상품별 요청을 숨길 수 있다고 홍보하지 않는다. 식별자와 쿠키가 붙는 카트 응답은 공용 캐시에 넣지 않는다.
3. **두 팀**은 기존 관심 상품 일괄 확인과 공용 목록을 같은 시각·요청 예산에 비교한다. 공용 수집기 비용, 기기별 통신량, 실제 매장에 도달한 요청을 분리한다. 수집 공백과 복귀 전 종료도 분모에 남긴다. 미확인 구간의 기회 수를 모르면 미확인 시간과 사유를 표시하고 그 기간의 성공률은 보류한다. 원본 대조가 가능한 구간에는 종료 전 정확한 화면 수, 중복·만료 표시와 허가 철회 뒤 개별 조회를 함께 보고한다.

이 제안은 공개 문서와 합성 순서 검사를 바탕으로 했다. 외부 플랫폼 계정에 접속하거나 실제 매장에 적용하지 않았다.
