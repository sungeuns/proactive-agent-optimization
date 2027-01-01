# 배송비를 읽을 수 있다면 어떤 할인부터 다시 확인할까

2026년 12월 29일 · [배송료 변경 실험 계획](catch-fare-plan.ko.md) · [과거 견적 재생 계획](catch-fare-replay-plan.ko.md) · [공동 조회 실험](catch-pool.ko.md)

**첫 도입 대상은 할인 중에도 무료배송 기준을 바꾸는 매장과, 여러 상품의 견적을 마감 전에 전부 갱신할 수 없는 비서다.** 한 권역에서 모두 같은 정액을 내면 단가순과 배송 포함 가격순은 같다. 이때는 금액을 상품마다 덧붙여도 확인 순서가 개선되지 않는다. 무료배송 경계의 양쪽에 상품이 있거나 견적을 받은 뒤 요금이 바뀌는 경우부터 시험한다.

## 매장 준비 검사에 통과해도 배송료는 비어 있었다

WooCommerce 11.4.1에서 [매장 점검 코드](https://github.com/woocommerce/woocommerce/blob/11.4.1/plugins/woocommerce/src/Internal/AgentReadiness/StoreOutputChecks.php#L566-L574)의 `product_shipping_schema`는 검사한 오퍼 중 하나에라도 비어 있지 않은 `shippingDetails`가 있으면 통과한다. [기본 생성 코드](https://github.com/woocommerce/woocommerce/blob/11.4.1/plugins/woocommerce/src/Internal/StructuredData/ShippingDestinations.php#L211-L226)는 배송 가능한 지역을 적고 그 지역의 첫 유효한 택배 방식에서 탐색을 끝낸다. 금액과 다른 배송 방식은 기록하지 않는다.

기존 [첫 실행](../results/measured/catch-pool.json)과 [반복 실행](../results/measured/catch-pool-repeat.json)의 상품 6개를 변경 전후로 다시 읽었다. 로컬 PHP 8.5에서 WordPress의 `wp-includes/functions.php`와 위 검사 클래스를 불러 각 상품의 `script`에서 추출한 Product 하나씩을 `StoreOutputChecks::offer_has([$product], 'shippingDetails')`에 전달했다. 내부 판정 함수만 실행했다. **24개 모두 참이었고 배송료가 든 항목은 0개였다.** 저장된 가격 HTML 조각에도 배송료는 없었다. 페이지의 다른 곳에 매장이 별도로 적은 문구까지 조사한 결과는 아니다.

| 한 실행의 시점 | 단가 95,000원 이하 | 실제 합계 95,000원 이하 | 단가에 4,000원을 더해 예상한 적격 |
|---|---:|---:|---:|
| 변경 전 | 6 | 2 | 2 |
| 변경 후 | 5 | 2 | 2 |

원문에서 `before_view`를 `bills`에, `after_view`를 `control`에 SKU로 연결했다. 한도는 사후에 정했고 4,000원은 이 매장의 알려진 정액이다. 두 번 모두 11건 중 7건이 한도를 넘었다. 가장 싼 두 상품을 먼저 보는 방법도 두 시점 모두 적격 두 건을 찾았다. 이 결과로 신규 필드의 우위나 알림 도달률을 주장할 수 없다. 두 실행은 같은 조건의 반복이다.

같은 자료의 첫 실행에서 WX-4의 `priceValidUntil`은 변경 전후 모두 12월 29일이었다. 오퍼의 `validThrough`는 한국 시각 21시 52분 17초에서 21시 52분 09초로 앞당겨졌다. [Woo의 날짜와 시각 출력](https://github.com/woocommerce/woocommerce/blob/11.4.1/plugins/woocommerce/includes/class-wc-structured-data.php#L522-L557)을 구분한다. 가격과 배송비가 같아도 날짜만 있으면 초 단위 마감은 모른다. 견적 이후 시작한 조회에서 상품과 마감도 함께 확인한다.

## 1원 더 싸지면 예산을 넘는 사례

로컬 11.4.1의 [무료배송 자격 함수](https://github.com/woocommerce/woocommerce/blob/11.4.1/plugins/woocommerce/includes/shipping/free-shipping/class-wc-shipping-free-shipping.php#L160-L212)와 [기본 배송 선택 함수](https://github.com/woocommerce/woocommerce/blob/11.4.1/plugins/woocommerce/includes/wc-cart-functions.php#L528-L605)를 직접 실행했다. 단품 한 개, 정액 4,000원, 무료 기준 93,000원 이상, 세금·쿠폰·이전 선택 없음으로 두었다. 카트와 수령 방식 조회는 대역으로 두고 필터는 입력을 그대로 돌려줬다. 자격이 있을 때만 무료를 요금 목록에 넣었다. 두 방식의 순서를 바꿔 `store-api`와 `shortcode` 각각 6조합을 실행했고 결과가 같았다. 이 표는 함수 단위 시험이다.

| 상품가 | 유료 우선 시 기본 합계 | 무료 우선 시 기본 합계 | 95,000원 한도에서 가능한 택배 |
|---:|---:|---:|---|
| 92,999원 | 96,999원 | 96,999원 | 없음 |
| 93,000원 | 97,000원 | 93,000원 | 무료 |
| 93,001원 | 97,001원 | 93,001원 | 무료 |

단가가 93,000원에서 92,999원으로 내려가면 최저 합계는 3,999원 오른다. 검산 두 번으로 최저 합계가 한도 안인 상품을 찾을 때 단가순은 한 건, 무료 가능 상품부터 보면 두 건이다. **기본 선택을 그대로 써야 하는 사용자라면 유료 우선 매장에서는 세 상품 모두 한도 밖이다.** [무료일 때 다른 요금을 숨기는 설정](https://woocommerce.com/document/hide-other-shipping-methods-when-free-shipping-is-available/)과 배송 순서를 확인한다. 사용자가 허용한 선택지를 실제 견적에 반영하고 택배와 방문 수령을 분리한다.

또한 93,000원에 일반 할인 1원을 적용한 대역 카트에서는 `ignore_discounts=no`일 때 무료가 사라졌고 `yes`일 때 남았다. [Woo 무료배송 조건](https://woocommerce.com/document/free-shipping/)에는 쿠폰 필수, 금액과 쿠폰 중 하나, 둘 다 필요한 경우도 있다. [기존 실측](floor-seller.ko.md)에서 별도 우편번호 요금과 개인별 면제가 확인됐다. 이런 주문에 위 단품 규칙을 적용하지 않는다.

## 새 형식을 설치하기 전에 확인할 경로

| 경로 | 읽을 수 있는 내용과 적용 범위 |
|---|---|
| 공개 HTML과 상품 JSON-LD | 배송지, 적용 상품, 세금, 금액, 무료 기준과 경계 포함 여부가 명시된 HTML도 사용한다. [OfferShippingDetails](https://schema.org/OfferShippingDetails)의 `shippingRate`는 범위나 설정 참조일 수 있다. 상한을 확정 배송비로 쓰지 않는다. |
| 매장 공통 정책 | [Google 검색의 ShippingService](https://developers.google.com/search/docs/appearance/structured-data/shipping-policy)와 [Schema.org ShippingConditions](https://schema.org/ShippingConditions)는 `orderValue` 구간과 `shippingRate`를 묶을 수 있다. 상품별 예외가 있으면 먼저 확인한다. 구간이 겹치거나 목적지 적용 범위를 모르면 미확정으로 남긴다. |
| 기존 상품 피드 | [Google Merchant Center](https://support.google.com/merchants/answer/14768922?hl=en)의 `free_shipping_threshold`는 한 국가의 단일 서비스에 쓰며 기본 `price`를 참조한다. 기본가 12만 원·할인가 92,999원일 때 Woo의 할인 중 소계에 같은 판정을 적용할 근거가 부족하다. |
| UCP | [2026-08-25 Fulfillment](https://ucp.dev/2026-08-25/specification/shopping/extensions/fulfillment/)에서는 카탈로그에서 수령 가능 방식을 찾고 결제에서 묶음별 선택지와 비용을 받는다. 로컬 Woo의 `src/Internal/ProductFeed/Mapping/UcpProductMapper.php`에서도 배송비를 직접 출력하는 코드는 찾지 못했다. 기존 결제 견적에 적합한 정보가 있으면 그 경로를 쓴다. |

### 판매자만 읽는 설정을 한 번에 점검하기

1. 판매자 측에서 [WooCommerce의 읽기 기능](https://developer.woocommerce.com/docs/features/mcp/abilities/)인 `woocommerce/shipping-zones-query` 지원 여부를 확인한다. [구현](https://github.com/woocommerce/woocommerce/blob/11.4.1/plugins/woocommerce/src/Internal/Abilities/Domain/ShippingZonesQuery.php#L95-L120)은 설정 읽기 권한을 요구하며 마지막에 나머지 지역인 구역 0을 포함한다. [첫 번째 일치 구역](https://woocommerce.com/document/setting-up-shipping-zones/)을 적용하므로 한국 전체 요금을 내기 전에 앞선 우편번호·세부 구역을 점검한다.
2. [반환 코드](https://github.com/woocommerce/woocommerce/blob/11.4.1/plugins/woocommerce/src/Internal/Abilities/Domain/Traits/ShippingZoneAbilityTrait.php#L93-L123)의 `enabled`, `method_id`, `order`와 기본 배송 방식의 문자열 설정을 읽는다. 정액은 `settings.cost`, 무료는 `settings.requires`와 `settings.min_amount`를 함께 본다. 외부 확장 방식의 설정은 생략된다. [기존 REST v3](https://developer.woocommerce.com/docs/apis/rest-api/v3/shipping-zone-methods)는 `settings.cost.value`처럼 한 단계 더 들어간다. [등급별 추가비 실측](parcel-woo-rank.ko.md)과 [Woo 정액 계산식](https://woocommerce.com/document/flat-rate-shipping/)을 참고해 수식·세금·등급별 비용·미확인 방식이 있으면 단순 정액 추정을 중단한다.
3. 판매자가 확인한 공통 조건만 기존 배송 정책이나 공개 목록에 반영한다. 관리 응답, 인증 정보, 주소, 관심 상품 목록은 공개하지 않는다. 매장 1곳의 정책이 여러 상품에 동일하다면 정책 한 번 갱신과 상품별 금액 재전송의 비용을 함께 비교한다. 여기서는 공식 문서와 로컬 소스를 대조했으며 관리 계정에 연결하지 않았다.

이 경로는 판매자의 사전 점검용이다. [이번 실험의 PHP 코드](../tools/offerwatch_catch_fare.php)는 서버 내부에서 설정을 직접 읽는다. 한국 단일 구역과 기본 두 방식, 무료일 때 유료 숨김 등을 요구한다. 승인한 비회원용 단순 상품에서 `extensions.offerwatch_fare.kr_guest`가 0이면 예상 무료이고 필드가 빠졌다면 미확정이다. 관리 기능이나 별도의 관리 API 키가 없어도 실행할 수 있다.

## 견적을 아껴도 되는 범위

단품 가격을 `p`, 무료 기준을 `T`, 고정 배송비를 `f`라고 두면 위 무료 우선 조건에서 예상 합계는 `p >= T`일 때 `p`, 나머지는 `p + f`다. 기준만 바뀐다면 두 기준 중 작은 값 이상, 큰 값 미만인 상품만 무료 자격이 뒤집힌다. 그 구간에서 새 예상 합계가 한도 안에 드는 상품을 먼저 확인한다. 기존에 알린 상품이 한도 밖으로 바뀔 위험도 같이 확인한다. 비용이 바뀐 상품은 예산 안에 남더라도 이전 총액을 계속 표시하지 않는다.

예를 들어 100건을 이미 확인했고 마감 직전에 1건만 다시 확인하면 후속 견적은 100건에서 1건으로 준다. 처음부터 합치면 200건에서 101건으로 줄어든다. 두 번 모두 필요한 최초 견적이 전체 절감 폭을 제한한다. 정책 조회와 카트별 호출 수까지 반영하기 전의 산술 예시다.

변경 범위나 최신성을 모르면 이전 추정으로 후보를 영구 삭제하지 않는다. [Woo 카트 응답](https://developer.woocommerce.com/docs/apis/store-api/resources-endpoints/cart/)에서 해당 단품과 수량, 배송 계산 완료, 선택한 방식, 세금·추가비와 총액을 확인한다. [계산 전 배송료](https://github.com/woocommerce/woocommerce/blob/11.4.1/plugins/woocommerce/src/StoreApi/Schemas/V1/CartSchema.php#L390-L400)는 `null`이다. 확인을 마치기 전에 마감되면 노출하지 않는다.

같은 검산 한도에서 단가순, 직전 정액과 문턱 재사용, 현재 조건이 같은 HTML과 JSON, 전수 재검산을 비교한다. 최초 견적과 재검산, 정책 조회를 합산하고 **종료 전 정확한 표시 수, 누락 수, 잘못된 총액이 보인 수**를 함께 기록한다. 확인을 줄이느라 누락이 늘면 적용 범위를 좁힌다. 동일한 정책을 이미 읽을 수 있는 매장은 전용 필드를 추가할 이유가 작다.
