# 상품 페이지에서 에이전트가 가격 조회 방법을 찾게 하려면

2026년 12월 27일 · Signpost 도입 제안 · WordPress 7.2와 WooCommerce 11.4.1 기준

**사용자가 이미 보고 있는 상품 페이지 한 장에서 시작한다.** 매장은 비회원이 읽을 수 있는 상품과 조회 방법을 공개한다. 에이전트는 사용자가 지정한 상품·예산·기한을 기기에 보관하고 허락한 기간에만 확인한다. 판매자가 페이지에 링크를 추가해도 구독 권한과 알림 권한은 생기지 않는다.

## 판매자가 추가하는 링크

```html
<link rel="service-desc" type="application/json" data-offerwatch="v1"
      href="https://shop.example/wp-json/offerwatch/v1/signpost"
      data-coverage="item" data-id="123" data-sku="X03"
      data-prices="https://shop.example/wp-json/offerwatch/v1/prices"
      data-until="1798401600">
```

[Signpost 실험 플러그인](../woocommerce/offerwatch-signpost/offerwatch-signpost.php)은 두 주소를 [WordPress의 rest_url()](https://developer.wordpress.org/reference/functions/rest_url/)로 생성한다. 고정 주소 설정에 따라 URL이 달라진다. [실험용 판독기](../tools/signpost.cjs)는 로컬 출처 `http://offerwatch.invalid`에서 `/index.php?rest_route=/offerwatch/v1/…`와 `/wp-json/offerwatch/v1/…` 두 형식만 허용한다. `GET /offerwatch/v1/signpost`는 서비스 설명 한 개를 반환하고 기존 `GET /offerwatch/v1/prices` 조회 방법을 가리킨다. 예시의 상품과 만료 시각은 가상이다. 기본값인 `item`은 선택한 상품에만 붙는다. 별도로 켜는 `store` 표시는 매장에 목록이 있다는 뜻이라 현재 상품의 ID와 SKU를 싣지 않는다. 다른 상품을 따로 지정하면 `reuse`로 같은 매장의 조회 주소만 재사용할 수 있다. 만료는 연장하지 않고 현재 목록에서 새 상품의 ID·SKU·재고를 다시 확인한다.

- **공통으로 해석할 수 있는 의미**는 기계가 읽는 서비스 설명이다. [IANA의 링크 관계 목록](https://www.iana.org/assignments/link-relations/link-relations.xhtml)과 [RFC 8631 §4.2](https://www.rfc-editor.org/rfc/rfc8631.html#section-4.2)에 `service-desc`가 등록돼 있다. 연결 대상에는 서비스가 제공하는 동작과 형식을 설명한다. 가격 행 자체와 구독 실행 주소는 이 용도에 맞지 않는다.
- **이 프로젝트의 약속**은 `data-offerwatch="v1"`, 같은 설명을 압축한 추가 속성, 응답 형식과 두 경로다. [HTML의 사용자 정의 데이터 속성](https://html.spec.whatwg.org/multipage/dom.html#custom-data-attribute)은 해당 앱 안에서 쓰는 정보다. 전용 판독기가 이를 활용할 수 있다. 다른 개발자가 구현할 때는 JSON 설명을 기준으로 삼고, 두 표현이 충돌하면 사용을 중지한다. [HTML 링크 확장 규칙](https://html.spec.whatwg.org/multipage/links.html#other-link-types)은 IANA 등록과 별개다. 브라우저의 자동 지원이나 기존 개인 에이전트의 채택은 전제하지 않는다.
- **기존 링크를 그대로 둔다.** [WordPress의 HTML 출력](https://developer.wordpress.org/reference/functions/rest_output_link_wp_head/)과 [HTTP 헤더](https://developer.wordpress.org/reference/functions/rest_output_link_header/)에서 `https://api.w.org/`는 REST 색인을 가리킨다. `alternate`와 JSON 조합은 현재 문서의 [대체 표현](https://html.spec.whatwg.org/multipage/links.html#link-type-alternate)에 이미 쓰인다. 첫 JSON 링크를 무조건 따르지 않는다. [WordPress 검색 절차](https://developer.wordpress.org/rest-api/using-the-rest-api/discovery/)에서 색인의 네임스페이스와 경로를 확인해도 해당 상품이 공개 대상인지는 별도로 검사한다.

## 기존 상점과 함께 쓰는 방법

[WooCommerce Store API](https://developer.woocommerce.com/docs/apis/store-api/resources-endpoints/products/)는 공개 상품의 검색과 상세 조회에 쓸 수 있다. [WooCommerce 11.4](https://developer.woocommerce.com/2026/12/17/woocommerce-11-4-release-notes/)에는 판매자가 활성화하는 [UCP API](https://developer.woocommerce.com/docs/apis/store-api/ucp/)도 있다. UCP는 `/.well-known/ucp`의 서비스 주소와 기능 선언을 읽어 카탈로그 검색·상품 조회·카트 등을 이용한다. 이 프로필을 덮어쓰거나 상품이 검색된 사실만으로 가격 감시 권한을 추론하지 않는다.

[로컬 실험의 고정 배포본](../optional/woo/runtime.py) 두 개의 해시를 확인하고 소스를 대조했다. WordPress의 `wp-includes/rest-api.php`에 위 두 링크가 있다. WooCommerce의 `FeaturesController.php`에서 UCP 기본값은 꺼짐이고, `UcpDiscovery.php`는 활성화된 매장에 탐색 문서를 제공한다. `StoreApi/Utilities/Ucp/Utils.php`의 [프로토콜 버전](https://ucp.dev/2026-04-08/specification/overview/)은 2026-04-08이다. 이 버전의 카탈로그·카트·결제·할인 선언에서 Signpost 감시 구독은 확인되지 않았다.

[Prices 실험 플러그인](../woocommerce/offerwatch-prices/offerwatch-prices.php)은 로컬 단일 매장, 비회원, 원화 단순 상품, 세금 비활성 조건에서 판매자가 선택한 목록을 최대 30분 공개한다. 각 응답은 최대 30초 유효하다. 이는 상품 단가와 구매 가능 여부다. 배송 포함 한도를 약속하려면 별도 카트 확인이 필요하다. 이 실험 설정을 실제 매장에 그대로 배포하는 단계는 남아 있다.

## 도입 순서와 검증 기준

1. **매장 한 곳과 독립 판독기 두 개로 시작한다.** 실제 상품 HTML, 설명 URL, 가격 목록의 상품 ID·SKU가 같은지 확인한다. 비회원 요청에 로그인 정보나 개인 예산을 싣지 않는다. 기본·일반 고정 주소, REST 색인만 있는 페이지, 다른 JSON 링크와 섞인 페이지, 공개 중단·만료·상충하는 링크도 시험한다. 오인식과 무단 등록은 건수로 따로 공개한다.
2. **페이지를 떠난 뒤의 결과를 잰다.** 같은 할인 일정과 요청 예산으로 일반 상품 페이지, Store API, 설명 링크, 앱 전용 압축 속성을 비교한다. 발견 성공률, 첫 유효 관측까지의 요청 수, 행사 종료 전 정확히 한 번 표시된 비율, 잘못된 알림, 철회 후 조회를 구분한다. 발견에 실패한 경우도 알림률 분모에 남긴다.
3. **채택 범위를 넓힐 때만 채널을 추가한다.** HTML을 읽지 않는 기기에는 같은 서비스 설명을 HTTP `Link`로 알릴 수 있다. 전용 관계를 만들 때는 [RFC 8288 §3.3](https://www.rfc-editor.org/rfc/rfc8288.html#section-3.3)에 따라 절대 URI를 사용한다. 사이트 전체의 여러 API를 모으려면 [RFC 9727의 API 카탈로그](https://www.rfc-editor.org/rfc/rfc9727.html)를 검토한다. [WebMCP 초안](https://webmachinelearning.github.io/webmcp/)은 열린 페이지에서 도구를 제공할 후보이며, 탭을 닫은 뒤의 일정과 사용자 허락은 에이전트가 관리해야 한다.

[Adobe의 12월 16일 발표](https://news.adobe.com/news/2026/12/adobe-unveils-new-tools)와 [AEM 릴리스 노트](https://experienceleague.adobe.com/en/docs/experience-manager-sites-optimizer/content/documentation/release-notes)는 개인 에이전트의 방문과 과제 수행, 사이트 개선, 상품·프로모션 제공을 다룬다. 이 두 자료에서 같은 상품·행사·요청 예산으로 페이지 이탈 후 알림의 성공률을 비교한 수치는 찾지 못했다. 그 수치를 재현 가능하게 공개하는 것이 이 프로젝트에서 검증할 차별점이다.
