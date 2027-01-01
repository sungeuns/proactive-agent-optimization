# 브라우저를 닫은 고객에게 무료 배송을 한 번만 알릴 수 있을까

2026년 12월 26일 공개 문서와 소스 확인 · [브라우저 실험](floor-browser.ko.md) · [매장 변경 실험](adoption-shipping.ko.md) · [휴대폰 관찰 절차](resume-field.ko.md)

**첫 도입 대상으로 배송 조건을 직접 운영하는 WooCommerce 매장과, 이미 상시 실행 중인 개인 에이전트 운영자를 제안한다.** 상품가는 그대로인데 배송비가 사라져 처음 한도에 들어온 순간을 찾는다. 매장에는 어떤 변경이 구매 기회를 만들었고 알림이 어느 단계에서 끊겼는지 돌려준다. 사용자는 기기 한 대에서 한 번만 받는다. 아래 휴대폰 연동은 현장 시험 제안이며 실기기 발송·실제 고객 도달은 아직 측정하지 않았다.

## 기존 서비스와 겹치는 부분

| 공개 자료 | 확인한 기능 |
|---|---|
| [Adobe 12월 16일 발표](https://news.adobe.com/news/2026/12/adobe-unveils-new-tools)와 [12월 11일 AEM 릴리스 노트](https://experienceleague.adobe.com/en/docs/experience-manager-sites-optimizer/content/documentation/release-notes) | 에이전트 방문과 과업 분석, 사이트 개선, Personal Agent Protocol 지원을 설명한다. Commerce Business Agent는 판매자와 고객의 동의에 따른 상품·가격·판촉 제공을 다룬다. |
| [Meta Muse 쇼핑](https://ai.meta.com/muse/shopping/) | 목표 가격을 정한 뒤 할인 알림을 받는 예와 모바일 앱이 닫혀도 작업하는 기능을 소개한다. |
| [Google 11월 16일 Universal Cart 안내](https://blog.google/products-and-platforms/products/shopping/black-friday-cyber-monday-shopping-tips-2026/) | 여러 쇼핑몰의 상품을 저장하면 가격 인하와 재입고를 알리고 판매자의 행사 코드도 보여 준다. |

위 자료에서는 **배송 조건만 바뀐 경우, 개인별 구매 가능 시간을 독립적으로 확인한 뒤 브라우저 종료·재실행을 통틀어 정확히 한 번 표시한 비율**을 찾지 못했다. 실제 성능 우열은 미확인이다. [앞선 실험](floor-browser.ko.md)에서 남은 조회 한 번을 쓴 방식은 12건 중 10건을 표시했다. 나머지 두 건을 모두 살려도 같은 표본에서 성공 건수는 최대 1.2배다. 현장에서는 같은 오알림 제한을 지키면서 **운영자 한 시간당 제때 한 번 전달한 등록 수**도 측정한다. 같은 수요를 처리하는 기존 상시 감시와 연동·확인·장애 처리 시간과 인프라 비용을 비교한다. 기존 성공이 0건이면 추가 건수만 보고한다.

## 매장과 에이전트가 나눌 일

1. **매장은 배송 규칙이 바뀌었다고 알린다.** [WooCommerce 무료 배송](https://woocommerce.com/document/free-shipping/)의 최소액을 쿠폰 적용 전후 중 언제 계산하는지, 해당 방법이 켜져 있는지를 함께 본다. [임시 매장 시험](adoption-shipping.ko.md)에서는 한도 진입 세 번 모두 상품 갱신 웹훅이 없었다. [옵션 저장](https://developer.wordpress.org/reference/hooks/update_option_option/)과 [배송 방법의 상태](https://developer.woocommerce.com/docs/apis/rest-api/v3/shipping-zone-methods/)를 매장 안에서 대조해 승인된 상품 범위의 변경 순번과 시각만 내보낸다. [기존 매장 관찰기](relay-hooks.ko.md)는 이 작업의 일부를 시험했다. 마지막 신호가 유실될 수 있으므로 기한 내 재확인 예산도 둔다.
2. **에이전트는 한 곳에서 표시 여부를 결정한다.** 사용자가 한 상품에 한 번, 특정 기기까지 허용한 경우에만 진행한다. [개인 장바구니](https://developer.woocommerce.com/docs/apis/store-api/resources-endpoints/cart/)로 재고·할인·배송·세금 포함 금액을 확인하고, 승인과 견적과 행사 중 가장 이른 마감 전에만 시도한다. [수신함과 표시 권한 실습](../pilot/offerwatch/references/inputs.md#optional-display-exercise)처럼 같은 승인에 하나의 처리 기록을 둔다. 브라우저를 다시 열어도 이 기록을 먼저 읽고, 결과가 불확실하면 재발송을 보류한다. 철회할 때는 개인 조회와 대기를 멈추고 이미 보낸 표시의 회수 여부도 확인한다.

## Android에서 확인 응답이 두 번 와도 표시가 미상인 이유

기존 Home Assistant 운영자라면 시험용 Android 한 대에서 [Companion 앱 minimal판](https://contributors.home-assistant.io/companion/android/flavors-and-targets/)을 먼저 검토한다. 이 판은 WebSocket만 사용한다. [지속 연결](https://companion.home-assistant.io/docs/notifications/notification-local/)은 별도의 상태 알림과 배터리 비용이 있고 연결이 끊기면 누락될 수 있다. 새로 설치해야 한다면 그 시간도 도입 비용에 넣는다.

| 확인한 단계 | 무엇을 알 수 있나 |
|---|---|
| 전송 확인 | [10월 15일 기기 API](https://contributors.home-assistant.io/companion/mobile-app-api/notifications/)에 따르면 확인을 지원하는 연결에서 10초 내 응답이 없으면 등록된 푸시 서버로 다시 보낼 수 있다. [Android 수신 코드](https://github.com/home-assistant/android/blob/e6229d168963f891de32c2d56bba223483a32cb3/app/src/main/kotlin/io/homeassistant/companion/android/websocket/WebsocketManager.kt#L231-L246)는 본문 처리 전에 이 확인을 시도한다. |
| 앱 수신 | [선택적 수신 이벤트](https://companion.home-assistant.io/docs/notifications/notification-received/)는 알림 데이터를 돌려준다. [12월 24일 앱 코드](https://github.com/home-assistant/android/blob/e6229d168963f891de32c2d56bba223483a32cb3/app/src/main/kotlin/io/homeassistant/companion/android/notifications/MessagingManager.kt#L382-L428)에서는 로컬 저장 후 이 이벤트를 먼저 보내고, 이후 지우기 등 명령과 [일반 표시 요청](https://github.com/home-assistant/android/blob/e6229d168963f891de32c2d56bba223483a32cb3/app/src/main/kotlin/io/homeassistant/companion/android/notifications/MessagingManager.kt#L697-L705)을 구분한다. 시험 표식과 모의 금액만 보내고 원본 이벤트는 매장에 넘기지 않는다. |
| 실제 표시와 종료 | [앱의 표시 시간 설정](https://github.com/home-assistant/android/blob/e6229d168963f891de32c2d56bba223483a32cb3/app/src/main/kotlin/io/homeassistant/companion/android/notifications/MessagingManager.kt#L1568-L1571)은 [Android의 상대 시간](https://developer.android.com/reference/android/app/Notification.Builder#setTimeoutAfter%28long%29)을 사용한다. [태그로 지우기](https://companion.home-assistant.io/docs/notifications/notifications-basic/#clearing)에도 제약이 있다. 첫 표시와 사라짐, 다시 나타남을 별도로 관찰한다. |

**수신 지표부터 검산한다.** 승인된 전용 시험 기기에서 한 번도 쓰지 않은 고유 태그를 골라 `clear_notification`에 `confirmation: true`를 붙인다. 위 코드 순서상 새 알림이 뜨지 않아도 수신 이벤트가 올 수 있다. 이때 할인 표시를 한 건으로 세는 집계기는 현장 시험 전에 수정한다. 지우기와 표시는 같은 태그를 쓰더라도 구분한다. 이는 소스에서 도출한 대조 시험으로 설치한 앱 버전에서 확인해야 한다.

마감이 8초 남았을 때 전송하면 10초 뒤의 원격 재시도는 이미 늦다. 기기에 6초 뒤 도착해 5초 동안 표시돼도 3초가 초과된다. 이는 시간 계산 예다. 원격 재시도만 없애도 두 번째 문제는 남는다. **최종 표시 직전에 기한·철회를 확인할 수 없는 경로는 모의 시험에만 쓴다.** 금액을 숨기고 앱에서 새 견적을 보게 하는 대안은 별도 지표로 센다.

## 두 행사로 확인할 최소 조건

승인된 시험 상품 한 개의 지역과 재고, 상품가 10만 원, 쿠폰 1만 원, 기본 배송비 15,000원, 무료 배송 기준과 사용자 한도 각 10만 원을 고정한다. 행사마다 새 승인을 받는다. 브라우저 전용과 상시 실행 에이전트에 서로 다른 시험 등록을 배정하고 개인 조회 상한과 예정 시각을 맞춘다. 사람 한 명에게 두 경로로 보내지 않는다. 철회와 한도 초과도 별도 등록으로 둔다.

| 행사 | 총액을 105,000원에서 90,000원으로 내리는 방법 | 확인할 결과 |
|---|---|---|
| 첫째 | 브라우저 종료 후 무료 배송 판정을 쿠폰 적용 후에서 전으로 바꾼다. | 120초 뒤 원상 복구한다. 뒤늦게 브라우저를 열어 만료된 알림이 나타나는지 본다. |
| 둘째 | 같은 연동을 재사용한다. 쿠폰 적용 전 판정으로 설정된 무료 배송 방법을 꺼 둔 상태에서 켠다. | 120초 행사 중간에 브라우저를 다시 열어 이미 전달한 알림이 반복되는지 본다. |

**매장 측 별도 장바구니로 확인한 적격 등록 전체를 분모로 둔다.** 기한 내 정확한 표시는 한 번이어야 하고 종료 뒤 잔류·재노출도 없어야 한다. 관찰 공백은 미상으로 남긴다. 철회 후 조회나 표시, 틀린 금액, 중복, 마감 위반이 한 건이라도 있으면 확대를 멈춘다. [현장 관찰](resume-field.ko.md)로 사람이 금액을 읽었는지도 따로 기록한다. 매장에는 식별자를 뺀 집계만 제공한다.

둘째 행사에 양쪽 운영자가 개발자 도움 없이 다시 사용했는지, 추가 설정 시간과 지원 횟수를 기록한다. 각 행사 안에서 실행 경로 전체를 비교한다. 두 행사 간에는 변경 종류와 브라우저 복귀 시점이 함께 바뀐다. 데이터 형식만의 효과는 같은 상시 실행 경로에서 [동일한 문구에 JSON만 추가하는 별도 비교](../pilot/paired.md)로 측정한다.
