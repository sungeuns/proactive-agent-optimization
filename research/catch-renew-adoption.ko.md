# 새 기획과 정상가 복귀 후 재할인을 구별하는 최소 정보

공식 문서와 로컬 WooCommerce 11.4.1 확인일 2026년 12월 29일 · [이번 실험 계획](catch-renew-plan.ko.md) · [판정 코드](../tools/offerwatch_catch_renew.py)

**“등록한 뒤 정상가였다가 다시 할인하면 알려줘”에는 행사 번호가 필요 없다.** 비서가 자리를 비운 사이 판매자나 공유 호스트가 같은 상품의 공개 정상가를 확인했다면, 그 단가와 언제 확인했는지만 넘겨서 시험할 수 있다. 반대로 사용자가 판매자의 새 기획을 기다린다면 기획표의 회차가 필요하다. 같은 기획이 잠깐 중단될 수도 있고 정상가로 돌아가지 않은 채 다음 기획이 이어질 수도 있다.

## 같은 상품이 다시 95,000원에 보일 때

아래는 등록 시점과 지금 모두 95,000원인 상품의 가상 예다. 배송비와 수량은 그대로다. 기획 여부는 판매자 원장으로 확인했다고 둔다.

| 등록 뒤 일어난 일 | 새 기획 | 정상가 관측 뒤 할인 | 등록한 가격보다 저렴 |
|---|---|---|---|
| 할인은 계속됐고 시작일만 어제로 정정 | 아니요 | 아니요 | 아니요 |
| 중간에 120,000원을 확인했고 같은 기획을 재개 | 아니요 | 예 | 아니요 |
| 같은 가격으로 새 기획이 바로 이어짐 | 예 | 아니요 | 아니요 |
| 중간에 정상가로 돌아간 뒤 새 기획이 열렸지만 해당 구간의 조회를 놓침 | 예 | 확인 불가 | 아니요 |

표의 세 조건은 독립적이다. 추가 절약을 원하면 동일한 옵션·수량·배송지에서 사용자가 지정한 총액 기준으로 비교한다. 현재 정상가 표시와 할인가의 차액만으로 과거 지출 대비 절약액을 계산하지 않는다.

## 공개 원문에서 얻을 수 있는 근거

### 매장의 상품 가격과 일정

- **WooCommerce.** [공개 상품 응답](https://developer.woocommerce.com/docs/apis/store-api/resources-endpoints/products/)에서 단순 상품의 현재 가격, 정상가, 할인가와 `on_sale`을 비교할 수 있다. [관리용 REST 상품](https://developer.woocommerce.com/docs/apis/rest-api/v3/products/)의 `date_on_sale_from_gmt`·`date_on_sale_to_gmt`는 상품에 설정한 할인 기간이고 `date_modified_gmt`는 상품을 수정한 시각이다. 로컬 11.4.1의 [할인 판정](https://github.com/woocommerce/woocommerce/blob/11.4.1/plugins/woocommerce/includes/abstracts/abstract-wc-product.php#L1931-L1946)과 [가격 작성](https://github.com/woocommerce/woocommerce/blob/11.4.1/plugins/woocommerce/src/StoreApi/Schemas/V1/ProductSchema.php#L1002-L1014)은 현재 가격과 설정을 사용한다. [JSON-LD 생성](https://github.com/woocommerce/woocommerce/blob/11.4.1/plugins/woocommerce/includes/class-wc-structured-data.php#L550-L557)은 할인 중인 단순 상품에 시작·종료가 설정돼 있으면 해당 시각을 쓴다. 할인 시작일을 소급하거나 정정하면 그 날짜를 기준으로 등록 뒤 실제 상태 변화를 복원할 수 없다.
- **Schema.org.** [Offer](https://schema.org/Offer)의 `validFrom`과 `validThrough`는 유효 기간이고 `priceValidUntil`은 가격이 유효한 마지막 날짜를 표현한다. `sku`는 상품을, `identifier`는 발행자가 정한 대상을 식별할 수 있다. 식별자에 회차를 넣으려면 적용 범위와 재사용 규칙을 함께 정한다. 이 속성들의 정의에는 과거 정상가 관측 시각이나 재개를 새 회차로 볼 기준이 없다.
- **Shopify.** [상품 세일 가격](https://help.shopify.com/en/manual/products/details/product-pricing/sale-pricing)은 비교 가격과 판매 가격으로 표시할 수 있다. [할인 관리 객체](https://shopify.dev/docs/api/admin-graphql/latest/objects/DiscountNode)의 `id`를 읽으려면 앱의 `read_discounts` 권한이 필요하다. [자동 할인](https://shopify.dev/docs/api/admin-graphql/latest/objects/DiscountAutomaticBasic)은 `startsAt`·`endsAt`·`updatedAt`을 둔다. [만료된 자동 할인 재활성화 예](https://shopify.dev/docs/api/admin-graphql/latest/mutations/discountAutomaticActivate)에서는 기존 ID로 다시 열어도 원래 시작일이 남고 종료일은 비워진다. [공개 카트의 자동 할인 배분](https://shopify.dev/docs/api/storefront/latest/objects/CartAutomaticDiscountAllocation)과 [적용 정보](https://shopify.dev/docs/api/storefront/latest/objects/CartAutomaticDiscountApplication)에서 제목과 금액은 확인할 수 있지만 이 필드 목록에서 관리자 할인 ID와의 직접 대응은 확인하지 못했다. 같은 제목으로 두 기록을 연결하지 않는다.

### 행사 관리와 발행

- **Google Merchant Promotions.** [상품 피드의 promotion_id](https://support.google.com/merchants/answer/7050148?hl=en-GB)는 1~50자이며 같은 행사는 값을 유지하고 다른 행사에는 재사용하지 않도록 안내한다. 상품 하나에 최대 10개까지 연결할 수 있고 전체 상품 행사는 상품 행의 ID가 빠질 수 있다. [정책 검토 관련 예외](https://support.google.com/merchants/answer/13507032?hl=en)도 있다. 검토에서 거절됐고 중지되지 않은 경우의 ID 재사용이 허용된다. 따라서 상품에서 ID 하나를 읽었다는 이유로 실제 적용 할인까지 확정할 수 없다.
- [Merchant API의 행사 리소스](https://developers.google.com/merchant/api/reference/rest/promotions_v1/accounts.promotions)는 계정·국가·언어·채널을 고려하며 `promotionId`와 선택적 `versionNumber`를 구분한다. 작은 버전의 삽입을 막고 같은 버전으로 다시 제출할 수 있다. 판매 사이트에서 시험 가능한 기간과 Google에 보이는 기간도 따로 지정한다. 이는 수정 순서를 관리하는 좋은 선례다. 판매자의 비공개 제출 자료를 비서가 읽을 수 있다는 의미는 없다.
- [Google 프로모션 정책](https://support.google.com/merchants/answer/2877565?hl=en)은 장바구니나 결제 단계의 혜택을 다룬다. 상품 페이지에 이미 반영된 단순 가격 인하는 [세일 가격 주석](https://support.google.com/merchants/answer/9017019?hl=en)도 따로 살펴야 한다. 한국 무료 등록의 한 요건은 지난 200일 중 30일의 유효한 기준 가격이다. 이 조건을 충족해도 어제 관심을 등록한 뒤 정상가가 한 번이라도 보였는지는 알 수 없다.
- **Adobe.** [2026년 12월 16일 발표](https://news.adobe.com/news/2026/12/adobe-unveils-new-tools)는 개인 에이전트 방문·과업 분석과, 판매자·사용자 동의에 따른 상품·가격·프로모션 제공을 설명한다. [AEM Sites Optimizer 릴리스 노트](https://experienceleague.adobe.com/en/docs/experience-manager-sites-optimizer/content/documentation/release-notes)는 방문 경로, 과업과 접근 장애 점검을 설명한다. [Adobe Commerce 카탈로그 가격 규칙](https://experienceleague.adobe.com/en/docs/commerce-admin/marketing/promotions/catalog-rules/price-rule-catalog-scheduled-changes)은 한 규칙에 순차적인 변경을 예약할 수 있다. 종료일 없이 활성화한 규칙을 끝낼 때도 비활성화 예약을 새로 만든다. 새 예약 수와 새 행사 수가 달라지는 사례다. 이 문서들에서는 중간 정상가 기록을 추가했을 때 관심 등록 이후의 정확한 기한 내 표시율이 얼마나 변하는지 비교한 결과를 확인하지 못했다. 타 제품의 지원 범위 전체를 판단할 근거도 없다.

## 이미 시험한 방식과 이번 변경

[기획표와 가격 기준 비교](catch-ledger-woo.ko.md), [쿠폰 한 장으로 100개 상품 연결](catch-origin-woo.ko.md), [회차와 재개 구분](catch-bridge-woo.ko.md), [변경 목록 전달](catch-delta.ko.md)은 판매자의 기획을 연결하거나 변경된 목록을 전달한다. 회차 시험의 합성 사례에서 정확한 회차를 주면 18건 중 18건을 찾았지만 의도적으로 잘못 준 별도 6건에서는 1건만 맞혔다. **새 기획을 다룰 때**는 매장·채널·상품 적용 범위를 고정하고 동일 기획의 단가 정정과 연장은 같은 회차에 둔다. 별도 기획에는 새 회차를 매긴다. 수정 순번은 늦게 도착한 이전 조건을 거르는 데 쓴다. 같은 순번에 내용이 다르면 원장을 확인할 때까지 보류한다. 내부 원본 ID나 쿠폰 코드 공개는 필요 없다.

[등록 뒤 시작일 비교](catch-seen-start.ko.md)는 공지 시각을 활용했다. [공개 가격표 재생](catch-ledger-sources.ko.md)에서는 관측한 재진입 16,964건 중 11,958건이 직전 할인가와 같았다. 이는 해당 미국 게임 가격표 표본의 수치다. 이번 변경은 정상가를 본 기록 하나를 공유해 **중간 조회를 놓친 기기**에서도 정상가 이후의 할인을 가려내는 실험이다. 행사 번호·수정 순번과 독립적으로 적용한다.

## 최소 도입 절차

1. **한 종류의 공개 가격만 선정한다.** 원화 단품, 비회원, 동일한 세금·지역 조건의 승인된 상품 그룹을 고정한다. [Store API의 상품 확장](https://developer.woocommerce.com/docs/apis/store-api/extending-store-api/available-endpoints-to-extend/)을 쓰면 `ProductSchema::IDENTIFIER`에 연결해 상품마다 `extensions` 안에 넣을 수 있다. 같은 정보가 기존 공개 HTML에 있으면 그 형식부터 시험한다.
2. **정상가를 보았을 때만 갱신한다.** 원본이 최신임을 별도로 확인하고 [목록 검사](../tools/offerwatch_catch_gap_catalog.py)를 통과한 상품에서 재고·구매 가능, 할인 꺼짐, 양수인 판매가와 정상가 일치를 확인한다. 상품별 최근 1회만 유지한다. `offerwatch_renew`의 `id`는 상품 ID, `unit`은 당시 단가, `from_ms`와 `to_ms`는 요청부터 응답까지의 UTC 밀리초 범위다. 예를 들어 200밀리초에 걸친 조회는 그 안의 어느 시점에 가격을 확인했다는 의미다. 200밀리초 내내 정상가였다고 가정하지 않는다. 미응답·품절·할인가 필드 누락을 정상가로 기록하지 않는다.
3. **비서 안에서 시간 순서를 확인한다.** 관측 범위는 최대 1초다. 그 시작이 등록 시각과 직전 표시 시각 모두를 엄격히 지나야 하고, 끝은 현재 할인 조회 시작보다 빨라야 한다. 서로 다른 시계의 오차까지 감안해 순서를 보장할 수 없으면 보류한다. 과거 단가보다 현재 단가가 낮고 지금 실제로 할인 중인지 확인한다. 등록 시각, 예산, 관심 목록, 동의와 표시 이력은 공유하지 않는다.
4. **표시를 별도 검증한다.** 현재 배송료를 더해 후보를 정한 뒤 승인된 카트에서 다시 계산하고 새 공개 응답과 대조한다. 조건이나 근거가 달라지면 멈춘다. [요청과 응답의 대조](catch-echo-adoption.ko.md)만으로 과거 기록의 진위를 보장할 수 없다. 호스트에서 동의·횟수·기한과 [표시·철회 결과](catch-seen-adoption.ko.md)를 관리한다. 열람 여부는 알 수 없다.

## 채택 판단

중간에 정상가가 짧게 나타나고 여러 기기가 그 구간을 놓치는 매장부터 시험한다. 같은 상품·조회 시각·검산 한도로 기본 HTML, 현재 일정, 정상가 기록을 포함한 HTML과 구조화 응답, 같은 이력을 직접 보관한 기기를 비교한다. 공유 관측이 중간 조회를 놓친 경우도 그대로 센다. 독립적인 가격 이력으로 확인한 적격 건수를 분모에 두고 마감 전 정확히 한 번 표시된 수, 조건 밖 표시, 중복, 확인 불명과 총 조회 비용을 나눠 본다. 공유 수집 비용과 원본 검증 비용을 합산한다.

이미 각 기기에서 같은 관측을 확보하거나 사용자가 배송 포함 추가 인하만 원하는 경우에는 이 확장을 생략한다. 새 기획 자체가 목표라면 회차 원장을 검토한다. 개인 가격·쿠폰·옵션을 분리할 수 없거나 공개 과거 가격의 노출을 원치 않거나 정상가 기록의 출처를 신뢰할 수 없으면 공개 실험을 진행하지 않는다. 이 조사는 공식 문서와 프로젝트 기록에 근거했다. 운영 매장 도입률과 고객 효과는 측정하지 않았다.
