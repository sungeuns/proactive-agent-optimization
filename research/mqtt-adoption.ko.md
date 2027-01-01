# 중단 뒤에도 할인 상태를 복구하는 MQTT 연동 경로

2026년 12월 26일 · [로컬 시험 계획](mqtt-plan.ko.md) · [토픽 크기 비교 계획](mqtt-size-plan.ko.md)

**첫 도입 후보는 이미 Node-RED와 MQTT 브로커를 운영하는 조직이다.** 판매자가 허용한 상품 하나에 최신 상태를 보관하고, 복귀한 수신기 한 개가 각 에이전트에 배포하는 흐름부터 시험한다. [기존 가격 이력 재생](sub-return.ko.md)에서 11일 만에 돌아왔을 때 남은 할인 353건 중 다음 변경까지 기다리면 18건, 하루 뒤 한 번 확인하면 347건을 찾았다. 기존 정기 조회를 복귀 시점으로 앞당기는 방식도 비교해야 한다. 이 수치는 MQTT의 성과가 아니다.

## 어떤 상태를 남길까

[OASIS MQTT 5.0 표준](https://docs.oasis-open.org/mqtt/mqtt/v5.0/os/mqtt-v5.0-os.html)의 절 번호를 기준으로 정리했다.

|결정|표준에서 정한 동작|이 프로젝트에서 확인할 조건|
|---|---|---|
|상품별 최신 상태 (§3.3.1.3, §4.7)|브로커는 정확한 토픽 이름별로 마지막 보관 메시지를 관리한다. RETAIN이 꺼진 발행은 기존 보관본을 바꾸지 않는다.|예를 들어 `offers/v1/{seller}/{market}/{variant}/state`에 상품별 전체 상태를 둔다. 매장 토픽 하나에 개별 변경만 쓰면 다른 상품의 마지막 상태가 사라진다. 묶을 경우 해당 묶음 전체를 보관한다.|
|복귀와 재구독 (§3.2.2.3.5, §3.8.3.1, §3.8.4)|일반 구독의 Retain Handling 0은 구독 요청 때마다, 1은 구독이 새로 생길 때만 보관본을 받는다. 2는 받지 않는다.|브로커의 Retain Available을 확인한다. 연결만 복원하면 재전송이 보장되지 않는다. 캐시가 사라졌다면 일반 구독을 다시 요청하고 0을 쓴다. 응답이 없으면 원본 조회로 보완한다.|
|밀린 변경 (§3.1.2.4, §3.1.2.11.2, §4.1)|같은 Client ID, Clean Start 0, 살아 있는 세션에서 구독과 대기 중인 QoS 1·2 전송 상태를 이어받는다. 세션 만료 기본값은 0초이며 보관본은 세션과 별개다.|고유하고 안정적인 ID, 실제 승인된 세션 만료 시간과 Session Present를 확인한다. 큐가 남아도 중단 중 만료·철회된 행사가 있을 수 있다.|
|공유 구독 (§3.8.4, §4.8.2)|`$share/{group}/{filter}`는 해당 그룹의 한 세션에 발행을 분배한다. 구독 시 보관본을 보내지 않는다.|구매자마다 받아야 하면 일반 구독을 쓰거나, 일반 구독 하나에서 승인된 감시별로 다시 나눈다. 작업자 간 부하 분산과 구별한다.|

판매자는 공개 판 번호, 발행·종료 시각, 통화와 금액, 배송 규칙, 철회 상태를 함께 보낸다. QoS 0 보관본은 브로커가 폐기할 수 있으므로 첫 시험에는 발행과 구독 모두 QoS 1을 쓴다. Retain As Published 설정에 따라 실시간 수신에도 RETAIN이 표시될 수 있다(§3.8.3.1). 이 비트만으로 내용이 오래됐는지 판정하지 않는다.

과거 판의 늦은 발행이 브로커의 최신 보관본을 덮을 수 있어 **발행 전에 판 번호를 검사**하고 수신기에도 마지막 승인 판을 남긴다. 같은 판의 다른 내용, 복귀 후 판 번호 역전, 누락은 원본으로 대조한다. 철회도 새 판으로 먼저 알린다. 빈 본문을 RETAIN으로 발행하면 보관본이 삭제되어 뒤늦은 구독자는 철회 이유를 알 수 없다. Message Expiry Interval과 별도로 표시 직전에 종료 시각을 다시 본다(§3.3.2.3.3).

## 실제 자동화 도구에 연결할 때

아래는 확인일의 공개 문서와 지정 버전 소스에 나온 동작이다. 이 세 제품에 직접 설치하거나 계정을 연결해 실행하지 않았다.

- **Node-RED 5.0.12**. [MQTT Input](https://nodered.org/cookbook/mqtt/subscribe-to-topic)에서 상품 상태를 받는다. [편집기 기본값](https://github.com/node-red/node-red/blob/5.0.12/packages/node_modules/@node-red/nodes/core/network/10-mqtt.html#L524-L547)은 프로토콜 레벨 4(MQTT 3.1.1), 새 세션, 만료 0초다. MQTT 5를 선택하고 [입력 옵션](https://github.com/node-red/node-red/blob/5.0.12/packages/node_modules/@node-red/nodes/core/network/10-mqtt.js#L1306-L1324)의 QoS 1과 `rh=0`으로 시작한다. 밀린 변경까지 필요하면 [연결 설정](https://github.com/node-red/node-red/blob/5.0.12/packages/node_modules/@node-red/nodes/core/network/10-mqtt.js#L670-L705)에서 고정 ID, Clean Start 해제, 양수 세션 만료를 함께 설정한다.
- **Home Assistant Core 2026.12.3**. [MQTT 연동](https://www.home-assistant.io/integrations/mqtt/)은 MQTT 5 지원 브로커를 요구한다. [MQTT 트리거](https://www.home-assistant.io/triggers/mqtt/)에서 수신하고 자격을 확인한 뒤 [알림 동작](https://www.home-assistant.io/integrations/notify/)을 별도로 호출한다. 이 버전은 MQTT 5 [연결 시 Clean Start를 켜고](https://github.com/home-assistant/core/blob/2026.12.3/homeassistant/components/mqtt/client.py#L834-L849) [복귀 시 재구독을 예약](https://github.com/home-assistant/core/blob/2026.12.3/homeassistant/components/mqtt/client.py#L1326-L1344)한다. 중단 중 변경 전부를 받을 것으로 가정하지 말고 재구독 시 최신판 복구를 검증한다.
- **n8n 3.7.6**. [MQTT Trigger](https://docs.n8n.io/integrations/builtin/trigger-nodes/n8n-nodes-base.mqtttrigger/)는 [소스](https://github.com/n8n-io/n8n/blob/n8n@3.7.6/packages/nodes-base/nodes/MQTT/MqttTrigger.node.ts#L96-L153)상 구독 QoS 기본값이 0이다. 토픽 뒤에 `:1`을 붙여 1을 요청할 수 있다. [연결 설정](https://docs.n8n.io/integrations/builtin/credentials/mqtt/)에서 Clean Session과 Client ID를 지정한다. [연결 코드](https://github.com/n8n-io/n8n/blob/n8n@3.7.6/packages/nodes-base/nodes/MQTT/GenericFunctions.ts#L30-L54)는 프로토콜 버전을 지정하지 않는다. [의존성](https://github.com/n8n-io/n8n/blob/n8n@3.7.6/packages/nodes-base/package.json#L1002)인 [MQTT.js 5.16.0의 기본값](https://github.com/mqttjs/MQTT.js/blob/v5.16.0/src/lib/client.ts#L65-L73)은 프로토콜 레벨 4다. 최신 상태 수신은 시험할 수 있으나 5.0 전용 옵션이 필요하면 별도 수신기를 앞에 둔다.

## 운영 비용과 정보 경계

- **판매자**는 상품·지역·옵션별 상태 생성, 변경 순서 보장, 철회와 재발행을 맡는다. 공개가 승인된 행사 조건만 보낸다. 판매자별 쓰기 권한과 구독자의 읽기 권한을 분리하고 TLS 인증서를 검증한다.
- **중계기 운영자**는 연결 수, 보관한 상태의 총바이트, 오프라인 세션별 큐, 재접속 시 전송량과 재시작 복구를 관리한다. [Mosquitto 설정 문서](https://mosquitto.org/man/mosquitto-conf-5.html)의 내장 디스크 저장 기본값은 꺼짐이다. 저장을 켜도 저장 간격과 종료 방식에 따라 복구 결과가 달라질 수 있다. 상품별 구독 내역 자체로 관심사가 드러날 수 있어 로그 보존과 토픽 접근 범위를 최소화한다.
- **에이전트 운영자**는 동의, 관심 목록, 예산, 배송지, 회원 자격, 개인 쿠폰과 장바구니 결과를 기기나 승인된 조직 안에 둔다. 같은 상품을 보는 8개 감시에 1개 수신기를 쓰면 변경 1건당 브로커에서 오는 본문 사본은 8개에서 1개가 되지만 내부 분배와 자격 확인은 남는다. 별도 네트워크로 다시 보낼 때는 그 비용도 센다. 이는 구조상 예시다.

[기존 화면 검증](subscription.ko.md)처럼 브로커 수락, 에이전트 수신, 최신판 채택, 승인된 장바구니 확인, 마감 전 정확한 화면 표시를 각각 센다. QoS 1은 중복이 가능하며 PUBACK만으로 화면 표시를 판단할 수 없다(표준 §4.3.2). 최종 비교에는 중복·잘못된 알림, 복귀 직후 지연, 감시당 개인 조회와 전체 양방향 바이트를 포함한다.
