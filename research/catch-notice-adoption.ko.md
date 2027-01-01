# WooCommerce 상품 목록 한 번으로 여러 할인의 마감 확인하기

2026년 12월 29일 · WordPress 7.2 · WooCommerce 11.4.1 · [화면 시험 계획](catch-notice-plan.ko.md) · [매장 비용 비교](catch-notice-shop.ko.md) · [판매자 코드](../tools/offerwatch_catch_notice.php)

**판매자 내부 서비스라면 기존 관리 API부터 쓴다. 외부 비서가 여러 상품을 한 번에 재확인해야 하고, 누구에게나 그 기간을 공개해도 되는 매장에만 목록 확장을 제안한다.** 여기서 한 번은 같은 매장의 상품 목록 GET 한 번이다. 사용자가 지불할 합계, 할인 취소 통지, 화면 표시는 별도로 확인해야 한다.

## 확장을 설치하기 전에

| 이미 있는 경로 | 여러 상품의 정확한 마감을 얻을 수 있는가 |
|---|---|
| 판매자용 [REST API v3 상품 목록](https://developer.woocommerce.com/docs/apis/rest-api/v3/products/) | 가능하다. `GET /wp-json/wc/v3/products?include=41,42&per_page=2`로 두 상품의 `date_on_sale_from_gmt`와 `date_on_sale_to_gmt`를 읽는다. [인증이 필요한 경로](https://developer.woocommerce.com/docs/apis/rest-api/)다. 미설정 값, 미래 일정과 현재 할인 여부를 구분하고 계정 키는 판매자 안에 둔다. |
| 공개 [Store API 상품 목록](https://developer.woocommerce.com/docs/apis/store-api/resources-endpoints/products/) | 기본 [상품 스키마](https://raw.githubusercontent.com/woocommerce/woocommerce/11.4.1/plugins/woocommerce/src/StoreApi/Schemas/V1/ProductSchema.php)에는 가격과 할인 여부가 있고 마감 필드가 없다. [collection-data](https://developer.woocommerce.com/docs/apis/store-api/resources-endpoints/product-collection-data/)는 가격 범위 등 집계를 준다. [기본 batch 경로](https://github.com/woocommerce/woocommerce/blob/11.4.1/plugins/woocommerce/src/StoreApi/Routes/V1/Batch.php#L66-L81)도 내부 요청의 허용 메서드에서 GET을 뺀다. |
| 상품 페이지 | [앞서 검증한 JSON-LD](catch-batch-adoption.ko.md) 외에 [Open Graph 생성 코드](https://raw.githubusercontent.com/woocommerce/woocommerce/11.4.1/plugins/woocommerce/src/Internal/StructuredData/ProductOpenGraphTags.php)도 진행 중인 단일 가격 할인에 종료가 있으면 `product:sale_price_dates:end`를 초와 오프셋까지 만든다. 이때 `og:price:amount`에는 정가가 들어가므로 할인가와 혼동하기 쉽다. [페이지별 처리](https://raw.githubusercontent.com/woocommerce/woocommerce/11.4.1/plugins/woocommerce/src/Internal/StructuredData/OpenGraph.php)가 다르고 출력도 바뀔 수 있어 개별 상품의 대조용으로 쓴다. |

이 세 경로와 해당 버전의 기본 동작을 조사했다. 이미 여러 제안을 한 페이지나 피드에 담는 매장은 SKU별 실제 종료 시각과 수정 반영을 먼저 검산하면 된다.

## 판매자가 공개할 값 두 개

1. 판매자가 관리하는 코드에서 [WooCommerce 초기화 안내](https://developer.woocommerce.com/docs/apis/store-api/extending-store-api/extend-store-api-add-data/)에 따라 `woocommerce_blocks_loaded` 시점에 도우미를 불러와 `OfferWatch_Notice::register([41 => 'WX-101', 42 => 'WX-102'])`처럼 승인한 상품 ID와 SKU를 요청당 한 번 등록한다. 예시 ID는 매장 값으로 교체한다. 파일만 올리면 등록되지 않는다. [등록 함수](https://woocommerce.github.io/code-reference/files/woocommerce-src-storeapi-functions.html)는 실패 시 오류 객체를 반환할 수 있어 도우미는 `true`만 성공으로 본다.
2. [상품 확장 지점](https://developer.woocommerce.com/docs/apis/store-api/extending-store-api/available-endpoints-to-extend/)에서 `woocommerce_store_api_register_endpoint_data`에 `ProductSchema::IDENTIFIER`, 이름 `offerwatch_notice`, `ARRAY_A`와 두 콜백을 등록한다. 공통 스키마에는 읽기 전용 정수 `start`와 `end`를 선언한다. 상품별 콜백은 승인한 공개 단순 상품의 진행 중인 할인에만 UTC 기준 Unix 초 두 개를 반환한다. 예시는 `"extensions":{"offerwatch_notice":{"start":1800000000,"end":1800003600}}`이다. 비서가 밀리초를 쓴다면 한 번만 1,000을 곱한다.
3. [ID 상세](https://woocommerce.github.io/code-reference/files/woocommerce-src-storeapi-routes-v1-productsbyid.html)와 [슬러그 상세](https://woocommerce.github.io/code-reference/files/woocommerce-src-storeapi-routes-v1-productsbyslug.html)도 같은 상품 스키마를 쓴다. 승인은 어떤 상품의 기간을 공개할지 정한다. 관심 등록을 하지 않은 방문자도 같은 기간을 읽을 수 있다. 승인 철회는 이 확장의 출력을 끄는 조치다. 기존 상품 페이지에 인쇄된 기간까지 지우지는 않는다.

## 비서가 보낼 요청과 확인 순서

아래는 승인된 두 상품의 예시다. 판매자의 PHP 등록은 ID → SKU 순이고 [비서 판독기](../tools/offerwatch_catch_notice.py)의 입력은 반대인 `{"WX-101": 41, "WX-102": 42}`다. SKU 집합이 매장과 접속 기록에 드러난다. 가격 한도와 우선순위는 기기에 남긴다.

```http
GET /wp-json/wc/store/v1/products?sku=WX-101,WX-102&per_page=2&catalog_visibility=visible&_fields=id,sku,type,is_in_stock,is_purchasable,is_password_protected,on_sale,prices,extensions.offerwatch_notice
```

- **전용 비회원 요청을 쓴다.** 이 도우미는 로그인 사용자, 쿠키 또는 Authorization 헤더가 있는 요청에서 기간을 비운다. 비회원 장바구니 세션도 쿠키가 있을 수 있다. [공개 API](https://developer.woocommerce.com/docs/apis/store-api/) 전체에 적용되는 조건은 아니다. 비밀번호 상품은 기본 가격이 보이더라도 제외한다.
- **ID와 SKU를 같이 맞춘다.** [조회 코드](https://raw.githubusercontent.com/woocommerce/woocommerce/11.4.1/plugins/woocommerce/src/StoreApi/Utilities/ProductQuery.php)는 SKU 검색에서 변형도 허용한다. 위 판독기는 응답에서 단순 상품을 선별한다. 조회 범위 자체를 좁히려면 `type=simple`을 추가한다. 쉼표로 나눈 값에 원래 전체 문자열도 넣는다. 단독 SKU `0`은 [PHP 조건에서 거짓](https://www.php.net/manual/en/language.types.boolean.php)이라 검색 조건이 빠질 수 있다. 판독기는 `0`을 거절한다. 해당 상품은 별도로 승인 ID 조회 경로를 마련한다. 예상 밖 상품, 누락, 중복은 보류한다. [페이지 크기](https://raw.githubusercontent.com/woocommerce/woocommerce/11.4.1/plugins/woocommerce/src/StoreApi/Routes/V1/Products.php)는 기본 10, 최대 100이다. [응답 헤더](https://woocommerce.github.io/code-reference/files/woocommerce-src-storeapi-utilities-pagination.html)의 `X-WP-Total`과 `X-WP-TotalPages`도 대조한다. 100개를 넘으면 승인 목록 자체를 나눠서 조회한다.
- **필요한 데이터만 남긴다.** [WordPress 중첩 필드 선택](https://developer.wordpress.org/rest-api/using-the-rest-api/global-parameters/#_fields)의 [재귀 함수](https://developer.wordpress.org/reference/functions/_rest_array_intersect_key_recursive/)는 배열만 더 내려간다. WooCommerce의 [extensions](https://woocommerce.github.io/code-reference/files/woocommerce-src-storeapi-schemas-extendschema.html)와 [prices](https://woocommerce.github.io/code-reference/files/woocommerce-src-storeapi-schemas-v1-productschema.html)는 PHP 객체다. [기존 매장 실험](bouquet-woo.ko.md)에서는 한 확장의 마감만 지정해도 두 확장이 남았다. 공개 범위는 콜백에서 제한하고, 클라이언트는 다른 확장을 버린다.
- **가격과 시간을 다시 맞춘다.** 재고·구매 가능·할인 중을 확인하고 원화 소수 자릿수 0에서 `prices.price = prices.sale_price < prices.regular_price`를 금액으로 비교한다. 판매자가 저장한 가격과 고객용 가격이 다르거나 한쪽 시각이 없으면 도우미가 기간을 비울 수 있다. 빈 배열, 누락, 응답 오류는 취소의 증거가 아니다. `start ≤ 현재 초 < end`를 확인하고 표시할 시간까지 남겨 둔다. 두 시각만으로 같은 조건의 재개와 새 회차를 구분할 수 없다.

[격리 매장에 저장한 응답](../results/measured/catch-notice-shop.json) 다섯 개를 비서의 `snapshot()`으로 다시 읽었다. 쿠키·인증 헤더 대조는 각각 `no_time`이었다. 다른 확장을 함께 등록한 응답에는 그 확장의 `ow_public_example.label`도 남았지만 판독기는 승인 기간만 선택했다. 변경 후 12개를 요청해 두 목록 모두 10개를 받았다. 품절·비밀번호 상품을 뺀 8개 중 기본 목록에서는 0개, 확장 목록에서는 WX-101·107 두 개에만 정확한 기간이 남았다. 이는 저장한 상품 응답의 판독 결과다.

## 기존 방문자에게도 비용이 생기는 지점

[WooCommerce가 상품별 응답을 만드는 단계](https://woocommerce.github.io/code-reference/files/woocommerce-src-storeapi-routes-v1-abstractroute.html)에서 확장 콜백까지 실행한 뒤 [WordPress가 응답 필드를 줄인다](https://developer.wordpress.org/reference/functions/rest_api_default_filters/). 따라서 확장을 요청하지 않은 기존 방문자에게도 처리 비용이 생길 수 있다. [매장 시험 A·B·C](catch-notice-shop-plan.ko.md)에 더해, 확장을 등록한 상태로 B와 똑같은 가격 필드만 요청하는 경우를 비교하면 이 비용을 분리할 수 있다. 응답 바이트가 같아도 상품당 콜백 실행 횟수와 처리 시간을 함께 확인한다.

## 변경 통지는 다시 확인할 계기다

[상품 갱신 웹훅](https://raw.githubusercontent.com/woocommerce/woocommerce/11.4.1/plugins/woocommerce/includes/class-wc-webhook.php)은 상품 저장 등에 연결된다. [본문](https://developer.woocommerce.com/docs/apis/rest-api/v3/webhooks/)은 관리 API 상품 응답에 준하므로 판매자 내부에서 받고 해당 상품의 재조회만 요청한다. [기존 대기열 시험](nativequeue.ko.md)에서는 예약·시작·종료 작업이 합쳐져 종료 후 정가만 나온 경우가 있었다. [WooCommerce 11.4 기본값](https://woocommerce.com/document/webhooks/)에서는 연속 전송 실패가 일곱 번이면 웹훅이 비활성화되므로 기기 복귀 때 다시 읽는다.

**상품을 그대로 두고 공개 승인만 철회하는 경우를 별도로 시험한다.** 승인표만 바꾸면 상품 저장 훅이 발생하지 않을 수 있다. [목록 수정 시각](https://raw.githubusercontent.com/woocommerce/woocommerce/11.4.1/plugins/woocommerce/src/StoreApi/Utilities/ProductQuery.php)도 전체 상품과 변형의 초 단위 최종 수정값이라 그대로일 수 있다. 이때 판매자가 관련 목록·상세 캐시를 비우고, 같은 요청을 비회원으로 반복해 철회한 상품의 기간만 사라졌는지 확인한다. 원본 응답과 실제 배포망의 마지막 잔존 시간을 분리해 기록한다. 기존 사본의 즉시 회수, 외부 웹훅 지연, 고객 수신 효과는 이 조사에서 확인하지 않았다.
