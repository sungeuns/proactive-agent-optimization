# 다시 연결된 휴대폰에서 사람이 할인 내용을 제때 확인했나

**첫 실증은 사진 없이 할 수 있습니다.** 시험용 알림을 본 참여자가 상품 표식과 배송비 포함 금액을 기한 안에 정확히 답하는지 현장에서 확인합니다. 알림이 화면에 나타난 시각, 사람이 답한 시각, 알림을 누른 시각은 각각 기록합니다. 화면만 보고 누르지 않아도 답할 수 있고, 알림을 누른 뒤 앱에서 처음 가격을 볼 수도 있습니다.

이 문서는 2026년 12월 26일 기준의 **현장 시험 제안**입니다. [브라우저의 알림 목록](receipt-browser.ko.md), [가상 화면에서 확인한 표시](receipts.ko.md), [스킬 수신함에 저장한 한 건](../pilot/offerwatch/references/inputs.md#optional-receiver-handoff)과 구분합니다. 실제 휴대폰이나 개인 계정으로 측정한 결과는 없습니다.

## 앱 수정 없이 매장과 기기 운영자가 시작하는 방법

기존 시험 채널로 가상 상품 이름과 금액을 보낼 수 있을 때 적용합니다. OfferWatch 스킬 단독으로는 휴대폰에 표시할 수 없습니다. 실제 수신 경로가 없으면 해당 경로를 미지원으로 남기고 로컬 데모 결과를 대신 넣지 않습니다.

1. **세 가지 동의를 나눕니다.** 참여자는 관찰에 동의하고, 특정 상품을 정해진 시각까지 한 번 알려 달라고 요청하며, 직접 기기 알림 권한을 선택합니다. 매장과 운영자는 허가된 시험 계정과 구매할 수 없는 상품만 씁니다. 잠금 미리보기, 집중 모드, 방해 금지, 알림 요약을 해제하지 않습니다. 기기별로 앱·OS 버전과 시험 채널의 허용 여부, 잠금·전경 상태만 적습니다.
2. **매장은 정답을 미리 봉인합니다.** 독립 장부에 상품·재고·총액·개시·종료·철회 시각을 기록합니다. 승인한 상품은 그대로 유지하고 시험용 표시명 끝에만 매회 새 표식(예시 ‘솔잎 47’)을 붙입니다. 같은 알림을 재시도할 때는 표식을 유지합니다. 참여자는 정답과 발송 시각을 미리 보지 않습니다. 고정 금액을 반복한다면 표식과 금액을 각각 채점합니다. 표식을 감출 수 없는 경우에는 ‘인지 확인’ 대신 ‘본인 보고’로 구분합니다.
3. **현장에서 확인합니다.** 기기 운영자는 전용 시험 기기에서 알림이 처음 보인 시각과 다시 나타나거나 사라진 때를 공통 시계로 기록합니다. 참여자는 재촉을 받지 않고 알림 내용을 확인한 즉시 시험 표식과 금액만 말하거나 종이에 적습니다. 운영자는 최초 답을 마친 시각과 정답 일치 여부, 알림에서 확인했는지 앱을 연 뒤 확인했는지를 표시합니다. 답을 마친 시각은 알아차린 순간보다 늦을 수 있습니다. 화면 내용이 가려졌다면 가려진 상태와 잠금 해제 뒤의 확인을 구분합니다.
4. **기록을 최소화합니다.** 잠금 화면 촬영, 화면 공유, 녹음, 알림 내역 전체 열람, 다른 앱 알림 접근 권한이 필요 없습니다. 개인 알림이 끼면 관찰을 멈추고 공백만 표시합니다. 참가자의 실제 메시지, 푸시 토큰, 주소, 기기 식별자는 받지 않습니다. 종이 답은 대조 후 폐기합니다. 운영자 로컬에는 시험 번호·시각·판정만 남기고 매장에는 조건별 합계와 미상 건수만 제공합니다.

매장과 관찰자는 시작 전과 종료 후에 시계 차이를 확인해 오차 범위를 남깁니다. 참여자의 답변은 아래 별도 표에 일치 여부만 적습니다. 기기에서 확인한 가상 상품과 금액은 기존 비공개 장부에서 관리합니다. 아래 행은 가상 예시입니다.

| 시험 | 연결 복구 | 첫 표시 | 첫 답 완료 | 표식·총액 | 확인 경로 | 추가 표시 | 관찰 공백 |
|---|---:|---:|---:|---|---|---:|---|
| 03 | +60초 | +67초 | +74초 | 둘 다 일치 | 알림 본문 | 0회 | 없음 |

## 한 채널에서 먼저 해 볼 여섯 가지 조건

[기존 실험 배정](../pilot/plan.md)과 별도로 진행하는 짧은 사전 점검입니다. 예시로 행사 개시를 0초, 종료를 120초로 두고 180초까지 관찰합니다. 전송 직전에 관측한 견적이나 동의가 더 일찍 끝나면 그 시각을 적용합니다. 평소 확인 간격이 이 창보다 길다면 첫 점검은 더 긴 행사와 신선한 견적을 사용합니다. 재시작과 통신 복구는 한 번에 하나씩만 바꾸고 매 조건마다 새 등록을 씁니다.

| 조건 | 조작과 관측 |
|---|---|
| 정상 연결 | 배송비만 내려가 처음 한도에 들어오게 합니다. 화면 표시와 응답을 각각 확인합니다. |
| 연결 복구 | 개시 전부터 통신을 끊고 60초에 복구합니다. 최신 금액이 마감 전에 한 번 보이고 확인되는지 봅니다. |
| 늦은 복구 | 135초에 복구합니다. 끝난 할인이 뒤늦게 나타나거나 계속 남아 있는지 기록합니다. |
| 조건 악화 | 연결이 끊긴 동안 30초에 배송비를 다시 올리고 60초에 복구합니다. 예전 금액 재노출과 새 가격 확인을 구분합니다. |
| 철회 | 연결이 끊긴 동안 30초에 시험 등록을 철회하고 60초에 복구합니다. 철회 뒤 노출은 별도로 조사합니다. 실제 참여 철회 시에는 시험 자체를 종료합니다. |
| 무변경 | 한도를 계속 초과한 채 같은 시각에 연결을 복구합니다. 잘못된 알림과 잘못 보고된 답을 모두 확인합니다. |

이미 표시된 알림을 직접 지운 뒤 앱을 다시 열었을 때 중복되는지도 별도 조건으로 확인할 수 있습니다. **앱 재실행, 네트워크 복구, 발신 확인 응답 유실은 다른 장애입니다.** 마지막 조건을 정확히 주입하려면 소유한 시험 발신기나 수신 어댑터를 수정해야 합니다. 비행기 모드만으로 어느 단계의 응답이 유실됐는지 단정하지 않습니다.

## 플랫폼 기록의 해석과 추가 권한

| 경로 | 변경 없이 확인할 설정과 기존 기록 | 앱 또는 웹 코드에 접근할 때 추가 확인할 수 있는 것 |
|---|---|---|
| Android와 FCM | Android 13 이상에서는 일반 알림의 [런타임 권한](https://developer.android.com/develop/ui/compose/notifications/notification-permission)과 [채널 중요도](https://developer.android.com/develop/ui/compose/notifications/channels)를 모두 확인합니다. [메시지 ID](https://firebase.google.com/docs/cloud-messaging/customize-messages/setting-message-lifespan)는 발송 접수입니다. 기존 [FCM 보고서](https://firebase.google.com/docs/cloud-messaging/understand-delivery)의 수신·백그라운드 표시·열기는 서로 다르고 집계가 늦을 수 있습니다. 이 시험을 위해 분석 수집을 새로 켤 필요는 없습니다. | [자체 앱의 활성 알림](https://developer.android.com/reference/android/app/NotificationManager#getActiveNotifications%28%29)은 아직 지워지지 않은 항목만 보여 줍니다. [기존 AndroidConfig와 V2](https://firebase.google.com/docs/cloud-messaging/android/receive-messages)의 콜백 경로가 다릅니다. [V2 자동 표시와 수정 경로](https://firebase.google.com/docs/cloud-messaging/send/v2-api)는 별도로 시험합니다. 콜백이 없어도 화면에 표시될 수 있습니다. |
| Web Push | [RFC 8030](https://www.rfc-editor.org/rfc/rfc8030.html#section-5)의 201은 푸시 서비스 접수입니다. 전달 확인을 받아도 브라우저 단계까지입니다. [iOS 16.4 이상 홈 화면 웹 앱](https://developer.apple.com/documentation/usernotifications/sending-web-push-notifications-in-web-apps-and-browsers)은 사용자 조작으로 권한을 요청합니다. | 기존 서비스 워커에 [알림 등록·클릭](https://notifications.spec.whatwg.org/)을 따로 계측할 수 있습니다. Safari는 보이지 않는 푸시를 허용하지 않습니다. [선언형 웹 푸시](https://webkit.org/blog/16535/)는 워커가 실행되지 않아도 원문을 표시할 수 있습니다. |
| iOS 네이티브와 APNs | [임시 허용](https://developer.apple.com/documentation/usernotifications/asking-permission-to-use-notifications)에서는 소리나 배너 없이 알림 센터 기록에만 남을 수 있습니다. [APNs 지표](https://developer.apple.com/documentation/usernotifications/viewing-the-status-of-push-notifications-using-metrics-and-apns)는 기기 전달·보관·폐기 상태를 집계합니다. | [전경 수신과 사용자 동작](https://developer.apple.com/documentation/usernotifications/handling-notifications-and-notification-related-actions)을 구분합니다. [알림 센터 조회](https://developer.apple.com/documentation/usernotifications/unusernotificationcenter/getdeliverednotifications%28completionhandler%3A%29)는 현재 남은 자체 앱 알림만 반환합니다. [알림 서비스 확장](https://developer.apple.com/documentation/usernotifications/unnotificationserviceextension)이 시간 안에 처리하지 못하면 원문이 표시될 수 있습니다. |

**기한 판단은 발신 시점부터 필요합니다.** [FCM의 보관 시간](https://firebase.google.com/docs/cloud-messaging/customize-messages/setting-message-lifespan), [Web Push TTL](https://www.rfc-editor.org/rfc/rfc8030.html#section-5.2), [APNs의 만료 시각](https://developer.apple.com/documentation/usernotifications/sending-notification-requests-to-apns)은 전송 대기와 재시도에 적용됩니다. 이미 표시된 알림이 기한에 맞춰 사라지는지는 따로 확인합니다. 자동 표시되는 원문에 만료된 금액이 남을 위험을 통제하기 어렵다면 발송을 보류합니다. 가격을 빼고 앱에서 확인하게 하는 방식은 별도 비교군으로 두며 알림에서 정확한 금액을 읽은 성공으로 세지 않습니다.

[Google Play 정책](https://support.google.com/googleplay/android-developer/answer/9969861?hl=en)은 시스템 알림을 앱의 본질적인 기능으로 제한합니다. [App Store 심사 지침 4.5.4](https://developer.apple.com/app-store/review/guidelines/#apple-sites-and-services)는 판촉·직접 마케팅에 앱 내 명시적 동의와 수신 해제 방법을 요구합니다. 행사 시험에 참여했다는 이유로 마케팅을 승인한 것으로 처리하지 않습니다.

## 성과를 기록하는 방법

- **기기 표시**는 [기존 관찰표](../pilot/import.md)의 기준으로만 작성합니다. 확인된 기기 수신 시각과 실제 시험 상품·금액을 적습니다. 사람의 답변 시각을 `received_at_utc`에 넣지 않습니다. 기록이 비었거나 화면을 놓쳤다면 `unknown`입니다. 독립적으로 무표시를 확인한 경우에만 `silent`를 사용합니다.
- **기한 내 내용 확인**은 별도 로컬 표에 기록합니다. 등록별로 최초 표식·총액 응답이 맞고 알림 자체에서 확인했으며 표시와 응답이 모두 유효한 시간 안에 있어야 통과입니다. 시계 차이와 기록 오차를 포함한 가능한 시각이 마감에 걸치면 미상입니다. 예를 들어 120초 마감에서 119초에 답했어도 오차가 ±2초이면 통과를 확정할 수 없습니다.
- **한 번만 표시**는 중복·잘못된 금액·종료 후 잔류·철회 후 재노출까지 확인합니다. 관찰 공백이 있으면 한 번만 표시됐다고 확정하지 않습니다. 참여자가 답하지 않은 것은 내용 확인 과제에서 따로 기록하며, 기기 미전달로 바꾸지 않습니다.
- **분모**는 독립 장부에서 적격이었던 승인 등록 수입니다. 시도별 콜백과 재시도는 한 등록으로 묶고 미상 건수를 유지합니다. 전체 관찰 중 답이 없으면 응답 과제는 미통과이고, 관찰을 못 했으면 미상입니다. 지표마다 확정 성공이 S, 미상이 U, 적격 등록이 N이면 가능한 성공률 범위는 S/N부터 (S+U)/N입니다. N이 0이면 비율을 계산하지 않습니다. 비적격·철회 후 노출은 별도 안전 지표로 보고합니다. 여섯 조건은 취약한 구간을 찾는 절차이며 평소 사용자의 주의력이나 도입 효과를 추정하는 표본이 아닙니다.
