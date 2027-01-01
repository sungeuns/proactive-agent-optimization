# 판매자가 배송비 변경을 적은 조회로 찾는 법

2026년 12월 27일 · 공식 문서와 프로젝트 기록 검토. 운영 매장에 접속하거나 실제 알림을 보내지 않았다.

**첫 도입 대상은 상품가를 그대로 두고 배송비나 포장비를 바꾸는 매장이다.** Gauge의 첫 결과물은 판매자가 다시 확인할 상품·권역 목록과 예상 조회 수다. 표본이 일치해도 다른 상품의 이전 견적을 승인하지 않는다.

[임시 WooCommerce 시험](bell-hooks.ko.md)에서 총액 변경 21건 중 상품 저장 신호가 2건, 요금 모듈의 신호와 예약 경계까지 반영한 방식이 17건을 찾았다. 마지막 4건은 따로 신호를 보내지 않은 포장비와 동적 배송료였다. 이미 정확한 변경 이력을 제공하는 모듈에는 그 신호를 쓴다. **기존 신호가 놓치는 건을 추가로 찾는지**가 표본 점검의 도입 기준이다.

## 첫 시험은 매장 안에서 끝낸다

1. **기존 기록부터 재생한다.** 판매자가 승인한 비회원 단품·같은 배송 방법·같은 지역의 과거 견적을 짝짓는다. 기록이 없으면 복제 매장에서 별도 시험 주소를 쓴다. [기존 설정 비교 실습](../pilot/switch.ko.md)은 두 권역과 배송 등급 하나를 지원하며 카트를 열지 않는다. 동적 수수료까지 평가하려면 해당 모듈이 작동하는 별도 대조 환경이 필요하다.
2. **표본과 추가 확인 비용을 미리 제한한다.** [시험 설계](gauge-plan.ko.md)의 상품 48개와 두 권역이라면 권역별 두 등급에서 하나씩 뽑아 최초 4건을 확인한다. 한 권역에서 차이가 나면 그 권역의 나머지 46건까지 합쳐 50건, 두 권역 모두 바뀌면 최대 96건이다. 이는 기준 견적이 이미 있는 경우의 계산 예다. 예산을 넘으면 미확인으로 남긴다. 실제 HTTP 요청·쓰기·세션 수는 상품 확인 건수와 따로 센다.
3. **같은 비용으로 경쟁시킨다.** 기존 변경 신호와 정기 재조회, 순환 표본, 등급별 표본을 비교한다. 오프라인 전수 기록으로 실제 차이 중 찾은 건, 놓친 단일 상품, 헛된 확대 조회를 센다. 변동 없음과 상품 하나만 1원 변경하는 시험을 넣는다. 한 권역 48개 중 하나만 달라지면 균등 무작위로 2개를 뽑아 찾을 확률은 2/48이다. 매장 전체의 안전 판정에 쓰기 어렵다.

## 카트를 건드리지 않고 알 수 있는 범위

**WooCommerce.** [읽기 권한](https://developer.woocommerce.com/docs/apis/rest-api/authentication/)으로 [상품의 배송 등급](https://developer.woocommerce.com/docs/apis/rest-api/v3/products/), [권역](https://developer.woocommerce.com/docs/apis/rest-api/v3/shipping-zones/)과 [대상 지역](https://developer.woocommerce.com/docs/apis/rest-api/v3/shipping-zone-locations/), [방법별 활성 상태와 설정](https://developer.woocommerce.com/docs/apis/rest-api/v3/shipping-zone-methods/)을 대조한다. 매장 내부에서 [배송 방법 옵션 저장](https://woocommerce.github.io/code-reference/files/woocommerce-includes-abstracts-abstract-wc-shipping-method.html) 후 승인한 설정의 추가·수정·삭제와 방법 활성화가 발생하면 해당 권역을 다시 읽는다. [켜기와 끄기의 웹훅 본문이 같았던 실험](adoption-shipping.ko.md)처럼 신호만으로 변경 방향을 추정하지 않는다.

- [배송 묶음 계산](https://woocommerce.github.io/code-reference/files/woocommerce-includes-class-wc-shipping.html)은 세션에 요금을 저장할 수 있다. [카트 추가와 수수료 계산](https://woocommerce.github.io/code-reference/files/woocommerce-includes-class-wc-cart.html)에는 별도 훅이 있다. 읽기 전용 시험에서 [GET /checkout](https://developer.woocommerce.com/docs/apis/store-api/resources-endpoints/checkout/)도 제외한다. 현재 카트로 주문 초안을 만들 수 있다.
- 기준은 격리한 새 비회원의 [Store API 카트](https://developer.woocommerce.com/docs/apis/store-api/resources-endpoints/cart/)에서 배송지를 설정하고 같은 배송 방법을 선택한 뒤의 응답이다. `total_shipping`, `total_fees`, 세금, 할인과 `total_price`를 따로 비교한다. 고객 쿠키나 카트 토큰을 공유하지 않는다. 통계 적재나 외부 호출을 분리할 수 없으면 기존 기록만 쓴다.

**Shopify.** 이미 `read_draft_orders` 권한이 있는 판매자 앱은 [draftOrderAvailableDeliveryOptions](https://shopify.dev/docs/api/admin-graphql/2026-10/queries/draftOrderAvailableDeliveryOptions)에 상품 옵션·수량과 유효한 시험 배송지를 넣는다. 카트 생성이나 주문 초안 저장 없이 `availableShippingRates`의 운임 선택지와 가격·통화를 비교할 수 있다. 이때 확보한 값은 초안용 선택지다. [Storefront 배송비](https://shopify.dev/docs/api/storefront/latest/objects/CartDeliveryOption)도 추정액이므로 같은 조건의 구매 화면을 별도로 대조한다.

- [배송 프로필·시장·상품·재고 변경](https://shopify.dev/docs/api/admin-graphql/latest/enums/WebhookSubscriptionTopic)을 승인된 범위에서 받고 [누락과 순서 역전에 대비해 주기적으로 재대조](https://shopify.dev/docs/apps/build/webhooks)한다. [시장 기준 배송](https://shopify.dev/docs/api/admin-graphql/2026-10/queries/deliveryProfile)이 켜져 있으면 판매자 관리 프로필 요금이 결제에서 무시된다. `Market.delivery.shipping`과 앱 관리 프로필을 확인한다.
- [관리 API 비용 한도](https://shopify.dev/docs/api/usage/limits)를 확인한다. [운송사 요율 서비스](https://shopify.dev/docs/api/admin-graphql/2026-10/objects/DeliveryCarrierService)는 조건이 같은 요청을 성공 시 15분, 오류 시 30초간 캐시할 수 있다. 이 값은 바뀔 수 있다. 같은 운임을 곧바로 두 번 읽은 결과를 새 원천 확인 두 번으로 세지 않는다.

## 개인 에이전트에는 무엇을 넘기나

- **UCP 2026-08-25**의 [Catalog Lookup](https://ucp.dev/2026-08-25/specification/shopping/catalog/lookup/)으로 상품·옵션을 묶어 확인할 수 있다. 10개 이상 지원은 권고이며 구현마다 한도가 있다. [배송 확장](https://ucp.dev/2026-08-25/specification/shopping/extensions/fulfillment/)의 카탈로그 정보는 배송 방법과 가능 여부를 찾는 데 쓴다. [Checkout 생성](https://ucp.dev/2026-08-25/specification/shopping/checkout/rest/)은 세션을 만든다. [기존 WooCommerce UCP 시험](quote-ucp.ko.md)에서도 생성 120회마다 세션과 멱등성 행이 각각 하나씩 늘었다.
- **MCP 2026-07-28**을 지원하는 호스트라면 판매자가 공개를 승인한 권역별 변경 자료만 [구독](https://modelcontextprotocol.io/specification/2026-07-28/basic/patterns/subscriptions)한다. `subscriptions/listen`의 승인된 URI를 확인하고 [변경 통지 후 원문을 다시 읽는다](https://modelcontextprotocol.io/specification/2026-07-28/server/resources). 연결이 끊기면 재구독하고 최신 판을 대조한다. 관심 목록, 예산, 상세 주소와 카트 결과는 공개하지 않는다.

**표시 직전에는 등록별 동의·철회·시한·재고와 해당 상품의 새 총액을 확인한다.** 점검이 실패하거나 시간이 부족하면 표시를 보류한다. 단 한 번만 허용된 조회를 판매자 표본에 쓰지 않는다. 개인 할인·복수 배송·실시간 외부 운임이 시험과 다르거나 승인 범위를 확인할 수 없는 매장에서는 자동 알림 단계로 넘어가지 않는다. [화면 비교 보고서](../pilot/standby-report.ko.md)로 제때 새로 잡은 건과 반대로 놓친 건, 오류, 추가 비용을 함께 확인하고 다음 행사에서 운영자가 직접 반복할 수 있는지도 기록한다.
