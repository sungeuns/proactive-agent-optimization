# 기존 장바구니를 건드리지 않고 배송 포함 견적을 받을 수 있나

2026년 12월 26일 공식 명세·소스 확인. **판매자가 계산만 제공하는 경로가 이미 있다.** 다만 기존 장바구니를 바꾸지 않는 것, 새 장바구니나 결제 세션도 만들지 않는 것, 한 번에 배송비가 확정되는 것은 각각 따로 검증해야 한다. 실제 매장 호출이나 도입률 조사는 하지 않았다.

[표준 비교](standards.md)와 [기존 시장 조사](receipt-market.ko.md)의 공개 카탈로그 범위를 넘어, [개인 확인](adoption.ko.md) 때 재사용할 수 있는 기능을 살폈다.

## 판매자가 계산만 제공할 때

- **Shopify Admin GraphQL 2026-10**의 [`draftOrderCalculate`](https://shopify.dev/docs/api/admin-graphql/latest/mutations/draftOrderCalculate)는 장바구니 ID 없이 주문 초안을 생성하지 않고 계산한다. 판매자 앱에 `write_draft_orders`가 필요하다. [결과 객체](https://shopify.dev/docs/api/admin-graphql/latest/objects/CalculatedDraftOrder)는 `read_draft_orders`와 보호 고객 데이터 접근을 명시한다. `availableShippingRates`에는 유효한 배송지가 있는 고객과 상품이 필요하다. [자동 할인 허용, 할인 코드, 배송 항목](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/DraftOrderInput)을 명시하고 `totalPriceSet`, `totalShippingPriceSet`, `totalTaxSet`의 통화를 맞춘다. [운임](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/ShippingLineInput)을 먼저 골라야 하면 재계산 비용이 든다. 같은 조건의 Storefront 결제액과 대조한 뒤 채택한다.
- **VTEX Checkout**은 [장바구니 생성과 별개인 시뮬레이션](https://developers.vtex.com/docs/api-reference/checkout-api) `POST /api/checkout/pub/orderForms/simulation`을 제공한다. 기존 장바구니 ID 없이 SKU·수량·판매자와 국가·우편번호로 가격·행사·배송 정보를 구할 수 있다. [공식 스키마](https://raw.githubusercontent.com/vtex/openapi-schemas/master/VTEX%20-%20Checkout%20API.json)상 `RnbBehavior=0`은 장바구니 단계의 할인까지 고려한다. [품절·잘못된 ID도 HTTP 200](https://developers.vtex.com/docs/guides/simulate-a-shopping-cart)이 가능하다. 배송 후보만 받은 경우에는 확정액으로 쓰지 않는다. 서버에 기록이 전혀 남지 않는다는 보장도 확인하지 못했다.

## 별도 세션이 필요한 경로

| 공식 경로 | 지원 범위와 비용 |
|---|---|
| [UCP Checkout 2026-08-25](https://ucp.dev/2026-08-25/specification/shopping/checkout/) | 견적 목적으로 `payment`를 생략할 수 있다. 기존 `cart_id` 없이 상품을 넣어도 [`POST /checkout-sessions`](https://ucp.dev/2026-08-25/specification/shopping/checkout/rest/)가 세션을 만든다. [배송 확장](https://ucp.dev/2026-08-25/specification/shopping/extensions/fulfillment/)에서 그룹별 `selected_option_id`를 추가하면 `PUT /checkout-sessions/{id}`로 전체 교체가 필요하다. 판매자의 `totals` 중 `type=total`을 사용한다. |
| [ACP Checkout 2026-04-17](https://github.com/agentic-commerce-protocol/agentic-commerce-protocol/blob/main/spec/2026-04-17/openapi/openapi.agentic_checkout.yaml#L16-L26) | 인증된 `POST /checkout_sessions`로 생성 후 필요시 `POST /checkout_sessions/{id}`로 [`selected_fulfillment_options`](https://github.com/agentic-commerce-protocol/agentic-commerce-protocol/blob/main/spec/2026-04-17/openapi/openapi.agentic_checkout.yaml#L3027-L3050)를 보낸다. [`quote_id`, `quote_expires_at`](https://github.com/agentic-commerce-protocol/agentic-commerce-protocol/blob/main/spec/2026-04-17/openapi/openapi.agentic_checkout.yaml#L2881-L2887)은 선택 필드다. 이 Checkout 명세에는 무세션 견적 발급 경로가 없다. 두 프로토콜 모두 세션 취소가 가능하며 감시 중에는 주문 완료를 호출하지 않는다. |
| [Shopify Storefront 2026-10](https://shopify.dev/docs/api/storefront/latest/mutations/cartCreate) | `cartCreate`로 별도 장바구니를 만든다. [배송 그룹](https://shopify.dev/docs/api/storefront/latest/objects/Cart)의 운송사 요금은 `withCarrierRates`와 `@defer`가 필요하다. [배송 선택](https://shopify.dev/docs/api/storefront/latest/mutations/cartSelectedDeliveryOptionsUpdate)은 장바구니를 바꾼다. [`cost.totalAmountEstimated`](https://shopify.dev/docs/api/storefront/latest/objects/CartCost)와 배송 확정 여부를 함께 확인한다. |
| [WooCommerce Store API](https://developer.woocommerce.com/docs/apis/store-api/resources-endpoints/cart/) | `/wc/store/v1/cart`에서 `add-item`, `update-customer`, `apply-coupon`, `select-shipping-rate`는 POST로 상태를 바꾼다. 사용자 쿠키·[Cart-Token](https://developer.woocommerce.com/docs/apis/store-api/cart-tokens/)을 재사용하지 않고 격리해도 매장에 새 세션이 생길 수 있다. [묶음 요청](turns-batch.ko.md)도 일부만 성공할 수 있다. |

## WooCommerce 11.4.1의 UCP를 대조군으로 쓸 때

1. [라우트 등록](https://github.com/woocommerce/woocommerce/blob/11.4.1/plugins/woocommerce/src/StoreApi/RoutesController.php#L115-L124)과 [기능 조건](https://github.com/woocommerce/woocommerce/blob/11.4.1/plugins/woocommerce/src/StoreApi/Utilities/Ucp/Utils.php#L127-L140)은 `ucp` 활성화와 비회원 결제 허용을 요구한다. [구현 판](https://github.com/woocommerce/woocommerce/blob/11.4.1/plugins/woocommerce/src/StoreApi/Utilities/Ucp/Utils.php#L275-L300)은 **2026-04-08**이다. `UCP-Agent`에 다른 판을 지정하면 422다. [Idempotency-Key](https://github.com/woocommerce/woocommerce/blob/11.4.1/plugins/woocommerce/src/StoreApi/Utilities/Ucp/IdempotencyClaim.php#L76-L154)는 기본 설정에서 영숫자·하이픈·밑줄 22~191자다. 재전송과 새 견적에는 각각 같은 키와 새 키를 쓴다.
2. [`POST /wp-json/wc/ucp/v1/checkout-sessions`](https://github.com/woocommerce/woocommerce/blob/11.4.1/plugins/woocommerce/src/StoreApi/Routes/V1/Ucp/CheckoutSessions.php#L106-L156)에 JSON으로 `line_items[].item.id`에 상품·변형 ID, `quantity`에 수량, `discounts.codes`에 코드를 보낸다. [주소](https://github.com/woocommerce/woocommerce/blob/11.4.1/plugins/woocommerce/src/StoreApi/Routes/V1/Ucp/AbstractCheckoutRoute.php#L490-L516)는 `shipping_address.address_country`, `postal_code` 등이다. `cart_id`를 주면 기존 장바구니를 전환하고 상품 입력을 무시한다. 생략해도 [새 체크아웃 상태를 WC 세션에 저장](https://github.com/woocommerce/woocommerce/blob/11.4.1/plugins/woocommerce/src/StoreApi/Routes/V1/Ucp/AbstractCheckoutRoute.php#L351-L358)한다.
3. **201과 합계만으로는 부족하다.** [결제 준비 판정](https://github.com/woocommerce/woocommerce/blob/11.4.1/plugins/woocommerce/src/StoreApi/Utilities/Ucp/CheckoutMapper.php#L80-L164)은 이메일·국가별 필수 청구지와 배송지·각 배송 묶음의 운임 선택을 확인한다. [결과 변환](https://github.com/woocommerce/woocommerce/blob/11.4.1/plugins/woocommerce/src/StoreApi/Utilities/Ucp/CartMapper.php#L136-L192)에서 배송 미산정과 무료 배송은 모두 `fulfillment` 행이 빠진다. 거절된 코드도 `discounts.codes`에 남는다. `messages`, `discounts.applied[].code`, 배송 근거를 확인하고 [`expires_at`](https://github.com/woocommerce/woocommerce/blob/11.4.1/plugins/woocommerce/src/StoreApi/Utilities/Ucp/CartMapper.php#L253-L263)은 장바구니 토큰 만료로만 읽는다.

## 도입 판단

[한 번 호출하는 모의 견적](quote-plan.ko.md)은 판매자가 허용한 감시에서만 쓴다. 공개 변경으로 후보를 좁히고, 한도와 관심 이력은 기기에 둔다. 판매자 서버가 관리 권한을 보관하고 품목·수량·필요 지역과 동의한 할인 자격만 받는다. 상세 주소나 이메일까지 필요하면 임의로 채우지 않고 확인을 보류한다. 개인 견적과 세션 ID는 공개 채널에 올리지 않는다.

차별화 지표는 동일 조건에서 **표시 직전 배송 포함 금액 일치율**, 놓친 유효 할인, 철회 후 조회, 유효 알림당 외부 요청·내부 계산·잔존 세션 수다. 판매자가 조건별 유효기간과 변경 시 무효화 방법을 보장할 때만 개인 응답을 재사용한다.
