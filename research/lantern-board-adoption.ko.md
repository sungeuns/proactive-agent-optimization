# 공개 쿠폰 한 건을 여러 상품에 알리는 방법

2026년 12월 28일 한국 시각 · [상품별 공지와 태그 비교](lantern-window.ko.md) · [장바구니 확인](lantern-cart-adoption.ko.md)

**여러 단품에 같은 공개 코드를 쓰고 적용 대상 명단을 이미 관리하는 매장**에서 먼저 시험할 만하다. 판매자는 WordPress 페이지 한 곳에서 행사와 대상 상품을 함께 고친다. 에이전트는 매번 같은 주소를 읽고 관심 목록과 기기 안에서 대조한다. 상품별 설명을 모두 고치는 비용은 줄어도 대상 명단 작성과 철회 관리는 남는다. 상품마다 조건이 다르거나 공개할 수 없는 코드가 많으면 이 방식의 이점이 작아진다.

## 기존 기능을 어디까지 쓸 수 있나

| 매장이 이미 쓰는 기능 | 재사용할 수 있는 부분과 주의점 |
|---|---|
| [WooCommerce 매장 공지](https://woocommerce.com/document/woocommerce-customizer/store-notice/) | 전체 방문자에게 공지 페이지를 안내할 수 있다. 방문자는 배너를 닫을 수 있다. 배너를 내려도 쿠폰은 별도로 중단해야 한다. |
| [Smart Coupons의 사용 가능 쿠폰 목록](https://woocommerce.com/document/smart-coupons/how-to-display-available-coupons-on-any-page-using-shortcode/) | 확장 기능으로 이미 한 페이지에 쿠폰을 모을 수 있다. 카트나 이메일에 따라 목록이 달라진다. [로그인 사용자의 자동 발급 예](https://woocommerce.com/document/smart-coupons/how-to-auto-generate-coupons-using-shortcode/)에는 새로고침마다 적립금이 생기는 설정도 있다. 이런 페이지를 주기적으로 읽거나 결과를 여러 사람에게 공유하지 않는다. |
| [Google Merchant Center 프로모션](https://support.google.com/merchants/answer/2906014?hl=en) | 상품 필터와 상품표의 `promotion_id`로 대상 명단을 만들 수 있다. 두 조건을 함께 쓴 경우 교집합을 확인한다. 행사 ID와 고객이 입력할 `generic_redemption_code`는 구분한다. 상품표 ID를 WooCommerce 상품 번호나 SKU로 바꿀 때 매장별 대응표가 필요하다. |

## 매장 담당자가 먼저 검증할 것

1. **공개 범위를 정한다.** [WooCommerce 기본 매장 관리자](https://woocommerce.com/document/roles-capabilities/)는 페이지를 만들고 편집할 수 있다. 실제 계정의 [게시 권한](https://wordpress.org/documentation/article/roles-and-capabilities/)도 확인한다. [쿠폰 내부 설명](https://woocommerce.com/document/coupon-management/)에는 고객 이름 등이 들어갈 수 있다. 공개를 승인한 코드·기간·조건과 공개 상품만 따로 내보낸다. [검색 색인 제외](https://developers.google.com/search/docs/crawling-indexing/block-indexing)는 접근을 막지 않는다. 비회원이 전체 대상 목록과 코드를 복사해도 되는 행사로 한정한다.
2. **같은 자료로 두 화면을 대조한다.** 판매자가 쓰는 편집기에서 저장한 뒤 로그아웃 상태의 페이지와 API 응답을 본다. [사용자 정의 HTML 블록](https://wordpress.org/documentation/article/custom-html/)은 작성 권한에 따라 허용하지 않는 마크업을 제거한다. [WordPress 응답 생성 코드](https://developer.wordpress.org/reference/classes/wp_rest_posts_controller/prepare_item_for_response/)도 본문에 `the_content` 필터를 적용한다. 코드·마감과 대상 명단이 두 곳에서 일치하는지, 처음·중간·마지막 상품과 제외 상품이 맞는지 확인한다. 서버 저장만 시험하면 편집기에서 생기는 차이를 알 수 없다.
3. **시작과 철회를 모두 시험한다.** [WooCommerce 관리자 화면의 만료일](https://woocommerce.com/document/coupon-management/)에는 이미 쿠폰을 쓸 수 없다. 공지에 적은 마지막 사용 시각을 매장 시간대와 실제 카트로 대조한다. [기본 WP-Cron](https://developer.wordpress.org/plugins/cron/)은 페이지 요청 때 예약 작업을 확인하므로 예약 시각과 공개 시각이 어긋날 수 있다. 게시·대상 축소·중단 때마다 쿠폰 설정, 공개 페이지, 비회원 응답이 각각 바뀐 시각을 기록한다. [HTTP의 `Age`](https://www.rfc-editor.org/rfc/rfc9111.html#section-5.1)가 없다는 사실만으로 최신 응답이라 판단하지 않는다.

## 에이전트가 연결할 한 곳

판매자가 알려 준 공개 공지 주소에서 [WordPress가 제공하는 JSON 대체 링크](https://developer.wordpress.org/reference/functions/rest_output_link_wp_head/)를 찾을 수 있다. 이 링크는 해당 페이지의 API 주소를 알려 준다. 어느 페이지가 공식 쿠폰 공지인지는 판매자와 미리 합의한다. [주소 설정에 따라](https://developer.wordpress.org/rest-api/using-the-rest-api/discovery/) API 경로가 달라질 수 있다. 아래는 [페이지 한 건](https://developer.wordpress.org/rest-api/reference/pages/)에서 [필요한 필드만 받는](https://developer.wordpress.org/rest-api/using-the-rest-api/global-parameters/) 예다.

```http
GET /wp-json/wp/v2/pages/{id}?_fields=id,slug,status,link,content
```

- **등록할 때** 매장과 공지 주소, 페이지 ID·슬러그·링크, 관심 상품의 ID·SKU·종류를 기기에 보관한다. 사용자가 허용한 감시 기간과 조회 예산을 기록한다. 공지 조회에는 로그인 쿠키와 카트 토큰, 관심 상품 번호를 보내지 않는다. 접속 시각과 IP 주소는 여전히 관측될 수 있다.
- **다시 시작할 때** 권한과 주소를 재확인한다. `status=publish`와 `content.protected=false`를 확인하고 `content.rendered`를 데이터로만 읽는다. 주소 변경, 승인하지 않은 이동, 비어 있거나 잘린 공지, 상충하는 명단은 보류한다. 직전에 보던 코드로 카트를 열지 않는다. 짧은 행사가 두 조회 사이에 시작하고 끝나면 최신 페이지 한 장으로 복구할 수 없다.
- **표시하기 전에** 별도로 허용받은 비회원 카트에서 상품·수량·코드·배송비·통화와 총액을 검증한다. [Cart API](https://developer.woocommerce.com/docs/apis/store-api/resources-endpoints/cart/)에서 쿠폰 적용은 카트를 바꾸며 상품과 배송 조건이 매장에 드러날 수 있다. 사용자 간에 카트를 공유하지 않는다. 권한 철회와 행사 마감을 다시 확인하고 이미 표시한 행사인지 대조한다.

## 도입 효과를 가르는 실험

[Adobe 발표](https://news.adobe.com/news/2026/12/adobe-unveils-new-tools)는 개인 에이전트의 방문·과업 분석과 동의에 따른 상품·할인 제공을, [AEM Sites Optimizer 릴리스 노트](https://experienceleague.adobe.com/en/docs/experience-manager-sites-optimizer/content/documentation/release-notes)는 개인 에이전트 트래픽 및 프로토콜 조회 집계를 다룬다. 두 자료에서는 **저장한 상품에 새로 생긴 유효 혜택 중 마감 전에 정확히 한 번 화면에 표시된 비율**을 일반 HTML과 구조화된 공지로 비교한 결과를 찾지 못했다. 다른 제품 기능이나 비공개 실험의 유무는 알 수 없다.

| 분리해서 볼 질문 | 비교 방법 |
|---|---|
| 같은 공지에서 표시를 추가하면 더 잘 읽는가? | 동일한 문안·배치·정보·조회 시각에서 표시만 바꾼다. 일반 HTML은 문맥과 표까지 활용한다. 판매자가 표시를 잘못 붙인 경우와 코드 하나만 있는 쉬운 경우도 포함한다. |
| 한 곳에 모아서 얼마나 절약하는가? | 같은 표시를 유지하고 상품별 공지, 기존의 한 페이지 공지, 대상 명단을 명시한 페이지를 비교한다. 일괄 편집을 허용하고 최초 설정, 명단 작성, 수정·철회 시간, 실제 저장 횟수와 전송량을 따로 잰다. |
| 실제로 다시 쓰는가? | 독립 매장의 다음 행사에서 도움 없이 재게시한 비율과 에이전트 재시작 후 유효 표시를 함께 본다. 공지에 빠진 상품도 판매자의 원래 행사 명단과 별도 기준 카트에서 찾아 분모에 남긴다. 잘못된 코드 제출·오표시·중복·관측 불가를 구분한다. |

이 비교는 도입 검증 제안이다. 실제 구매, 기기 수신과 판매자 재사용률은 별도 동의와 관측이 필요하다.
