# 예약 시각을 매장 연동 데이터에서 꺼낼 수 있을까

**매장에 저장한 미래 할인 시각을 Google for WooCommerce의 판매자용 변환 단계에서 읽을 수 있었습니다.** [공개 플러그인](https://wordpress.org/plugins/google-listings-and-ads/) 3.14.0이 가상의 매장 5곳에서 만든 요청 본문 95개를 조사했습니다. 이 본문은 매장이 Google로 제출할 용도입니다. 상품 페이지 방문자나 개인 에이전트가 접근할 수 있다는 근거는 없습니다. 매장과 합의한 별도 공개 경로가 여전히 필요합니다.

[상세 결과](../results/feed-export.json) · [실험 실행기](../optional/woo/feed_export.py) · [격리된 매장 코드](../optional/woo/feed_export.php) · [변환 결과 재검사](../tests/test_feed_export.py)

## 어느 단계까지 확인했나

- [Google 판매자 파일 규격](https://support.google.com/merchants/answer/6324460?hl=en)은 CSV·TSV·XML에서 `sale_price_effective_date`에 두 시각을 슬래시로 구분하는 형식을 설명합니다. 분과 시간대까지 있는 예시입니다. [Merchant API 상품 속성](https://developers.google.com/merchant/api/reference/rest/products_v1/ProductAttributes)은 `salePriceEffectiveDate`를 두 경계가 있는 객체로 표현합니다. 이번에 실행한 경로는 Merchant API용 변환입니다.
- WordPress 7.2와 WooCommerce 11.4.1을 매번 새 로컬 DB에 설치했습니다. 서울, 뉴욕, 파리, 콜카타와 UTC 시간대로 나누고 통화는 KRW로 고정했습니다. 상품을 저장한 뒤 다시 읽어 배포본의 [WCProductInputAdapter](https://github.com/woocommerce/google-listings-and-ads/blob/3.14.0/src/Product/WCProductInputAdapter.php#L300-L358)와 [ProductInput](https://github.com/woocommerce/google-listings-and-ads/blob/3.14.0/src/API/Google/Mapi/Models/ProductInput.php#L77-L104)을 실행했습니다. 실제 Merchant Center 계정 연결, 승인, 외부 전송, 동기화 대기열, 쇼핑 노출, 알림 수신은 시험하지 않았습니다.
- `tools.sale_times.select`에 변환한 요청 본문 전체를 로컬로 넣었습니다. 선택 기준 시각은 미래 행사의 하루 전이며 시작이 없거나 과거인 대조는 2032년 1월 1일로 정했습니다. 결과 파일의 `projection`에는 모의 상품의 식별자와 주소, 할인 금액, 날짜와 그룹만 보존했습니다. 재검사는 이 부분만 다시 입력한 결과를 전체 본문에서 나온 `hint`와 대조합니다.

## 판매자 연동에 쓸 수 있는 정보

| 실제 변환한 조건 | 건수 | 판매자용 본문과 시작 시각 선별 결과 |
|---|---:|---|
| 예약 생성, 동일 상품 시작 1초 연기 | 10 | 초 단위 변경 5건을 포함해 모두 UTC 원본과 일치 |
| 옵션 4종, 미국과 유럽 시각 변경 구간 | 20 | 각 옵션의 시작과 종료가 오프셋과 함께 유지됨 |
| 종료가 없는 미래 할인과 다음 날에 끝나는 할인 | 20 | 시작은 전부 정확함. 10쌍의 변환 결과 전체가 같음 |
| 매장이 다른 동일 판매자 피드 ID | 5 | 유효한 미래 시작 5건. 매장 연결을 별도로 검증해야 함 |
| 예약 전, 취소 후, 종료 후 | 15 | 가격 할인과 행사 구간 필드가 사라져 시작 후보 0건 |
| 종료만 지정, 생성일에 시작, 이미 시작, 날짜 없음 | 20 | 예약할 미래 시작 0건 |
| 시작과 종료가 같은 초 | 5 | 두 경계가 같아서 시작 후보 0건 |

합성 입력 95건 중 55건에서 미래 시작을 정확히 읽었습니다. 나머지 40건은 거절해야 하는 대조 조건입니다. 모든 미래 시작 사례는 저장 직후 가격 할인이 아직 활성화되지 않았는데도 판매자용 데이터에 할인 금액이 들어 있었습니다. 금액을 미리 읽었다는 이유로 사용자에게 알리면 오표시가 될 수 있습니다.

### 날짜 두 개가 채워졌다고 둘 다 판매자가 지정한 것은 아닙니다

[예약일 변환 로직](https://github.com/woocommerce/google-listings-and-ads/blob/3.14.0/src/Product/WCProductInputAdapter.php#L759-L831)은 미래 시작만 지정하면 현지 달력으로 하루 뒤를 종료로 가정합니다. 뉴욕 매장에서 봄과 가을 전환을 지나면서 실제 간격은 각각 23시간과 25시간이었습니다. 미래 종료만 지정한 5건에는 상품 생성 시각을 사용했습니다. 각 상품을 같은 ID로 다시 저장해 그 추정값을 명시하자 총 15쌍 모두 변경 전후의 요청 배열 전체가 같았습니다. 원본 계약이나 매장 저장값 없이는 변환 결과만 보고 입력을 구별할 수 없습니다.

[WooCommerce 11.4.1의 할인 판정](https://github.com/woocommerce/woocommerce/blob/11.4.1/plugins/woocommerce/includes/abstracts/abstract-wc-product.php#L1931-L1945)은 저장된 마지막 초를 포함합니다. [Merchant API Interval](https://developers.google.com/merchant/api/reference/rest/Shared.Types/Interval)은 종료 시각을 제외합니다. 변환기는 명시된 종료 시각의 숫자를 그대로 전달했습니다. 같은 초에 시작과 종료를 둔 시험에서는 API 구간이 비어 있습니다. 종료 시각이 정밀하더라도 구매 가능한 마지막 순간은 다시 확인해야 합니다.

### 매장과 상품을 어떻게 연결할까

[기본 식별자와 링크 변환](https://github.com/woocommerce/google-listings-and-ads/blob/3.14.0/src/Product/WCProductInputAdapter.php#L422-L452)은 WooCommerce 상품 ID를 이용한 식별자와 상품 고유주소를 보냅니다. 실습 SKU `OW-Q`의 ID는 `gla_11`이었습니다. `select`가 반환하는 `sku`는 이 단계에서 피드 ID입니다. 매장이 관리하는 SKU와 별도로 연결합니다.

- 매장별로 상품과 시간을 다르게 만든 `cross_store`에서 피드 식별자 `gla_23`, 라벨 `KR`, 언어 `en`이 5곳에서 모두 같았습니다. 가상 주소를 구분하려고 이 행만 WordPress `home_url` 필터에서 서로 다른 HTTPS 테스트 호스트를 지정했습니다. 어떤 호스트에도 접속하지 않았습니다.
- 옵션 4개는 각각 다른 피드 ID를 받았지만 이 간소화한 시험 상품에서는 같은 상위 상품 주소와 그룹을 받았습니다. 옵션 구성이 다른 실제 매장에서는 주소 형태가 달라질 수 있습니다. 정확한 매장 주소, 개별 옵션 ID, 시장과 언어, 판매자가 확인한 시작 시각을 함께 대조해야 합니다. 주소 문자열 일치만으로 발행자를 인증할 수 없습니다.
- 판매자에게 요청할 최소 자료는 사전 공개에 동의한 상품의 식별자와 확인한 행사 시각입니다. 전체 요청 본문, 판매 계정, 사용자 가격 한도는 공개하지 않습니다. 연기와 취소 처리는 변경된 본문이 원래 등록 뒤에도 에이전트에 도착하는지 별도로 확인해야 합니다.

[공개 전 대조 도구](../tools/sale_times.py)의 `approved`에 5개 매장 승인 예시와 5개 프로그램 출력에서 뽑은 `cross_store` 자료를 교차 입력했습니다. 일치하는 5건에서만 해당 매장의 SKU와 UTC 시각을 돌려받았습니다. 20개 잘못된 조합을 모두 거절했고, 추가로 주소만 달랐던 20건과 시각만 달랐던 20건도 거절했습니다. 승인 예시는 시험용으로 미리 정한 값입니다.

## 다시 실행하기

기록만 확인할 때는 Python 3.10 이상과 시스템 시간대 자료가 필요합니다.

```sh
python3 -B -m unittest discover -s tests -p test_feed_export.py
```

새 매장을 만드는 선택 실험은 [WooCommerce 로컬 환경](woo-preflight.md)과 [3.14.0 배포본](https://downloads.wordpress.org/plugin/google-listings-and-ads.3.14.0.zip)을 사용합니다. 해당 ZIP을 풀지 않고 `artifacts/google-listings-and-ads.3.14.0.zip`에 둡니다. [실행기](../optional/woo/feed_export.py)가 SHA-256으로 버전을 대조합니다. 실제 계정 설정은 필요 없습니다. 가상 2032년 행사가 테스트 실행 시점보다 미래여야 합니다.

```sh
python3 -B -m optional.woo.feed_export --check
```
