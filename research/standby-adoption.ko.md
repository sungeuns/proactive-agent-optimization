# 저장 직후 견적을 확인하는 기능은 어느 매장에 필요한가

2026년 12월 27일 · 공개 문서와 로컬 실험에 근거한 도입 제안

**첫 출시 후보는 WooCommerce 매장용 비교 보고서다.** 배송비가 자주 바뀌고 사용자가 요청한 예산 알림을 이미 운영하는 곳에서, 기존 경로가 놓친 기회와 추가 서버 비용을 먼저 잰다. 사용자에게 알림을 하나 더 보내지 않고도 시험할 수 있다.

## 기존 기능으로 충분한 경우

- **재입고나 단가 하락만 필요할 때** [Shop 앱](https://help.shopify.com/en/manual/online-sales-channels/shop/customer-experience)은 저장 상품의 가격 하락과 재입고를 푸시로 알린다. 판매자는 고객이 저장한 상품을 보거나 알림을 맞춤 설정할 수 없다. [WooCommerce 11.4의 내장 재입고 기능](https://woocommerce.com/document/woocommerce-analytics/)은 기본으로 꺼진 실험 기능이며 신청·발송·고객 수를 집계한다. [별도 확장 Smart Stock Notifications](https://woocommerce.com/document/smart-stock-notifications/)는 목표 가격도 지원한다. 이 수요만으로 새 연동의 비용을 정당화하기 어렵다.
- **매장 저장 경로를 건드리기 어려울 때** [WooCommerce의 기본 `product.updated`](https://developer.woocommerce.com/docs/apis/rest-api/v3/webhooks/)를 기존 [NativeWatch 수신기](nativewatch.ko.md)에서 검증하고 별도 프로세스에서 새 카트를 확인하는 경로를 먼저 비교한다. 기본 전송은 백그라운드에서 처리된다. [연속 실패로 비활성화될 수 있어](https://woocommerce.com/document/webhooks/) 누락 대조가 필요하다. 배송비만 바꾼 경우에도 상품 변경 신호가 온다고 가정하지 않는다.
- **Shopify로 확장할 때** [상품·배송 프로필 변경](https://shopify.dev/docs/api/admin-graphql/latest/enums/WebhookSubscriptionTopic)과 [재고 수준 변경](https://shopify.dev/docs/apps/build/inventory-management-apps)을 따로 구독할 수 있다. [HTTPS 요청 제한 5초와 실패 시 4시간에 걸친 8회 재시도](https://shopify.dev/docs/apps/build/webhooks/verify-deliveries)는 수신 서버에 적용된다. [순서와 도착이 보장되지 않아](https://shopify.dev/docs/apps/build/webhooks) 중복을 제거하고 현재 상태를 재조회한다. WooCommerce 내부 저장 프로세스의 측정치를 이 경로에 적용할 근거는 없다.

## 매장 한 곳에서 내릴 세 가지 결정

아래 기준은 실험 제안이다. 실제 수요, 운영 지연, 판매 증가분은 아직 측정하지 않았다.

1. **실험 대상 선정.** 예산과 배송지를 승인한 등록 중 배송비 변경만으로 한도를 넘나든 사례를 센다. 같은 판매 조건·알림 권한·카트 호출 한도에서 기본 웹훅과 새 카트, 코드 캐시를 공유한 [새 프로세스](standby-base-plan.ko.md), [저장 직후 확인](standby-plan.ko.md)을 비교한다. 판매자 저장 응답이 카트를 기다리거나 다른 관리 도구가 수정할 때 이전 판을 폐기할 수 없으면 내장 방식을 보류한다. [격리 실험](standby-drift.ko.md)에서는 부팅만 앞당겨도 16건 중 6건이 변경 전 금액을 반환했다.
2. **시간과 정확성.** 독립 카트로 확인한 적격 등록·행사 전체를 분모로 둔다. 누락과 전송 미확인도 포함한다. 저장 완료부터 정확한 총액의 첫 화면까지 재고, 실험의 500ms 표시와 60ms 종료 여유를 확보한다. 가령 800ms 마감이면 첫 화면에 쓸 수 있는 시간은 최대 240ms다. [OpenClaw의 전송 확인](https://docs.openclaw.ai/automation/cron-jobs/delivery)은 열람을 증명하지 않고 [모바일 푸시](https://firebase.google.com/docs/cloud-messaging/customize-messages/setting-message-lifespan)는 오프라인에서 지연되거나 폐기될 수 있다. 기기에서 만료·철회·판본을 다시 확인한다. 잘못된 총액·품절·중복·철회 후 표시가 한 건이라도 있으면 중단한다. 기존 최선 경로보다 제때 표시한 순증이 없으면 그 경로를 유지한다.
3. **유료 도입.** [WooCommerce의 세션 내 마지막 클릭](https://woocommerce.com/document/order-attribution-tracking/)과 [Shopify의 방문 기반 귀속](https://help.shopify.com/en/manual/promoting-marketing/analyze-marketing/marketing-performance)은 유입 진단에 쓴다. 동의한 이용자를 무작위로 기존 경로와 개선 경로에 고정 배정해 같은 기간의 환불 반영 주문당 공헌이익과 등록자당 주문 수를 비교한다. 미사용 대기 시간, 카트·전송·운영 인건비를 포함해 월 추가비용이 10만 원이고 추가 주문당 공헌이익이 5천 원이라는 가정이면 월 20건이 손익분기점이다. 표본이 부족하거나 추가 공헌이익의 95% 신뢰구간 하한이 비용을 넘지 못하면 확대를 보류한다.

다음 배포물에는 매장별로 **새로 잡은 건·반대로 놓친 건·금액 오류·저장 응답 지연의 95백분위·미사용 작업자 시간**을 함께 싣는다. 관심 목록과 예산은 에이전트에 두고 매장에는 집계만 제공한다. 500ms 표시는 자동 화면 시험 지표이며 구매자가 실제로 읽거나 결제할 시간을 따로 검증해야 한다.
