# 상품이 한꺼번에 바뀌면 쿠폰 공지만 어떻게 찾을까

2026년 12월 28일 한국 시각 · [상품 설명에 표시 붙이기](../pilot/lantern-bulletin.ko.md) · [수정 시각과 기한 실험](lantern-channel.ko.md)

**매장 전체 상품은 많아도 공개 쿠폰을 안내하는 상품이 적다면, 기존 상품 태그 하나로 그 목록을 공유하는 방법을 먼저 시험한다.** 판매자는 어떤 상품을 목록에 넣을지 관리한다. 개인 에이전트는 받은 목록을 기기 안의 관심 상품과 대조한다. 상품명이나 SKU를 바꿀 필요가 없다.

## 판매자가 먼저 확인할 세 가지

1. **공개 범위.** [WooCommerce의 상품 태그 관리](https://woocommerce.com/document/managing-product-taxonomies/#product-tags)에서 여러 카테고리에 걸쳐 쓸 태그를 만든다. 예를 들어 이름은 ‘공개 쿠폰 안내’, 슬러그는 `ow-coupons`로 정한다. 일괄 편집으로 기존 상품에도 붙일 수 있다. 태그는 방문자에게 보일 수 있으므로 공개해도 되는 상품에만 쓴다. 이 이름은 참여 매장과 에이전트가 합의할 예시다.
2. **공지 저장.** 판매자가 허용한 단순 상품에 태그를 미리 붙인다. 새 쿠폰이 생기면 짧은 설명에 적용 상품, 공개 코드, 종료 시각을 함께 적는다. `data-ow-code`는 그 안에서 어느 코드를 확인할지 가리킨다. [상품 저장 코드](https://raw.githubusercontent.com/woocommerce/woocommerce/11.4.1/plugins/woocommerce/includes/data-stores/class-wc-product-data-store-cpt.php)에서 요약문 변경과 태그 연결은 별도 처리된다. 저장 직후 비회원 응답에서 둘 다 확인한다.
3. **철회.** 쿠폰을 중단하고 같은 상품의 설명도 갱신한다. 태그를 바로 떼면 해당 태그로 좁힌 변경 목록에서 상품 자체가 빠져 에이전트가 철회 문구를 읽지 못할 수 있다. 태그를 유지할 기간을 정하고, 내용이 사라지거나 대상을 확인할 수 없으면 이전 코드를 재사용하지 않는다.

## 가장 작은 공개 요청

[상품 태그 목록](https://developer.woocommerce.com/docs/apis/store-api/resources-endpoints/product-tags/)에서 매장이 지정한 슬러그와 ID를 확인한다. 빈 태그까지 확인하려면 `hide_empty=false`를 쓴다. 아래는 태그가 붙은 공개 단순 상품을 읽는 예다. 첫 연결에서 한 번 더 읽는 비용과 태그가 바뀔 때의 재확인 비용도 기록한다.

```http
GET /wp-json/wc/store/v1/products?tag=ow-coupons&type=simple&catalog_visibility=visible&per_page=100&page=1&orderby=id&order=asc&_fields=id,sku,permalink,type,tags,is_password_protected,short_description
```

[Products API](https://developer.woocommerce.com/docs/apis/store-api/resources-endpoints/products/)에는 태그 ID 설명과 슬러그 예시가 같이 있다. [11.4.1의 조회 매개변수](https://raw.githubusercontent.com/woocommerce/woocommerce/11.4.1/plugins/woocommerce/src/StoreApi/Routes/V1/Products.php)와 [필터 구현](https://raw.githubusercontent.com/woocommerce/woocommerce/11.4.1/plugins/woocommerce/src/StoreApi/Utilities/ProductQuery.php)은 두 형태를 받는다. 숫자만으로 된 슬러그는 ID와 혼동할 수 있다. 이 예시는 [카탈로그와 검색 양쪽에 표시되는 상품](https://woocommerce.com/document/managing-products/product-editor-settings/)으로 제한한다. 암호 보호 상품, 옵션, 공지 누락은 별도로 집계한다.

| 후보를 찾는 방법 | 쓸 수 있는 조건과 한계 |
|---|---|
| `tag=ow-coupons` | 여러 카테고리에 걸친 공개 공지에 유용하다. 태그를 빠뜨리면 검색 대상에서도 빠진다. 정기적으로 매장 내부의 발행 명단과 대조한다. |
| `category=…` | 행사 카테고리가 이미 있다면 재사용한다. 일반 카테고리는 할인과 관계없는 상품이 많을 수 있다. |
| `search=data-ow-code` | [WordPress 기본 검색](https://developer.wordpress.org/reference/classes/wp_query/parse_search/)은 요약문을 포함하지만, [Store API 11.4.1 검색](https://raw.githubusercontent.com/woocommerce/woocommerce/11.4.1/plugins/woocommerce/src/StoreApi/Utilities/ProductQuery.php)은 상품명과 사용 설정된 SKU를 검사한다. 짧은 설명에만 있는 표시는 이 검색으로 찾을 수 없다. |
| `include=…` 또는 `sku=…` | 소수의 관심 상품을 바로 지정하면 매장의 추가 분류 작업이 줄어든다. 요청에 관심 목록이 드러나므로 승인 범위를 확인한다. SKU 검색에는 옵션도 섞일 수 있다. |

## 100개를 넘을 때

[Store API 페이지 규칙](https://developer.woocommerce.com/docs/apis/store-api/#pagination)에 따르면 기본 10행, 최대 100행이다. 목록이 작으면 태그 전체를 읽고, 커지면 [수정일 조회](lantern-channel-adoption.ko.md)와 페이지 분할을 검토한다. 태그를 쓰더라도 동시에 공지를 바꾼 상품이 많으면 여러 페이지가 필요하다.

- `X-WP-Total`과 `X-WP-TotalPages`를 확인한다. 승인한 조회 예산 안에서 같은 필터와 ID 순서를 유지하며 필요한 페이지를 읽는다. 100행만 보고 정확히 100개인지 더 있는지 판단할 수 없다.
- [페이지 번호는 결과 내 위치를 가리킨다](https://developer.wordpress.org/rest-api/using-the-rest-api/pagination/). 첫 페이지를 읽은 사이 앞쪽 상품이 하나 빠지면 101번째 상품이 100번째로 이동해 두 번째 페이지에서 누락될 수 있다. 전체 건수와 ID 중복을 대조하더라도 동시 교체를 모두 감지할 수 없다. [11.4.1의 `Last-Modified`](https://raw.githubusercontent.com/woocommerce/woocommerce/11.4.1/plugins/woocommerce/src/StoreApi/Utilities/ProductQuery.php)는 상품과 옵션 전체에서 가장 늦은 수정 시각이며, 특정 요청의 목록을 고정해 주지 않는다.
- 응답이 불완전하거나 조회 예산이 소진되면 마지막으로 확인한 시각을 유지한다. 관심 상품 ID를 전송하는 방식으로 자동 전환하지 않는다. 코드를 찾았어도 승인과 남은 시간, [배송비를 포함한 장바구니](../pilot/lantern-cart.ko.md)를 확인한 다음에만 알림을 검토한다.

실제 도입 판단에는 같은 상품과 확인 횟수에서 기한 안에 표시한 건수, 불필요한 카트 확인, 태그 누락과 철회 반영 시간, 판매자의 추가 편집 시간까지 포함한다.
