# 할인 종료 시각을 에이전트에 전달하는 방법

**판매자에게 새 문구를 요청하기 전에 판독기가 받는 데이터를 확인한다.** 기존 할인 일정에 접근할 수 있으면 그 값을 재사용한다. 공개 페이지만 읽는 경우에는 원본 HTML이나 JSON-LD를 받을 수 있는지부터 확인한다.

2026-12-26 한국 시각 기준으로 아래 공식 문서와 [실험 사전 계획](holdout-plan.ko.md)을 대조했다. 외부 상점이나 계정으로 동작을 시험하지 않았다.

## 도구가 판독기에 넘길 수 있는 정보

| 수집 경로 | 문서에 명시된 출력 | 연동 시 확인할 점 |
| --- | --- | --- |
| [OpenClaw `web_fetch`](https://docs.openclaw.ai/tools/web-fetch) | 본문을 추출해 기본값인 `markdown` 또는 `text`로 반환한다. | 두 모드 모두 HTML 원문이나 JSON-LD 전달을 보장하지 않는다. 결과 잘림과 캐시 사용 여부를 확인한다. 기본 캐시 15분은 실험의 5초 행사보다 길다. |
| [MCP 참조 서버 Fetch](https://github.com/modelcontextprotocol/servers/blob/main/src/fetch/README.md) | 기본적으로 HTML을 Markdown으로 변환한다. `raw=true`는 HTTP 응답 본문을 그대로 읽는다. 두 모드 모두 페이지 자바스크립트를 실행하지 않는다. | 서버가 보낸 HTML에 JSON-LD가 있으면 원문에서 파싱할 수 있다. 기본 반환량은 5,000자이므로 필요하면 `start_index`로 이어 읽는다. |
| [Firecrawl Scrape API 직접 호출](https://docs.firecrawl.dev/features/scrape) | `markdown`, 정리한 `html`, 원본 `rawHtml`을 선택할 수 있다. HTML의 JSON-LD는 크기 제한 내에서 파싱해 `data.metadata.jsonLd`로 제공한다. | 연동 코드가 메타데이터까지 넘기는지 확인한다. OpenClaw가 Firecrawl을 보조 수단으로 사용해도 두 도구의 반환 형식은 따로 확인한다. |

## 판매자가 이미 관리하는 기한

- **WooCommerce** 판매자 권한이 있으면 [상품 REST API v3](https://developer.woocommerce.com/docs/apis/rest-api/v3/products/)에서 SKU별 `sale_price`, `date_on_sale_from_gmt`, `date_on_sale_to_gmt`를 확인한다. [공개 상품 API 예시](https://developer.woocommerce.com/docs/apis/store-api/resources-endpoints/products/)에는 가격과 할인 여부가 있지만 할인 종료 필드는 없다. 쿠폰·배송비가 반영된 금액은 [장바구니 API](https://developer.woocommerce.com/docs/apis/store-api/resources-endpoints/cart/)의 `totals.total_price`와 배송비 계산 여부를 따로 확인한다.
- **Google Merchant Center** 판매자는 [할인가 적용일](https://support.google.com/merchants/answer/6324460?hl=ko)로 시작과 종료를 Google에 제출할 수 있다. Google은 `sale_price_effective_date`에 대응하는 Schema.org 속성을 지정하지 않는다. [Merchant API의 `salePriceEffectiveDate`](https://developers.google.com/merchant/api/reference/rest/products_v1/ProductAttributes?hl=en)에는 [시작을 포함하고 종료를 제외하는 구간](https://developers.google.com/merchant/api/reference/rest/Shared.Types/Interval)을 쓴다. 이 일정을 이미 관리한다면 페이지도 같은 원천에서 생성할 수 있다.

## 공개 페이지에 적용할 때

[Schema.org의 `Product.offers`](https://schema.org/offers)에 할인 제안을 담는 B에서는 [`Offer.validThrough`](https://schema.org/validThrough)에 시간대와 초를 포함한 `DateTime`을 쓸 수 있다. [`priceValidUntil`](https://schema.org/priceValidUntil)은 날짜만 받는다. `validThrough` 정의만으로 종료 순간의 포함 여부를 단정하기 어려우므로 판매자와 판독기 개발자가 종료 시각을 할인 기간에 포함할지 미리 정한다.

C의 [`time datetime`](https://html.spec.whatwg.org/multipage/text-level-semantics.html#the-time-element)은 시각을 기계가 읽을 수 있게 표현한다. 어느 상품의 할인 마감인지는 주변 문맥에서 확인해야 한다. 본문만 전달되는 환경에서는 기존 문구 A에서 상품 코드·현재가·기한이 함께 남는지 먼저 확인한다. D는 세 값을 한 줄에 모으고 판독기에 그 문법을 미리 알려 준 실험용 약속이다. 다른 에이전트가 자동으로 인식한다고 가정할 근거는 없다.
