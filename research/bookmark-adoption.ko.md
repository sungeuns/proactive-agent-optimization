# 관심 상품을 저장할 때 어느 옵션까지 확인할 수 있을까

2026년 12월 27일 · [상품 URL 검증](url-woo.ko.md) · [에이전트의 응답 잘림](url-agent.ko.md) · [페이지를 떠난 뒤의 알림](doorway-adoption.ko.md) · [옵션 실험 계획](bookmark-variants-plan.ko.md)

**먼저 판매자 플러그인 없이 공개 단순 상품 한 개를 정확히 저장한다.** 사용자가 고른 침대가 퀸이라면 싱글의 할인으로는 알리지 않는다. 현재 Bookmark의 저장 범위는 단순 상품이다. 아래 옵션 절차는 별도 검증을 거쳐 지원 범위를 넓히기 위한 제안이다.

## URL에서 알 수 있는 것

상품 페이지의 `rel="https://api.w.org/"`는 [WordPress REST 색인의 위치](https://developer.wordpress.org/rest-api/using-the-rest-api/discovery/)다. 고정 주소 설정에 따라 `/wp-json/`이나 `?rest_route=/` 형태가 된다. 페이지와 같은 출처인지 확인한다. 단축 주소, 슬러그, 구매 버튼 값, JSON-LD에 나온 최저가는 각각 후보를 찾는 단서다. [기존 실험](url-woo.ko.md)에서는 같은 주소를 다른 상품에 재할당했을 때 페이지와 API가 모두 새 상품을 가리켰다. 저장한 ID와 SKU가 바뀌면 자동으로 대상을 바꾸지 않는다.

옵션 상품의 주소에는 `?attribute_pa_color=blue&attribute_size=queen`처럼 선택값이 붙을 수 있다. 로컬 WooCommerce 11.4.1의 `includes/class-wc-product-variation.php`에서 `get_permalink()`는 부모 주소에 값이 있는 속성을 인코딩해 붙인다. 속성이 비면 부모 주소만 남을 수 있다. [WooCommerce 옵션 안내](https://woocommerce.com/document/variable-product/)에 따르면 자식 SKU가 비어 있으면 부모 SKU가 표시되며 ‘모든 값’ 옵션은 정렬 순서에 따라 일치 대상이 달라질 수 있다. 부모 주소나 SKU 한 개만으로 선택 의사를 복원할 수 없는 이유다.

## 옵션 지원을 열기 전에 확인할 순서

1. 사용자가 실제 고른 속성 전체와 선택된 자식 ID를 같은 화면에서 확인한다. URL에 선택값이 있으면 대조한다. 중복 값, 충돌, 일부만 선택한 경우에는 보류한다. 추적 매개변수를 그대로 저장하지 않는다.
2. [Store API 상품 목록](https://developer.woocommerce.com/docs/apis/store-api/resources-endpoints/products/)에서 부모 ID와 상품 링크, `type=variable`, `variations`의 자식 ID·속성 조합을 확인한다. 부모의 선택지와 정확히 한 행이 대응해야 한다. 빈 값이나 겹치는 조합은 자동 등록 대상에서 뺀다.
3. 같은 API에서 아래 두 요청처럼 부모와 자식을 따로 읽는다. 예시에서 41은 부모, 58은 사용자가 고른 옵션이다. 일반 목록은 기본적으로 옵션 상품을 제외한다. `include`만 지정한 빈 결과로 품절을 판단하면 안 된다.

```text
GET wc/store/v1/products?include=41&_fields=id,sku,type,permalink,variations
GET wc/store/v1/products?type=variation&parent=41&include=58&_fields=id,parent,type,sku,permalink,prices,is_purchasable,is_in_stock,is_on_backorder
```

4. 자식 응답의 `parent`, `id`, `type`, SKU와 옵션 주소를 원래 선택에 대조한다. 11.4.1의 `src/StoreApi/Schemas/V1/ProductSchema.php`에서 부모의 `variations`는 보이는 자식과 속성의 대응표다. 자식의 `variation`은 표시용 문구다. 자식 SKU가 비거나 부모와 같으면 보류한다. 같은 SKU를 다른 자식으로 옮기거나 기존 ID의 속성을 바꿔도 원래 조합이 유지되는지 재확인한다.
5. 품절·이월 주문·구매 불가를 제외하고 허락받은 범위에서 해당 자식 한 개의 카트 총액을 확인한다. [WooCommerce UCP](https://developer.woocommerce.com/docs/apis/store-api/ucp/)도 옵션 상품을 카트에 담을 때 자식 ID를 사용한다. 주소 저장과 카트 확인, 알림, 구매 권한은 각각 분리한다.

## 세 가지 배포 경로

| 경로 | 첫 도입 대상과 동작 | 개인정보와 중단 조건 |
| --- | --- | --- |
| 개인 에이전트 연결 | 사용자가 넘긴 상품 주소나 승인한 JSON을 읽고 기존 Store API로 재확인한다. [필드 선택](https://developer.wordpress.org/rest-api/using-the-rest-api/global-parameters/)과 작은 묶음으로 시작한다. | 조회한 ID는 서버에 전달된다. 예산을 가격 필터에 넣지 않고, 응답이 잘리거나 일부 ID가 누락되면 보류한다. |
| 브라우저에서 직접 저장 | 사용자가 상품 페이지에서 확장을 열어 출처·ID·SKU를 확인한 뒤 파일로 저장한다. [Chrome의 activeTab](https://developer.chrome.com/docs/extensions/develop/concepts/activeTab)과 [scripting](https://developer.chrome.com/docs/extensions/reference/api/scripting)을 이용한다. | 로컬 시험 전용이다. 로그인 정보·본문·열람 기록을 파일에 담지 않는다. 검토 중 문서나 대상이 바뀌면 다시 시작한다. |
| 판매자 선택 목록 | 매장이 상품 선별을 원할 때 [Doorway](doorway-adoption.ko.md) 가격표를 검토한다. 공개 목록에서 에이전트가 기기 안의 관심 상품을 고른다. | 현재 단순 상품 전용이다. 목록에 없는 상품이나 자식 옵션까지 허용됐다고 추론하지 않는다. |

**채택 기준**은 저장 요청 전체에서 정확히 일치한 비율, 잘못 연결한 수, 보류한 사유, 처음 저장할 때와 재확인할 때의 요청 수다. 이후에는 실제로 한도에 든 등록 중 행사 종료 전 정확히 한 번 표시된 비율을 따로 잰다. 저장 실패도 해당 분모에 남긴다. 옵션 오연결이나 철회 뒤 조회가 한 건이라도 확인되면 그 경로를 멈춘다. 기존 API와 비교해 정확도·요청 비용·관심 목록 노출이 모두 개선되지 않으면 판매자 설치를 권하지 않는다.

## 이번 실험으로 바뀐 우선순위

[Adobe 발표](https://news.adobe.com/news/2026/12/adobe-unveils-new-tools)와 [AEM 릴리스 노트](https://experienceleague.adobe.com/en/docs/experience-manager-sites-optimizer/content/documentation/release-notes)에서 에이전트 방문 분석, 작업 완료 지원과 동의에 따른 프로모션 전달을 확인했다. [Google의 가격 추적](https://support.google.com/googleshopping/answer/13971184?hl=en)도 일부 국가에서 옵션과 목표가를 지정할 수 있다. 이들 자료로 구매자가 떠난 뒤의 옵션 일치, 배송 포함 가격, 철회, 기한 내 실제 화면 표시를 같은 분모로 비교한 수치는 확인할 수 없었다. 상대 제품의 성능이나 미지원 여부는 단정하지 않는다.

1. **에이전트 개발자**에게는 단순 상품 하나로 시작하는 [설치 없는 예제](../pilot/bookmark-start.ko.md)를 먼저 제공한다. 실제 [확장 실험](bookmark-popup.ko.md)에서 얻은 항목을 [브라우저 종료 뒤 다시 읽었다](bookmark-follow.ko.md). 추가 인증과 임의 수집 없이 저장할 수 있는 범위를 먼저 확인한다.
2. **판매자**는 대표 SKU·옵션 교체·수량·무료 배송 경계를 실패 사유별로 확인한다. [기본 API와의 동률](bookmark.ko.md) 때문에 단순히 묶어서 읽는 기능을 설치 이유로 삼기 어렵다. 우선 배송 조건 변경만 알리는 신호를 기존 목록과 조합해 비교한다. 개인의 기준가를 매장에 넘기지 않고도 카트를 줄이는 것이 목표다.
3. **독립 매장과의 검증 설계**에서는 반복 노출을 막기 위해 같은 저장 요청을 여러 방법으로 내부 계산하고 사용자에게 허용된 한 경로만 표시한다. 분모는 저장 시도 중 대상이 실제로 행사 조건을 충족한 건수다. 저장 실패도 그 분모에 남긴다. 기존 API·매번 총액 확인·판매자의 추가 변경 신호를 동등한 비용 한도에서 비교한다. 오표시와 철회 위반을 별도로 공개하고, 유효 표시당 총비용이 기본 API의 10분의 1 이하인지 검증한다. 이 기준은 향후 목표이며 매장 제휴나 도입률을 달성했다는 뜻이 아니다.
