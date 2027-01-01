# WooCommerce에서 장바구니 확인 뒤 바뀐 마감을 찾는 방법

2026년 12월 29일 · WooCommerce 11.4.1 · [화면 시험 계획](catch-batch-plan.ko.md) · [100개 상품의 검산 계획](catch-batch-shop-plan.ko.md)

**우선 판매자가 플러그인을 설치하지 않아도 되는 경로를 시험한다.** 비회원에게 공개된 단순 상품의 [장바구니 합계](https://developer.woocommerce.com/docs/apis/store-api/resources-endpoints/cart/)를 확인한 뒤 상품 페이지에서 현재가와 마감을 다시 읽는다. 같은 값이 글자로도 표시된다면 그것도 대조한다. 여러 페이지를 읽느라 표시할 시간이 부족할 때만 판매자에게 기존 상품 목록에 마감을 함께 실어 달라고 요청한다.

## 이미 읽을 수 있는 정보

- [공개 상품 목록](https://developer.woocommerce.com/docs/apis/store-api/resources-endpoints/products/)과 [기본 상품 응답 코드](https://raw.githubusercontent.com/woocommerce/woocommerce/11.4.1/plugins/woocommerce/src/StoreApi/Schemas/V1/ProductSchema.php)에서 `on_sale`, `prices.price`·`prices.regular_price`·`prices.sale_price`, 통화와 소수 자릿수, `is_in_stock`, `is_purchasable`을 확인한다. 기본 응답에는 할인 마감이 없다. [기존 목록 판독기](../tools/offerwatch_catch_gap_catalog.py)는 원화 단순 상품만 골라 SKU·단가·할인 여부를 남긴다. 누락된 상품의 상태는 알 수 없다.
- [기본 상품 페이지의 JSON-LD 생성 코드](https://github.com/woocommerce/woocommerce/blob/11.4.1/plugins/woocommerce/includes/class-wc-structured-data.php#L465-L558)는 진행 중인 할인의 종료가 지정돼 있으면 해당 `Offer.validThrough`에 매장 UTC 오프셋과 초를 쓴다. 같은 제안의 `priceValidUntil`과 `priceSpecification[].validThrough`에는 날짜 또는 연말 대체값도 들어간다. 이 값으로 시각을 채우지 않는다. 테마나 확장이 출력을 바꿀 수 있어 실제 비회원 페이지에서 매장·SKU·통화·단가가 맞는 제안 하나를 확인한다.
- [정정 실험](change-end-woo.ko.md)에서 같은 날 마감만 바꾼 12건 중 상품 JSON-LD는 12건, 가격 HTML 조각과 기본 상품 API는 각각 0건에서 변경된 마감을 찾았다. 한편 매번 새 장바구니를 읽어 그 순간을 판정하면 유효한 56건을 모두 찾았다. 마감을 한 번 더 확인하는 효과는 **검산 뒤 정확한 금액을 화면에 유지할 수 있는 시간**으로 평가한다.

## 판매자가 바꾼 내용과 비서의 처리

| 관측한 상태 | 기존 검산 결과의 처리 |
|---|---|
| 단가가 같고 종료만 단축·연장 | 최신 마감으로 교체한다. 단축되면 대기 중인 표시도 다시 검사한다. 연장만으로 재알림하지 않는다. |
| 할인 해제 또는 단가 변경 | 이전 합계를 폐기한다. 더 싸졌어도 배송비·쿠폰이 달라질 수 있어 새 합계를 확인한다. |
| 할인 중인데 종료만 사라짐 | 이전 마감을 무효화하고 기한이 필요한 표시를 보류한다. 할인 자체는 계속될 수 있다. |
| 페이지 누락, 오래된 응답, 두 출처의 불일치 | 상태 미상으로 보류한다. 취소를 단정하거나 사용자의 관심 등록을 지우지 않는다. |

[기본 편집기의 일정 취소 동작](https://raw.githubusercontent.com/woocommerce/woocommerce/trunk/plugins/woocommerce/client/legacy/js/admin/meta-boxes-product.js)은 날짜 입력만 비운다. 로컬 11.4.1 배포본에서도 같았다. [할인 판정 코드](https://raw.githubusercontent.com/woocommerce/woocommerce/11.4.1/plugins/woocommerce/includes/abstracts/abstract-wc-product.php)상 낮은 할인가가 남으면 날짜 없이도 유효할 수 있다. 즉시 종료하려면 할인가도 해제하고 저장한 뒤 비회원 가격을 다시 확인한다. [이번 시험 코드](../optional/catch_batch.php)는 `set_date_on_sale_to(null)` 등 개별 함수를 직접 호출하고 할인가도 비운다. [일괄 저장 함수](https://raw.githubusercontent.com/woocommerce/woocommerce/11.4.1/plugins/woocommerce/includes/abstracts/abstract-wc-data.php) `set_props()`는 `null`을 건너뛰어 [기존 시험](retime-woo.ko.md)에서 원래 종료가 남았다.

[기본 날짜 입력](https://raw.githubusercontent.com/woocommerce/woocommerce/11.4.1/plugins/woocommerce/includes/admin/meta-boxes/class-wc-meta-box-product-data.php)은 종료일 23시 59분 59초를 쓴다. 매장 내부에서는 [관리자 API](https://developer.woocommerce.com/docs/apis/rest-api/v3/products/)의 저장 후 `date_on_sale_to_gmt`와 교차 확인한다. [종료 작업](https://github.com/woocommerce/woocommerce/blob/11.4.1/plugins/woocommerce/includes/wc-product-functions.php#L760-L784)은 그 초부터 실행될 수 있지만 할인 판정은 그 초까지 참일 수 있다. [로컬 두 상품](catch-gap-shop.ko.md)은 종료 200~483ms 뒤에도 공개가와 카트에 할인이 남았다. 이번 시험은 종료 초를 보수적으로 제외한다. 예를 들어 오후 3시 정각 마감이면 2시 59분 57초에 표시를 시작해도 3초를 채우고 마감 전에 내릴 수 없다.

## 묶음으로 확인할 때 필요한 최소 변경

[WooCommerce의 상품 확장](https://developer.woocommerce.com/docs/apis/store-api/extending-store-api/available-endpoints-to-extend/)에서 `ProductSchema::IDENTIFIER`로 진행 중인 승인 상품에만 UTC 종료 초 하나를 붙이는 방안을 제안한다. 예컨대 `extensions.shop.end_s`를 기존 할인 여부와 함께 **카트 검산 뒤** 다시 받는다. [앞선 매장 실험](catch-bridge-woo.ko.md)은 회차와 시각을 함께 넣을 수 있음을 확인했다. 종료 초 한 필드만 넣은 방식은 별도 구현·시험이 필요하다. 기존 판독기는 확장을 요청하지 않고 추가 필드도 버린다. 같은 조건으로 중단·재개한 행사를 구별하려면 판매자가 확인한 회차도 필요하다.

- [Store API](https://developer.woocommerce.com/docs/apis/store-api/)는 비회원도 읽는다. 비밀번호 상품도 가격이 보이므로 공개 승인 목록, 게시·카탈로그 노출, 비밀번호 보호 여부를 판매자 쪽에서 확인해 보호 상품은 뺀다. 미래 일정, 관리 키, 개인별 조건은 제외한다. 변형은 해당 옵션 ID로 따로 확인한다. [회원 할인](https://woocommerce.com/document/woocommerce-memberships-plans/)과 [할인 상품 제외 쿠폰](https://woocommerce.com/document/coupon-management/)은 공개가만으로 판단할 수 없다.
- [Woo 캐시 안내](https://developer.woocommerce.com/docs/best-practices/performance/configuring-caching-plugins)는 장바구니·결제·계정 페이지를 캐시에서 제외하도록 권한다. 상품 페이지와 목록의 최신성은 별도 검증한다. 판매자 수정 직후 두 경로의 캐시를 함께 갱신하고, 이전 응답이 남는 시간과 재조회 비용을 측정한다. 마지막 조회 뒤 다시 바뀌는 위험은 남는다.

## Google Merchant Center에도 같은 판단을 적용할 수 있을까

[할인가](https://support.google.com/merchants/answer/6324471?hl=en)를 두고 [적용 기간](https://support.google.com/merchants/answer/6324460?hl=en)만 생략하면 즉시 적용될 수 있다. [Merchant API의 부분 수정](https://developers.google.com/merchant/api/reference/rest/products_v1/accounts.productInputs/patch)은 삭제할 속성을 갱신 목록에 지정하고 본문에서 값을 빼야 한다. 조기 종료 때는 할인가와 기간 둘 다 확인한다. 변경이 반영된 상품을 다시 읽기까지 몇 분이 걸릴 수 있다. [기존 Woo 연동 실험](feed-export.ko.md)에서는 실제 종료가 없는 미래 할인과 다음 날 끝나는 할인 10쌍의 변환 결과가 같았다. 이 판매자용 입력만으로 비서가 현재 마감이나 취소를 확정하기 어렵다.

도입 판단에는 같은 상품·수정 시점에서 정확한 합계를 3초 이상 마감 전에 표시한 건수, 취소 뒤 오표시, 놓침, 요청 수와 전송량을 함께 쓴다. 이 문서는 공식 자료와 기존 격리 시험을 대조했다. 외부 매장의 캐시 지연, 실제 고객 수신·구매, Google 반영 시간은 측정하지 않았다.
