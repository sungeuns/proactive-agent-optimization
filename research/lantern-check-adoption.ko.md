# 매장 웹훅이 조용하면 쿠폰이 여전히 한 번 남았을까

2026년 12월 28일 한국 시각 · [알림 화면 실험](lantern-refresh.ko.md) · [모바일 전송 방식](lantern-refresh-adoption.ko.md)

**매장 전체에 한 번 남았을 때만 알림을 앞당기려면, 매장이 마지막으로 그 조건을 확인한 시각이 필요하다.** 전체 한도 두 번 중 다른 결제가 한 번을 임시로 차지했다가 시간이 지나 풀리면 두 번 남는다. 그 사이 판매자가 쿠폰을 편집할 필요가 없다. [앞선 지연 실험](../results/measured/lantern-queue.json)에서는 마지막 조회 뒤 점유를 해제한 네 경우 모두 잘못 앞당겼다. 아래는 공개 문서와 구현을 검토한 결과다. 세 플랫폼에서 실사용자에게 발송한 비교 결과는 없다.

## 매장에서 확인할 수 있는 정보

| 경로 | 공식 자료에서 확인한 동작 | 도입 제안 |
| --- | --- | --- |
| WooCommerce 11.4.1 | [기본 웹훅 목록](https://raw.githubusercontent.com/woocommerce/woocommerce/11.4.1/plugins/woocommerce/includes/class-wc-webhook.php)에서 `coupon.updated`는 `woocommerce_process_shop_coupon_meta`와 `woocommerce_update_coupon`에 연결된다. [기본 전송 처리](https://raw.githubusercontent.com/woocommerce/woocommerce/11.4.1/plugins/woocommerce/includes/wc-webhook-functions.php)는 요청 종료 시 비동기 작업을 예약한다. 같은 웹훅과 인자로 가까운 시각에 이미 예약된 작업이 있으면 다음 예약을 생략할 수 있다. | 변경을 받으면 대기 중인 판단을 보류하고 다시 읽는다. 웹훅이 오지 않은 경우에도 표시 전 확인을 유지한다. 매장 훅 발생, 전송 예약, 에이전트 수신을 따로 센다. |
| Shopify | [할인 설정](https://shopify.dev/docs/api/admin-graphql/latest/objects/DiscountCodeBasic)의 `usageLimit`은 코드별 한도다. [개별 코드](https://shopify.dev/docs/api/admin-graphql/latest/objects/DiscountRedeemCode)의 `asyncUsageCount`도 비동기로 갱신돼 실제 사용 횟수와 다를 수 있다. | 두 숫자의 차가 1이어도 조기 알림은 보류한다. 희망 시각에 [카트 적용 여부](https://shopify.dev/docs/api/storefront/latest/objects/CartDiscountCode)와 [총액 및 추정 여부](https://shopify.dev/docs/api/storefront/latest/objects/CartCost)를 확인한다. 정확한 총액이 필요하면 추정액은 제외한다. |
| Adobe Commerce | [쿠폰 관리 안내](https://experienceleague.adobe.com/en/docs/commerce-admin/marketing/promotions/cart-rules/price-rules-cart-coupon)는 동시 사용 시 처리 지연으로 한도 초과가 가능하다고 설명한다. [장바구니 조회](https://developer.adobe.com/commerce/webapi/graphql/schema/cart/queries/cart)에서 적용 코드와 선택 배송 방법, 총액과 통화를 확인할 수 있다. | 동일한 상품·수량과 배송 조건에서 `applied_coupons`와 `prices.grand_total`을 확인한다. 이 결과로 마지막 한 장을 확보했다고 알리지 않는다. |

## WooCommerce에서 먼저 해 볼 일

1. **매장 내부에서만 계산한다.** [쿠폰 관리 API](https://developer.woocommerce.com/docs/apis/rest-api/v3/coupons/)의 `usage_count`와 `usage_limit`을 읽고, 한도가 있다면 [할인 검사 구현](https://raw.githubusercontent.com/woocommerce/woocommerce/11.4.1/plugins/woocommerce/includes/class-wc-discounts.php)처럼 유효한 임시 점유도 차감한다. [기본 저장소](https://raw.githubusercontent.com/woocommerce/woocommerce/11.4.1/plugins/woocommerce/includes/data-stores/class-wc-coupon-data-store-cpt.php)는 점유를 SQL로 기록하고 조회 당시 시각으로 집계한다. 쿠폰을 저장하지 않아도 점유가 만료될 수 있다. 저장소를 교체한 매장은 이 동작부터 대조한다.
2. **사용자가 선택할 수 있는 조건을 제한한다.** 매장이 공개를 허용한 행사에 대해 식별자, 확인 시각, 유효 기한과 ‘한 번 남음’ 여부만 전달한다. 관리 응답의 `used_by`에는 고객 ID나 비회원 이메일이 담길 수 있어 응답 전체를 전달하지 않는다. 잔여 횟수를 확인할 수 없는 매장에는 처음부터 정시 알림만 제공한다.
3. **전송을 기다린 뒤 다시 판단한다.** 에이전트가 동의와 중복 여부를 먼저 확인한다. 철회되면 조회도 중지한다. 앞당길 근거가 사라지면 원래 일정을 유지한다. 허용된 조회 횟수 안에서 [해당 고객의 카트](https://developer.woocommerce.com/docs/apis/store-api/resources-endpoints/cart/)로 대상 상품, 적용 쿠폰, 배송 포함 총액과 오류를 점검한다. 마지막 관측 이후에도 조건은 바뀔 수 있다.

## 독립 매장과 에이전트에서 검증할 가설

첫 행사에서는 고객에게 보내지 않고 **기존 매장 웹훅만 반영한 판단**, **기기 표시 직전 매장에 한 번 더 물은 판단**, **두 경로를 함께 쓴 판단**을 같은 변경 이력에서 대조한다. 가격과 카트 예산은 맞추고 추가 공개 조회 수를 기록한다. 판매자 편집, 결제 점유, 명시적 해제, 자연 만료, 실제 사용을 구분한다. 매장에 변화가 없는데 조기 알림을 막은 경우와 변화가 있었는데 놓친 경우를 함께 센다.

다음 행사에서는 동의한 사람마다 한 경로만 실제로 표시한다. 행사 중 유효한 기회가 있던 등록 전체에서 마감 전 정확한 최초 기기 표시 비율을 잰다. 매장 확인과 표시 사이에 바뀐 건, 표시 확인 불가, 정시로 돌아가 성공한 건, 유효 표시당 매장 요청 수를 별도로 남긴다. 매장과 기기의 시계 오차로 순서가 불분명한 건은 미확인으로 둔다.
