# PriceBuddy에서 짧은 할인을 놓치는 두 시점

2026년 12월 28일 한국 시각 · [공식 릴리스 v1.1.7](https://github.com/jez500/pricebuddy/releases/tag/v1.1.7) 기준 · [이전 도입 후보 비교](lantern-circle-adoption.ko.md)

**첫 도입 대상으로 같은 페이지에서 여러 옵션을 팔고 짧은 할인을 여는 매장을 택한다.** 매장은 원하는 옵션의 새 가격과 유효 기간을 공개하고, 에이전트는 기존 가격 알림을 유지한 채 추가 기회를 계산한다. 결과는 같은 사람·같은 옵션·같은 행사에서 기존에 놓친 건과 새로 잃은 건을 나눠 보여준다.

이미 PriceBuddy는 [매장 자동 설정 때 JSON-LD를 먼저 시도하고 CSS와 재고 규칙도 지원](https://pricebuddy.jez.me/stores)한다. [공식 CLI](https://pricebuddy.jez.me/cli)의 `deals --agent`는 목표에 도달한 상품을 JSON으로 보여 주며 [MCP 연동](https://github.com/jez500/pricebuddy/blob/v1.1.7/docs/docs/cli.md#L282-L295)도 있다. 새 연동의 효용은 **기존 조회 사이에 열렸다 닫힌 할인과, 가격을 알아냈어도 표시 전에 끝난 할인**을 얼마나 복구하는지로 판단한다.

## 가격을 언제 알았고 기기에는 언제 나타났나

1. [상품별 최소 간격은 5분](https://pricebuddy.jez.me/products)이다. [상품 코드](https://github.com/jez500/pricebuddy/blob/v1.1.7/app/Models/Product.php#L146-L160)는 300초 설정에 임의의 0~30초를 더한다. [매분 확인하는 예약기](https://github.com/jez500/pricebuddy/blob/v1.1.7/app/Services/Helpers/ScheduleHelper.php#L71-L82)가 [대상 작업을 큐에 넣은 뒤 다음 차례를 잡는다](https://github.com/jez500/pricebuddy/blob/v1.1.7/app/Services/PriceFetcherService.php#L50-L73). 매분 0초에 즉시 처리해도 지연이 1초면 다음 확인이 6분째가 된다.
2. [Home Assistant 연동](https://github.com/jez500/pricebuddy/blob/v1.1.7/docs/docs/home-assistant.md#L68-L76)은 기본 15분마다 PriceBuddy에서 읽는다. 이 간격을 바꿔도 매장의 가격 수집 주기는 그대로다. [가격 인하 이벤트](https://github.com/jez500/pricebuddy/blob/v1.1.7/docs/docs/home-assistant.md#L149-L157)는 이전 조회와 비교하며 재시작 후 첫 조회에서는 발생하지 않는다. 가격이 내려왔다가 돌아간 뒤에 처음 읽으면 그동안의 기회를 놓칠 수 있다.

### 두 번의 대기가 생기는 경우를 전수 계산한 모형

**아래 모형은 매번 매장 원본을 읽는다고 가정한다.** [페이지 캐시의 기본 보관 시간](https://github.com/jez500/pricebuddy/blob/v1.1.7/docs/docs/settings.md#L46-L48)은 720분이다. [페이지를 불러오는 경로](https://github.com/jez500/pricebuddy/blob/v1.1.7/app/Services/ScrapeUrl.php#L373-L402)는 캐시 사용 여부와 보관 시간을 수집기에 전달한다. 캐시가 쓰인 경로에서는 매분 예약이 정상 실행돼도 같은 원본이 다시 보일 수 있다. 시험할 때 예약·저장 시각과 별도로 매장 원본이 실제 읽힌 시각을 센다.

두 시스템이 한 상품의 정상가를 이미 읽은 뒤 임의의 초에 할인이 시작된다고 가정했다. 조회와 동시에 시작하면 할인가를 읽는다. 가격을 받은 뒤 판정과 가상 표시에 2초가 걸리며 종료와 같으면 늦다. 임의 지연 31가지 중 1가지는 300초, 30가지는 360초 간격이다. 간격별 모든 시작 초와 다음 시스템의 대기 0~899초를 독립적으로 조합했다. 더 긴 간격에 더 많은 시작 초가 들어간다.

| 행사 길이 | 정확히 300초마다 읽고 바로 처리 | 매분 예약에 맞춰 읽고 바로 처리 | 매분 예약 후 별도 15분 조회를 기다림 |
|---|---:|---:|---:|
| 30초 | 9.33% | 7.82% | 0.13% |
| 60초 | 19.33% | 16.20% | 0.53% |
| 5분 | 99.33% | 83.23% | 13.82% |
| 15분 | 100% | 100% | 79.92% |
| 30분 | 100% | 100% | 100% |

60초 행사에서 매장 가격을 읽고 바로 처리할 수 있었던 시작 초는 11,100개 중 1,798개다. 추가 조회까지 기다리면 9,990,000개 조합 중 53,041개만 제때 처리가 가능하다. **이는 기한 안에 처리할 수 있는 시간 조건만 계산한 값이다.** 실제 두 주기가 서로 고정돼 있을 수 있다. 통신 시간, 큐 밀림, 가격 파싱 오류, 취소와 재시작, 실제 사용자 수신을 측정하지 않았다. 30분 행사에서는 시간상 추가 이득이 사라진다.

<details>
<summary>Python 3으로 표 다시 계산하기</summary>

대기 시간이 0초부터 다음 조회 직전까지 균등하다. 남은 정수 초가 양수이면 별도 조회의 대기 0~899초 중 그보다 작은 값의 수를 센다.

```python
periods = [60 * ((300 + jitter + 59) // 60) for jitter in range(31)]
for duration in (30, 60, 300, 900, 1800):
    remaining = [max(0, duration - 2 - wait)
                 for period in periods for wait in range(period)]
    fixed = min(300, duration - 2) / 300
    direct = sum(t > 0 for t in remaining) / len(remaining)
    second = sum(min(900, t) for t in remaining) / (900 * len(remaining))
    print(duration, *(f"{100*x:.2f}%" for x in (fixed, direct, second)))
```

</details>

## 매장과 운영자가 각각 준비할 것

**매장**은 시험 상품에 한해 같은 내용의 HTML과 구조화된 공지를 준비한다. 같은 주소의 옵션별 식별자·가격·통화·재고를 적고, 행사 변경과 만료를 별도 원장에 남긴다. [설정 화면의 Test와 옵션 추출](https://github.com/jez500/pricebuddy/blob/v1.1.7/docs/docs/stores.md#L177-L201)로 옵션이 다르게 읽히는지 확인한다. [매장 설정 JSON 가져오기](https://github.com/jez500/pricebuddy/blob/v1.1.7/docs/docs/stores.md#L732-L757)는 추출 규칙을 공유하는 방법이다. 배송 추출 전략은 포함되지만 세금과 배송 조정값은 빠진다. 원본에 개인 쿠키나 내부 정보가 없는지 검토하고, 설정이 [모든 사용자에게 공유](https://pricebuddy.jez.me/stores)되므로 별도 시험 환경에서 먼저 확인한다.

**개인 운영자**는 동의한 시험 상품 하나를 정한다. [자신의 설치본이 제공하는 API 문서](https://pricebuddy.jez.me/api)에서 읽기 권한과 응답을 확인한다. 목록 읽기는 `product:pagination`, 상세 읽기는 `product:detail`로 나뉜다. [권한 설명](https://github.com/jez500/pricebuddy/blob/v1.1.7/docs/docs/home-assistant.md#L48-L59)을 확인하고 필요한 쪽만 부여한다. 운영 제품의 목표가·조회 주기·중지 설정을 바꾸지 않는다. 시험 기록으로 다음 차이를 먼저 대조한다.

| 필드 또는 동작 | 판정에 필요한 추가 확인 |
|---|---|
| `current_price` | [사용 가능한 항목의 단가 또는 0](https://github.com/jez500/pricebuddy/blob/v1.1.7/app/Models/Product.php#L1005-L1016)이다. [개별 항목](https://github.com/jez500/pricebuddy/blob/v1.1.7/app/Models/Product.php#L860-L905)의 `store_id`, `url_id`, `variant`와 매장 SKU의 대응을 확인한다. [같은 페이지의 여러 항목이 동시에 현재 주소로 표시](https://github.com/jez500/pricebuddy/blob/v1.1.7/docs/docs/api.md#L324-L346)될 수 있다. |
| `price_cache` | [마지막 확인이 실패해도 이전 가격이 남는다](https://github.com/jez500/pricebuddy/blob/v1.1.7/docs/docs/api.md#L335-L353). `last_checked`와 `last_scrape`, 실패 여부를 구분한다. `price_factor`, 통화 변환과 [세금·배송 내역](https://github.com/jez500/pricebuddy/blob/v1.1.7/docs/docs/api.md#L485-L488)을 확인하고 기한과 구매 가능성은 현재 매장에서 다시 확인한다. |
| `availability` | [공란을 재고 있음으로 해석하는 코드](https://github.com/jez500/pricebuddy/blob/v1.1.7/app/Enums/StockStatus.php#L67-L82)가 있다. 구매 즉시 확보를 원하는 사용자는 명시적인 옵션 재고를 확인해야 한다. |
| 목표와 허가 | [목표가 이하 또는 최초 가격 대비 인하율](https://github.com/jez500/pricebuddy/blob/v1.1.7/app/Models/Product.php#L1140-L1173)이 기본 가격 조건이다. `ignore_price_above`는 가격 오류를 거르는 설정이다. 상품 감시, 카트 확인, 알림 표시 동의를 따로 기록한다. |

**알림 자료를 매장에 그대로 넘기지 않는다.** [사용자가 활성화한 Discord 알림](https://pricebuddy.jez.me/users)은 개인 웹훅이 없으면 공통 설정을 쓸 수 있다. [메시지](https://github.com/jez500/pricebuddy/blob/v1.1.7/app/Notifications/Messages/DiscordProductMessage.php#L25-L68)에는 현재가와 이전 가격 외에 사용자 목표가와 인하율이 실릴 수 있다. [상품과 가격 이력 링크](https://github.com/jez500/pricebuddy/blob/v1.1.7/app/Notifications/Messages/DiscordProductMessage.php#L148-L158)도 포함된다. [발송 처리](https://github.com/jez500/pricebuddy/blob/v1.1.7/app/Listeners/PriceCreatedListener.php#L25-L43)에서 가격에 남긴 `notified` 값만으로는 화면에 보인 시각을 알 수 없다.

## 기존 서비스를 유지하며 판단하는 기준

발송을 끈 시험 장치에서 기존 방식과 새 방식을 함께 관측한다. 매장 원장으로 할인 시작과 마감, 옵션, 개인별 자격을 먼저 확정한다. 같은 조회 시각에서 HTML·JSON-LD를 비교한 뒤 동일한 표현에서 매장의 변경 신호와 주문 전 재확인을 추가한다. [짝비교 양식](../pilot/lantern-circle-audit.ko.md)에 양쪽 모두 놓친 기회도 넣는다. 기기 표시 기록이 없다면 후보 발견으로만 보고한다.

새 방식에서 기존 성공이 사라진 행사 길이에는 기존 조회를 유지한다. 계정이 다르거나 동의 철회 뒤 알린 경우 시험을 중단한다. 신규 성공이 없고 확인 비용만 늘면 해당 유형에 추가 알림 경로를 도입하지 않는다. [옵션 비교 계획](lantern-bridge-variant-plan.ko.md)과 [가격 이력 재생 계획](lantern-bridge-history-plan.ko.md)은 각각 파싱과 시간 조건을 분리한다. 이 문서에서는 운영 계정, 매장이나 실제 기기에 연결하지 않았다.
