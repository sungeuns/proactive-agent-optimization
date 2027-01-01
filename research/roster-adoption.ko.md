# 행사 파일을 이미 쓰는 매장에서 무엇을 더 확인해야 할까

2026년 12월 28일 한국 시각 · [비교 실험 설계](roster-plan.ko.md) · [매장 원본 검증](roster-native-plan.ko.md) · [명단 이력 검증](roster-history-plan.ko.md)

**첫 도입 후보는 여러 대체 상품 중 일부에만 정액 쿠폰이 적용되고, 사용자가 단품 견적 한 번을 허용한 매장이다.** 판매자는 기존 상품·행사 파일에서 대상을 추리고 실제 매장 설정과 대조한다. 에이전트는 사용자가 고른 후보 중 배송 포함 최저가를 확인하고, 기한 안에 검증된 기회 한 건만 알린다. 한 상품만 지정했다면 다른 상품으로 바꾸지 않는다.

## 이미 가능한 일

- [Adobe의 12월 16일 발표](https://news.adobe.com/news/2026/12/adobe-unveils-new-tools)는 에이전트 방문·과제 분석, 사이트 개선과 함께 판매자와 사용자 동의 아래 상품·가격·행사를 제안하는 Commerce Business Agent를 설명한다. [AEM 릴리스 노트](https://experienceleague.adobe.com/en/docs/experience-manager-sites-optimizer/content/documentation/release-notes)에는 에이전트 트래픽과 접근·과제 진단이 있다. 이 두 자료에서는 방문이 끝난 뒤 **같은 행사를 서로 다른 형식으로 제공해 마감 전 정확한 알림률을 비교한 수치**를 확인하지 못했다.
- [Google의 가격 추적과 구매 지원](https://blog.google/products-and-platforms/products/shopping/agentic-checkout-holiday-ai-shopping/)은 옵션과 예산을 지정한 알림을 설명한다. 미국에서 발표한 [Universal Cart](https://blog.google/products-and-platforms/products/shopping/universal-cart-launch/)는 여러 매장 상품을 모으고 가격 하락·재입고를 백그라운드에서 알리며 카트에 관련 프로모션 코드를 보여 준다.

이 프로젝트가 입증할 가치는 **독립된 에이전트들이 같은 판매자 자료로 필수 쿠폰과 배송비를 반영해 올바른 상품을 제때 선택하는 비율**이다. 보관과 가격 추적 자체의 신규성이나 특정 상용 서비스에 대한 성능 우위를 주장할 근거는 없다.

## 판매자 파일에서 대상 판정까지

판매자 내부에서 [행사 파일과 상품 파일](https://support.google.com/merchants/answer/13421476?hl=en)을 연결한다. 상품 파일의 `id`는 [Merchant API의 `offerId`](https://developers.google.com/merchant/api/reference/rest/products_v1/accounts.products), 상품별 `promotion_id`는 [`promotionIds[]`](https://developers.google.com/merchant/api/reference/rest/products_v1/ProductAttributes)에 대응한다. 계정·언어·피드 라벨·상품 ID를 함께 대조하고 대상 국가, 온라인 채널, 매장의 실제 상품·옵션과 연결한다. [행사 ID](https://support.google.com/merchants/answer/7050148?hl=en)는 대소문자를 구별하며 다른 행사에 재사용하지 않는다. 코드와 행사 ID, 매장 SKU를 임의로 같은 값으로 처리하면 안 된다.

| [행사 속성](https://developers.google.com/merchant/api/reference/rest/promotions_v1/accounts.promotions) | 승인된 후보별로 확인할 내용 |
| --- | --- |
| `ALL_PRODUCTS` | 해당 상품 자료에 속한 후보 전체가 상품 범위에 든다. 구매 조건과 개인 자격은 별도다. 충돌하는 필터가 들어오면 검토한다. |
| `SPECIFIC_PRODUCTS`와 `itemIdInclusion` | 포함 목록에 ID가 있는지 검사한다. 같은 ID가 `itemIdExclusion`에도 있으면 제외한다. |
| `SPECIFIC_PRODUCTS`와 제외 목록만 | [제외 상품 ID 지침](https://support.google.com/merchants/answer/13863524?hl=en)에 따라 상품 자료 안에서 제외한 ID를 뺀다. 소속이 불확실한 신상품을 자동 추가하지 않는다. |
| `SPECIFIC_PRODUCTS`와 상품 필터 없음 | 상품별 행사 연결을 확인한다. 누락된 파일이나 잘린 응답만으로 전체 포함 또는 전체 제외를 정할 수 없다. |
| 상품 필터와 상품별 연결을 함께 사용 | 두 입력을 함께 확인한다. 한쪽 자료만 읽거나 두 파일의 갱신 시점이 어긋났다면 보류한다. |

[Google 행사 데이터 명세](https://support.google.com/merchants/answer/2906014)는 같은 필터의 반복 값 중 하나를 만족하면 되고, 서로 다른 필터는 모두 충족해야 하며 충돌하면 제외가 우선이라고 설명한다. 브랜드·상품군·분류 필터를 생략하면 결과가 달라질 수 있다. 위 표는 연동 검토 기준이다. [기존 단일 상품 변환기](../tools/promo_import.py)는 정확히 한 상품의 명시적인 포함 목록만 받는다.

## 갱신과 중단

1. **범위와 실제 사용 가능성을 나눠 확인한다.** [행사 리소스](https://developers.google.com/merchant/api/reference/rest/promotions_v1/accounts.promotions)의 `GENERIC_CODE`에는 코드가 필요하다. 판매자 내부에서 발급 코드와 공개 별칭의 연결을 검증한다. `promotionEffectiveTimePeriod`는 매장에서 시험할 수 있는 기간이고 `promotionDisplayTimePeriod`는 Google 노출 기간이다. 후자가 없으면 Google은 전자를 사용한다. 고객에게 알릴 기간은 별도로 승인받는다. 개인 자격·횟수·최소 구매액·배송 예외가 불명확하면 보류한다. [WooCommerce 쿠폰 설정](https://woocommerce.com/document/coupon-management/)과 [배송 조건 차이 실험](promotions.ko.md)을 함께 확인한다.
2. **행사 ID가 같아도 변경을 검사한다.** [Promotions API 가이드](https://developers.google.com/merchant/api/guides/promotions/overview)는 `insert`로 갱신할 수 있으며 같은 `versionNumber`도 받아들이고 번호를 빼면 저장된 번호가 사라진다고 설명한다. 최종 결과를 읽기까지 [수분이 걸릴 수 있다](https://developers.google.com/merchant/api/reference/rest/promotions_v1/accounts.promotions). 상품 파일에서 연결만 바뀌어도 명단이 달라진다. 두 자료와 매장 원본을 함께 확인한 시각·대상·유효기간을 관리한다. 순서가 뒤집히거나 같은 판본에 내용이 다르면 새 원본을 확인할 때까지 멈춘다.
3. **종료는 매장에서 즉시 반영한다.** [API에서 행사를 끝낼 때](https://developers.google.com/merchant/api/guides/promotions/overview)는 유효 종료 시각을 과거로 갱신할 수 있다. [Merchant Center 편집 지침](https://support.google.com/merchants/answer/13506134?hl=en)은 승인된 행사를 파일로 수정할 때 새 ID로 등록하고 기존 행사를 종료하며 상품을 다시 연결하도록 한다. 심사 중 수정은 같은 ID로 재제출할 수 있다. 종료 후 Google에서 사라지기까지 수 시간이 걸릴 수 있다. 기존 ID를 새 행사에 자동 승계하지 않는다.
4. **통지는 재확인 계기로만 쓴다.** [Notifications v1 이벤트 목록](https://developers.google.com/merchant/api/reference/rest/notifications_v1/accounts.notificationsubscriptions)에서 상품 승인 상태와 계정 서비스 변경은 확인했지만 행사 대상 명단 전용 이벤트는 찾지 못했다. 매장 변경 통지와 만료 전 재조회를 조합한다. 사용자가 철회하면 신규 요청을 멈추고 도착한 응답을 폐기한다.

## 가장 적은 변경으로 검증하는 순서

판매자는 실제 제출 전에 이미 생성하는 파일 한 쌍으로 시작한다. 내부 프로그램이 현재 매장과 대조한 뒤 공개가 허용된 상품에 한해 행사 별칭·할인액·적용 대상·확인 시각과 종료 시각을 내보낸다. 원본 코드, 계정 정보와 비공개 상품 목록은 외부에 전달하지 않는다. 에이전트는 사용자가 허용한 판매자와 상품만 조회하고 선택한 상품의 최종 카트로 한 번 더 확인한다. 이 절차는 도입 제안이며 Google 계정 연동이나 실제 발송을 수행한 결과는 아니다.

- **형식 대조**에서는 같은 시점에 같은 명단을 담은 HTML, JSON, 매장 변환 결과를 직접 읽는 방식을 비교한다. HTML과 JSON에서는 명단을 뺀 조건도 대조한다. 정보가 같고 결과가 같으면 판매자가 이미 유지하는 형식을 우선한다.
- **조회 대조**에서는 충분한 권한이 있을 때 단품 견적을 싼 순서대로 확인하다 처음 성공하면 멈춘다. [고정 조건의 순차 확인](recheck-scale.ko.md)과 비교할 때는 첫 조회, 목록 갱신·전송량과 판매자 계산도 비용에 넣는다. 가격이나 자격이 탐색 도중 바뀌면 앞선 탈락 판정을 다시 확인해야 한다.
- **10배 가능성**은 현장의 대조군 성공률부터 본다. 기회가 있었던 동일한 요청들 중 대조군이 기한 내 정확히 표시한 비율이 10%를 넘으면 완벽한 새 방식도 10배에 못 미친다. 12회 중 1회가 성공한 대조군이라면 새 방식은 최소 10회 성공해야 한다. 최초 등록이 실패한 경우, 동의 철회 전후의 요청, 오표시, 기회 없는 때의 잘못된 알림을 별도로 공개한다.
- **채택 가설**은 기존 파일을 재사용하면 두 번째 행사 준비 시간이 줄고 독립적인 에이전트 두 곳이 같은 명단으로 같은 결론을 낼 수 있다는 것이다. 시범 매장에서는 첫 설정과 다음 행사 수정 시간, 자동 처리 가능한 상품 비율, 마감 전에 일치한 표시, 오표시와 철회 후 요청을 함께 기록한다. 오표시나 철회 뒤 새 요청이 한 건이라도 발생하면 발송을 중단하고 원인을 확인한다.
