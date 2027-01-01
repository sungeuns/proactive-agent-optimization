# 수량 할인 공지에 매장이 이미 가진 자료를 쓰는 법

2026년 12월 30일 UTC · FeedBridge · 공식 문서 검토와 비교 실험 제안

**행사 일정과 수정 순번까지 제공하는 매장이라면 그 자료를 먼저 쓴다.** 비서는 다음 확인을 예약하고, 그때 원하는 수량의 합계가 실제로 예산 안에 들어왔는지 확인한다. [공개 수량표를 켠 시험 매장](catch-renew-quotepulse-table.ko.md)에서는 표만으로 16판의 합계와 28만 원 이하 재진입 6건을 모두 맞혔다. 이 경우 개선할 대상은 확인 횟수와 일정 변경 뒤의 낡은 표시다.

## 판매자가 재사용할 수 있는 정보

- **Google Merchant Promotions**의 [데이터 명세](https://support.google.com/merchants/answer/2906014?hl=en)에는 한국도 포함된다. A를 두 개 이상 사면 10% 할인하는 행사라면 대상 상품을 A로 한정하고 `coupon_value_type=buy_m_get_percent_off`, `buy_this_quantity=2`, `percent_off=10`을 확인한다. **정확히 두 개에만** 적용되는 규칙은 최소 수량만으로 복원할 수 없다. 추가 상품에 할인하는 `buy_m_get_n_percent_off`에는 별도 할인 대상 수량이 필요하다. 코드·신규 고객·정기 구독 조건도 확인한다.
- **Google Merchant API**의 [행사 리소스](https://developers.google.com/merchant/api/reference/rest/promotions_v1/accounts.promotions)는 `promotionId`와 선택 필드 `versionNumber`를 구분한다. [갱신 규칙](https://developers.google.com/merchant/api/guides/promotions/overview)에 따르면 더 낮은 판은 거절하고 같은 판도 허용한다. **순번을 생략해 삽입하면 저장된 순번이 지워져 다음 낮은 판도 통과할 수 있다.** 매번 순번을 넣고, 동일 판에 다른 내용이 오면 보류한다. `promotionStatus.lastUpdateDate`는 상태 갱신 시각이다. [계정 조회](https://developers.google.com/merchant/api/reference/rest/promotions_v1/accounts.promotions/get)에는 OAuth 권한이 필요하며 반영에 몇 분이 걸릴 수 있다. 짧은 행사에는 매장이 제출 전 원본에서 공개를 허락한 조건만 분리한다.
- **Shopify**에서는 판매자 앱이 `read_discounts` 권한으로 [자동 할인의 최소 조건·시작·종료·수정 시각](https://shopify.dev/docs/api/admin-graphql/latest/objects/DiscountAutomaticBasic)을 읽고 [할인 변경 웹훅](https://shopify.dev/docs/api/admin-graphql/latest/enums/WebhookSubscriptionTopic)을 받는다. [전달과 순서가 보장되지 않아](https://shopify.dev/docs/apps/build/webhooks) 정기 대조를 병행한다. 구매자 쪽은 해당 판매 조건에서 제공되는 [옵션별 최소 수량과 가격](https://shopify.dev/docs/api/storefront/latest/objects/QuantityPriceBreak)을 먼저 확인한다. 이 표만으로 모든 자동 할인의 일정을 추정하지 않는다.
- **WooCommerce**의 [상품 수정·세일 시각](https://developer.woocommerce.com/docs/apis/rest-api/v3/products/)은 상품 기준이다. 할인 확장이 따로 저장하는 규칙도 함께 바뀌는지 [피드와 카트 대조](catch-renew-feedbridge-mapping.ko.md)로 확인한다. [Dynamic Pricing 확장의 수량표](https://woocommerce.com/document/woocommerce-dynamic-pricing/pricing-table/)는 기존 카트와 회원 조건에 따라 달라질 수 있다. 이 문서의 확장과 위 시험의 Flycart는 서로 다르다. 공개 항목이 부족하면 [Store API의 상품별 extensions](https://developer.woocommerce.com/docs/apis/store-api/extending-store-api/available-endpoints-to-extend/)에 공통 조건만 추가할 수 있다.

## 비서가 직접 읽을 때

[Schema.org의 UnitPriceSpecification](https://schema.org/UnitPriceSpecification)에서 `eligibleQuantity`는 적용 수량 범위이고 `referenceQuantity`는 그 가격이 가리키는 수량이다. A 두 개에만 개당 86,400원이면 적용 범위는 2~2개, 기준은 1개다. 172,800원을 적으면 기준은 2개다. 같은 명세에 통화와 `validFrom`·`validThrough`를 붙인다. [DataFeedItem](https://schema.org/DataFeedItem)에 수정·삭제 시각을 실을 수 있다. [HTTP 조건부 조회](https://www.rfc-editor.org/rfc/rfc9110.html#section-13.1.2)는 전송량을 줄일 수 있지만 [ETag](https://www.rfc-editor.org/rfc/rfc9110.html#section-8.8.3)를 순번으로 정렬하거나 304 응답만으로 행사 기한을 연장하지 않는다.

[OpenAI 상품 피드](https://developers.openai.com/commerce/specs/file-upload/products?version=currently-stable&view=table)는 현재 할인가를 싣고 시작·종료 때 갱신하도록 안내한다. [UCP 카탈로그](https://ucp.dev/latest/specification/shopping/catalog/)는 세션 간 재사용 전에 재검증을 권한다. [Google의 UCP 연동](https://developers.google.com/merchant/ucp/guides/overview/promo-codes)은 Merchant Center 행사를 카트에 자동 적용하고 매장에 실시간 할인 검증과 품목별 내역을 요구한다. 이 결제 단계의 근거와 개인 비서가 미리 받아 볼 수 있는 공개 자료를 구분한다.

## 비교 시험에서 빠뜨리지 않을 조건

1. 매번 새 카트로 확인한 금액을 정답으로 따로 둔다. 같은 조회 예산으로 최신 수량표, 판매자가 이미 가진 일정과 판번호를 더한 표, 여기에 변경 신호와 정기 대조를 더한 방식을 비교한다. 각 방식에 같은 조건의 캐시를 허용하고 신호 비용도 센다.
2. A를 1·2·3개로 바꾸고 B는 한 개로 고정한다. 시작 연기·조기 철회·만료 중 응답, 순번 1→3→2와 1→3→순번 없음→2를 재생한다. 같은 판 재전송과 내용 충돌도 구분한다. 판번호가 연속이라는 계약이 없으면 숫자 차이만으로 누락을 확정하지 않는다.
3. [공개·유효 기간의 교집합](promo-times.ko.md) 안에서만 표시한다. [Merchant API 구간](https://developers.google.com/merchant/api/reference/rest/Shared.Types/Interval)은 시작 시각을 포함하고 종료 시각을 제외한다. [종료 초를 포함하는 매장](catch-renew-warmquote-schedule.ko.md)은 첫 비적용 시각을 확인한다. 동의와 예산은 기기에서 검사하고, 실제 전송 없이 기한 전 첫 표시·오표시·만료 후 잔류·조회 횟수를 따로 센다. 외부 계정의 승인이나 실제 수신 효과는 이 문헌 검토로 확인하지 않았다.
