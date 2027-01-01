# 발행에 성공한 쿠폰이 에이전트에서 사라졌을 때

2026년 12월 28일 · [카트와 수신기 실험 계획](lantern-persist-plan.ko.md) · [대기열 실험 계획](lantern-persist-broker-plan.ko.md) · [단절 시간 재생 계획](lantern-persist-history-plan.ko.md)

**첫 도입 후보는 공개 쿠폰의 할인 수량을 바꾸는 WooCommerce 매장과, Python 수신기를 직접 운영하는 개인 에이전트 개발사다.** 이미 메시지를 메모리 대기열에 넣고 별도 작업으로 처리하는 팀부터 찾는다. 매장은 공개 가능한 변경 번호 하나만 발행한다. 사용자 허가와 장바구니, 예산은 에이전트가 관리한다. 아래 내용은 공개 문서와 코드에 근거한 도입 제안이다. 협력사가 참여하거나 클라우드에서 성능을 검증한 단계는 아니다.

## 판매자에게 어떤 숫자를 보여 줄 수 있나

| 관찰한 사실 | 보고할 수 있는 범위 |
|---|---|
| 판매자가 성공 PUBACK을 받았다 | 중계 서버가 발행을 수락했다. [AWS의 응답 코드](https://docs.aws.amazon.com/iot/latest/developerguide/mqtt.html)에서 이 응답은 발행자에게 돌아간다. 개인별 수신 건수는 알 수 없다. |
| 수신기가 재시작 뒤 저장한 변경 번호를 읽었다 | 해당 기기의 재검사 작업이 복원됐다. 매장에서 이 사실까지 알고 싶으면 별도로 동의한 집계가 필요하다. |
| 대조 카트가 한도 안에 있고 종료 전에 정확한 화면을 관측했다 | 시험 환경에서 유효한 기회가 표시됐다. 휴대폰 수신·열람·구매는 각각 별도 측정한다. [Firebase](https://firebase.google.com/docs/cloud-messaging/understand-delivery)도 서버 접수, 기기 SDK 도착, Android 백그라운드 알림 표시와 열기를 구분한다. |

## 매장 쪽에서 철회가 빠지는 경우

[WooCommerce 11.4.1의 쿠폰 저장 코드](https://github.com/woocommerce/woocommerce/blob/11.4.1/plugins/woocommerce/includes/data-stores/class-wc-coupon-data-store-cpt.php#L237)는 `woocommerce_update_coupon`을 호출한다. 여기서 별도 발행 작업을 예약할 때 [Action Scheduler의 중복 방지](https://actionscheduler.org/api/#unique-actions)를 켜면 같은 작업이 대기 또는 실행 중일 때 새 예약이 생략될 수 있다. 발행기가 할인을 읽은 직후 철회가 들어왔는데 쿠폰 ID만으로 둘을 합치면 철회 신호가 빠질 수 있다.

로컬 PHP 8.5.4에서 매장에 포함된 [Action Scheduler 4.2.0의 작업 키 함수](https://github.com/woocommerce/action-scheduler/blob/4.2.0/classes/data-stores/ActionScheduler_DBStore.php#L331-L344)를 직접 실행했다. 훅 `lantern_publish`, 그룹 `lantern`으로 쿠폰 1~64에 변경 1~8을 차례로 넣고 마지막 변경을 한 번씩 더 넣었다. 576개 입력에서 서로 다른 작업 키는 정수 인자 `coupon`만 쓰면 **64개**, `coupon`과 `revision`을 함께 쓰면 **512개**였다. 후자는 마지막 변경의 재시도 64건만 기존 키와 같았다. DB 예약과 실제 누락 건수는 측정하지 않았다.

모든 변경을 구분해야 하면 변경 번호를 포함한다. 최신 상태만 필요하면 매장에 최신 번호와 발행 확인 번호를 따로 남기고 두 번호가 다른 행을 다시 점검한다. 예약 함수의 반환값 0은 중복과 오류 모두에서 나올 수 있다. Paho 발행 프로세스도 [미확인 발행을 잃을 수 있으므로](https://github.com/eclipse-paho/paho.mqtt.python/tree/v2.1.0#known-limitations) 재시작 후 이 기록을 사용한다.

## 수신기에서 가장 작은 수정부터 시험한다

[Paho Python 2.1.0 코드](https://github.com/eclipse-paho/paho.mqtt.python/blob/v2.1.0/src/paho/mqtt/client.py#L3802-L3827)에서 QoS 1의 기본 PUBACK은 메시지 콜백이 반환된 뒤 나간다. 메모리에만 넣고 반환하면 그 뒤 종료된 프로세스의 작업을 중계 서버가 이미 처리된 것으로 볼 수 있다.

1. **콜백 안에서 짧게 저장한다.** 매장·행사·변경 번호와 대기 상태를 한 번에 커밋한다. 같은 변경이 다시 오면 이미 저장한 작업에 합친다. 자동 확인을 그대로 쓸 수 있는 대조군이다. 저장 실패를 삼키고 정상 반환하면 이 보호가 사라진다.
2. **저장이 오래 걸리면 확인을 미룬다.** [수동 확인 API](https://eclipse.dev/paho/files/paho.mqtt.python/html/client.html)를 써서 저장 성공 뒤 해당 연결에서 `ack(mid, qos)`를 호출한다. 저장 직후 확인 전에 죽어도 작업은 남는다. 재시작하면 미완료 작업을 먼저 읽고, 허가가 남은 경우에만 최신 조건과 카트를 확인한다. 화면 표시와 완료 기록 사이의 추가 종료는 별도 시험이 필요하다.
3. **확인 전에 작업을 잃었다면 세션을 점검한다.** 같은 MQTT 클라이언트 ID로 만료 전 세션을 복구해 미확인 메시지를 받는다. 세션이 사라졌으면 재구독하고 현재 상태를 읽는다. 세션이 있어도 미발행이나 대기열 초과를 놓칠 수 있다. 복귀 때마다 읽는 방식과 비교해 추가 조회당 몇 건을 더 찾았는지 센다. [Mosquitto의 기본 저장 방식](https://mosquitto.org/man/mosquitto-conf-5.html)은 디스크 저장을 켜도 주기적으로 기록하므로 중계 서버 자체가 갑자기 꺼지는 경우는 따로 시험한다.

기기 측 시험 후보는 Home Assistant OS의 별도 앱이다. [Core 2026.12.3의 MQTT 처리](https://github.com/home-assistant/core/blob/2026.12.3/homeassistant/components/mqtt/client.py#L1342-L1364)는 구독 작업에 토픽·본문·QoS 등을 넘긴다. 이 경로의 일반 자동화에는 Paho의 수동 확인에 필요한 패킷 번호가 전달되지 않는다. [앱 전용 쓰기 공간](https://contributors.home-assistant.io/apps/reference/configuration/)인 `/data`에 작업을 저장하는 독립 수신기로 비교한다. [Companion 앱의 수신 확인 이벤트](https://companion.home-assistant.io/docs/notifications/notification-received/)에는 알림 내용과 기기 정보가 담길 수 있어 원문은 기기 측에 둔다.

## 로컬 64개 행사 실험을 AWS에 적용하면

- [AWS IoT Core 할당량](https://docs.aws.amazon.com/general/latest/gr/iot-core.html)에 따르면 구독 요청당 최대 8개, 연결당 기본 50개다. 행사별 64개를 여덟 번에 나눠도 한 연결에서 동시 구독하려면 한도 증설이 필요하다.
- [AWS의 MQTT 동작](https://docs.aws.amazon.com/iot/latest/developerguide/mqtt.html)상 와일드카드로 구독하면 기존 보관본을 받지 못한다. 일반 세션의 오프라인 대기열은 복귀 후 초당 최대 10건씩 전달한다. 512건이 모두 남았다면 전량을 받는 데만 약 51초 분량이다. 특정 행사가 언제 도착할지는 이 계산으로 알 수 없다. 보관본과 실시간 변경의 도착 순서도 보장되지 않는다.
- 관심이 적으면 정확한 토픽을 다시 구독한다. 관심이 많으면 매장 서버가 [GetRetainedMessage](https://docs.aws.amazon.com/iot/latest/apireference/API_iotdata_GetRetainedMessage.html)로 승인된 공지를 읽어 공용 목록으로 배포하는 경로도 비교한다. 읽기 권한은 매장에 둔다. API 호출, 메시지 요금, 목록 갱신 지연과 철회 누락을 함께 센다.

## 기존 서비스를 쓰는 매장이 바꿀 이유

[Adobe의 12월 발표](https://news.adobe.com/news/2026/12/adobe-unveils-new-tools)와 [AEM 릴리스 노트](https://experienceleague.adobe.com/en/docs/experience-manager-sites-optimizer/content/documentation/release-notes)는 에이전트 방문과 과업 분석을 다룬다. 별도 제품인 [Adobe I/O Events](https://developer.adobe.com/events/docs/support/faq)는 중복·순서 역전을 고려해야 하며 [저널](https://developer.adobe.com/events/docs/guides/journaling-intro)에서 최대 7일치 누락 이벤트를 다시 읽을 수 있다. [Google Cloud Pub/Sub](https://cloud.google.com/pubsub/docs/exactly-once-delivery)도 단일 리전의 pull 구독에서 중복 전달 방지 기능을 제공하며 처리 진척을 저장하라고 안내한다. 이 기능을 쓰는 팀은 기존 수신 경로를 비교 기준으로 유지한다.

**도입 판단은 같은 비용에서 만료 전에 추가로 살린 유효한 카트 수로 한다.** 복귀 전에 끝난 행사도 분모에 넣고 허가 철회 뒤 추가 조회, 만료·중복 표시는 별도로 센다. 강제 종료 빈도는 매장별 자연 발생 빈도로 다시 가중한다. 기존 콜백 저장과 수동 확인의 결과가 같다면 단순한 쪽을 유지한다. 이미 기회의 절반을 포착한다면 같은 분모에서 포착률 개선은 최대 2배다. 10배 개선을 주장하려면 누락률이나 기회당 비용 등 실제로 그만큼 바뀐 지표와 원래 건수를 공개한다.
