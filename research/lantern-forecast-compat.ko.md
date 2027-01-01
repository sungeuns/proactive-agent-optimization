# 할인 예고를 먼저 넣으면 기존 추적기가 행사 전부터 할인가를 읽는다

2026년 12월 28일 한국 시각 · [시험 계획](lantern-forecast-compat-plan.ko.md) · [원본 파서 호출](../optional/lantern_forecast_compat.php) · [페이지 생성과 채점](../optional/lantern_forecast_compat.py) · [관측 원장](../results/measured/lantern-forecast-compat.json) · [독립 검산](../tests/test_lantern_forecast_compat.py)

**현재 구매할 수 있는 가격을 Product에 유지하고 예고 시각을 따로 공개하면, 이번 시험에서 기존 가격 추적기의 판독이 유지됐다.** 할인이 시작되기 1초 전 화면의 현재가는 10,000원이었다. 유효 시각을 명시한 9,000원 할인 오퍼를 배열 맨 앞에 넣었더니 PriceBuddy의 Schema.org 파서가 이 가격을 골랐다. 같은 페이지에서 현재가를 가리키도록 설정한 CSS는 10,000원을 골랐다.

이 시험은 [PriceBuddy v1.1.7](https://github.com/jez500/pricebuddy/releases/tag/v1.1.7)이 **가격·통화·재고를 어떻게 읽는지** 측정했다. 가격과 재고가 개인의 조건에 맞는다고 분류한 횟수는 별도의 채점 결과다. 앱의 내부 알림 생성, 외부 발송, 기기 표시, 실제 거래를 세지 않았다.

## 순서만 바꾸면 어떻게 달라질까

정상가는 10,000원, 목표가는 9,500원 이하다. 같은 상품을 할인 시작 1초 전, 시작 순간, 마지막 1초와 종료 순간에 각각 읽었다. 할인 단가 세 가지, 행사 중 판매 상태 세 가지, 가격 표기 두 가지, 시각 표기 두 가지로 만든 36개 조건에서 총 144개 시점을 채점했다. 이 중 할인 중에 목표가를 충족하고 즉시 구매할 수 있는 경우는 8개 조건에서 두 번씩 총 16개 시점이다.

표의 ‘일치’는 현재 단가·원화·판정 재고 세 값이 모두 맞은 시점 수다. ‘시작 전’과 ‘종료 후’는 각각 한 시점에서 생긴 잘못된 후보 수다. ‘판매 불가’는 할인 중 품절이나 예약 판매인데도 당장 살 수 있다고 판단한 횟수다.

| 같은 상품 페이지를 읽는 방법 | 일치 / 144 | 정확한 후보 / 16 | 시작 전 | 종료 후 | 판매 불가 |
|---|---:|---:|---:|---:|---:|
| 현재 Offer 하나 | 144 | 16 | 0 | 0 | 0 |
| 현재 Offer + 화면의 HTML time | 144 | 16 | 0 | 0 | 0 |
| 현재 Offer + 별도 JSON 시각 안내 | 144 | 16 | 0 | 0 | 0 |
| offers 배열에서 정상가를 항상 먼저 | 72 | 0 | 0 | 0 | 0 |
| offers 배열에서 할인가를 항상 먼저 | 72 | 16 | 8 | 8 | 0 |
| offers 배열에서 현재가가 먼저 오도록 변경 | 144 | 16 | 0 | 0 | 0 |
| Product 스크립트 두 개에서 정상가를 항상 먼저 | 72 | 0 | 0 | 0 | 0 |
| Product 스크립트 두 개에서 할인가를 항상 먼저 | 72 | 16 | 8 | 8 | 0 |
| @graph의 Product 두 개에서 정상가를 항상 먼저 | 72 | 0 | 0 | 0 | 0 |
| @graph의 Product 두 개에서 할인가를 항상 먼저 | 72 | 16 | 8 | 8 | 0 |
| 두 기간의 가격을 AggregateOffer에 합친 진단 | 24 | 16 | 24 | 24 | 32 |
| 현재 Offer의 구조화 재고를 생략한 진단 | 96 | 16 | 0 | 0 | 32 |
| 현재가·재고에 맞춰 설정한 CSS, 각 방법별 | 144 | 16 | 0 | 0 | 0 |

- 정상가를 항상 먼저 뒀을 때는 할인 중에도 이미 끝난 정상가를 읽었다. 할인가를 항상 먼저 뒀을 때는 행사 시작 전과 종료 후까지 할인 가격을 읽었다. 가장 앞에 있는 오퍼가 바뀌지 않는 두 경우에서 유효 조건 8개 중 **행사 안에서 정확하고 양쪽 경계 밖에서 조용했던 조건은 0개**다. 현재 Offer만 두고 시각을 따로 알리면 8개 모두 이 조건을 충족했다.
- 두 기간을 한 최저·최고가 범위로 요약하는 행은 가격과 재고를 모두 잃을 수 있는 경우를 알아보는 진단이다. 상위 오퍼에 재고가 없었다. 현재가만 주고 재고를 뺀 대조에서도 32번의 오판이 있었다. 각 진단의 결과는 유효 조건 8개만 평가하면 드러나지 않는 문제를 보여 준다.
- 현재가가 먼저 오도록 매번 재정렬해도 같은 좋은 결과를 얻었다. 단, 전환할 때마다 제때 순서를 갱신해야 한다. 실험에서는 원본을 매번 새로 전달했다. [가격 응답 캐시와 반복 알림](lantern-bridge.ko.md)의 영향을 별도로 확인해야 한다.

## 왜 이런 결과가 나왔나

[공식 매장 설정 문서](https://pricebuddy.jez.me/stores)는 자동으로 매장을 만들 때 Schema.org 전략을 먼저 시험한다고 설명한다. 이번에는 두 전략을 명시적으로 지정했다. [원본 StrategyExtractor](https://github.com/jez500/pricebuddy/blob/v1.1.7/app/Services/StrategyExtractor.php#L19-L44)와 [SchemaOrgService](https://github.com/jez500/pricebuddy/blob/v1.1.7/app/Services/SchemaOrgService.php#L28-L61)는 첫 Product에서 가격을 찾는다. 종합 최저가, 오퍼의 직접 가격, 첫 배열 요소의 가격, 가격 명세의 가격 순으로 찾는 이 경로에서는 유효 시각을 대조하지 않는다. [재고 변환 코드](https://github.com/jez500/pricebuddy/blob/v1.1.7/app/Enums/StockStatus.php#L172-L204)는 Schema.org 재고가 없을 때 판매 중으로 판정할 수 있다.

[validFrom](https://schema.org/validFrom)과 [validThrough](https://schema.org/validThrough)는 Offer에 날짜나 시각을 넣을 수 있는 속성이다. 여기서는 종료 순간이 포함되지 않는다는 별도 규칙을 페이지의 문구와 판정 양쪽에 적용했다. UTC와 한국 시각, 숫자와 숫자 문자열을 바꾸어도 각 방식 안에서 판독 결과가 같았다. 일반 매장의 시각·통화 표기를 모두 시험한 결과는 아니다.

## 판매자가 바로 시험할 수 있는 방법

1. 현재 판매하는 SKU의 단가·통화·재고만 한 Product의 현재 Offer에 유지한다. 화면에서도 현재 가격과 행사 예고를 분리한다.
2. 표시할 수 있는 행사 시각은 HTML의 `time` 요소에 넣거나 별도 `application/json` 블록에 SKU·시작·종료만 담는다. 이번 실험에서 이 두 방법을 사용해도 기존 가격 파서는 현재가를 읽었다. PriceBuddy가 이를 읽고 향후 작업을 예약한다는 뜻은 아니다.
3. 개인 에이전트는 허용한 상품의 시각 안내로 원본 확인을 예약한다. 알리기 직전 유효한 현재 단가, 수량, 배송비, 재고와 동의를 확인한다. 행사 일정이 바뀌거나 취소될 수 있다. 갱신 시각이 오래됐거나 화면과 구조화 데이터가 다르면 발송을 보류한다.
4. 판매자는 공개 전에 정상가, 할인 직전, 할인 중, 마감 순간, 품절 예제를 기존 수집기로 검사한다. 매장별로 쓸 CSS 선택자를 이미 관리한다면 그 선택자도 같은 페이지에서 대조한다. 여러 옵션을 같이 판매한다면 [SKU별 실험](lantern-bridge-variant.ko.md)도 참고한다.

## 재현 범위

원본 [단위 시험과 동일한 방식](https://github.com/jez500/pricebuddy/blob/v1.1.7/tests/Unit/Services/StrategyExtractorTest.php#L11-L25)으로 HTML을 WebScraperFake에 전달하고 가격·통화·재고를 추출한 뒤 [재고 판정 함수](https://github.com/jez500/pricebuddy/blob/v1.1.7/app/Services/ScrapeUrl.php#L606-L631)를 호출했다. 각 합성 HTML은 현재 가격과 별도 예고 문구를 보여 준다. CSS는 `#live .price`, `#live .currency`, `#live .stock`과 판매 불가 상태 두 가지의 명시적 매핑을 쓴다. 총 1,728페이지에서 2가지 전략의 3,456개 판독을 비교했다. 실측 빈도나 독립 구매자 수를 뜻하지 않는다.

할인 기간은 2026년 12월 28일 UTC 0시부터 1분 동안으로 정했다. 할인 중에는 이전 정상가의 기간이 끝나 있고 행사 종료 뒤에는 새 정상가가 효력을 갖는다. PHP 8.5.4, Laravel 13.47.0, web-scraper-for-laravel 1.1.0, Symfony DomCrawler 8.2.2에서 Carbon 가상 시계를 사용했다. 모든 HTML은 로컬에서 생성했다. 입력, 실행기, 계획, 관련 원본 파일과 결과의 지문을 대조했다. 실제 매장과 네트워크·데이터베이스를 연결하지 않았다.

```sh
python3 -B -m optional.lantern_forecast_compat
python3 -B -m unittest tests.test_lantern_forecast_compat
python3 -B -m optional.lantern_forecast_compat --example offer_sale
python3 -B -m optional.lantern_forecast_compat --example hint
```

로컬에 별도 PriceBuddy 원본과 의존성, PHP 실험 환경이 있으면 `python3 -B -m optional.lantern_forecast_compat --live`로 다시 읽는다. 위 네 명령은 저장 결과와 페이지 생성기를 사용한다.
