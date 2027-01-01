# 관심 상품의 새 쿠폰을 WooCommerce 기본 장바구니에서 확인할 수 있을까

2026년 12월 27일. WooCommerce 11.4.1 배포본과 이 버전이 구현한 UCP 2026-04-08을 대조했다. **판매자가 이미 AI 쇼핑과 쿠폰을 켰다면, 에이전트는 별도 매장 플러그인 없이 알고 있는 코드를 시험할 수 있다.** 새 코드의 공개 시점과 행사 종료 시각을 전달할 경로는 따로 필요하다. 아래 자료로는 실제 매장 채택률이나 알림 성과를 알 수 없다.

## 판매자가 준비할 것

[11.4 출시 안내](https://developer.woocommerce.com/2026/12/17/woocommerce-11-4-release-notes/)에 따르면 기존 매장은 이전 설정을 유지한다. [판매자 안내](https://woocommerce.com/document/woocommerce-ai/agentic-commerce/)에 따라 HTTPS, AI 쇼핑 설정, 상품 공개 여부와 연결 주소를 점검한다. 외부 서비스마다 매장 등록 조건이 다르다. WooCommerce가 [장바구니와 결제 경로를 따로 등록](https://github.com/woocommerce/woocommerce/blob/11.4.1/plugins/woocommerce/src/StoreApi/RoutesController.php#L86-L123)하므로 장바구니 시험을 위해 비회원 결제 설정까지 바꿀 필요는 없다.

## 에이전트가 확인할 것

| 시점 | 확인할 근거와 동작 |
|---|---|
| 관심 등록 | [WooCommerce UCP API](https://developer.woocommerce.com/docs/apis/store-api/ucp)의 `/.well-known/ucp`에서 REST 주소와 장바구니 지원을 확인한다. [할인 확장](https://ucp.dev/2026-04-08/specification/discount/#discovery)이 장바구니에도 적용되는지 본다. 옵션 상품은 선택한 변형 ID를 쓴다. |
| 행사 변경 | [장바구니 명세](https://ucp.dev/2026-04-08/specification/cart/#operations)의 GET은 기존 세션의 현재 상태를 읽는다. 새 코드를 제출하려면 생성 또는 갱신이 필요하다. PUT은 명세상 전체 교체다. WooCommerce는 `line_items` 생략도 허용하며, 전송한 상품 목록과 `discounts.codes`는 각각 기존 목록을 교체한다. 사용자가 허용한 별도 장바구니에서만 시험한다. |
| 알림 직전 | HTTP 상태와 함께 `ucp.status`, `messages`, 상품·수량·통화, [실제로 적용된 할인](https://ucp.dev/2026-04-08/specification/discount/#operations)과 합계를 확인한다. `codes`에는 거절된 코드도 남는다. `provisional`은 추가 검증이 필요하다. [WooCommerce 금액 변환](https://github.com/woocommerce/woocommerce/blob/11.4.1/plugins/woocommerce/src/StoreApi/Utilities/Ucp/CartMapper.php#L120-L194)에서 무료와 운임 미산정은 모두 배송 행이 빠진다. 배송 포함 한도라면 목적지와 선택 운임을 확인할 때까지 알림을 보류한다. |
| 감시 종료 | [장바구니 만료 시각](https://github.com/woocommerce/woocommerce/blob/11.4.1/plugins/woocommerce/src/StoreApi/Utilities/Ucp/CartMapper.php#L252-L262)은 세션 토큰에서 온다. 행사 기한은 별도로 확인한다. 취소 응답에는 삭제 전 상태가 올 수 있다. 취소나 만료 이후 `not_found`가 오면 이전 가격을 폐기한다. 장바구니 ID와 복구 링크는 보고서와 공개 알림에 남기지 않는다. |

## 재확인 실험의 핵심

[같은 쓰기 요청을 재시도](https://github.com/woocommerce/woocommerce/blob/11.4.1/plugins/woocommerce/src/StoreApi/Routes/V1/Ucp/AbstractCartRoute.php#L90-L120)할 때는 같은 멱등성 키로 저장된 응답을 받을 수 있다. 새 시점에 확인할 때는 새 키를 쓴다. 그래도 [이미 적용된 코드는 적용 단계를 건너뛰고 합계를 다시 계산](https://github.com/woocommerce/woocommerce/blob/11.4.1/plugins/woocommerce/src/StoreApi/Routes/V1/Ucp/AbstractCartRoute.php#L816-L862)한다. 거절된 코드가 다시 유효해진 경우와 유효했던 코드가 소진된 경우를 나눠 기존 세션 조회·갱신과 새 세션을 비교할 이유다.

[앞선 체크아웃 실험](quote-ucp.ko.md)처럼 같은 조건의 별도 게스트 금액과 대조한다. 도입 판단에는 정확한 알림 한 건당 요청 수, 남는 세션 수, 사용자가 감시를 끈 뒤 발생한 요청 수도 포함한다. 관심 목록과 한도는 기기에 두고, 판매자는 공개 행사 정보와 변경 시점만 알려 주는 방식을 우선 검토한다.

## 판매자와 에이전트가 함께 채택할 이유

[Adobe 발표](https://news.adobe.com/news/2026/12/adobe-unveils-new-tools)는 에이전트 방문량과 의도, 탐색 중 마찰, 과업 완수 개선을 다룬다. [AEM Sites Optimizer 릴리스 노트](https://experienceleague.adobe.com/en/docs/experience-manager-sites-optimizer/content/documentation/release-notes)에도 개인 에이전트 트래픽 측정 범위와 프로토콜 파일 조회 집계가 나온다. 두 문서에서 관심 등록 후 사용자가 자리를 비운 사이에 **정확한 배송 포함 금액이 마감 전에 실제로 표시된 비율**의 비교 결과는 확인하지 못했다. 제품 전체의 지원 여부를 단정할 수는 없다.

[기존 비교](lantern-refresh.ko.md)에서는 정보와 시점이 같을 때 일반 한국어 공지와 구조화된 공지가 모두 16/20이었다. [이번 비교](lantern-cart.ko.md)에서도 UCP 갱신을 한 번 더 거치는 것이 오히려 요청 수를 늘렸다. 도입 시에는 아래 순서로 가치를 확인한다.

1. **에이전트부터 연결한다.** 사용자가 상품을 저장할 때 배송비 포함 한도, 코드 확인 권한과 만료 시각을 선택한다. [기본 Store API](https://developer.woocommerce.com/docs/apis/store-api/resources-endpoints/cart/)를 사용할 수 있는 제휴 시험 매장에서는 호스트가 제품·목적지·쿠폰 결과를 확인하고, [판독기](../tools/lantern_cart.py)의 결과를 알림 직전 검사에 쓴다. 신규 판매자 설정 없이도 시작할 수 있는 구간이다. 개인 정보와 장바구니 원문을 개발자 이벤트에 넣지 않는다.
2. **판매자에게 놓친 근거를 돌려준다.** 실험에 동의한 매장에만 가격 차이, 품절, 거절, 배송료 불명, 결제 전 변경, 기한 초과를 구분한 집계를 제공한다. 비공개 쿠폰과 개인별 관심 목록은 제외한다. 첫 도입 실험은 추가 설정 없이 할 수 있는 기본 확인과 행사 대상·기한을 공개한 경우의 차이를 비교한다. 같은 행사에서 형식만 바꾸는 비교와 새 정보를 보강하는 비교를 분리한다.
3. **반복 호출은 비용과 부작용을 함께 평가한다.** 쿠폰 적용·해제는 [카트를 바꾸는 작업](https://developer.woocommerce.com/docs/apis/store-api/resources-endpoints/cart/#remove-coupon)이다. 실제 고객 카트에는 시험 요청을 보내지 않는다. 판매자가 지정한 시험 환경에서 이탈 마케팅, 부정 사용 탐지, 예약 재고, 분석 이벤트에 영향을 주는지 검사한다. 저장된 세션 수만으로 배포를 결정하지 않는다.
4. **기기에서 분모를 보존한다.** 먼저 전체 등록 건 중 사용자가 허용한 유효 행사 수를 독립적으로 확정한다. 그중 마감 전 올바른 상품·쿠폰·배송 포함 총액을 정확히 한 번 표시한 비율을 계산한다. 무응답과 미관측, 사전 철회, 오표시, 중복은 분리하고 실제 읽음과 구매는 별도 동의가 있을 때만 측정한다. 10배 목표는 유효 표시당 판매자 비용과 기존 경로에서 놓친 기회 회복으로 나눠 평가한다.

위 내용은 도입 실험 제안이다. 외부 매장에 배포하거나 고객을 모집하지 않았다.
