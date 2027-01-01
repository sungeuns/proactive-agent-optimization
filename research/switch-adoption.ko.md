# 가격은 그대로인데 무료배송 대상이 바뀌면 누가 알릴까

2026년 12월 27일 · **매장에 이미 있는 변경 신호를 받아 승인된 배송 조건을 다시 읽는 방식부터 시험하자.** 판매자가 무료배송 등급을 X37에서 X38로 옮긴 [임시 매장 실험](zone-sparse.ko.md)에서는 상품 코드와 단가가 같아도 X38의 배송 포함 금액이 10,039원에서 9,738원으로 내려갔다. 이전 공지로 후보를 거르면 한도 1만 원인 신청을 놓친다. 700건은 실제 단품 카트 기록이고, 개인별 선택은 기록을 재생한 결과다.

## 판매자에게 이미 있는 신호

| 바뀐 것 | 실제 연동 후보와 한계 |
|---|---|
| WooCommerce 상품의 배송 등급 | [실험 매장](../optional/zone_sparse_store.php)처럼 상품을 저장하면 11.4.1의 [상품 저장 코드](https://raw.githubusercontent.com/woocommerce/woocommerce/11.4.1/plugins/woocommerce/includes/data-stores/class-wc-product-data-store-cpt.php)가 등급 관계를 기록하고 `woocommerce_update_product`를 호출한다. [기본 웹훅 매핑](https://raw.githubusercontent.com/woocommerce/woocommerce/11.4.1/plugins/woocommerce/includes/class-wc-webhook.php)에서 `product.updated`의 대상이다. 가격만 비교하는 방식과 상품 웹훅을 별도로 대조해야 한다. |
| 같은 등급의 요금이나 배송 방법 | [등급별 비용](https://woocommerce.com/document/product-shipping-classes/)은 [처음 일치한 지역](https://woocommerce.com/document/setting-up-shipping-zones/)의 배송 방법에 설정한다. [배송 방법 저장 코드](https://raw.githubusercontent.com/woocommerce/woocommerce/trunk/plugins/woocommerce/includes/abstracts/abstract-wc-shipping-method.php)는 옵션을 갱신한다. 매장 안에서 해당 방법의 [옵션 변경](https://developer.wordpress.org/reference/hooks/updated_option/)과 활성화·비활성화를 감지한다. [기존 두 매장 시험](adoption-shipping.ko.md)에서 무료 기준 변경과 방법 활성화 때 상품 웹훅은 조용했고 켜기와 끄기의 신호 본문은 같았다. |
| Shopify 배송 프로필 | 권한이 있는 앱은 [프로필 갱신 웹훅](https://shopify.dev/docs/api/admin-graphql/latest/enums/WebhookSubscriptionTopic)을 구독할 수 있다. [시장 기준 배송을 쓰는 매장](https://shopify.dev/docs/api/admin-graphql/latest/objects/DeliveryProfile)에서는 판매자 프로필 요금과 결제 금액이 다를 수 있다. Shopify도 [정기 재대조](https://shopify.dev/docs/apps/build/webhooks#implement-reconciliation-jobs)를 권한다. |
| Google 판매자 피드 | [배송 라벨](https://support.google.com/merchants/answer/6324504?hl=en)로 상품군을 구분하고 적용되는 여러 서비스 중 최저 요금을 표시한다. [Merchant API 알림 목록](https://developers.google.com/merchant/api/guides/notifications/overview)은 상품 승인 상태와 계정 서비스 관계를 명시한다. 이 목록에서 배송비 변경 구독은 확인하지 못했다. |

[행사 도중 정정 실험](switch-plan.ko.md)은 변경 직후 판매자 조회를 시작할 수 있다고 가정한다. 실제 훅이 실행되기까지의 지연이나 웹훅 유실은 따로 측정해야 한다.

## 어디까지 전달됐는지 측정하기

[Adobe의 발표](https://news.adobe.com/news/2026/12/adobe-unveils-new-tools)는 Personal Agent Optimization의 방문·탐색 분석과 Commerce Business Agent의 동의 기반 가격·행사 제공을 구분한다. [AEM 릴리스](https://experienceleague.adobe.com/en/docs/experience-manager-sites-optimizer/content/documentation/release-notes)는 과업 수행과 사이트 진단을 다루며, 별도 [Adobe 유통 사례](https://experienceleague.adobe.com/en/docs/blueprints-learn/architecture/industry-use-cases/retail-overview)에는 관심 상품 가격 인하 푸시도 있다. [Channel3](https://channel3.ai/docs/product-subscription-webhooks)는 가격·재고·오퍼 생성과 삭제를 구독할 수 있다. 이 자료들에서는 **배송 조건만 바뀐 적격 신청 중 정확한 총액이 마감 전에 화면에 표시된 비율**을 찾지 못했다. 해당 기능의 부재나 성능 차이는 판단할 수 없다.

1. 매장 안에서 변경을 모아 저장이 끝난 뒤 승인 상품·등급·지역 요금을 함께 읽는다. [기존 판매자 도구](../pilot/zone.ko.md)는 상품별 등급을 지원하지 않으므로 연구 매장에서 먼저 검증한다. 원본 관리 이벤트나 신청자의 관심 목록을 외부에 배포하지 않는다.
2. 공용 문서의 버전은 요금만 바뀌어도 갱신한다. 콜백을 운영하는 수신기는 [WebSub](https://www.w3.org/TR/websub/#content-distribution)로 받고 누락·재접속 때 [ETag와 조건부 GET](https://www.rfc-editor.org/rfc/rfc9110.html#section-13.1.2)으로 재대조한다. WebSub의 성공 응답은 수신을 뜻하고, HTTP 304는 해당 표현이 일치함을 뜻한다. 둘 다 사용자 노출을 증명하지 않는다.
3. 등급 이동·요금만 수정·변경 없음에서 가격 비교, 상품 웹훅, 상품과 설정 신호 병행, 주기적 전체 확인을 같은 기한과 동의 한도로 대조한다. 중간 공지를 한 번 빠뜨리고 마감 직전 정정도 넣는다. [화면 실험](zone.ko.md)처럼 적격 대비 제때 정확히 보인 비율을 먼저 보고, 누락·오표시·개인 카트 수·판매자 재조회 비용과 다음 행사 설정 시간을 함께 기록한다.
