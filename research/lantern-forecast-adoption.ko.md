# 내일의 할인가가 오늘의 가격으로 읽히지 않게 하려면

2026년 12월 28일 한국 시각 · 판매자용 공개 문서 조사 · [반복 할인 실험](lantern-bridge.ko.md) · [기존 매장 파서 비교 계획](lantern-forecast-compat-plan.ko.md)

**첫 도입 대상으로 이미 할인을 예약하고 상품별로 현재가를 제공하는 매장을 권한다.** 차 한 상자가 오늘 10,000원이고 내일 9,000원이 될 예정이라면, 현재 가격은 10,000원으로 유지한다. 매장이 예고 공개를 승인한 경우에만 에이전트가 내일 재확인할 시각을 제공한다. 내일 행사가 취소돼 정상가가 유지되면 9,500원 이하를 요청한 사람에게는 알리지 않는다.

[Adobe의 발표](https://news.adobe.com/news/2026/12/adobe-unveils-new-tools)도 동의를 전제로 에이전트에 제공할 상품·가격과 허용할 행동을 판매자가 정한다고 설명한다. 이 프로젝트에서 추가로 측정할 가치는 **기존 가격 추적기의 조기 알림을 막으면서, 관심을 등록한 사람이 마감 전에 확인한 기회를 얼마나 늘리는가**다.

## 한 매장의 행사 정보를 채널마다 다르게 보내야 하는 이유

| 경로 | 공식 문서에서 확인한 동작 | 매장에서 확인할 것 |
|---|---|---|
| Google Merchant Center 상품 피드 | [적용 기간 없이 정상가와 할인가를 제출하면 할인가가 즉시 적용된다](https://support.google.com/merchants/answer/6324471?hl=en). [할인가 적용 기간](https://support.google.com/merchants/answer/6324460?hl=en)은 반복할 수 없는 필드다. | 미래 가격에 기간이 빠지거나 잘못된 경우 전송을 보류한다. 같은 옵션의 다음 행사까지 한 행에 합치지 않는다. |
| Google 검색용 상품 페이지 | [2026년 7월 7일 갱신](https://developers.google.com/search/updates)된 [판매자 목록 안내](https://developers.google.com/search/docs/appearance/structured-data/merchant-listing#sale-duration)는 현재 할인가가 담긴 `Offer`에 시작·종료를 표시한다. 할인가를 `PriceSpecification`에 넣을 때는 그 객체에 `validFrom`과 `validThrough`를 쓴다. | 상품 피드 표에 대응하는 Schema.org 속성이 없다고 적혀 있어도 검색용 페이지에는 가격 기간을 기술할 수 있다. 예정 가격을 첫 번째 `Offer.price`로 올려도 다른 판독기가 기간까지 검사한다는 보장은 없다. |
| OpenAI 상품 탐색용 표준 파일 | [상품 피드 규격](https://developers.openai.com/commerce/specs/file-upload/products)은 `sale_price`를 현재 할인가로 정의한다. 날짜를 올려도 가격·재고 변경이 예약되지 않는다. [제출 안내](https://developers.openai.com/commerce/guides/submit-product-feeds)는 신원 확인 후 전체 목록을 보내고, 구매 시점의 제안은 매장 또는 플러그인이 확인하도록 설명한다. | 같은 `item_id`를 유지하며 시작과 종료 때 현재가와 재고를 갱신한다. 표준 파일의 기본 대상은 미국이다. 한국 원화 실험이 한국 매장 연동을 입증하지 않는다. |
| OpenAI 광고 상품 피드 변경 API | [기존 할인의 기간 변경](https://developers.openai.com/ads/reference/resources/feeds/methods/patch_product_feed_products)에서는 시작과 종료를 모두 포함한다. 두 날짜를 생략하면 기존 기간이 남는다. [처리 결과 안내](https://developers.openai.com/ads/product-feeds)에 따르면 접수 뒤 비동기로 반영된다. | 두 필드 삭제만으로 취소 처리됐다고 판단하지 않는다. 접수 시각과 실제 반영 시각을 따로 남긴다. |

**같은 마감 시각을 복사하면 판정이 달라질 수 있다.** [Google Merchant API의 상품 할인 기간](https://developers.google.com/merchant/api/reference/rest/products_v1/ProductAttributes)은 [시작 포함·종료 제외](https://developers.google.com/merchant/api/reference/rest/Shared.Types/Interval)다. 두 API에 종료를 똑같이 한국 시각 오후 3시로 적었다면 정각은 Google 상품 기간 밖이고 위 광고 API의 기간 안이다. 실제 노출 여부와 별개로, 매장이 마지막 유효 시각과 최초 무효 시각 중 무엇을 제공했는지 먼저 확인한다. 초 단위로 임의 반올림하면 짧은 행사에서 기회를 잃거나 만료 뒤까지 연장할 수 있다.

## 매장 한 곳에서 먼저 검증할 순서

1. **공개할 수 있는 정보만 고른다.** [Google의 프로모션 표시 기간](https://support.google.com/merchants/answer/13861050?hl=en)은 해당 채널의 대외 표시 시점을 정한다. 다른 채널에 미리 공개할지는 판매자에게 별도로 확인한다. 할인 시각만 공개해도 행사 계획이 드러날 수 있다. 미승인 시각·회원별 조건·비공개 할인 코드는 공개 HTML과 부가 파일 양쪽에서 제외한다.
2. **같은 페이지를 기존 도구로 먼저 읽는다.** 화면의 현재가와 구조화된 현재가를 맞추고, 허용된 예고 문구의 시작과 끝을 [HTML의 `time datetime`](https://html.spec.whatwg.org/multipage/text-level-semantics.html#the-time-element)으로 표시한 판도 만든다. 이 요소는 시각을 기계가 읽을 수 있게 한다. 어떤 옵션을 언제 확인할지는 연동 당사자가 정한다. [Google의 자동 갱신](https://support.google.com/merchants/answer/12157888?hl=en)은 마크업이 불완전할 때 본문에서도 가격을 추출할 수 있다. 예고 금액을 본문에만 옮겨도 조기 인식 위험이 사라진다고 가정하지 않는다.
3. **실제 적용 여부를 다시 확인한다.** 예를 들어 Shopify에서 [자동 할인 설정](https://shopify.dev/docs/api/admin-graphql/2026-10/objects/DiscountAutomaticBasic)을 읽는 매장 앱에는 `read_discounts` 권한이 필요하다. 할인 자체의 기간과 할인을 추가·제거하는 배포 일정이 다를 수 있다. 매장 쪽에서 대상 옵션과 최소 수량을 확인하고, 허가받은 개인 장바구니에서 [품목별 적용액](https://shopify.dev/docs/api/storefront/2026-10/interfaces/CartDiscountAllocation)과 배송비를 포함한 합계를 확인한다. 관리자 권한을 개인 에이전트에 넘길 필요가 없다.
4. **현재 경로를 유지하고 추가 경로의 외부 발송을 끈다.** 동일한 예고 문구의 일반 HTML과 기계 판독 시각을 더한 HTML을 같은 조회 한도로 대조한다. 등록 직후, 예고 수정 직후, 할인 중, 만료 직후에 기존 판독기의 현재가도 함께 기록한다. 기존 알림이 앞당겨져 오보가 생기면 배포를 중단한다. 시간 정보를 얻은 건수, 실제 가격이 맞은 건수, 마감 전에 기기에서 확인한 건수는 분리한다.

위 표는 각 채널의 문서상 입력 규칙을 비교했다. 해당 업체 계정에 상품을 올리거나 검색 결과, 광고 송출, 소비자 기기의 알림을 관측하지 않았다.
