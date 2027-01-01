# 쿠폰 알림을 열면 같은 금액에 필요한 수량을 살 수 있을까

2026년 12월 28일 한국 시각 · WooCommerce 11.4.1 코드와 공식 문서 검토 · 매장 도입 제안

**처음에는 배송비가 고정되고 옵션별 재고를 관리하는 매장에서, 사용자가 돌아온 순간에만 확인한다.** [기존 할인 유지 실험](lantern-pledge-adoption.ko.md)에 한 가지 질문을 더한다. 쿠폰이 그대로여도 마지막 한 개가 팔렸다면 에이전트는 이전 금액을 언제 거둬야 할까? 판매자는 알림에서 시작해 사용자가 처음 본 결제 금액과 구매 가능 수량까지 어디서 약속이 어긋났는지 알 수 있다.

## WooCommerce에서 확인할 증거

| 관측 | 판정 근거 |
|---|---|
| 결제 조회에 `checkout-draft`가 보인다 | [API 예시](https://developer.woocommerce.com/docs/apis/store-api/resources-endpoints/checkout/)에는 주문 번호가 있다. [10.9 변경 안내](https://developer.woocommerce.com/2026/06/09/woocommerce-10-9-beta/)와 [11.4.1 응답 코드](https://github.com/woocommerce/woocommerce/blob/11.4.1/plugins/woocommerce/src/StoreApi/Schemas/V1/CheckoutSchema.php#L253-L280)에 따르면 재사용할 주문이 없는 새 세션은 저장 없이 `order_id=0`으로 응답한다. [이전 결제를 재시도하는 세션](https://github.com/woocommerce/woocommerce/blob/11.4.1/plugins/woocommerce/src/StoreApi/Routes/V1/Checkout.php#L240-L270)은 기존 주문을 갱신할 수 있어 제외한다. |
| 쿠폰과 합계가 남아 있다 | [결제 조회](https://github.com/woocommerce/woocommerce/blob/11.4.1/plugins/woocommerce/src/StoreApi/Routes/V1/Checkout.php#L529-L544)는 현재 카트를 직렬화한다. `__experimentalCart` 값만으로 재계산 여부를 알 수 없다. 같은 세션의 [카트 조회](https://developer.woocommerce.com/docs/apis/store-api/resources-endpoints/cart/)는 [필요할 때 합계를 계산](https://github.com/woocommerce/woocommerce/blob/11.4.1/plugins/woocommerce/src/StoreApi/Utilities/CartController.php#L70-L85)한다. 별도 세션으로 결제만 조회한 경우와 카트를 먼저 조회한 경우를 비교한다. |
| 상품과 쿠폰이 표시된다 | [9.2 재고 변경](https://developer.woocommerce.com/2024/08/21/woocommerce-9-2-a-better-experience-for-all-users/) 이후 [주문 제출 과정](https://github.com/woocommerce/woocommerce/blob/11.4.1/plugins/woocommerce/src/StoreApi/Routes/V1/Checkout.php#L651-L701)에서 보류를 시도한다. 대상은 [재고를 관리하고 초과 주문을 허용하지 않는 상품](https://github.com/woocommerce/woocommerce/blob/11.4.1/plugins/woocommerce/src/Checkout/Helpers/ReserveStock.php#L121-L181)과 [전체 또는 고객별 사용 횟수가 제한된 쿠폰](https://github.com/woocommerce/woocommerce/blob/11.4.1/plugins/woocommerce/includes/abstracts/abstract-wc-order.php#L1631-L1671)이다. 할인되는 상품 개수 제한은 별도다. 조회만으로 이들 자원을 확보할 수 없다. |

## 구매 없이 검증하는 순서

1. **매장과 사용자가 범위를 정한다.** 매장은 대상 옵션, 조회량, 중단 기준을 승인한다. 사용자는 관심 알림과 복귀 시 카트 확인을 따로 선택한다. 상점 내부에서만 세션을 대조하고 토큰·주소·주문 키를 분석 기록에 남기지 않는다. 로컬 실험에서는 결제 제출과 실사용자 접촉을 제외한다.
2. **표시와 재고를 따로 확인한다.** 복귀 시 옵션·수량·통화·쿠폰·세금·배송비 포함 총액과 판매자 측 가용 수량을 대조한다. 만료·수량 부족·가격 변경 시 이전 문구를 거두고, 필드 누락이나 조회 실패 시 ‘확인 필요’로 표시한다. API 응답과 실제 화면 첫 표시를 별개로 기록한다. Shopify도 [카트 총액의 추정 여부](https://shopify.dev/docs/api/storefront/latest/objects/CartCost)를 확인하고 판매자 권한이 있으면 [초안을 저장하지 않는 계산](https://shopify.dev/docs/api/admin-graphql/latest/mutations/draftOrderCalculate)을 대조에 쓸 수 있다.
3. **효과와 비용을 함께 센다.** 같은 상품·시각·조건에서 기존 안내와 복귀 시 재확인을 비교한다. 동의한 최초 복귀 전체 중 기한 안에 화면 금액과 가용 수량이 모두 맞은 비율을 본다. 화면 미관측, 틀린 안내, 유효한 혜택을 숨긴 건, 미복귀를 따로 보고한다. 매장별 추가 요청 수와 지연, [초안을 명시해 조회한](https://developer.woocommerce.com/2026/05/26/woocommerce-10-8-0-release/) 주문 증감, 재고 점유 시간과 쿠폰 사용 가능 횟수 변화를 대조한다. 의도하지 않은 주문 변경이나 보류가 발생하면 중단한다.

결제 시점의 가격 상승은 판매자 측 [`expected_total` 검사](https://github.com/woocommerce/woocommerce/blob/11.4.1/plugins/woocommerce/src/StoreApi/Routes/V1/Checkout.php#L1245-L1290)가 별도로 다룬다. 주문 제출 때 이 값을 보냈다면 서버 총액이 더 높을 때 409로 재확인을 요구한다. 이번 조회 범위에서는 결제 성공이나 가격 보장까지 판단할 수 없다.
