# 배송비만 내려간 할인은 누가 다시 알려 줄 수 있나

**첫 실증은 공개 상품 목록과 시험 장바구니 견적을 이미 따로 보관하는 WooCommerce 매장에 제안합니다.** 배송비 변경으로 한도에 들어온 순간부터 수신 확인이 유실된 뒤까지 같은 등록을 추적합니다. 기존 가격 추적기가 이 조건에서 이미 한 번만 정확히 표시한다면 새 도구를 추가할 이유가 작습니다.

2026년 12월 26일에 확인한 공개 문서와 프로젝트 코드 기준입니다. 아래에서 ‘미확인’은 인용한 경로에서 보장을 찾지 못했다는 뜻입니다. 외부 계정이나 매장에서 실측하지 않았습니다.

## 판매자와 구매자가 각각 확인할 수 있는 것

| 경로 | 상품가와 배송비 | 유효기간 | 응답 유실 뒤 확인할 수 있는 범위 |
|---|---|---|---|
| WooCommerce Store API와 매장 관리자 | [상품](https://developer.woocommerce.com/docs/apis/store-api/resources-endpoints/products)의 할인가와 [해당 세션 장바구니](https://developer.woocommerce.com/docs/apis/store-api/resources-endpoints/cart)의 배송비·총액을 분리합니다. [무료배송 기준](https://woocommerce.com/document/free-shipping/)을 쿠폰 적용 전으로 바꾸면 같은 상품가에서도 결과가 달라집니다. | 관리용 [상품 API](https://developer.woocommerce.com/docs/apis/rest-api/v3/products)의 `date_on_sale_to_gmt`는 상품 할인 종료입니다. 개인 배송료의 보장 시각은 별도로 확인합니다. | [웹훅](https://woocommerce.com/document/webhooks/)은 매장이 설정한 주제와 주소로 갑니다. 상품 갱신 신호가 모든 배송 규칙 변경을 포함하거나 재조회가 이미 끝난 할인을 복원한다는 보장은 미확인입니다. |
| Shopify 구매자 에이전트 | [12월 4일 Catalog 변경](https://shopify.dev/changelog/posts/catalog-api-returns-shipping-prices-and-delivery)으로 옵션별 예상 배송료와 무료배송 기준을 조회할 수 있습니다. 운송사 견적이 빠질 수 있고 최종 요금은 결제 단계에서 확인합니다. | 배송 예정일과 행사 종료를 구별합니다. [가격·재고 캐시 상한 10분](https://shopify.dev/docs/agents/catalog#usage-guidelines)은 가격 보장 기간으로 쓸 수 없습니다. | 새 조회에서 현재 값을 비교할 수 있습니다. 같은 지침에서 체계적·자동 수집을 금지하므로 상시 감시용 반복 수집 경로로 채택하지 않습니다. |
| Shopify 판매자 앱 | [`products/update`, `profiles/update`, `discounts/update`](https://shopify.dev/docs/api/webhooks/latest)가 서로 다릅니다. 배송 프로필 갱신 예시에는 구매자별 결제액이 없습니다. | [무료배송 자동 할인](https://shopify.dev/docs/api/admin-graphql/latest/objects/DiscountAutomaticFreeShipping)의 `endsAt`은 비어 있을 수 있고 앱에 할인 읽기 권한이 필요합니다. | [일반 웹훅](https://shopify.dev/docs/apps/build/webhooks/verify-deliveries)의 재시도는 같은 `X-Shopify-Webhook-Id`로 걸러냅니다. 한 변경에서 여러 구독에 간 전송은 `X-Shopify-Event-Id`로 연결합니다. [유실·순서 역전](https://shopify.dev/docs/apps/build/webhooks)에 대비해 원본과 대조합니다. |
| Google Merchant Center와 Google 쇼핑 | 판매자는 [배송비](https://support.google.com/merchants/answer/6324484?hl=en)를 제출합니다. [쇼핑 가격 추적](https://support.google.com/googleshopping/answer/13971184?hl=en)은 목표가 하락 시 앱 푸시와 이메일을 안내합니다. 지원 국가 목록에 한국은 없습니다. | [할인가 적용 기간](https://support.google.com/merchants/answer/6324460?hl=en)은 선택 입력입니다. 배송비만 달라진 개인 총액의 유효기간은 미확인입니다. | [판매자 알림 API](https://developers.google.com/merchant/api/guides/notifications/overview)는 상품 승인 상태와 계정 서비스 변경을 다룹니다. 개인 에이전트가 놓친 가격 알림을 재생하는 경로는 미확인입니다. |

## 재시도할 때 어느 기록을 믿을까

- **판매자 변경, 개인 견적, 알림 동의를 구분합니다.** [OfferWatch 스크립트](../pilot/offerwatch/scripts/watch.py)는 공개 관측 시각이 같아도 개인 견적의 새 `revision`을 판정합니다. 기본 모드는 출력 전에 최초 후보를 기록하므로 출력이 끊기면 재실행 시 `repeat`만 남을 수 있습니다. `--handoff`에서는 수신함이 받아들일 때까지 새 견적으로 다시 판정하고 한 동의에 같은 ID를 냅니다. 수신함이 이 ID를 중복 없이 저장한 뒤에만 `ack`합니다. 표시 직전에는 등록·공개 가격·개인 견적 중 가장 이른 만료와 철회를 다시 확인합니다. 수신함 수락과 실제 표시는 별도로 관측합니다.
- **실행과 표시도 나눕니다.** [OpenClaw의 에이전트 훅](https://docs.openclaw.ai/automation/cron-jobs/webhooks)은 같은 키와 본문으로 재시도할 수 있습니다. [프로젝트의 훅 시험](openclaw.md)은 외부 전달을 껐습니다. [D-Bus](https://specifications.freedesktop.org/notification/latest/protocol.html)의 기존 알림 ID, [Dunst](https://dunst-project.org/documentation/)의 같은 앱·태그, [웹 알림](https://notifications.spec.whatwg.org/)의 동일 태그는 활성 항목 교체에 쓰입니다. 이미 사라진 알림이 보였는지 이 값만으로 판정하면 안 됩니다.

## 기존 자료로 누락률을 계산할 수 있나

**검토한 공개 자료에는 실제 적격 감시의 분모가 없습니다.** [가격 이력](skill-history.ko.md)과 [매장 가격 기록](store-prices.md)은 가격 변화만, [클릭](watcher-overlap.ko.md)과 [구매](retail.md)는 행동만 알려 줍니다. 가장 가까운 [Complete Journey](https://bradleyboehmke.github.io/completejourney/articles/completejourney.html)도 [캠페인 배정 6,589건과 쿠폰 사용 2,102건](../results/coupons.json)을 담습니다. 가구별 캠페인 배정과 쿠폰 사용은 집계 단위가 다르고, 사용하지 않은 원인을 알 수 없습니다. 두 수의 차이를 알림 누락 건수로 셀 수 없습니다. [가상 매장 등록 48건](skill.ko.md)은 시험용이고 [현장 장부 양식](../pilot/observations.csv)은 열 이름만 있습니다.

## 다음 매장에서 답할 한 가지 질문

**첫 결과가 유실돼도 기한 안에 한 번만 정확한 금액을 보여 줄 수 있는가?**

1. 매장에 새 플러그인이나 웹훅을 요구하지 않습니다. 승인된 원화 단순 상품 한 가지의 기존 Store API 사본은 [로컬 변환기](../tools/woo_list.py)로 준비합니다. 시험 구매자 쪽에서 [입력 규격](../pilot/offerwatch/references/inputs.md)에 맞는 신뢰할 수 있는 견적을 이미 만들 수 있어야 합니다. 준비할 수 없다면 연동 필요로 기록합니다. 스킬은 원격 장바구니를 가져오지 않습니다.
2. [기존 시험](woo-rest.md)의 상품가 10만 원, 쿠폰 1만 원에 실결제 한도를 9만 원으로 고정하고 배송료만 15,000원에서 0원으로 바꾸는 경우와 유지하는 경우를 짝짓습니다. 같은 조회 시점과 개인 견적으로 현행 판정과 수신함 확인 방식을 대조합니다. [장애 실험 계획](receipt-plan.ko.md)에 따라 출력 직전 유실과 표시 후 확인 응답 유실을 분리하고 철회·만료 후 재시도를 포함합니다.
3. [사전 배정 장부](../pilot/reconcile.md)를 독립적인 결제 가능 기록과 대조합니다. 승인·상품·재고·한도·시간을 충족한 등록을 한 번씩 세어 N으로 둡니다. 그중 제때 정확한 표시가 없었다고 확인한 건수가 M, 관찰 공백으로 판정할 수 없는 건수가 U라면 누락률 범위는 M/N부터 (M+U)/N까지입니다. N이 0이면 계산하지 않습니다. 적격 여부 자체가 미상이면 그 건수를 따로 공개합니다. 중복과 철회·만료 뒤 표시는 별도 실패로 집계합니다. 다음 행사에서 같은 매장과 운영자가 다시 사용했는지도 남깁니다.
