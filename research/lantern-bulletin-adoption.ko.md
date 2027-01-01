# 새 쿠폰을 발견하려면 판매자가 무엇을 더 표시해야 할까

2026년 12월 28일 한국 시각. **판매자가 이미 쓰는 공지에서 같은 상품·코드·마감을 한 묶음으로 읽을 수 있게 하는 실험을 먼저 권한다.** 상품이 많고 행사표가 있는 판매자는 기존 표에서 공개를 허용한 행만 내보내는 편이 자연스럽다. 두 방식의 실제 설치 시간과 유지 비용은 아직 측정하지 않았다.

## 이미 있는 정보의 쓰임새

| 판매자 자료 | 연결할 수 있는 정보와 남는 확인 |
|---|---|
| [WooCommerce 매장 공지](https://woocommerce.com/document/woocommerce-customizer/store-notice/) | 사이트 전체에 같은 문구가 노출될 수 있다. 공지를 지워도 쿠폰이 자동 종료되지 않는다. 현재 방문한 페이지의 상품에 해당한다고 추정하지 말고 명시된 적용 상품을 대조한다. [기본 쿠폰 설정](https://woocommerce.com/document/coupon-management/)의 내부 설명에는 고객 정보가 들어갈 수 있으므로 이를 공지로 복사하지 않는다. |
| [Schema.org Offer](https://schema.org/Offer) | `itemOffered`와 매장별 [SKU](https://schema.org/sku), `validFrom`·`validThrough`로 상품과 기간을 나타낼 수 있다. [priceValidUntil](https://schema.org/priceValidUntil)은 가격의 기한이다. [discountCode](https://schema.org/discountCode)의 적용 유형으로는 `Order`만 기재돼 있다. `Offer.discountCode`를 아무 에이전트나 읽을 수 있다고 가정하면 안 된다. |
| [Google Merchant Center 프로모션 사양](https://support.google.com/merchants/answer/2906014?hl=en) | 특정 상품 행사는 `item_id` 필터 또는 상품표의 `promotion_id`로 대상을 연결한다. 행사 ID와 고객이 입력하는 `generic_redemption_code`를 구분한다. [데이터소스 FAQ](https://support.google.com/merchants/answer/13507032?hl=en)에 따르면 사전 검증이 가능한 시점과 공개 시작 시점이 다를 수 있다. |
| [Gmail 프로모션 메일](https://developers.google.com/workspace/gmail/promotab/reference) | 메일용 `DiscountOffer`는 선택 필드로 `discountCode`와 `availabilityEnds`를 지원한다. 코드 형식은 대문자 영숫자 4~20자다. WooCommerce가 받는 일부 특수 문자가 여기에는 맞지 않는다. 메일용 주석만으로 특정 상품·옵션의 적용 여부나 웹 공개 권한을 확정할 수 없다. |
| [UCP 할인 확장](https://ucp.dev/2026-04-08/specification/discount/) | 프로필은 매장이 어떤 거래 단계에서 할인을 지원하는지 알려 준다. 코드를 발견한 뒤 카트에서 `codes`와 `applied`, 경고를 대조한다. 매장의 할인 기능 지원만으로 새 공용 코드가 발행됐다고 판단할 수 없다. |

## 도입 순서와 비교 방법

1. **공지가 한 곳이라면** 사람이 읽는 할인 문구에 대상 상품과 정확한 종료 시각을 함께 보여 준다. 그 문구를 생성한 동일 자료로 요소 하나에 식별용 속성을 붙이는 방법을 비교한다. [HTML 표준](https://html.spec.whatwg.org/multipage/dom.html#custom-data-attribute)은 `data-*`를 페이지·애플리케이션 내부 확장으로 설명한다. 참여한 도구 사이에서만 통하는 약속으로 명시하고, 화면에 보이는 코드와 다르면 자동 적용을 멈춘다.
2. **상품별 JSON-LD가 있다면** 매장과 SKU가 일치하는 제안의 기간을 활용한다. 별도 코드 필드를 추가할 때는 해석 규칙과 버전을 공개한다. 여러 행사에 같은 상품이 연결되면 각 행사와 코드를 따로 검증한다.
3. **이미 상품표와 행사표를 운용한다면** 매장·판매 채널·대상 상품을 연결하고 판매자가 외부 공개를 허락한 공용 코드만 내보낸다. 공개와 사용이 동시에 가능한 기간에만 개인 카트를 확인한다. [기존 표 연결 실험](promo-sources.ko.md)과 [시간대 시험](promo-times.ko.md)에서 확인한 중복과 시각 경계를 포함한다.

효과를 비교할 때는 보통 HTML과 구조화된 공지에 같은 사실을 담고 게시·조회 시각, 카트 기회와 화면 마감을 맞춘다. 새 급행 알림이나 추가 조회를 허용한 경우는 따로 집계한다. 채택 가능성은 첫 연동에 걸린 시간, 한 번 수정할 때 손대는 곳의 수, 잘못 연결된 코드와 놓친 행사의 수로 검증한다. 공개 자료만으로 채택률이나 유효 알림률은 알 수 없다.
