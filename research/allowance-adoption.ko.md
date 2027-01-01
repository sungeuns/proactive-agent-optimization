# 쿠폰을 보내기 전에 무료 배송이 유지될지 알 수 있을까

2026년 12월 27일 · [단품 12개 비교 계획](allowance-plan.ko.md) · [배송 경계 실측 계획](allowance-edge-plan.ko.md) · [과거 가격 대조 계획](allowance-history-plan.ko.md)

**첫 도입처는 한 배송 권역에서 서로 대체 가능한 단품을 여러 개 지켜보는 개인 에이전트다.** 매장이 이미 배송료, 무료 기준, 쿠폰 적용 순서를 정확히 공개하면 이를 먼저 쓴다. 세 값이 같고 자료가 최신이면 이 연구의 추가 필드와 계산 결과가 같다. 판매자가 설치를 검토할 이유는 배송 조건이 바뀔 때 상품 목록에 자동 반영하고, 같은 최저가 알림에 필요한 개인 카트와 쿠폰 전송을 줄일 수 있을 때다.

## 기존 제품과 표준이 알려 주는 범위

| 현재 쓸 수 있는 수단 | 확인한 기능과 남는 질문 |
| --- | --- |
| [WooCommerce Cart Goals](https://woocommerce.com/document/cart-goals/) | 가장 가까운 판매자용 비교 대상이다. 배송 권역의 무료 기준을 읽고 쿠폰 할인 반영 설정을 처리한다. 옵션을 켜면 빈 카트에서도 상품 페이지에 목표가 보인다. 수동 목표가 실제 배송 기준과 다를 수 있어 표시 문구만 보고 후보를 탈락시키면 위험하다. |
| [Google Merchant Center](https://support.google.com/merchants/answer/14768922?hl=en) | `free_shipping_threshold`가 국가와 금액을 담는다. 문서상 기준은 상품의 기본 `price`다. 이 필드로 개인 쿠폰을 적용한 뒤 무료 자격을 다시 계산하는지 판별할 수 없다. |
| [Schema.org ShippingConditions](https://schema.org/ShippingConditions) · [Google의 배송 정책 예시](https://developers.google.com/search/docs/appearance/structured-data/shipping-policy) | `orderValue`와 `shippingRate`로 금액 구간별 배송료를 표현한다. 두 속성에 WooCommerce의 쿠폰 적용 전후를 가르는 값은 없다. 권역·적용 순서가 별도로 보장되면 재사용한다. |
| [UCP 배송](https://ucp.dev/specification/shopping/extensions/fulfillment/) · [UCP 할인](https://ucp.dev/specification/shopping/extensions/discount/) · [WooCommerce UCP](https://developer.woocommerce.com/docs/apis/store-api/ucp/) | 카탈로그의 배송 가능 정보, 결제 단계의 배송 선택과 비용, 카트·결제의 코드 제출과 적용 결과가 구별된다. 매장 프로필에서 지원 범위를 확인한다. 공개 상품 응답이 개인 쿠폰의 실제 적용액까지 보장한다고 가정하지 않는다. |

[Capital One Shopping](https://capitaloneshopping.com/about)은 배송료를 포함한 가격 비교, 결제 시 쿠폰 시험, 가격 하락 알림을 제공한다. [Google도 30일 최저가에 할인과 배송료를 통상 반영한다](https://support.google.com/faqs/answer/10675605?hl=en). [Adobe Personal Agent Optimization](https://news.adobe.com/news/2026/12/adobe-unveils-new-tools)도 에이전트 행동 분석과 상품·프로모션 전달을 다룬다. 이 공개 설명에서 **페이지를 닫은 뒤 개인 쿠폰을 한 상품에만 제출해 기한 내 최저 배송 포함 총액을 표시한 비율**은 확인하지 못했다. 이 수치를 같은 조건에서 비교할 가치가 있다.

## 계산을 믿을 수 있는 범위

[WooCommerce 무료 배송 설정](https://woocommerce.com/document/free-shipping/)은 기본적으로 할인 후 금액을 쓰며 체크하면 할인 전 금액을 쓴다. 11.4.1의 `includes/shipping/free-shipping/class-wc-shipping-free-shipping.php` 177–189행에서 표시 소계, 할인액과 표시 방식에 따른 할인 세액, 반올림을 거쳐 기준 이상인지 검사한다. [여러 배송 수단이 동시에 보일 수 있어](https://woocommerce.com/document/troubleshooting-core-shipping/) 실제 선택된 배송료까지 확인해야 한다.

실험은 원화 정수, 비과세 단순 상품 한 개, 빈 비회원 카트, 고정 권역, 일반 할인 쿠폰 최대 한 장에 한정한다. 단가를 U, 무쿠폰 배송료를 f, 유료 정액을 F, 무료 기준을 T로 둔다. U가 T보다 작으면 L은 −1이고 f는 F다. 이미 무료면 f는 0이고, 할인 전 기준일 때 L은 U, 할인 후 기준일 때 L은 U−T다. 할인 d가 L 이하면 무료다. 상한 D는 U까지로 제한한다.

- **적용액이 불확실할 때** 모든 정수 할인액을 허용한 하한은 무료 구간의 마지막 금액 `U−min(D,L)`과 유료 구간의 마지막 금액 `U−D+F` 중 작은 값이다. L이 음수면 첫 항을, D가 L 이하면 둘째 항을 뺀다. 각 구간 안에서 1원 더 할인할 때 총액도 1원 떨어지기 때문이다. 하한이 예산을 넘을 때만 탈락시킨다.
- **적용액이 정확히 d일 때** 쿠폰이 선택 사항이면 무쿠폰과 d 두 경우만 비교한다. 필수면 d만 쓰고 적용 실패를 제외한다. U 52,000원, T 50,000원, F 3,000원, 정액 쿠폰 4,000원이면 구간 하한은 50,000원이지만 실제 선택지는 52,000원과 51,000원이다. 2,000원만 골라 할인받을 수 없기 때문이다.
- **어느 집단에 도움이 되는가** F가 양수일 때 무쿠폰 배송료까지 아는 하한 `U−D+f`보다 구간 하한이 높아지는 조건은 `0≤L<D`이고 차이는 `min(D−L,F)`다. 추가로 제외할 수 있는 예산 B는 `U−D≤B<min(U−L,U−D+F)`다. 따라서 할인 후 기준에서 B가 T 이상이면 이 방식으로 추가 탈락하는 상품은 없다. 정액을 아는 경우나 최저가 순위의 개선은 별도다.

## 전부 확인하는 방법보다 강한 비교군

[12개 상품 설계](allowance-plan.ko.md)에서 정액 할인이 동일하고 무료 기준이 하나라는 보장이 있으면, 단가 순으로 쿠폰 적용 후 처음 무료가 되는 상품을 이진 탐색할 수 있다. 유료 최저 총액은 105,200원으로 예산 99,000원을 넘는다. 탐색 중 확인한 첫 무료 상품의 실제 카트를 그대로 쓸 수 있다.

왼쪽 0, 오른쪽 12에서 시작해 중간 인덱스를 내림한다. 무료면 오른쪽을 중간으로, 유료면 왼쪽을 중간 다음으로 옮겨 두 값이 같아지면 끝낸다. 첫 무료 인덱스가 0부터 11까지 한 번씩 나오는 설계에서 카트 수는 차례로 `4 4 4 4 4 4 3 4 4 3 4 4`로 합계 46회다. 전부 유료면 3회다. 이는 계산한 비교 비용이다. 매번 한 카트로 맞혀도 이 비교군 대비 46/12 ≈ 3.83배다. 현재 T까지 공개한 매장과는 동률이다. 상품별 무료 기준이나 쿠폰 자격이 다르면 이 탐색의 전제가 깨진다.

## 도입과 중단 기준

1. 판매자는 [Store API의 상품별 extensions](https://developer.woocommerce.com/docs/apis/store-api/extending-store-api/available-endpoints-to-extend/)에 같은 권역·시점의 값을 선택적으로 싣는다. L이 U보다 작고 음수가 아니면 T를 역산할 수 있다. 기준을 숨겨야 하는 매장에는 맞지 않는다. 무료 배송을 부여하는 쿠폰, 등급별 요금, 동적 수수료, 오래된 정책이나 할인 상한이 의심되면 이 방식의 탈락 판정을 끈다.
2. 에이전트는 목록 조회 시 예산·코드·우편번호를 로컬에 둔다. [실험 판독기](../tools/allowance.cjs)의 `include`는 관심 상품을 드러낸다. 같은 응답의 재사용도 요청별 확인값으로 막는다. 허락받은 후보에만 [독립 카트](https://developer.woocommerce.com/docs/apis/store-api/cart-tokens/)를 열어 필요한 배송지와 쿠폰을 매장에 보낸다. 코드와 토큰은 URL·로그·공개 캐시에 남기지 않는다. 화면에 알리기 직전 [최신 카트](https://developer.woocommerce.com/docs/apis/store-api/resources-endpoints/cart/)에서 상품, 재고, 할인 적용, 배송 수단, 최종 총액과 동의·기한을 확인한다. 선택 쿠폰이면 같은 상품의 무쿠폰 주문도 비교한다. 더 싼 후보가 남아 있으면 최저가라고 알리지 않는다.
3. 같은 과제에서 기한 내 정확한 최저가 표시, 임의 적격 표시, 놓친 기회, 코드·주소 전송 수, 총 요청 수와 바이트를 분리한다. 단일 상품, 무료 기준 근처와 바깥을 따로 보고, 기존 공개 조건과 동률이거나 누락이 생기면 추가 설치를 권하지 않는다.
