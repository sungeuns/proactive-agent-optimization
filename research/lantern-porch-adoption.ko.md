# 알림에서 본 세 개와 결제 첫 화면의 세 개가 같을까

2026년 12월 28일 한국 시각 · WooCommerce 11.4.1 코드와 공식 문서 검토 · 매장 시험 제안

**첫 도입 매장에서는 결제 화면을 바꾸기 전에 기본 화면이 스스로 금액을 바로잡는지부터 확인한다.** [이전 실험](lantern-desk.ko.md)에서 할인 한도가 줄어도 결제 API에 297,700원이 남았고 카트를 다시 계산하면 302,700원이었다. 이 차이만으로 고객에게 5천 원 낮게 보였다고 결론 내릴 수 없다.

## 결제 조회와 화면이 달라질 수 있는 이유

WooCommerce는 [페이지를 보낼 때 카트 상태를 함께 제공](https://developer.woocommerce.com/docs/block-development/reference/overview-of-data-flow/)한다. 11.4.1의 [결제 블록](https://github.com/woocommerce/woocommerce/blob/11.4.1/plugins/woocommerce/src/Blocks/BlockTypes/Checkout.php#L594-L598)은 일반 방문에서 카트를 먼저 준비한다. [데이터 등록 코드](https://github.com/woocommerce/woocommerce/blob/11.4.1/plugins/woocommerce/src/Blocks/Assets/AssetDataRegistry.php#L330-L364)는 이미 준비한 카트가 있으면 재사용하고 결제 데이터는 출력할 때 불러온다. [카트 합계 계산](https://github.com/woocommerce/woocommerce/blob/11.4.1/plugins/woocommerce/src/StoreApi/Utilities/CartController.php#L65-L86)도 같은 요청 안에서 이미 계산했는지에 따라 달라진다.

서버가 [내부에서 요청을 처리](https://github.com/woocommerce/woocommerce/blob/11.4.1/plugins/woocommerce/src/Blocks/Domain/Services/Hydration.php#L181-L213)하면 브라우저의 네트워크 기록에는 별도 카트 조회가 안 보일 수 있다. 매장은 시험 중에만 `woocommerce_hydration_request_after_callbacks`에서 경로와 응답 시각을 세고, 합계를 계산한 횟수와 브라우저가 보낸 HTTP 횟수를 따로 기록한다.

## 판매자가 먼저 해볼 세 가지

1. **기본 화면을 보존한다.** 매장이 승인한 시험 상품과 새 비회원 세션을 쓴다. 동일한 알림 조건에서 한쪽은 결제 페이지를 바로 열고 다른 쪽만 먼저 개인 카트를 다시 확인한다. 각각 독립된 세션을 쓰고 각 경로 안에서는 처음 담은 카트를 유지한다. 기본 화면을 보기 전에 대조 목적으로 같은 카트를 조회하면 실험 조건이 바뀐다. 주문은 제출하지 않는다.
2. **처음 보인 값과 계산이 끝난 값을 따로 본다.** 브라우저에서 합계가 화면 안에 처음 나타난 시각과 금액을 기록한다. 주문 내역이 접혀 있으면 수량·쿠폰은 미관측으로 두고 펼친 뒤 따로 확인한다. [카트 상태](https://developer.woocommerce.com/docs/block-development/reference/data-store/cart/)에서 상품별 수량·쿠폰·배송비·총액과 오류를 대조한다. [결제 계산 상태](https://developer.woocommerce.com/docs/block-development/extensible-blocks/cart-and-checkout-blocks/checkout-payment-methods/checkout-flow-and-events/)가 풀린 뒤 바뀐 값과 첫 표시부터 걸린 시간도 남긴다. 매장이 [쿠폰 문구](https://developer.woocommerce.com/docs/block-development/extensible-blocks/cart-and-checkout-blocks/filters-in-cart-and-checkout/coupons/)와 [합계 표기](https://developer.woocommerce.com/docs/block-development/extensible-blocks/cart-and-checkout-blocks/filters-in-cart-and-checkout/totals-footer-item/)를 바꿀 수 있어 화면 문구만으로 적용 코드를 판정하기 어렵다.
3. **최초 복귀를 한 번만 센다.** 동의가 유효하고 행사 중 처음 돌아온 건을 분모로 둔다. 마감 전에 알림의 상품·수량·할인·배송 포함 금액이 첫 화면에서 모두 확인되고 매장의 당시 조건과 맞은 건을 분자로 둔다. 금액만 맞은 건, 처음엔 달랐다가 고쳐진 건, 수량 부족, 화면을 관측하지 못한 건을 따로 보고한다. 미복귀와 철회는 별도 집계한다. 기기가 표시했어도 사람이 읽었는지, 재고를 확보했는지, 구매했는지는 알 수 없다.

매장에는 일치 여부와 지연, 오류 종류만 집계한다. 주문 키·쿠폰 원문·주소·화면 전체를 보관하지 않는다. 기본 화면에서 이미 바로잡힌다면 추가 요청의 가치는 **결제 페이지로 이동하기 전에 틀린 알림을 거둘 수 있었는지**로 평가한다.

## 다른 플랫폼에서 같은 지표를 쓸 때

[Adobe 발표](https://news.adobe.com/news/2026/12/adobe-unveils-new-tools)와 [AEM 릴리스 노트](https://experienceleague.adobe.com/en/docs/experience-manager-sites-optimizer/content/documentation/release-notes)는 에이전트 방문·과업·오류와 개인화된 판촉을 다룬다. 두 문서에서 사용자가 자리를 비운 사이 발생한 할인이 첫 복귀 화면의 수량과 결제액까지 일치한 비율은 확인하지 못했다. 이 지표를 함께 제공하는 것이 차별화 가설이다. 제품 간 성능 비교는 아직 없다.

Shopify의 [`checkout_started`](https://shopify.dev/docs/api/web-pixels-api/standard-events/checkout_started)는 Checkout Extensibility 환경에서 진입할 때마다, 이전 방식에서는 최초 진입 때만 발생한다. 재진입을 구분하고 할인·수량·금액을 대조하는 데 쓸 수 있다. 정보·배송·결제 단계의 [UI 확장은 Plus 전용](https://shopify.dev/docs/api/checkout-ui-extensions/latest)이고 [실제 결제 화면의 DOM을 읽을 수 없다](https://shopify.dev/docs/api/checkout-ui-extensions/latest/web-components). 이벤트만 받은 매장에는 ‘결제 진입 시 데이터 일치율’로 보고하고, 별도 동의한 기기에서 화면까지 확인한 결과와 구분한다.
