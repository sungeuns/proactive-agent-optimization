# 배송 포함 총액의 상한을 어디에 써야 할까

2026년 12월 27일 · [한 번의 조회 실험](rung-plan.ko.md) · [임시 매장 조건](rung-store-plan.ko.md) · [시간별 대조](rung-history-plan.ko.md)

**정확한 단가는 공개하고 배송비는 매장에서 계산할 수 있는 판매자에게, 카트를 열 시점을 고르는 별도 공지로 시험하자.** 기존 배송비 상한도 비교 대상이다. 판매자가 배송비를 공개할 수 있다면 정확한 금액을 쓰는 대조군을 유지한다. 배송비 추론 자체가 허용되지 않는 상품은 제외한다.

## 기존 필드가 표현하는 금액

| 경로 | 그대로 쓸 수 있는 정보와 한계 |
|---|---|
| Google Merchant Center | [상품 가격](https://support.google.com/merchants/answer/6324371?hl=ko)은 배송비를 분리한다. [배송비 지침](https://support.google.com/merchants/answer/6324484?hl=ko)은 정확한 비용을 제공할 수 없을 때 “고객이 지불할 비용과 동일하게 맞추거나 약간 더 높게 설정”하라고 안내하고 지나친 과대 책정에 따른 실적 저하를 경고한다. 임의로 올린 총액을 두 필드에 대입할 근거로 쓰지 않는다. |
| Schema.org와 Google 검색 | [`shippingRate`](https://schema.org/shippingRate)의 `MonetaryAmount.maxValue`와 통화로 목적지별 **배송비 상한**을 표현할 수 있다. Google도 [개별 상품](https://developers.google.com/search/docs/appearance/structured-data/merchant-listing)의 `shippingRate.maxValue`와 [배송 정책](https://developers.google.com/search/docs/appearance/structured-data/shipping-policy)의 조건별 최고 배송비를 지원한다. 정책의 주문액 범위에도 `maxValue`가 있으므로 소속 필드를 확인한다. [`highPrice`](https://schema.org/highPrice)는 여러 오퍼 중 최고가, [`maxPrice`](https://schema.org/maxPrice)는 가격 범위의 상단이다. 어느 쪽도 올림 간격을 알려주지 않는다. |
| OpenAI 상품 피드 | [상품 명세](https://developers.openai.com/commerce/specs/file-upload/products)의 `price`와 현재 `sale_price`는 상품가다. 선택 항목 `shipping_price`의 0은 무료, 공란은 미상이다. 명세는 배송 금액이 결제 총액 견적을 뜻하지 않는다고 밝힌다. [플러그인 결제 안내](https://developers.openai.com/commerce/guides/build-a-plugin)는 배송 정보와 현재 총액을 별도로 확인한다. 올림 상한을 피드의 청구액으로 보내지 않는다. |
| Shopify와 WooCommerce | Shopify의 [배송 옵션](https://shopify.dev/docs/api/storefront/latest/objects/CartDeliveryOption)은 `estimatedCost`, [카트](https://shopify.dev/docs/api/storefront/latest/objects/CartCost)는 `totalAmountEstimated`를 제공한다. 추정치는 결제 단계에서 바뀔 수 있어 상한으로 간주할 수 없다. [WooCommerce 카트](https://developer.woocommerce.com/docs/apis/store-api/resources-endpoints/cart/)에서는 현재 배송료·배송세·총액을 각각 읽어 검산한다. |

## 왜 배송비를 올릴 때와 결과가 다른가

단가 9,701원과 배송비 299원을 합하면 정확히 1만 원이다. 500원 단위로 배송비만 올려 더하면 10,201원이라 예산 1만 원인 기기는 지나친다. 총액부터 올리면 1만 원 그대로다. 반대로 단가 9,700원에 같은 배송비라면 실제 9,999원도 상한은 1만 원이다. 예산 9,999원인 기기가 놓친다. 같은 조건에서 **예산이 눈금의 배수일 때만 모든 총액에 대해 판정 일치가 보장**된다. 기존에 유효한 배송비 상한이 있다면 단가에 더해 바로 대조할 수 있다. 올림 규칙이 명시되지 않은 일반 상한으로 하한까지 추론할 수는 없다.

## 공개 전에 확인할 두 가지

1. **얼마나 드러나는가.** 단가가 P, 총액 상한이 V, 올림 간격이 g이면 정수 배송비 후보는 `max(0, V−g+1−P)`부터 `V−P`까지다. [매장 A의 X35](rung-store-plan.ko.md)는 63122에서 500원 눈금일 때 첫 회차 9,700원과 상한 10,500원으로 배송비가 301~800원이다. 셋째 회차 9,699원과 상한 10,000원으로는 0~301원이다. 두 회차에 같은 요금이라는 사실까지 알려지면 **301원 하나**로 좁혀진다. 100원·1,000원 눈금도 이 예에서 같다. 한 번의 공지만으로도 단가와 상한이 모두 9,500원이면 무료임을 알 수 있다. [Adobe Commerce의 최저 광고가 설정](https://experienceleague.adobe.com/en/docs/commerce-admin/catalog/products/pricing/product-price-minimum-advertised)처럼 실제 단가 노출도 제한하는 경우에는 별도 판매자 승인을 확인한다.
2. **어떤 카트에 적용되는가.** [WooCommerce 무료배송](https://woocommerce.com/document/free-shipping/)은 쿠폰 적용 전후 중 어느 금액으로 기준을 판정할지 설정할 수 있다. 예를 들어 기준 1만 원, 단가 1만 원, 쿠폰 100원, 유료 배송비 301원이면 설정에 따라 9,900원 또는 10,201원이 된다. 동일한 상한을 공유하면 한 번뿐인 조회를 잃을 수 있다.

## 첫 연동 제안

판매자가 기존 상품 파일을 만들 때 같은 원본에서 협력 에이전트용 문서를 따로 만든다. 비회원 단품 한 개, 배송 서비스와 지역, 세금·쿠폰 조건을 고정한다. 승인한 상품의 식별자·단가·상한·통화·눈금·적용 범위·재고·회차·만료를 담는다. 공개 전에 과거 공지와 대조해 요금이 드러나는 상품을 검토한다. 기존 플랫폼이 이 별도 문서를 자동 수신한다고 가정하지 않는다.

기기는 예산과 관심 목록을 로컬에 두고 상한이 예산 이내일 때만 새 카트를 조회한다. 실제 총액이 상한을 넘거나 조건이 다르면 표시를 보류하고 해당 공지를 다시 검증한다. [화면 시험](rung-screen-plan.ko.md)에서는 실제 카트 금액만 표시한다. 첫 기회 누락, 조회 조기 소진, 역산 가능한 사례와 판매자 재계산 비용을 각각 기록해 도입을 판단한다.
