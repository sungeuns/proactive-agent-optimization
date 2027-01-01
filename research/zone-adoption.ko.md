# 같은 배송비 표를 다른 곳에 옮기면 왜 금액이 바뀔까

2026년 12월 27일 · [기존 단품 카트 실험](parcel-woo.ko.md) · [배송 조건 변경 시점](fare.ko.md)

**첫 도입은 국내 정액 배송과 우편번호 예외를 함께 운영하는 매장에서 시작한다.** 판매자가 준비할 것은 기본 요금, 예외의 적용 순서와 배송 불가 조건이다. 에이전트는 같은 공개 자료를 받아 기기에서 후보를 고른 뒤, 사용자가 허락한 경우에만 새 카트를 확인한다. 전국 요금과 지역 요금이 동시에 보일 때 어느 쪽을 쓰는지가 핵심이다.

## 세 가지 우편번호 예외를 다시 계산했다

[기존 매장의 원자료](../results/parcel-woo.json)에서 `postal_more`, `postal_less`, `postal_block`을 골랐다. [설치 코드](../optional/parcel_woo.php)가 가상 우편번호 `99999` 전용 구역을 순위 1, 한국 공통을 순위 10에 뒀다. 각 설정에서 `04524`와 `99999`의 새 비회원 카트의 기본 선택을 읽었다. 상품가 97,000원, 단품 한 개, 배송 포함 100,000원 한도다.

| 매장 설정 | 일반 주소 합계 | 예외 주소 합계 | 두 요금 중 싼 쪽을 예외 주소에 쓰면 |
|---|---:|---:|---|
| 공통 1천 원, 예외 4,500원 | 98,000원 | 101,500원 | 98,000원으로 잘못 통과 |
| 공통 4,500원, 예외 1천 원 | 101,500원 | 98,000원 | 98,000원으로 통과 |
| 공통 1천 원, 예외 배송 불가 | 98,000원 | 배송 불가 | 불가 조건을 별도로 지키면 제외 |

세 경우 모두 일반 주소에는 공통 요금만 적용했다. 예외 주소까지 공통 요금으로 계산하면 **6건 중 3건**의 금액 또는 배송 불가 상태가 맞았다. 실제 적격 3건 중 1건을 놓치고, 2건을 잘못 통과시켰다. 예외 주소에서 배송 불가를 우선하고 나머지는 겹치는 요금 중 최저가를 쓰면 **5/6건**, 매장의 순위를 그대로 적용하면 **6/6건**이었다. 배송 불가일 때 카트의 합계 필드에는 97,000원이 남아 있었다. 선택한 배송 수단과 가능한 요금이 없어서 제외했다.

[첫 확장 설치](../results/parcel-woo-first.json)와 [수정 설치](../results/parcel-woo-extension.json)에서도 같은 6건이 재현됐다. 세 설치를 독립적인 구매자 18명으로 합산하지 않았다. 의도적으로 만든 반례의 사후 재계산이며 아래 외부 서비스의 실제 응답이나 기기 알림 성공률을 측정한 값은 아니다.

## 발행 경로별로 지켜야 하는 차이

- [WooCommerce 배송 구역](https://woocommerce.com/document/setting-up-shipping-zones/)은 위에서부터 처음 일치하는 구역 하나를 선택한다. 판매자의 실제 설정 순서를 보존해야 한다. [JSON-LD 1.1](https://www.w3.org/TR/json-ld11/#sets)에서 일반 배열에 담긴 여러 값은 기본적으로 순서를 보장하지 않는다. 배열 순서만으로 구역 우선순위를 전달하면 처리 과정에서 의미를 잃을 수 있다.
- [Schema.org의 DefinedRegion](https://schema.org/DefinedRegion)은 우편번호와 범위를 표현하고 [ShippingConditions](https://schema.org/ShippingConditions)는 지역과 주문 금액 같은 조건을 함께 표현한다. [Google 검색의 조직 배송 정책](https://developers.google.com/search/docs/appearance/structured-data/shipping-policy)은 여러 조건이 동시에 적용되면 배송료가 가장 낮은 것을 사용하며 동가일 때 더 빠른 배송을 고른다. 이런 경로로 내보낼 때는 두 구역이 겹치지 않게 표현할 수 있는지 먼저 확인한다.
- **한국 주소를 쓰는 경우** [Merchant Center 상품 배송 속성](https://support.google.com/merchants/answer/6324484?hl=en)에서 한국은 배송비 필수 국가에 들지만 상품의 `postal_code` 지원 국가 목록에는 없다. [Google 검색의 상품](https://developers.google.com/search/docs/appearance/structured-data/merchant-listing)과 [조직](https://developers.google.com/search/docs/appearance/structured-data/shipping-policy) 배송 정보도 우편번호 지원 국가로 호주·캐나다·미국을 명시한다. 따라서 한국 우편번호 예외를 검색에 노출할 수 있다고 약속하지 않는다.
- 국내 판매자의 [네이버 커머스API 상품 설정](https://apicenter.commerce.naver.com/docs/commerce-api/current/create-product-product)은 내륙과 제주·도서산간을 가르는 2권역, 제주와 그 외 도서산간을 다시 나누는 3권역의 **추가 요금**을 구별한다. 묶음배송 가능 상품은 N배송 예외 등을 확인한 뒤 [묶음배송 그룹 설정](https://apicenter.commerce.naver.com/docs/commerce-api/current/get-delivery-bundle-group-product)까지 대조한다. 그룹의 추가 요금을 WooCommerce의 구역별 정액으로 바로 복사하지 않는다. 가상 코드 한 개로 실제 도서산간 권역을 추정할 수 없다.

## 첫 행사에서 측정할 것

1. 판매자는 먼저 기존 자료로 위 세 경우를 재생한다. 공통 요금, 겹친 요금의 최저가, 명시적 순위, 모든 건을 새 카트로 확인하는 네 방식을 비교한다. 같은 금액·시간·구역 정보를 담은 짧은 HTML과 구조화 공지도 짝지어 비교한다. 매장 순위는 유지한 채 전송 배열만 뒤집으면 판정은 같아야 한다. 실제 매장 순위가 달라지면 새 카트와 다시 대조한다.
2. 기기는 우편번호 앞의 0을 유지하고 등록한 배송지가 바뀌면 이전 견적을 폐기한다. **공개 목록을 같은 주소에서 받아도 최종 조회까지 익명인 것은 아니다.** [WooCommerce 카트](https://developer.woocommerce.com/docs/apis/store-api/resources-endpoints/cart/)는 배송지 우편번호를 받을 수 있다. 특정 지역만 적격인 상품을 조회하는 행동 자체도 지역의 단서가 된다. 공개 수신과 개인 카트 승인을 분리하고, 발행자에게 보인 상품 수와 배송지 전송 횟수를 따로 센다.
3. 첫 행사와 다음 행사를 구분한다. 실험용 주소마다 마감 전 정확한 표시, 누락, 잘못된 표시, 발행 수정 시간과 추가 조회 수를 기록한다. 한도가 바뀌지 않아도 [쿠폰 전후 무료 기준](https://woocommerce.com/document/free-shipping/)이나 지역 규칙을 확정할 수 없으면 결제 총액 표시를 보류한다. 다음 행사에서도 설정을 재사용했는지와 기존 방식보다 줄어든 수작업을 확인한다.
