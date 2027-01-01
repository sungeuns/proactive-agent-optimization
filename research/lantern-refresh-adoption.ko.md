# 쿠폰 금액이 맞아도 지금 알려도 될까

2026년 12월 28일 한국 시각에 확인한 공개 자료와 시범 도입 제안 · [직전 매장 실험](lantern-discovery.ko.md) · [고객별 한도 검사](lantern-identity.ko.md) · [확인 시각과 화면](lantern-timing.ko.md)

**표시할 가격과 지금 알려야 하는 이유를 따로 검증하자.** “저녁 8시에 알려 줘. 매장 전체에 한 번만 남았다면 일찍 알려 줘”라는 요청을 생각해 보자. 오후 6시에 다른 고객의 임시 점유가 풀리면 배송 포함 94,200원이 여전히 맞아도 앞당길 이유는 사라진다. [두 임시 매장](../results/measured/lantern-binding.json) 모두 첫 응답의 유효 시간이 9초 남은 시점에 이전 판단과 새 판단이 갈렸다. 이 사례에서 쿠폰 가격을 다시 보는 것만으로는 사용자의 요청을 지킬 수 없다.

## 어떤 차이를 입증해야 할까

[Adobe의 12월 16일 발표](https://news.adobe.com/news/2026/12/adobe-unveils-new-tools)는 에이전트의 과제 수행 측정과 동의에 기반한 가격·판촉 제안을 설명한다. [AEM 릴리스 노트](https://experienceleague.adobe.com/en/docs/experience-manager-sites-optimizer/content/documentation/release-notes)는 일부 프로토콜 파일 확인도 트래픽과 성공률 집계에 포함한다고 명시한다. 두 자료에서 사용자가 사이트를 떠난 뒤 **표시 시점에도 조기 알림 조건과 총액이 맞았는지**를 대조한 수치는 찾지 못했다. 제품 기능 전체의 부재를 뜻하지 않는다.

[Personal Agent Protocol의 공개 제안 22번](https://github.com/personal-agent-protocol/personal-agent-protocol/issues/22)은 변경 안내를 받은 에이전트가 현재 상태를 읽는 방식을 제안한다. 확인 당시 열린 제안이며, 3절은 기존 주문이나 예약을 바꾸는 혜택으로 범위를 한정한다. 새 쿠폰 실증은 사용자가 정한 감시 일정으로 시작할 수 있다. 프로젝트가 제안하는 차별점은 변경을 빨리 찾는 능력과 함께 **앞당길 이유가 사라졌을 때 원래 일정으로 복귀해 여전히 유효한 기회를 잡는 능력**이다.

## 판매자가 이미 쓰는 응답에서 확인할 것

| 연동 경로 | 상태가 달라졌을 때의 처리 제안 |
| --- | --- |
| [WooCommerce Store API](https://developer.woocommerce.com/docs/apis/store-api/resources-endpoints/cart/) | 카트 변경 중 쿠폰이 빠지면 409 응답에 현재 카트가 포함될 수 있다. 이전 금액의 표시를 중지하고 누락된 쿠폰과 배송 총액을 확인한다. 승인받은 카트 횟수가 끝났다면 재시도하지 않는다. |
| [WooCommerce UCP](https://developer.woocommerce.com/docs/apis/store-api/ucp/) | 문서에 명시된 2026-04-08 버전에서는 HTTP 200에도 업무 오류가 올 수 있다. `ucp.status`와 `messages`를 읽는다. [할인 확장](https://ucp.dev/2026-04-08/specification/discount/)에서 `discounts.applied`에 `provisional`이 참인 혜택이 있으면 카트에서 잠정 혜택으로 보여 주고 확정가 알림에서는 제외한다. 각 매장의 지원 범위는 연동 전에 확인한다. |
| Shopify Storefront API | [할인 코드의 적용 여부](https://shopify.dev/docs/api/storefront/latest/objects/cartdiscountcode)는 카트 내용에 따라 바뀐다. [총액 추정 여부](https://shopify.dev/docs/api/storefront/latest/objects/cartcost)의 `totalAmountEstimated`도 검사한다. 코드를 사용할 수 있어도 총액이 추정치이면 정확한 총액이 필요한 알림을 보류한다. |

세 경로 모두 에이전트가 매장과 합의한 방법으로 **최신 조기 확인 조건**을 별도로 대조해야 한다. 사용자 승인이 유효하고 다음 확인 여력이 있으면 희망 시각을 유지한다. 철회했다면 이후 요청도 중단한다. 확인 횟수를 다 썼으면 놓친 기회로 따로 추적한다. 개인 카트와 권한 판정은 다른 감시에 넘기지 않는다.

## 휴대전화에서 놓치기 쉬운 두 경로

- [Firebase의 메시지 구분](https://firebase.google.com/docs/cloud-messaging/customize-messages/set-message-type)에 따르면 백그라운드에서 알림과 데이터를 함께 받으면 알림이 먼저 보이고 앱은 사용자가 눌러야 데이터를 처리할 수 있다. 가격을 먼저 보내고 앱에서 취소하는 설계는 늦을 수 있다.
- [Apple의 알림 확장](https://developer.apple.com/documentation/usernotifications/unnotificationserviceextension/serviceextensiontimewillexpire%28%29)은 처리 시간이 초과되면 원래 알림 내용을 표시한다. [APNs 전송 기한](https://developer.apple.com/documentation/usernotifications/sending-notification-requests-to-apns)을 지정해도 늦게 도착할 수 있다. [백그라운드 갱신](https://developer.apple.com/documentation/usernotifications/pushing-background-updates-to-your-app)은 전달이 보장되지 않는다.

첫 실증은 기기가 표시 직전까지 개입할 수 있는 경로로 한정한다. 자동 표시될 본문에 이전 가격이나 긴급 문구를 넣지 않는다. 검증이 끝나지 않으면 조용히 보류한다. 확인이 늦어 놓친 기회와 기기 미수신도 함께 센다. 이 문서에서 실기기 전송을 시험하지는 않았다.

## 현장 비교에서 남길 숫자

기존 관심 상품 저장 기능을 쓰는 한 매장과 독립 에이전트에서 먼저 발송 없이 같은 변경 이력을 재생한다. 일반 상품 HTML과 같은 사실을 담은 구조화 자료 각각에 대해 첫 판단 유지와 표시 직전 재확인을 교차 비교한다. 확인 시각, 카트 한도, 상품과 사용자 동의는 맞추고 추가 조회 비용을 기록한다. 일반 페이지에 한도 정보가 빠지면 정보량 차이로 별도 집계한다.

실제 알림은 명시적으로 참여한 사람에게만 보낸다. 오표시 가능성이 있는 대조군은 발송하지 않고 예상 결과를 따로 보고한다. 매장 대조로 허용 구간 중 적격 기회가 확인된 감시 전체에서 **마감 전에 상품·배송 포함 총액·표시 허용 시각이 모두 맞은 최초 기기 표시**를 센다. 기기가 꺼진 경우도 분모에 남긴다. 표시를 확인할 수 없으면 미확인으로 분리한다. 별도로 조기 조건이 사라진 감시 중 실제로 일찍 표시한 수, 기다렸다가 희망 시각에 성공한 수, 재확인 도중 소진된 수와 유효 표시당 매장 요청 수를 공개한다. 조건을 되읽은 뒤 화면에 뜨기 전에도 상태가 바뀔 수 있으므로 매장 측 대조 시각과 기기 표시 시각의 차이도 기록한다.
