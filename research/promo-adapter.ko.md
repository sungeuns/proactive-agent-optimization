# 기존 WooCommerce 프로모션에서 사라지는 결제 조건

**같은 Google 판매자용 프로모션 본문으로 95,000원과 110,000원이 모두 나왔다.** 11만 원 상품에 15,000원 할인을 적용한 뒤 무료 배송만 바꾼 결과다. 무료 배송 쿠폰을 그대로 두고 매장의 배송 방법만 바꿔도 같은 일이 일어났다. 판매자가 기존 연동으로 만든 상품·쿠폰 연결을 재사용하고, 매장 안에서 실제 적용 조건을 추가로 확인하는 방식을 시험했다.

[사전 계획과 후속 질문](promo-adapter-plan.ko.md) · [주 데이터](../results/promo-adapter.json) · [추가 반례](../results/promo-adapter-crossing.json) · [PHP 변환](../optional/woo/promo_adapter.php) · [매장 실행](../optional/woo/promo_adapter.py) · [오프라인 대조](../optional/promo_adapter.py) · [회귀 검사](../tests/test_promo_adapter.py)

## 실제 변환기와 실제 장바구니

[Google for WooCommerce](https://wordpress.org/plugins/google-listings-and-ads/) 3.14.0 배포 ZIP을 [기존 상품 변환 실험](feed-export.ko.md)과 같은 SHA-256으로 고정했다. 일회용 WordPress 7.2와 WooCommerce 11.4.1에 가상 조명과 비교 상품을 만들고 같은 합성 쿠폰을 반복 편집했다. 각 행은 기준 조건을 복원하고 그 행의 조건과 공개 승인만 적용한 독립 대조다.

플러그인의 자동 로더로 `WCCouponAdapter::get_promotion()`과 `WCProductInputAdapter::get_product_input()`을 실행했다. 쿠폰과 지원 국가 확인 함수도 따로 호출했다. UTC 매장 32가지, 첫 측정 뒤 추가한 서울 매장 7가지다. 새 Store API 손님 장바구니는 각각 38건과 10건이었다. 두 기록을 별도의 새 설치에서 다시 만들어 전체 결과가 일치했다. 주문은 모두 0건이다. 판매자 계정 연결, 외부 요청, 동기화 대기열, Google의 승인, 실제 노출은 시험하지 않았다.

## 그대로 쓸 수 있는 필드

[Merchant API 프로모션 정의](https://developers.google.com/merchant/api/reference/rest/promotions_v1/accounts.promotions)와 로컬 변환기 결과를 대조했다. 아래는 이 버전과 테스트 설정의 출력이다.

| 필드 | 관측 결과와 적용 범위 |
|---|---|
| `promotionId`, `targetCountry`, `contentLanguage`, `redemptionChannel` | 기본값은 `gla_16`, `KR`, `en`, `["ONLINE"]`이었다. 쿠폰 편집 후에도 ID가 같아 별도의 개정 번호가 필요하다. 독립 매장끼리도 같은 값이 나와 판매자별로 연결해야 한다. |
| `offerType`, `genericRedemptionCode` | `GENERIC_CODE`와 합성 코드 `save10`이다. 코드명과 할인액은 독립적이다. 공개 권한도 따로 확인한다. |
| `itemIdInclusion`, `itemIdExclusion` | 포함·제외 목록의 `gla_10`, `gla_11`은 같은 매장에서 상품 변환기가 낸 `offerId`와 일치했다. LAMP만 허용하면 OTHER가 거절됐고 LAMP를 제외하면 반대였다. 전체 상품은 `ALL_PRODUCTS`였다. |
| `moneyOffAmount`, `minimumPurchaseAmount` | 15,000원과 100,000원은 각각 `amountMicros` 문자열 `15000000000`, `100000000000`과 `currencyCode=KRW`로 나타났다. 최소 구매액을 110,001원으로 올리면 조명 한 개는 거절됐다. |
| `promotionEffectiveTimePeriod` | 직접 지정한 종료 시각을 1초 바꾼 편집이 보존됐다. 서울 설치에서 시작은 UTC, 끝은 +09:00으로 나타났다. 동일한 절대 시각으로 변환해 대조했다. |

[공식 규격의 노출 위치](https://developers.google.com/merchant/api/reference/rest/promotions_v1/accounts.promotions#attributes)에 속하는 `FREE_LISTINGS`는 배송료를 알려 주지 않는다. 한국·미국은 이 값과 `SHOPPING_ADS`가 함께 나왔고 영국·싱가포르는 `SHOPPING_ADS`만 나왔다. 모든 경우 원화가 유지됐다. 싱가포르는 이 배포본의 프로모션 지원 국가 목록에 없는데도 변환기만 직접 부르면 본문이 생성됐다. 해외 주문은 시도하지 않았다.

## 같은 본문이 다른 결과를 낸 경우

주 데이터 32개 중 기준 자체를 포함해 13개의 전체 프로모션 배열이 기준과 같았다. 아래 비교는 한 행의 모든 프로모션 필드가 같은 사례를 묶었다. 오른쪽은 따로 조회한 장바구니다.

| 실제로 바꾼 조건 | 변환 결과 | 결제액 또는 판정 |
|---|---|---|
| 무료 배송 끔 → 켬 | 15,000원 정액 할인 | 110,000원 → 95,000원 |
| 무료 배송 켠 채 금액 또는 쿠폰 허용 → 금액만 허용 → 복원 | 같은 15,000원 할인 | 95,000원 → 110,000원 → 95,000원 |
| 장바구니 정액 → 상품별 정액 → 상품별 한 개까지만 할인 | 전부 `MONEY_OFF` | 두 개 주문 견적 205,000원 → 190,000원 → 205,000원 |
| 12.5% → 13% | 두 경우 다 `percentOff="13"` | 111,250원 → 110,700원 |
| 후속 22.5% → 23% | 두 경우 다 `percentOff="23"` | **100,250원 → 99,700원** |
| 전역 한도 1회에서 사용 가능 → 소진 | 사용량 필드 없음 | 110,000원 → 거절 |

- **수량과 상한을 별도로 대조해야 한다.** [프로모션 규격](https://developers.google.com/merchant/api/reference/rest/promotions_v1/accounts.promotions#attributes)에는 최소 구매 수량과 최대 수량 필드가 있다. 이번 상품별 할인 개수 제한은 변환되지 않았다. 최대 구매액은 `limitValue`로 나타났고 WooCommerce에서 15만 원 상한이면 11만 원 상품 한 개는 통과했으나 두 개는 거절됐다. 이를 상품 한 개의 가격 제한으로 해석하면 두 개 견적을 잘못 판단한다.
- **기간이 채워져도 판매자가 직접 지정했는지 알 수 없다.** 기한 없음과 직접 입력한 시작 183일 뒤가 동일했다. 생성 시각보다 앞선 종료일과 생성 1초 뒤도 같은 값이 됐다. 시작은 해당 쿠폰 게시 시각에서 왔다. 외부 공개 허용 시각은 별도로 확인해야 한다.
- **변환할 수 있는 범위와 공개 허용 범위가 다르다.** 이메일 제한과 할인 상품 제외 설정에서 `CouponSyncer::is_coupon_supported()`가 거짓이었다. 그 경우에도 실험을 위해 변환기를 직접 호출한 결과는 기본 쿠폰과 같았다. 실제 동기화로 이런 코드가 유출됐다는 근거는 없다. 반대로 전역 횟수 소진과 초안은 이 함수가 참이어도 장바구니에서 거절됐다.

## 판매자 도입에 필요한 대조

매장 안에서 승인한 코드와 상품 ID, 한국 배송 방식, 원본 할인 유형과 반올림 전 금액, 명시한 종료 시각, 사용 제한과 공개 상태를 확인했다. 조건을 모르는 경우는 보류했다. 저장 데이터에는 합성 값만 쓰며 대조 입력과 손님 견적을 공개 문서에 넣지 않는다. 한도 판정에 사용할 시간은 2026년 12월 26일 UTC 0시로 고정했다.

1. 39개 입력 중 15개에 대해 단품 한 개의 [공지 양식](../tools/perks.py)을 만들었다. 일반 HTML과 JSON을 포함한 HTML을 각각 재해석했다. 높은 한도에서 총액 14개와 최소 구매액 미달 1개가 확인됐고, 10만 원 이내인 경우는 6개였다. 나머지 24개는 이 예시가 다루지 않는 조건이거나 공개할 수 없어 판정을 보류했다.
2. 그중 [프로모션 가져오기 도구](../tools/promo_import.py)의 지원 배송 규칙과 일치하는 14개를 별도로 변환해 두 결과의 모든 필드가 같았다. 정률은 원본 정수 비율을 대조했다. 금액만으로 무료 배송을 정하는 후속 사례 한 건은 로컬 계산에서 쿠폰의 실효 무료 배송을 해제했고 가져오기 도구는 지원하지 않는 규칙으로 거절했다.
3. 기존 프로모션을 에이전트가 직접 읽을 수 있다고 가정하지 않았다. 판매자가 승인한 범위에서 상품 연결을 재사용하고, 쿠폰이나 배송 방법을 바꿀 때 각 원본을 다시 확인하는 접근이 적합하다. 실제 할인이 적용되는지는 개인의 최신 장바구니를 확인해야 한다. 이 실험은 판매자 작업 시간과 사람에게 도달한 알림을 측정하지 않았다.

## 재현

```sh
python3 -B -m optional.promo_adapter
python3 -B -m optional.promo_adapter --preview free
python3 -B -m optional.promo_adapter --holdout --preview rule_changed
python3 -B -m unittest discover -s tests -p test_promo_adapter.py
```

[로컬 실행 환경](../optional/woo/runtime.py)과 고정 ZIP이 있는 일반 사용자 계정에서는 아래 명령으로 임시 매장을 두 번 새로 만든다. 기본 장바구니 실험기의 사본에서만 같은 상품 두 개를 허용한다.

```sh
python3 -B -m optional.woo.promo_adapter --verify
python3 -B -m optional.woo.promo_adapter --verify --holdout
```
