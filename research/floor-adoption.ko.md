# 판매자가 배송 포함 결제액의 하한을 보장할 수 있는가

2026년 12월 26일 공식 문서·공개 스키마 확인. [기존 알림 비교](positioning.md)와 [개인 견적 API](quote-adoption.ko.md)에서 한 단계 앞선 질문이다. **개인 견적을 생략해도 첫 유효 할인을 놓치지 않는다고 언제 판단할 수 있는가?**

판매자가 실제로 강제하는 최소 주문액은 제한된 조건에서 근거가 된다. 조사한 상품 피드와 가격 알림에는 모든 고객의 중복 할인과 지역별 배송비를 일정 기간 포괄한다고 명시하는 공통 필드를 찾지 못했다.

고정된 판매자·상품 옵션·수량·배송권역·통화·유효기간에 모든 허용 구매자와 할인·배송 조합의 결제액이 `L` 이상이어야 한다. 사용자가 배송 포함 `B` 이하를 원한다면 **`L > B`일 때만** 이 근거로 조회를 생략한다. `L`에 실제로 살 수 있을 필요는 없다. 반면 9만 원에 살 수 있는 경로 하나를 찾으면 실제 최솟값이 9만 원 *이하*라는 것만 알 수 있다. 숨은 코드로 8만 원에도 살 수 있다면 한도 8만 5천 원의 감시를 잘못 거르게 된다.

## 기존 기능 중 가장 가까운 것

| 공식 기능 | 무엇을 재사용할 수 있나 | 조회 생략 전 필요한 확인 |
|---|---|---|
| [Google Merchant Center 회원 혜택](https://support.google.com/merchants/answer/12922446?hl=en) | `loyalty_program.price`에 상시 회원가와 함께 적용할 수 있는 계절 행사까지 반영한 최저 회원가를 요구한다. 등급, 회원가 적용 기간, 회원 배송 라벨도 있다. | 적용 국가·등급의 범위가 있다. 일본 판매자에 대해서는 포인트만 해당한다고 명시한다. 회원·비회원·개인 쿠폰과 지역별 배송 예외를 전부 포괄하는지 별도로 확인한다. |
| [Google 자동 가격 조정 최저가](https://support.google.com/merchants/answer/10071801?hl=en)와 [배송료](https://support.google.com/merchants/answer/6324484?hl=en) | `auto_pricing_min_price`로 Google의 가격 제안·자동 할인 범위를 제한한다. 배송료는 제외한다. | [결제 지침](https://support.google.com/merchants/answer/9158778?hl=en)은 장바구니 행사로 더 낮은 가격을 허용한다. 배송료는 실비보다 조금 높여 제출할 수도 있다. 두 값을 단순히 더하면 실제 하한을 초과할 수 있다. |
| [Amazon 판매자 가격 변경 통지](https://raw.githubusercontent.com/amzn/selling-partner-api-models/main/schemas/notifications/AnyOfferChangedNotification.json) | `LowestPrices`에 상품 상태·이행 채널별 `LandedPrice`, 표시가와 배송료를 함께 보낸다. [별도 가격 API](https://raw.githubusercontent.com/amzn/selling-partner-api-models/main/models/product-pricing-api-model/productPricing_2022-05-01.json)의 `listingPrice`는 배송·포인트·판촉을 제외하며 개별 행사 후 가격도 표현할 수 있다. | 이미 배송 포함 최저가 변경 통지가 있다. 해당 판매자용 스키마에서 모든 개인의 중첩 혜택을 정해진 기간 보장하는 선언은 확인하지 못했다. |
| [Schema.org lowPrice](https://schema.org/lowPrice)와 [minPrice](https://schema.org/minPrice) | 각각 집계한 오퍼와 가격 범위의 최솟값이다. [가격 명세](https://schema.org/PriceSpecification)에 회원 등급과 유효기간을 붙일 수 있다. | [Google 상품 스니펫](https://developers.google.com/search/docs/appearance/structured-data/product-snippet)은 판매자별 오퍼 집계와 상품 변형을 구별한다. 표시되지 않은 자격·조합까지 배제한다는 의미를 덧붙이면 안 된다. |
| [UCP Catalog 2026-08-25](https://ucp.dev/2026-08-25/specification/shopping/catalog/)와 [할인 확장](https://ucp.dev/2026-08-25/specification/shopping/extensions/discount/) | `price_range.min`은 상품 변형 전체의 가격 범위다. 자격 등은 결제 단계에서 확인하며 `discounts.applied`는 해당 세션에서 실제 적용한 코드·자동 할인을 나타낸다. | 특정 옵션의 모든 사용자에 대한 증명으로 확대할 수 없다. 추가 보장은 [UCP의 확장 협상](https://ucp.dev/2026-08-25/specification/overview/)에 따라 사업자 소유 역도메인 이름으로 별도 구현할 수 있다. 양쪽의 지원이 필요하다. |

## 처음 도입할 매장

1. **실제로 강제하는 주문 규칙부터 쓴다.** [Adobe Commerce 최소 주문액](https://experienceleague.adobe.com/en/docs/commerce-admin/config/sales/sales)은 소계 제한과 할인·세금 포함 설정을 제공한다. 상품 한 개만 주문하고 할인 후 모든 구매에 최소 소계가 강제되며 이후 추가 감액이 없다면 그 값은 보수적인 하한이다. 장바구니 전체의 최소액을 묶음 속 개별 상품에 배분하지 않는다. [최저 광고가](https://experienceleague.adobe.com/en/docs/commerce-admin/catalog/products/pricing/product-price-minimum-advertised)는 더 싼 실판매가가 숨겨질 수 있어 제외한다.
2. **할인 경로를 빠짐없이 확인할 수 있는 범위만 넓힌다.** [Shopify의 조합 규칙](https://help.shopify.com/en/manual/discounts/discount-combinations)처럼 상품·주문·배송 할인이 차례로 적용될 수 있다. 중첩 할인 상한과 개인 예외를 확인할 수 없으면 보류한다. 배송료가 음수가 되지 않는다는 보장만 있으면 최소 배송료를 0으로 둔다. [실험 매장](floor-seller-plan.ko.md)에서는 쿠폰 생략과 다른 배송 방법·하위 지역까지 반례를 찾는다. 한 건의 위반이면 해당 범위의 사용을 중단한다.
3. **사용자 한도와 자격은 에이전트에 둔다.** 판매자는 보장 범위·하한·시작과 만료·규칙 버전을 공개한다. 비공개 행사가 드러날 우려가 있으면 하한을 더 낮춰 공개하거나 보류할 수 있다. 더 싼 조건이 발효되기 전에 기존 보장이 끝나야 한다. 변경 통지를 놓친 기기까지 이 기간을 보장할 수 없거나 적용 범위·버전을 확인하지 못하면 허가된 개인 확인으로 돌아간다. [첫 적격일 재생](floor-history-plan.ko.md)에서 확인 횟수와 함께 첫 기회 누락을 비교한다.

## 누가 실제로 쓰나

[Google Shopping](https://support.google.com/googleshopping/answer/13971184?hl=en)은 옵션과 목표가 추적·알림을, [Amazon Alexa for Shopping](https://www.aboutamazon.com/news/retail/alexa-for-shopping-ai-assistant)은 목표가 알림과 자동 구매를 지원한다. [Adobe의 12월 16일 발표](https://news.adobe.com/news/2026/12/adobe-unveils-new-tools)와 [AEM 릴리스 노트](https://experienceleague.adobe.com/en/docs/experience-manager-sites-optimizer/content/documentation/release-notes)는 에이전트 행동 분석·사이트 개선을 다루며 Commerce Business Agent는 동의에 따른 상품과 가격·행사 제공까지 설명한다.

확인한 자료에서 이들 서비스가 외부 판매자의 하한 선언으로 개인 조회를 생략한다는 근거는 찾지 못했다. 첫 적용처는 판매자의 규칙 엔진과 협력 에이전트를 함께 검증할 수 있는 매장이다. 기존 피드는 후보 변경 감지에 쓰고, 하한 보장만 별도로 대조한다. [기존 모형](quote-filter.ko.md)의 큰 절감 폭에는 상품별 할인 범위를 아는 효과가 포함돼 있으므로 배송 하한만 추가한 효과도 분리해 보고한다.
