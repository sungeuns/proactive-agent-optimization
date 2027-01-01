# 할인 마감 전에 무엇을 확인할 수 있을까?

2026년 12월 30일 UTC · [매장 도입 조사](catch-renew-dispatch-adoption.ko.md) · [화면 기록 판정 기준](../pilot/renew-roundtrip.ko.md)

**Firebase Cloud Messaging(FCM)에서 기기 도착까지 확인해도 화면에 98,000원이 보였는지는 미확인입니다.** 매장팀은 먼저 발송과 도착 사이의 공백을 찾을 수 있습니다. 할인 금액이 실제로 보인 시점과 사라진 시점은 시험 화면을 따로 관찰해야 합니다.

## 공식 자료에서 확인한 사실

| 자료 | 확인 가능한 기록 | 해석할 때 주의할 점 |
|---|---|---|
| [FCM BigQuery 내보내기](https://firebase.google.com/docs/cloud-messaging/understand-delivery) | `PROJECT_ID.firebase_messaging.data`의 `event`가 `MESSAGE_ACCEPTED`이면 FCM 서버가 유효한 요청을 접수했고, `MESSAGE_DELIVERED`이면 기기의 앱 FCM SDK에 도착했습니다. | `event_timestamp`는 서버가 기록한 TIMESTAMP입니다. `_PARTITIONTIME`은 UTC 적재일의 시작입니다. 하루치만 조회하면 자정 전후의 짝을 놓칠 수 있습니다. |
| [HTTP v1 발송 응답](https://firebase.google.com/docs/reference/fcm/rest/v1/projects.messages)과 [Android RemoteMessage](https://firebase.google.com/docs/reference/android/com/google/firebase/messaging/RemoteMessage) | 응답 `name`은 `projects/*/messages/{message_id}` 형식입니다. 앱의 `getMessageId()`는 비어 있을 수 있는 불투명 문자열입니다. | `getSentTime()`은 발송 시각을 유닉스 밀리초로, `getTtl()`과 BigQuery의 `ttl`은 보관 기간을 초로 표현합니다. [Android TTL](https://firebase.google.com/docs/cloud-messaging/customize-messages/setting-message-lifespan)은 최대 28일이고 0이면 즉시 전달할 수 없는 메시지를 버립니다. 게시한 알림의 제거 시각이나 행사 종료 시각은 알 수 없습니다. |
| [Android 수신 동작](https://firebase.google.com/docs/cloud-messaging/android/receive-messages)과 [활성 알림 목록](https://developer.android.com/reference/android/app/NotificationManager#getActiveNotifications()) | 백그라운드 알림 메시지는 시스템 알림 영역으로 갑니다. API 23 이상에서 앱은 자신이 게시한 활성 알림을 조회할 수 있습니다. | `onMessageReceived`만 기록하면 일부 경로가 빠집니다. [getPostTime()](https://developer.android.com/reference/android/service/notification/StatusBarNotification#getPostTime())은 단말의 게시 시각입니다. 한 번 조회해 목록에 없어도 이전에 잠시 보였을 수 있습니다. |
| [FCM 보고서](https://firebase.google.com/docs/cloud-messaging/understand-delivery)와 [Google Analytics 앱 이벤트](https://support.google.com/analytics/answer/9234069?hl=en) | Android의 Impressions는 앱이 백그라운드에 있을 때 표시된 알림 메시지 집계입니다. Analytics에는 수신·열기·사용자 닫기 이벤트가 있습니다. | [GA4 BigQuery](https://support.google.com/analytics/answer/7029846?hl=en)의 `event_timestamp`는 Analytics 수집 시각을 UTC 기준 마이크로초 정수로 기록합니다. FCM과 열 이름이 같아도 형식과 의미가 다릅니다. 열기 기록만으로 금액·표시 시간·이해 여부를 확인할 수 없습니다. |

FCM의 [공식 스키마와 예시 쿼리](https://firebase.google.com/docs/cloud-messaging/understand-delivery)는 메시지별 추적에 `message_id`와 `instance_id`를 함께 사용합니다. 전자는 전역 유일성이 보장되지 않고 후자는 앱 인스턴스 ID 또는 Firebase 설치 ID로, 누락될 수 있습니다. `project_number`, `app_name`, `sdk_platform`으로 범위를 좁혀도 한 게시와 확실하게 연결되는지 확인해야 합니다. 토픽 원본 한 건에서 여러 수신 기록이 생길 수 있습니다. 분석 라벨은 보고서에서 하루 고유값 100개까지 지원하므로 개별 발송 번호로 쓰기 어렵습니다.

프로젝트의 BigQuery 연결과 [Android 앱의 전달 지표 내보내기](https://firebase.google.com/docs/reference/android/com/google/firebase/messaging/FirebaseMessaging#setDeliveryMetricsExportToBigQuery(boolean))는 별도 설정입니다. Android FCM SDK 20.1.0 이상에서 앱 기본값은 꺼짐입니다. 최초 반영은 최대 48시간, 이후 내보내기는 일 단위입니다. 도착 행이 없을 때는 수집 설정과 관측 기간부터 확인합니다. [FCM Data API](https://firebase.google.com/docs/cloud-messaging/understand-delivery)는 일부 메시지를 표본으로 삼아 앱·날짜·분석 라벨별 집계를 제공하므로 누락된 개별 기록을 복원할 수 없습니다.

## 기존 자료로 시작하는 방법

1. [동봉 예제](../pilot/renew-roundtrip.ko.md)로 판정 기준을 확인합니다. 고객 데이터, 관리자 권한, 실제 발송이 필요하지 않습니다.
2. 기존 내보내기가 있는 팀은 승인된 환경 안에서 시험 게시의 발송 기록과 접수·도착을 대조합니다. 연결이 모호한 건은 별도로 셉니다. 원본 식별자, 푸시 토큰, 메시지 본문은 공유하지 않습니다.
3. 화면 판정에는 시험 게시 번호와 방법별 관찰 결과를 사용합니다. FCM의 `event`는 이벤트 종류이고 실습 CSV의 `event`는 게시 번호입니다. 화면 관측이 없으면 `unknown`, 끝까지 관측해 표시가 없었을 때만 `blank`입니다. `shown`에는 관찰한 금액과 게시 준비 시점부터 첫 표시와 마지막 표시까지 각각 걸린 시간(ms)이 필요합니다.

## 차별화 가설

[Adobe 발표](https://news.adobe.com/news/2026/12/adobe-unveils-new-tools)는 에이전트의 탐색과 구매, 동의에 따른 가격·프로모션 제공을 다룹니다. [AEM 릴리스 노트](https://experienceleague.adobe.com/en/docs/experience-manager-sites-optimizer/content/documentation/release-notes)에는 방문과 과업 점검 기능이 나옵니다. 두 자료에서 **이미 관심을 등록한 상품의 재할인 때 판매자 데이터 형식만 바꿔 마감 전 정확한 합계 표시율을 비교한 결과**는 찾지 못했습니다.

가설은 매장과 비서 개발자가 같은 게시에서 실패한 단계를 구별할 수 있으면 다음 행사에도 이 검사를 반복한다는 것입니다. 독립 팀이 예제를 끝낸 비율과 다음 행사에서 다시 검사한 비율로 도입 가설을 확인할 수 있습니다. 형식의 효과는 직전 가격·조회 예산·마감·표시 기준을 맞춘 별도 비교에서 확인해야 합니다. 이번 조사는 공개 문서에 한정했습니다.
