# 쿠폰이 카트에 들어가면 바로 알려도 될까

2026년 12월 28일 한국 시각 · [실험 설계](lantern-plan.ko.md) · [사용자별 한도 실측](lantern-identity.ko.md) · [이전 판매자 자료 대조](roster-native.ko.md)

**첫 도입처로는 한 매장의 대체 상품을 여러 명이 감시하지만 실제 카트를 열어 볼 사람은 적은 매장이 적합하다.** 예를 들어 한 주에 여러 조명을 번갈아 할인하고 구매자가 정한 규격과 예산이 제각각인 매장이다. 판매자가 이미 확인하는 공통 조건은 여러 에이전트가 재사용한다. 개인 조건은 매장이 해당 고객에 한해서만 확인한다. 사용자에게 약속할 결과는 확인 시각의 배송 포함 카트 금액이다.

## 구매자에게 보이는 세 단계

| 단계 | 근거 | 구매자에게 할 수 있는 일 |
| --- | --- | --- |
| 확인 후보 | 공개 승인된 상품에 정액 쿠폰이 적용될 수 있고 사용자가 정한 조건에 맞을 가능성이 있다. | 에이전트가 후보를 좁힌다. 가격 알림은 아직 보내지 않는다. |
| 개인 자격 확인 | 사용자가 별도로 허용한 매장과 현재 세션에서 실제 구매에 쓸 고객 정보로 판매자가 제한을 검사했다. | 해당 세션의 후보 한 개만 추가 검증한다. 고객 식별이나 사용 이력을 알 수 없으면 보류한다. 개인 제한이 없으면 이 단계를 건너뛴다. |
| 표시 가능 | 필수 쿠폰·수량·선택 상품·통화·배송·세금·총액이 새 카트에서 일치했다. 그 뒤 매장 조건과 변경 가능성이 있는 한도를 다시 확인했고 권한과 기한이 아직 유효하다. | “방금 확인한 6번 조명은 쿠폰 적용 시 배송 포함 94,200원이에요. 결제 전 소진될 수 있어요.”처럼 알린다. |

위 문구는 [조명 실험](roster-native.ko.md)의 예시다. 사용자가 요청한 것이 결제 가격 보장이라면 이 경로에서는 표시를 보류한다. [WooCommerce의 카트 쿠폰 응답](https://developer.woocommerce.com/docs/apis/store-api/resources-endpoints/cart-coupons/)과 [Adobe Commerce의 카트 적용 결과](https://developer.adobe.com/commerce/webapi/graphql/schema/cart/mutations/apply-coupon)는 각각 그 카트에 반영된 상태를 보여 준다. 할인 물량의 확보나 결제 성공을 입증하지 않는다.

[합성 고객 실험](lantern-identity.ko.md)에서 같은 청구 이메일을 카트와 후속 검사에 넣은 8개 사례 모두 카트 총액은 94,200원이었다. 그중 5건은 고객별 쿠폰 검사에서 오류가 났고 카트에는 여전히 코드가 남아 있었다. 에이전트가 할인 표시를 한 번 더 읽는 것만으로는 이 다섯 건을 구별할 수 없다. 판매자 내부의 고객별 판정 결과가 필요하다.

## 앞서 보류한 네 가지 조건의 처리

1. **비공개 상품이 함께 포함된 경우**에는 판매자가 자기 매장 안에서 원본의 포함·제외 규칙을 먼저 평가한다. 평가 결과를 공개 승인 목록과 교차해 내보낸다. 원본에 포함 조건이 없던 경우와, 포함 조건이 있었으나 승인 상품과 겹치지 않는 경우를 구분한다. 후자는 승인 범위 내 대상 0건이다. 명단 자체가 불완전하면 보류한다. 비공개 상품 ID나 개수는 공개할 필요가 없다.
2. **판매자가 종료일을 지정하지 않은 경우**에는 관측의 유효 시각과 판매자의 공개 승인 기한, 사용자의 요청 종료 시각을 각각 관리한다. 가장 이른 기한에서 이전 판단을 폐기한다. [Google의 183일 한도](https://support.google.com/merchants/answer/13836990?hl=en)는 해당 채널의 행사 기간 제한이다. [변환기가 계산한 날짜](roster-native.ko.md)를 매장이 약속한 마지막 구매일로 표시하면 안 된다.
3. **전체 발급 물량이 제한된 경우**에는 [WooCommerce 11.4.1의 할인 검사](https://raw.githubusercontent.com/woocommerce/woocommerce/11.4.1/plugins/woocommerce/includes/class-wc-discounts.php)처럼 기록한 사용 수에 임시로 잡힌 수량까지 더해 확인한다. 마지막 한 장을 두 에이전트가 동시에 볼 수 있다. 둘의 카트가 성공했더라도 어느 쪽도 확보했다고 알릴 수 없다. [Adobe도 동시 사용 시 처리 지연으로 한도가 초과될 수 있다고 설명한다](https://experienceleague.adobe.com/en/docs/commerce-admin/marketing/promotions/cart-rules/price-rules-cart-coupon). 실제 소진을 감지하면 미표시 건은 취소하고 표시 중인 값은 지운다. 갱신 이후의 변경 위험은 남는다.
4. **사용자당 한 번인 경우**에는 판매자에게 판정을 맡긴다. [Adobe Commerce의 고객당 한도](https://experienceleague.adobe.com/en/docs/commerce-admin/marketing/promotions/cart-rules/price-rules-cart-create)는 게스트나 로그인하지 않은 구매자에게 적용되지 않는다. 반면 WooCommerce 11.4.1의 [카트 고객 검사](https://raw.githubusercontent.com/woocommerce/woocommerce/11.4.1/plugins/woocommerce/includes/class-wc-cart.php)와 [Store API의 주문 검사](https://raw.githubusercontent.com/woocommerce/woocommerce/11.4.1/plugins/woocommerce/src/StoreApi/Utilities/OrderController.php)는 비회원의 청구 이메일과 연결 계정까지 고려할 수 있다. 같은 고객당 1회 문구를 모든 매장에 똑같이 적용할 수 없다. 이메일 제한은 [허용 주소 목록과의 대조](https://woocommerce.com/document/coupon-management/)가 추가되는 별도 조건으로 이번 도입 범위에서 제외한다.

**한도를 알아내기 위해 결제 단계를 시작하지 않는다.** [WooCommerce의 Checkout API](https://developer.woocommerce.com/docs/apis/store-api/resources-endpoints/checkout/)는 조회만으로도 초안 주문을 다룬다. [11.4.1의 주문 처리 코드](https://raw.githubusercontent.com/woocommerce/woocommerce/11.4.1/plugins/woocommerce/src/StoreApi/Routes/V1/Checkout.php)에서는 주문 제출 중 결제 전 검증 후 쿠폰을 임시로 확보한다. 알림을 위해 이 절차를 반복하면 실제 고객이 쓸 자원을 차지할 수 있다. 정기 조회는 공개 명단까지만 허용하고, 새 카트를 여는 횟수와 목적으로 별도 승인을 받는다.

## 다른 에이전트와 연결할 때

- [Google의 UCP 할인 처리 안내](https://developers.google.com/merchant/ucp/guides/overview/promo-codes)는 실제 계산에 반영한 할인과 거절 사유를 구분한다. [WooCommerce UCP](https://developer.woocommerce.com/docs/apis/store-api/ucp/)에서도 HTTP 200만으로 판단하지 않고 `ucp.status`와 `messages`를 읽는다. 필수 코드가 `discounts.applied`에 있는지, 다른 자동 할인과 합해 우연히 같은 총액이 나온 건 아닌지 확인한다. 결제 세션을 완료해도 구매자가 매장에서 계속 진행할 URL이 돌아올 수 있다.
- [UCP 할인 확장](https://ucp.dev/specification/shopping/extensions/discount/)은 카트에서 쓴 코드가 결제 단계에서 무효가 될 수 있다고 설명한다. 회원 혜택처럼 `context.eligibility`에서 온 임시 할인에는 `provisional` 표시가 있을 수 있다. 일반 쿠폰 코드에는 이 표지가 없더라도 사용자당 사용 가능 횟수를 검증했다는 뜻이 아니다. 임시 혜택은 확인된 최저가 알림에 포함하지 않는다.
- [UCP 구매자 동의 확장](https://ucp.dev/specification/shopping/extensions/buyer-consent/)은 목적과 세부 범위별 결정을 전달한다. 이 실험에서는 마케팅 수신, 상품 감시, 쿠폰 제출, 고객 확인, 알림 표시를 따로 다룬다. 판매자 측 로그인 세션 등에서 이미 확인한 고객 맥락을 우선한다. 타인의 주소로 사용 이력을 질의할 수 있는 공개 경로를 만들지 않는다. 공개 명단에는 이메일·카트 식별자·남은 사용 횟수를 넣지 않는다. 비공개 응답도 해당 요청에 묶인 판정과 확인 시각만 보관하고 공개 캐시에서 분리한다.

## 무엇과 비교해야 도입할 이유가 생기는가

가장 강한 대조군은 판매자의 기존 시스템이 같은 시각의 원본과 고객별 카트, 한도 사용 이력에 직접 접근해 같은 판단을 하는 경우다. 이 방식이 정확도와 비용에서 같다면 기존 계산을 유지하고 독립 에이전트에 필요한 최소 결과만 전달한다. [직전 17개 조건](roster-native.ko.md)에서 정답이 있던 11개 중 7개를 이미 지원했다. 네 경우를 모두 복구해도 지원 기회 수는 최대 **11/7배인 약 1.57배**다. 구매 전환율이나 10배 성과로 표현할 근거가 없다.

공유가 효과적인 조건은 별도로 계산할 수 있다. 같은 매장·행사·시각에 승인된 관심 목록이 N개이고 이 중 K개가 실제 개인 카트를 한 번 열었다고 하자. 카트 직후 변동 여부 확인도 한 번 수행한다. 아래는 K가 1 이상인 경우의 **논리적 조회 수 모형**이다.

| 방식 | 공통 명단과 개인 카트 및 재확인 합계 | N=100, K=10 |
| --- | ---: | ---: |
| 독립 확인 | N + 2K | 120 |
| 첫 명단만 공유 | 1 + 2K | 21 |
| 카트 전후 공통 확인을 모두 공유 | 2 + K | 12 |

마지막 방식은 개인별 자격 판정이 각 카트에 포함되고, 모두 같은 승인 범위와 최신 조건으로 묶여 마지막 개인 카트가 끝난 뒤에도 첫 사용자의 유효 기한이 남을 때만 가능하다. 개인별 재확인이 별도로 필요하면 그 비용을 추가한다. K가 0이면 사후 확인을 생략한다. 이 예에서는 독립 확인 대비 10배지만 첫 명단을 이미 공유한다면 **1.75배**다. 전송한 전체 상품 수, 실제 카트 내부 처리, 동시 카트 경합과 대기 시간도 함께 측정해야 한다.

시범 운영 첫 주에는 실제 발송 없이 판매자 측에서 제때 판정한 수와 보류 사유를 집계한다. 개인 확인 미동의, 이전 사용, 권한 철회, 소진, 정보 누락, 처리 지연을 구별한다. 동의가 없어 확인할 수 없는 경우는 적격 여부 미상으로 남긴다. 이어 승인된 참여자에 한해 최초 표시와 구매자가 열었을 때의 재확인을 별도 지표로 기록한다. 철회 후 요청, 다른 고객의 결과 재사용, 미확인 가격 표시가 한 번이라도 나오면 발송을 멈추고 원인을 조사한다.
