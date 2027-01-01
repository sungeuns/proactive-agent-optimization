# 구매자가 원하는 시각보다 일찍 알려도 되는 경우

2026년 12월 28일 한국 시각 · [확인 시점 비교 계획](lantern-timing-plan.ko.md) · [판독기 실습](lantern-timing-reader.ko.md) · [앞선 카트 실험](lantern.ko.md) · [고객별 확인](lantern-identity.ko.md)

**첫 적용처로는 기존 가격 알림에서 쿠폰 확인까지 원하는 고객이 있는 매장을 권한다.** 예를 들어 구매자가 “쿠폰을 적용해 배송 포함 99,000원 이하면 저녁 8시에 한 번 알려 줘”라고 요청했다. 알림을 앞당겨도 되는지 먼저 묻고, 동의한 경우에만 사용 한도 신호도 쓸지 추가로 묻는다.

- **마감 전 확인**　저녁 8시에 확인하면 쿠폰 기한이 부족한 경우에 한해 일찍 확인하고 알려 줘.
- **사용 한도 확인**　매장이 전체 사용 한도 중 한 번만 남았다고 확인한 경우에도 일찍 확인하고 알려 줘.

두 항목은 기본으로 끈다. 사용자가 허용한 가장 이른 시각, 방해 금지 시간과 알림 횟수는 지킨다. [실험용 판독기](../tools/lantern_timing.cjs)는 새 확인의 시작 시점만 정한다. 기기 설정, 동의 철회와 실제 표시를 관리하는 일은 연동 프로그램이 맡는다. 구매를 허용하는 단계는 따로 둔다.

## 이미 쓰는 가격 알림과 어떻게 비교할까

[국내 폴센트](https://fallcent.com/guide/%ED%8F%B4%EC%84%BC%ED%8A%B8%EB%9E%80/)는 목표가·재입고·보유 카드 할인 알림을 설명하고 회원가·쿠폰 등에 따라 결제액이 달라질 수 있다고 안내한다. [알림 설정](https://fallcent.com/guide/%EC%BF%A0%ED%8C%A1-%EA%B0%80%EA%B2%A9-%EB%96%A8%EC%96%B4%EC%A7%80%EB%A9%B4-%EC%95%8C%EB%A6%BC-%EB%B0%9B%EB%8A%94-%EB%B0%A9%EB%B2%95/)에는 상품별 알림과 야간 차단이 있다. [Google의 가격 추적](https://support.google.com/googleshopping/answer/13971184?hl=en)은 지원 시장에서 옵션과 목표 가격을 고르고 앱과 메일로 알림을 받는 방식이다. [Shopify의 Shop](https://help.shopify.com/en/manual/online-sales-channels/shop/customer-experience)은 저장한 상품의 가격 인하와 재입고를 알린다. 판매자가 고객의 저장 목록을 보거나 그 알림을 임의로 바꿀 수 없다. 따라서 매장이 할인 조건을 공개하고 개인 에이전트가 관심 상품과 비교하는 방식을 먼저 시험할 만하다.

[Adobe의 12월 16일 발표](https://news.adobe.com/news/2026/12/adobe-unveils-new-tools)는 에이전트의 방문과 과제 분석, 동의가 있는 가격·판촉 제안을 설명한다. [AEM 릴리스 노트](https://experienceleague.adobe.com/en/docs/experience-manager-sites-optimizer/content/documentation/release-notes)와 이 발표에서 **매장 방문을 마친 뒤 사용자가 허용한 시간 안에 정확한 개인별 총액이 화면에 표시된 비율**을 비교한 결과는 찾지 못했다. 위 서비스의 실제 수신 속도와 오차는 이 조사에서 측정하지 않았다.

## 매장 원본에서 확인할 시각

| 출처 | 판매자가 확인할 일 |
| --- | --- |
| [WooCommerce 쿠폰 API](https://developer.woocommerce.com/docs/apis/rest-api/v3/coupons/) | 매장 시각인 `date_expires`와 GMT인 `date_expires_gmt`를 구별한다. [관리 화면 안내](https://woocommerce.com/document/coupon-management/)에 따르면 지정한 만료일에는 쿠폰을 쓸 수 없다. 날짜만 보고 그날 밤까지 쓸 수 있다고 계산하지 않는다. |
| [Shopify 기본 할인 코드](https://shopify.dev/docs/api/admin-graphql/latest/objects/DiscountCodeBasic) | `endsAt`이 비어 있으면 고정 종료 시각이 없다. 별도 적용 일정인 `rollouts`로 할인을 추가하거나 제거할 수 있어 현재 적용 상태도 다시 확인한다. |
| [Adobe Commerce SaaS의 개별 쿠폰](https://experienceleague.adobe.com/en/docs/commerce-admin/marketing/promotions/cart-rules/price-rules-cart-coupon) | 개별 기한 사용을 켜면 해당 코드 만료와 규칙 종료 중 이른 시각이 적용된다. 꺼 두면 개별 날짜를 저장했어도 무시한다. 쿠폰 화면은 매장 시각, 내보낸 파일은 UTC다. |
| [Adobe Commerce의 카트 규칙 예약 변경](https://experienceleague.adobe.com/en/docs/commerce-admin/marketing/promotions/cart-rules/price-rule-cart-scheduled-changes) | 기본 관리자 시간대를 쓴다. 이미 활성화된 규칙에 예약 종료를 설정하면 종료가 적용되지 않을 수 있다. 매장에서 실제로 규칙이 해제되는지 시험한다. |
| [Google Merchant API 판촉 속성](https://developers.google.com/merchant/api/reference/rest/promotions_v1/accounts.promotions#Attributes) | `promotionEffectiveTimePeriod`는 온라인 매장에서 판촉을 시험할 수 있는 기간으로 설명된다. `promotionDisplayTimePeriod`는 Google과 쇼핑 광고에 노출할 기간이다. 둘 중 하나만 읽고 개인 쿠폰의 최종 사용 시각으로 확정할 수 없다. |

같은 행사의 종료일을 세 곳에 중복 입력하게 하기보다 매장 내부에서 적용 중인 규칙과 코드를 대조한다. 예를 들어 규칙 종료가 밤 10시, 개별 코드 종료가 저녁 7시라면 위 Adobe SaaS 설정 하나에 따라 저녁 8시 알림을 앞당길 필요가 바뀐다. 코드와 고객 정보는 공개 명단에서 뺀다. 개인별 기한이 다른 코드를 같은 공개 별칭으로 묶으면 그 기한은 매장의 비공개 확인에서만 사용한다.

## 다음 조회 시각을 정하는 방법

[기존 Lantern 플러그인](../woocommerce/offerwatch-lantern/offerwatch-lantern.php)의 `until`은 관측 후 최대 10초, 매장의 공개 승인, 배송 정보와 쿠폰 만료를 함께 제한한다. [에이전트](../tools/lantern.cjs)는 사용자 권한과 5초 내 카트 확인도 요구한다. 이 짧은 유효 시간으로 행사가 곧 끝난다고 추론할 수 없다. [HTTP 캐시 유효 시간](https://www.rfc-editor.org/rfc/rfc9111.html#section-4.2)은 응답을 다시 검증할 때를 정한다. 이 경로의 [`no-store` 지시](https://www.rfc-editor.org/rfc/rfc9111.html#section-5.2.2.5)에 따라 응답을 저장해 다음 조회에 재사용하지 않는다.

- **마감이 확인된 경우**에는 희망 시각에 카트 확인, 전송과 구매자 준비 시간을 더한다. 이 시각이 마감과 같거나 늦으면 허락한 범위에서 앞당긴다. 지금 시작해도 여유가 부족한 경우는 누락으로 따로 기록한다. [WooCommerce 11.4.1의 기본 만료 검사](https://raw.githubusercontent.com/woocommerce/woocommerce/11.4.1/plugins/woocommerce/includes/class-wc-discounts.php)는 서버 초가 만료 초를 넘었을 때 만료로 본다. 이 실험은 마감과 같은 초부터 표시를 멈추는 편이 보수적이다.
- **기한이 미지정 또는 비공개인 경우**에는 마감만을 이유로 앞당기지 않는다. 이전 [WooCommerce 변환 실험](roster-native.ko.md)에서 자동 생성한 183일 뒤 날짜도 이 경우다. 출처가 불명확하거나 필드가 손상된 응답은 보류한다. 다음 시각에는 현재 권한과 새 자료를 읽는다.
- **한도 신호를 공개해도 되는 경우**에는 [WooCommerce 할인 검사](https://raw.githubusercontent.com/woocommerce/woocommerce/11.4.1/plugins/woocommerce/includes/class-wc-discounts.php)처럼 전체 한도에서 기록된 사용량과 임시 점유를 함께 뺀다. 양수 한도가 있고 계산 결과가 정확히 1일 때만 신호를 켠다. 확인할 수 없거나 공개하지 않으면 미상으로 둔다. [임시 점유](https://raw.githubusercontent.com/woocommerce/woocommerce/11.4.1/plugins/woocommerce/includes/data-stores/class-wc-coupon-data-store-cpt.php)가 풀리면 다시 늘 수 있다. 고객당 한도, 재고, 구매 예약과 구별한다.

같은 한도 1회를 여러 에이전트가 동시에 볼 수 있다. 이 신호는 에이전트가 **언제 확인할지** 정하는 데만 쓴다. 화면에는 “방금 확인한 쿠폰 적용 총액은 배송 포함 94,200원이에요. 결제 전에 다시 확인해 주세요”처럼 견적과 확인 시각을 표시한다. [영국 CMA의 사례](https://competitionandmarkets.blog.gov.uk/2023/03/31/urgency-and-price-reduction-claims-are-your-online-tactics-legal/)에서 지적한 근거 없는 마감 시계, 재고 부족 문구를 피한다. [Apple의 알림 설계 지침](https://developer.apple.com/design/human-interface-guidelines/managing-notifications)은 마케팅에 동의했더라도 마케팅 알림을 `Time Sensitive`로 보내지 않도록 명시한다.

## 실제 도입 전 추가로 비교할 항목

1. **매장 측 사전 대조**에서 같은 상품과 변경 이력, 한 사람당 한 번의 카트, 같은 조기 확인 권한을 준다. 실제 종료와 한도 신호를 모두 읽는 매장 원본을 가장 강한 대조군으로 둔다. 같은 정보를 넣은 HTML과 JSON을 비교하고, 종료만 넣거나 한도만 넣은 조건도 둔다. 즉시 확인과 희망 시각 확인을 별도로 비교한다. 조기 확인을 거절한 사람에게는 조기 발송을 하지 않는다.
2. **명시적으로 참여한 사람의 기기**에서 원래 희망 시각, 허용한 조기 구간, 실제 표시 시각을 구분한다. [Firebase Cloud Messaging](https://firebase.google.com/docs/cloud-messaging/customize-messages/setting-message-lifespan)의 메시지 ID는 접수 증거다. 즉시 전송하지 못한 메시지를 폐기하는 설정도 있다. 전송 직전 유효 기한을 제한하고 기기에서 표시 직전에 권한, 금액과 기한을 다시 확인한다.
3. **한 사람의 한 감시**에서 가장 먼저 정확히 표시한 알림만 성공으로 센다. 판매자 측 별도 대조로 허용 시간 안에 적격이었던 감시 전체를 분모로 삼는다. 기기가 꺼져 놓친 감시도 여기에 남긴다. 적격 여부를 판정할 수 없으면 그 수를 따로 공개한다. 희망 시각에도 유효해 앞당길 필요가 없던 경우, 기다리는 동안 소진된 경우, 열었을 때 이미 거절된 경우를 나눈다. 마지막 한도를 여러 명이 본 경우에는 표시 인원과 실제 혜택을 받은 인원을 분리한다. 철회·방해 금지 위반과 잘못된 표시가 발생하면 발송을 멈추고 검토한다.
