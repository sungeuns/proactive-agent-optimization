# PriceBuddy에서 같은 URL과 가격 이력을 유지하며 다시 읽기

2026년 12월 28일 · [첫 계획](lantern-bell-cache-plan.ko.md) · [기록](../results/measured/lantern-bell-cache.json)

**가격 재확인과 감시 이력 갱신은 별개였다.** PriceBuddy v1.1.7의 [메타 추출 API](https://github.com/jez500/pricebuddy/blob/v1.1.7/docs/docs/api.md#meta-extraction)는 원본 단가를 65회 모두 다시 읽었지만 배송비 필드가 없었고 기존 감시 이력과 알림도 바뀌지 않았다. 반대로 일반 갱신과 화면의 Check now 동작은 과거 본문을 다시 읽고도 이력과 마지막 확인 시각을 갱신했다. 강제 조회와 일반 조회를 섞으면 같은 행사의 알림이 중복될 수 있다.

## 기존 URL 한 개에서 상품가 인하와 무료배송을 각각 한 번 시행

모든 방식에서 처음에 103,000원으로 등록하고 10초 간격으로 13개 가격 기록을 만들었다. 10~40초에 97,000원 + 배송료 3,000원, 70~100초에 100,000원 + 무료였다. 배송 포함 10만 원이 한도다. 매 단계 로그인된 시험 소유자의 API로 별도 메타 조회 한 번과 상품 상세 조회 한 번을 실행했다. 아래 모의 원본 횟수에는 모든 경로에 공통인 메타 검사용 13회가 빠져 있다.

|가격 기록 방법|원본|단가·배송료 일치 / 13|DB 알림 시점(초)|중복|
|---|---:|---:|---|---:|
|기본 720분|1|5|없음|0|
|처음부터 1분|3|5|없음|0|
|강제와 일반 교대|7|9|10, 30, 70, 90|2|
|등록 후 매번 내부 강제|13|13|10, 70|0|
|변경 때 해당 캐시 항목만 지우고 기본 명령|5|13|10, 70|0|

- [GET 상품 상세](https://github.com/jez500/pricebuddy/blob/v1.1.7/app/Filament/Resources/ProductResource/Api/Handlers/DetailHandler.php)는 저장한 가격만 반환했다. 10초에 기본·1분 두 설정에서 [Check now의 PHP 동작](https://github.com/jez500/pricebuddy/blob/v1.1.7/app/Filament/Resources/ProductResource/Widgets/ProductUrlStats.php#L139-L172)을 호출하자 이전 103,000원과 새 확인 시각이 함께 기록됐다. 20초에 `buddy:regenerate-price-cache`를 호출해도 모의 원본 요청과 이력 추가는 없었다.
- [내부 강제 조회](https://github.com/jez500/pricebuddy/blob/v1.1.7/app/Services/ScrapeUrl.php#L374-L402) 뒤에는 직접 같은 등록 행의 가격 저장 함수를 호출했다. 일반 조회로 돌아가면 20초에 다시 103,000원이 기록되고 30초에 같은 할인으로 다시 알림이 생겼다. [알림 판단](https://github.com/jez500/pricebuddy/blob/v1.1.7/app/Models/Url.php#L961-L982)이 직전 알림 이후의 이력을 참조한다.
- 마지막 경로에서는 시험 앱의 캐시 저장 이벤트로 해당 모의 상품 키를 알아내고, 매장이 알려 준 네 변경 시점에 한해 Laravel의 단일 항목 무효화와 `buddy:fetch-all`을 호출했다. 이 명령은 대상 상품 한 개만 있는 시험 매장에서 실행했다. 실제로는 전역 일정의 다른 상품까지 처리할 수 있다. 관련 키와 모든 변경 시점을 알고 관리 권한이 있는 실험 경로다. 조사한 상품 REST 인터페이스에서는 동일 기능의 단일 URL 강제 저장 요청을 찾지 못했다.

## 공식 주기 변경으로 가능한 것

[주기 변경 시험](lantern-bell-cache-due-plan.ko.md)에서 등록 후 10초에 `PUT /api/products/{id}`로 기존 제목과 이미지, `refresh_interval=300`을 저장했다. [전역 명령과 개별 주기 명령](https://github.com/jez500/pricebuddy/blob/v1.1.7/app/Services/PriceFetcherService.php)은 대상을 나눴다. 전역 명령이 갱신하지 않는 상품을 도래 명령이 처리했다. [예약 코드](https://github.com/jez500/pricebuddy/blob/v1.1.7/app/Models/Product.php#L150-L160)는 300초에 0~30초를 무작위로 더한다.

[일부 시각에만 명령을 실행](../results/measured/lantern-bell-cache-due.json)하면 720분과 1분 캐시 모두 두 행사를 놓쳤다. 이에 [매분 대조](lantern-bell-cache-cadence-plan.ko.md)를 추가했다. 10~599초 무료배송과 900~1199초 가격 할인에서 [실측](../results/measured/lantern-bell-cache-cadence.json) 결과 기본 캐시는 알림 0회, 1분 캐시는 370초와 1,090초에 한 번씩 알렸다. 1,210초에는 이미 종료된 가격이 여전히 남았다. 매번 도래 명령을 실행해도 상품을 매분 읽는다는 뜻은 아니다. 다른 실행에서는 추가 지연이 달라질 수 있다.

**두 번의 API 응답을 합치는 데도 한계가 있었다.** 메타 추출의 일회성 가격 선택자를 배송비 속성으로 바꾸면 무료인 0도 반환했다. 고정된 각 시점의 단가와 배송료를 두 요청으로 복원했다. 그러나 두 요청 사이에 97,000원 + 3,000원에서 100,000원 + 무료로 바뀌면 앞의 단가와 뒤의 배송료가 합쳐져 존재하지 않은 97,000원이 된다. 같은 판의 두 값을 함께 읽고 발송 직전에는 선택 배송료와 카트 총액을 확인해야 한다.

## 검산과 범위

[실행기](../optional/lantern_bell_cache.py) · [기본 경로](../optional/lantern_bell_cache.php) · [주기 변경](../optional/lantern_bell_cache_due.php) · [테스트](../tests/test_lantern_bell_cache.py)

```sh
python3 -B -m optional.lantern_bell_cache
python3 -B -m unittest tests.test_lantern_bell_cache
```

격리 앱 사본·임시 DB·Laravel 시험 시계와 동기 큐를 사용했다. 인증된 REST 요청은 HTTP 커널로 전달하고 판매자 원본만 HTTP 모의 응답으로 공급했다. 실제 사용자 화면, 네트워크, 운영 큐 대기, 구매와 알림 수신은 측정하지 않았다. 새 측정은 별도 시험 설치본에서 `--measure` 뒤 새 출력 경로를 지정한다. 추가 비교에는 각각 `--due`와 `--cadence`를 붙인다.
