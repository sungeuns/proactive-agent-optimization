# 지점이 목록에서 빠졌을 때 판매자와 에이전트가 확인할 것

2026년 12월 28일 한국 시각 · [조회 비용 비교 계획](lantern-rollcall-history-plan.ko.md) · [중간 자료 복원 계획](lantern-rollcall-panel-plan.ko.md)

**첫 도입 후보는 지점별 행사 원장과 상품별 판매 가능 수량을 따로 관리하는 체인이다.** 판촉 담당자가 이번에 확인한 지점 범위를 기존 자료와 함께 남기면 에이전트가 원문 조회 기회를 언제 쓸지 정할 수 있다. [앞선 공개 자료 재생](lantern-chime-history.ko.md)에서 마지막 예고판에 상품과 금액이 빠진 19건 중 17건이 다시 확인됐다. 실제 판매 중단 여부는 이 자료만으로 알 수 없다.

## 세 가지 목록을 분리한다

- **판매 대상**은 어느 지점에 행사가 적용되는지 나타낸다. [Google Merchant API의 프로모션](https://developers.google.com/merchant/api/reference/rest/promotions_v1/accounts.promotions)은 `promotionId`, `storeApplicability`, 특정 지점의 포함·제외 목록과 행사 유효 기간을 지원한다. 노출 기간도 별도다. 전 지점 대상 행사에도 수집이 끝나지 않은 지점이 있을 수 있다.
- **수집 범위**는 판매자가 이번 판에 어느 지점의 자료를 끝까지 확인했는지 나타낸다. [Google 재고 목록](https://developers.google.com/merchant/api/reference/rest/inventories_v1/accounts.products.localInventories/list)은 상품별 조회다. 요청한 개수보다 적게 와도 `nextPageToken`이 있으면 다음 장을 읽는다. [Shopify 페이지 안내](https://shopify.dev/docs/api/usage/pagination-graphql)에 따라 `hasNextPage`와 `endCursor`를 확인한다. 한 상품의 마지막 장까지 받아도 전 지점의 행사 수집 완료를 보장하지 않는다.
- **유효 행이 있는 지점**은 이번 판에서 검사를 통과한 행을 하나 이상 찾은 지점이다. 공개 자료 재생은 이 목록만 만들 수 있다. 전송 실패, 유효 행이 0개인 정상 수집, 형식 오류로 전부 탈락한 경우가 모두 같은 공백으로 보인다. 실제 도입 시험에서 이 셋을 분리해야 한다.

예를 들어 본사 행사 대상이 A·B·C이고 A에 행사 3건, B에 0건, C에 전송 실패가 있었으면 수집 완료 지점은 A·B, 유효 행이 있는 지점은 A뿐이다. B의 해당 판에는 게시된 행사가 없고 C는 판단을 보류한다. 두 지점 모두 상품이 품절됐다고 기록할 근거가 없다.

## 원장에서 구별할 사건

| 담당자가 확인한 사실 | 판매자 측 처리와 에이전트 판단 |
|---|---|
| 같은 상품의 한 지점 행이 누락됨 | [Google 지역 재고 피드](https://support.google.com/merchants/answer/14819809?hl=en)는 `id`, `store_code`, `availability`를 요구한다. 상품 ID 불일치, 지점 코드 대소문자 오류도 [누락 진단](https://support.google.com/merchants/answer/14980864?hl=en-001)의 원인이다. 매장·지점·상품 변형의 대응부터 확인한다. |
| 재고 행에 `out_of_stock`이 명시됨 | 그 지점의 즉시 구매 알림을 보류한다. 재입고가 확인되면 남은 행사 기간에 다시 평가한다. `on_display_to_order`는 주문 가능 여부를 별도로 확인한다. [Google 판매 상태 규격](https://support.google.com/merchants/answer/14819809?hl=en) |
| 재고 연결이 비활성화됨 | Shopify Admin GraphQL 2026-04부터 [비활성 연결에 수량이 남을 수 있다](https://shopify.dev/changelog/posts/add-isactive-field-to-inventorylevel). 기본 조회는 활성 연결만 반환한다. 내부 대조용 조회에 [`includeInactive: true`](https://shopify.dev/changelog/posts/add-includeinactive-argument-to-inventorylevels-and-inventorylevel-fields)를 사용하고 `InventoryLevel.isActive`를 확인한다. 양수만 보고 구매 가능으로 처리하지 않는다. |
| 지점 재고 행을 교체하거나 삭제함 | Google의 [갱신](https://developers.google.com/merchant/api/guides/inventories/update-local-inventory)은 해당 리소스 전체를 교체한다. [새 값 표시](https://developers.google.com/merchant/api/reference/rest/inventories_v1/accounts.products.localInventories/insert)에는 최대 30분, [삭제 반영](https://developers.google.com/merchant/api/reference/rest/inventories_v1/accounts.products.localInventories/delete)에는 최대 1시간이 걸릴 수 있다. 삭제 성공 뒤 이전 행이 보여도 그 행으로 알림을 재개하지 않는다. 다른 지점과 행사 자체의 상태는 유지한다. |
| 본사가 행사를 조기 종료함 | [Google 행사 종료](https://support.google.com/merchants/answer/13506134?hl=en-GB) 후 노출이 사라질 때까지 수 시간이 걸릴 수 있다. [Shopify 자동 할인 종료 예시](https://shopify.dev/docs/api/admin-graphql/latest/mutations/discountAutomaticDeactivate)에서는 종료 시각이 당겨지고 상태가 `EXPIRED`가 된다. 조기 종료와 예정 만료를 구분하려면 담당자 작업 기록과 변경 전후 시각을 남긴다. 확인된 종료는 해당 행사 범위에 즉시 적용한다. |

## 공식 수치로 확인한 두 가지 변환 오류

[Shopify의 오타와점 응답 예시](https://shopify.dev/docs/api/admin-graphql/2026-10/queries/inventoryItem)에서 상품 30322695의 `on_hand`는 33개, `available`은 2개다. 같은 예시의 주문 배정 11개와 예약 20개가 이 차이를 설명한다. 이 한 건에서 보유량을 그대로 쓰면 판매 가능 수량을 **16.5배**로 기재하게 된다. 입고 예정 2개도 별도다. 다른 상품은 수량 상태가 더 있을 수 있어 판매 가능 수량을 직접 읽는다.

[Google 피드의 수량 규칙](https://support.google.com/merchants/answer/14819809?hl=en)에 따르면 선택 항목인 수량을 함께 보내면 판매 상태와 수량 등급 중 낮은 쪽이 적용된다. 판매 상태가 `in_stock`이라고 가정하면 위 33개는 일반 재고, 2개는 소량 재고다. 조회 당시 [API 열거값 설명](https://developers.google.com/merchant/api/reference/rest/inventories_v1/accounts.products.localInventories#availability)에는 `LIMITED_AVAILABILITY`와 `OUT_OF_STOCK`의 설명이 같았다. 피드 규격은 1~2개와 0개를 구별한다. 원래 값을 보존하고 아래 검산은 피드 규격을 따른다. 실제 API의 판정은 확인하지 않았다.

판매 상태 3개와 경계 수량 5개를 조합했다. 수량을 무시하면 15건 중 **4건**에서 등급을 높게 잡는다. 누락된 수량만 0으로 대체하면 수량을 생략한 3건 중 **2건**에서 잘못 품절 처리한다. 모두 판매 상태가 있는 행이다. 행 전체가 없으면 이 계산에 넣지 않는다.

```python
from itertools import product

# 0 품절, 1 소량, 2 일반 재고
def grade(status, qty):
    if qty is None:
        return status
    return min(status, 0 if qty == 0 else 1 if qty < 3 else 2)

cases = list(product(range(3), (None, 0, 1, 2, 3)))
assert (33 / 2, grade(2, 33), grade(2, 2)) == (16.5, 2, 1)
assert sum(s > grade(s, q) for s, q in cases) == 4
assert sum(grade(s, 0) < grade(s, None) for s in range(3)) == 2
```

이는 공식 예시 한 건과 규격의 경곗값 검사다. 판매자 전체의 오류율이나 알림 개선 배수를 추정하지 않는다.

## 첫 매장 시험의 작업표

아래 필드는 판매자 내부에 둘 **시험 제안**이다. 기존 플랫폼의 제출 항목과 별도로 관리한다.

1. **수집 담당자**가 판 번호, 원본 기준 시각, 수집 완료 시각, 전체·변경분 구분, 지점별 예정·완료 여부, 읽은 행과 탈락한 행 수를 남긴다. 변경분은 기준판과 연결될 때만 합친다. 지점 범위가 달라지거나 페이지가 끊기면 부분 수집으로 표시한다. 에이전트에는 공개 가능한 지점 코드와 판 번호, 기준 시각, 범위와 유효 기한만 먼저 제공한다. 내부 계정 키와 개인 관심 목록은 공유하지 않는다.
2. **판촉 담당자**가 지점·행사·상품 변형별 금액, 통화, 자격, 시작·종료 시각과 시간대, 조기 종료 이력, 판매 가능 여부를 독립 원장에 남긴다. 게시 지연과 수집 공백도 평가 대상에 포함한다. 사용자 동의 철회는 에이전트가 별도로 즉시 적용한다.
3. **에이전트 운영자**가 실제 발송을 끈 상태에서 같은 관심 조건을 세 번 재생한다. 기존 재시도, 유효 행이 있는 지점만 조회, 수집 완료 여부까지 활용하는 방식을 짝지어 비교한다. 세 번째 방식은 수집 실패 때만 원문 확인 기회를 남긴다. 목록이 늦거나 끊기면 기존 방식으로 돌아간다. 세 방식 모두 원문 확인은 최대 두 번이며 목록 조회와 재시도를 포함한 총 요청·바이트 상한도 동일하게 고정한다.
4. **판정 담당자**가 사전에 분리한 지점과 이후 기간에서 원장상 한 번이라도 유효했던 관심 조건을 분모로 삼는다. 마감 전 지점·상품·금액·자격이 맞는 첫 알림 후보를 조건마다 한 번만 세고, 기존 방식 대비 추가·손실 건수와 첫 확인 지연, 요청 수, 바이트를 함께 낸다. 독립 원장을 확인할 수 없는 건수도 따로 공개한다. 실제 기기 도착률은 후속 동의 시험에서만 측정한다.

공백 뒤 재등장, 정상 수집 0건, 다음 장 유실, 비활성 양수, 삭제 직후 이전 판 재도착, 조기 종료와 동의 철회 각각을 넣어 본다. **다른 지점·품절·종료·철회 후 알림 후보가 한 건이라도 나오거나 비용 상한을 넘으면 확대를 멈춘다.** 지점과 기간을 바꿔도 같은 예산에서 마감 전 정확한 후보가 늘어난 경우에만 실제 도착 시험으로 넘어간다.
