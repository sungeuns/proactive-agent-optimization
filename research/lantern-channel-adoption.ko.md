# 새 쿠폰을 발견하는 데 판매자 전용 서버가 필요할까

2026년 12월 28일 한국 시각 · [기존 공지에 쿠폰 표시 넣기](../pilot/lantern-bulletin.ko.md) · [방문한 상품 저장](bookmark.ko.md)

**WooCommerce의 단순 상품을 이미 저장한 에이전트라면 먼저 매장의 공개 상품 목록으로 확인한다.** 판매자는 공개용 쿠폰과 종료 시각을 상품의 짧은 설명에 한 번 입력한다. 이 방법이 통하려면 매장이 공지를 실제로 그 위치에 게시하고, 에이전트가 판매자와 합의한 표시를 읽을 수 있어야 한다.

## 매장에서 처음 확인할 세 가지

1. **게시 위치.** [WooCommerce 11.4.1의 상품 저장 코드](https://github.com/woocommerce/woocommerce/blob/11.4.1/plugins/woocommerce/includes/data-stores/class-wc-product-data-store-cpt.php)는 짧은 설명을 WordPress의 `post_excerpt`와 연결한다. 매장 전체 배너나 결제 화면에서만 보이는 코드는 여기에 없을 수 있다. 상품의 단가가 그대로여도 쿠폰을 새로 발행할 수 있으므로 `on_sale=true`로 대상을 미리 좁히지 않는다.
2. **공개 응답.** [Products API](https://developer.woocommerce.com/docs/apis/store-api/resources-endpoints/products/)는 게시된 상품을 돌려준다. 암호가 필요한 상품은 목록에 보여도 비회원에게 설명이 빈 문자열로 올 수 있다. 빈 설명, 누락된 상품, 공개 중단은 구분해서 기록한다. 이때 과거 코드를 계속 적용하지 않는다.
3. **저장 뒤 표시.** [Store API 상품 스키마](https://github.com/woocommerce/woocommerce/blob/11.4.1/plugins/woocommerce/src/StoreApi/Schemas/V1/ProductSchema.php)는 `short_description`에 [허용된 HTML만 남기는 처리](https://developer.wordpress.org/reference/functions/wp_kses_post/)와 본문 서식을 적용한다. [WordPress 속성 검사](https://developer.wordpress.org/reference/functions/wp_kses_attr_check/)는 해당 태그에서 `data-*`가 허용된 경우에만 그 규칙을 적용한다. 실제 편집기에서 저장하고 로그아웃한 뒤 반환된 JSON을 풀어 상품 번호, 보이는 코드, `data-ow-code`와 종료 시각이 일치하는지 검사한다. 서버가 돌려준 HTML은 실행하지 않는다.

## 개인 에이전트가 요청할 범위

[Store API](https://developer.woocommerce.com/docs/apis/store-api/)는 공개 상품을 읽을 때 관리자 키가 필요 없고, 목록은 기본 10건에 페이지당 최대 100건이다. 아래는 주소 설정이 일반적인 매장에서 상품 2개를 확인하는 예다. [WordPress의 `_fields`](https://developer.wordpress.org/rest-api/using-the-rest-api/global-parameters/)로 응답에 필요한 항목만 지정한다.

```http
GET /wp-json/wc/store/v1/products?include=10,44&per_page=2&orderby=include&_fields=id,sku,type,permalink,is_password_protected,short_description
```

- 저장 당시의 매장, ID, SKU, 주소, 상품 유형과 대조한다. 반환 순서를 믿지 않는다. 옵션 상품은 별도로 확인한다. 공개 조회에는 예산, 주소지, 고객 식별자, 로그인 쿠키를 넣지 않는다.
- 요청 URL만으로도 관심 상품 조합이 매장과 중간 서버에 드러난다. 사용자가 허용한 범위에서만 묶는다. 관심 목록을 밝히지 않으려면 매장이 이미 배포하는 공용 목록을 일정한 방식으로 받아 기기 안에서 거른다. 그때 늘어난 전송량과 페이지 누락도 집계한다.
- 쿠폰을 찾으면 감시 권한과 마감을 다시 확인한다. 별도로 허용된 경우에만 [해당 사용자의 배송 조건으로 카트를 확인](../pilot/lantern-cart.ko.md)한다. 공개 공지에서 얻은 코드를 곧바로 유효한 할인으로 알리지 않는다.

## 빠뜨리기 쉬운 변경

| 선택 | 누락될 수 있는 이유와 점검법 |
|---|---|
| 수정된 상품만 조회 | [상품 검색 구현](https://github.com/woocommerce/woocommerce/blob/11.4.1/plugins/woocommerce/src/StoreApi/Utilities/ProductQuery.php)은 `after`와 `date_column`을 WordPress에 넘긴다. 기본 열은 게시일이라 기존 상품의 공지를 고쳤을 때 놓칠 수 있다. [날짜 비교](https://developer.wordpress.org/reference/classes/wp_date_query/get_sql_for_clause/)는 기본적으로 경계 시각을 제외하고, [시각 변환](https://developer.wordpress.org/reference/classes/wp_date_query/build_mysql_datetime/)은 ISO 시각을 사이트 시간대로 바꿀 수 있다. 사이트가 한국 시각이라면 `modified`와 `modified_gmt` 각각을 UTC 입력으로 시험한다. 직전 조회 시작 시각보다 앞서 다시 읽고 중복을 제거한다. 주기적으로 전체 허용 목록과 대조한다. |
| RSS로 발견 | [상품 유형의 피드 주소](https://developer.wordpress.org/reference/functions/get_post_type_archive_feed_link/)가 있는 매장에서 [기본 RSS 2.0 템플릿](https://github.com/WordPress/wordpress-develop/blob/trunk/src/wp-includes/feed-rss2.php)은 설명에 [필터를 거친 발췌문](https://developer.wordpress.org/reference/functions/the_excerpt_rss/)을 싣는다. `pubDate`는 상품 게시 시각이라 기존 상품의 공지 수정 시각과 다를 수 있다. 오래된 상품을 고친 뒤 피드 첫 페이지에 실제로 나타나는지 확인한다. |
| 캐시에서 다시 읽기 | [HTTP 캐시 규격](https://www.rfc-editor.org/rfc/rfc9111.html#section-5.1)에 따르면 `Age`가 없어도 원 서버에 도달했다고 단정할 수 없다. 게시 직후와 철회 직후에 같은 주소로 응답을 비교한다. [캐시 키](https://www.rfc-editor.org/rfc/rfc9111.html#section-2)에 요청 주소가 포함되므로 매번 달라지는 시각과 상품 조합으로 공유 효과가 떨어질 수 있다. |

도입 판단에는 **판매자가 저장한 시점부터 마감 전 정확한 표시까지**를 잰다. 공지 형식의 효과를 볼 때는 양쪽의 조회 시각과 횟수, 상품 범위, 카트 기회를 맞춘다. 목록 묶기와 수정일 필터의 효과는 같은 공지로 따로 비교한다. 요청 수, 압축 후 전송량, 매장 처리 시간, 놓친 변경, 잘못 적용한 코드와 화면 표시를 구분한다. [배송 설정만 바뀐 경우](mismatch-woo.ko.md)처럼 상품 수정 시각만으로 잡히지 않는 변화도 포함한다.
