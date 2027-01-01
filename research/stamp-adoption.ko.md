# 복귀한 기기가 저장한 배송비를 다시 쓸 수 있는 조건

2026년 12월 27일 · [매장 실험 계획](stamp-plan.ko.md) · [시간별 재생 계획](stamp-history-plan.ko.md)

**이미 단품별 배송비를 산출하는 판매자부터 시작한다.** [기존 피드](patrol-adoption.ko.md)의 금액을 공개할 수 있으면 현재 배송비까지 제공하는 방식을 먼저 비교한다. 금액 공개가 어려우면 판매자가 관측한 **배송비의 마지막 변경 회차**만 가격 옆에 붙인다. [복귀 시 최신 목록](rejoin.ko.md)을 받은 기기가 예전 배송비를 버려야 하는지 판단할 수 있다.

예를 들어 매장이 세 번 관측한 배송비가 301원 → 0원 → 0원이고 기기가 둘째 회차를 놓쳤다. 셋째 회차의 ‘직전과 같음’은 맞지만 기기가 기억한 301원은 틀렸다. 마지막 변경 회차가 2라면 첫째 회차의 기억을 폐기한다. 반대로 301원 → 0원 → 301원이라도 회차는 3으로 전진한다. 이때 재확인은 보수적으로 더 치르는 비용이다. 판매자 관측 사이에 시작하고 끝난 혜택은 두 방식 모두 놓칠 수 있다.

## 기존 신호에서 무엇을 빌릴 수 있나

| 경로 | 신호가 가리키는 대상과 복구 방법 |
|---|---|
| Google Merchant API | [`versionNumber`](https://developers.google.com/merchant/api/guides/products/add-manage)은 판매자가 기본 데이터 소스에 상품을 삽입할 때 지정한다. 같은 번호 재삽입도 허용한다. [`ShippingSettings.etag`](https://developers.google.com/merchant/api/reference/rest/accounts_v1/accounts.shippingSettings)는 계정 설정을 읽고 덮어쓸 때 충돌을 막는 본문 필드다. [상품별 예외와 계정 설정](https://developers.google.com/merchant/api/guides/accounts/manage-shipping-settings)을 함께 다시 읽어야 한다. [승인 상태 알림](https://developers.google.com/merchant/api/guides/notifications/overview)만으로 배송비 변경을 잡는다고 가정할 수 없다. |
| Shopify | [Events](https://shopify.dev/docs/api/events/latest)는 `product.variants.price`를 구독할 수 있고 계산·파생 필드는 트리거에서 제외한다. [상품 수정 시각](https://shopify.dev/docs/api/admin-graphql/latest/objects/Product)은 재고 조정에도 바뀐다. [기존 웹훅](https://shopify.dev/docs/apps/build/webhooks/delivery-structure)의 `X-Shopify-Event-Id`는 같은 판매자 동작, `X-Shopify-Webhook-Id`는 개별 전달을 식별한다. [배송 프로필 갱신](https://shopify.dev/docs/api/admin-graphql/latest/enums/WebhookSubscriptionTopic)도 받고, [순서·배달이 보장되지 않으므로](https://shopify.dev/docs/apps/build/webhooks#implement-reconciliation-jobs) 주기적으로 원본을 대조한다. |
| WooCommerce 11.4.1 | [배송 캐시 키](https://raw.githubusercontent.com/woocommerce/woocommerce/11.4.1/plugins/woocommerce/includes/class-wc-shipping.php#L387)는 계산 전 패키지 정보와 배송 캐시 버전으로 만든다. [전달 ID](https://raw.githubusercontent.com/woocommerce/woocommerce/11.4.1/plugins/woocommerce/includes/class-wc-webhook.php#L502)는 웹훅 ID와 현재 시각으로 만든다. [연속 실패 시 중단](https://woocommerce.com/document/webhooks/)될 수 있다. [상품·설정 변경 신호](switch-adoption.ko.md)로 계산을 앞당기고 [새 카트](https://developer.woocommerce.com/docs/apis/store-api/resources-endpoints/cart/)의 같은 배송 방법에서 `rate_id`와 실제 `price`를 구분해 읽는다. |
| OpenAI 상품 파일 | [상품 명세](https://developers.openai.com/commerce/specs/file-upload/products)는 가격이 변해도 `item_id`를 유지하며 `shipping_price` 공란은 미상이다. [전체 파일 제출](https://developers.openai.com/commerce/guides/submit-product-feeds) 전에 판매자 쪽에서 정액을 비교해 별도 공지를 만든다. 제출 파일 사이의 변경 이력이나 카트 갱신은 추정하지 않는다. |

검토한 공개 문서에서 위 값으로 **같은 상품·판매자·지역·배송 방법의 계산 결과가 언제 마지막으로 바뀌었는지** 보장하는 계약은 확인하지 못했다. 특정 앱의 별도 구현 여부는 조사 범위 밖이다.

## 계정 연결 없이 시험할 순서

1. **판매자**는 승인한 단일 지역·통화·서비스·수량 1의 전체 상태를 시간순으로 비교한다. 무료 기준을 넘는 가격 변경도 배송비를 다시 계산한다. 매장과 버전, 대상 조건을 고정하고 회차와 마지막 변경 회차를 함께 저장한다. 품절 뒤 복귀, 미상, 기록 유실, 기준 변경 때는 기존 기억을 무효화한다. 회원가·묶음·실시간 운임의 입력을 재현할 수 없으면 보류한다.
2. **기기**는 공용 문서에 [조건부 GET](https://www.rfc-editor.org/rfc/rfc9110.html#section-13.1.2)을 쓸 수 있다. [ETag](https://www.rfc-editor.org/rfc/rfc9110.html#section-8.8.3)는 선택된 표현에 붙는다. 다른 상품 때문에 바뀔 수도 있고 [수정 시각](https://www.rfc-editor.org/rfc/rfc9110.html#section-8.8.1)은 같은 초의 두 변경을 구분하지 못할 수 있다. `If-None-Match`는 약한 비교를 쓰며 304는 중간 이력이나 행사 연장을 증명하지 않는다. 만료·역순이면 표시를 보류하고, 저장한 본문이 없으면 최신 전체본을 다시 받는다. 마지막 변경 회차가 다르면 단가가 한도를 넘어도 저장 배송비부터 버린다.
3. **도입 판단**은 공백마다 무조건 재확인, 상품가나 배송비의 마지막 변경, 배송비만의 마지막 변경, 현 배송비 공개를 같은 접속 일정으로 비교한다. 복귀 후 첫 적격 시점의 누락과 잘못된 표시는 동의받은 새 카트로 확인한다. 개인 조회 감소와 판매자 전체 재계산 횟수, 공지 전송량, 운영 시간을 분리해 보고한다. 공백 중 끝난 행사는 별도로 센다.
