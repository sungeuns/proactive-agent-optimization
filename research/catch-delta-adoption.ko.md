# 이미 변경분을 받는 매장이 OfferWatch를 도입할 이유

2026년 12월 29일 · [기존 기획표 연결](catch-origin.ko.md) · [국내 매장 도입 연구](catch-origin-adoption.ko.md) · [공개 파일 구독](catch-origin-mcp.ko.md)

**첫 고객 후보는 여러 상품을 함께 할인하고, 이미 판매 채널에 상품 변경을 보내는 매장이다.** 기존 연동에서 공개할 수 있는 행사만 골라 여러 비서가 같은 파일을 읽게 한다. 판매자에게는 기존 행사 등록 뒤 추가로 몇 번 확인해야 하는지, 비서에는 연결을 잃은 사이에 생겨 아직 유효한 할인을 얼마나 되찾는지 묻는다. 아래는 공식 문서를 대조한 도입 설계다. 운영 계정이나 경쟁 제품을 직접 시험하지 않았다.

[Adobe의 12월 발표](https://news.adobe.com/news/2026/12/adobe-unveils-new-tools)는 매장과 사용자 동의를 거쳐 쇼핑 중인 개인 비서에게 상품과 가격·판촉을 제공하는 기능을 소개한다. [AEM 릴리스 노트](https://experienceleague.adobe.com/en/docs/experience-manager-sites-optimizer/content/documentation/release-notes)는 일부 에이전트의 규약 파일 확인도 트래픽과 성공률 집계에 들어갈 수 있다고 설명한다. **방문 기록과 사용자 기기의 표시 기록은 따로 잰다.** 두 자료에서는 관심 등록 뒤 연결이 끊긴 경우까지 포함한 마감 전 기기 표시율을 찾지 못했다.

## 기존 동기화가 이미 해결한 부분

| 실제 연동 지점 | 확인한 기능 | 도입자가 실수하기 쉬운 조건 |
| --- | --- | --- |
| [Square 카탈로그 동기화](https://developer.squareup.com/docs/catalog-api/sync-with-external-system) | 일괄 갱신 요청 하나로 최대 1만 객체를 다뤄도 통지 한 건이면 된다. 요청 시각 이후의 변경만 조회할 수 있다. | [관리자 파일 가져오기](https://developer.squareup.com/docs/catalog-api/webhooks)에서는 항목마다 통지될 수 있다. 같은 상품 수라도 등록 경로가 다르면 알림 폭주나 절감 배수가 달라진다. |
| [Square SearchCatalogObjects](https://developer.squareup.com/reference/square/catalog-api/search-catalog-objects) | 시작 시각과 같은 변경은 제외한다. 삭제 항목은 기본적으로 제외하며 명시적으로 포함할 수 있다. | 막 받은 이벤트 시각을 시작점으로 쓰면 그 이벤트의 변경을 건너뛴다. 이전에 완료한 기준에서 시작하고 삭제를 포함한다. 요청한 개수보다 적게 받아도 응답의 다음 페이지 커서가 사라질 때까지 읽는다. |
| [commercetools 할인 가격 메시지](https://docs.commercetools.com/api/projects/messages/product-catalog-messages) | `ProductPriceDiscountsSet`은 한 상품에 연결된 가격 변경을 묶는다. 옵션과 SKU, 가격 식별자, 할인 가격과 게시 전 자료에만 적용됐는지를 제공한다. | 게시 전 변경만으로 카드를 만들지 않는다. [가격 할인 규칙](https://docs.commercetools.com/api/projects/productDiscounts)은 우선순위가 있고 적용·해제 결과가 시각 경계에 즉시 반영되지 않을 수 있다. |
| [commercetools 구독](https://docs.commercetools.com/api/projects/subscriptions) | 메시지 순번은 자원별로 증가한다. 메시지 종류를 선택할 수 있다. 별도 변경 통지의 삭제는 바로 전 변경과 같은 버전을 쓴다. 순서와 도착 시각은 보장되지 않는다. | 특정 종류만 구독하면 순번 공백만으로 유실을 단정할 수 없다. 변경 통지는 자원 ID와 버전에 종류를 더해 중복을 구별한다. 같은 버전의 삭제를 무시하면 종료한 상품을 계속 보여 줄 수 있다. |

예를 들어 이전에 완료한 판이 10시이고 10시 1분에 100개 상품을 한꺼번에 바꿨다고 하자. 10시 1분 통지를 받아 10시 1분 **이후**를 조회하면 그 100개가 모두 빠질 수 있다. 반대로 10시부터 읽다가 1쪽만 반영하고 기준을 앞으로 옮기면 뒤쪽 삭제를 놓칠 수 있다. 판매자 쪽에서 마지막 쪽까지 검산한 다음 공개판과 복구 기준을 함께 저장한다. 중단·불일치 때에는 불완전한 파일로 이전 게시물을 덮지 않는다.

## 저장 시각만으로는 알 수 없는 것

- [Square의 반복 시간 할인](https://developer.squareup.com/docs/catalog-api/cookbook/auto-apply-discounts/timeframe-discounts)은 시간표와 상품 묶음, 할인을 한 규칙에 연결한다. 상품 하나를 편집하지 않고도 다음 적용 시각이 온다. 시각마다 상품 변경 통지가 온다는 보장은 확인하지 못했다. 상품만 구독하고 규칙과 적용 대상을 빼먹는 조건, 규칙을 읽고 경계에서 다시 검산하는 조건을 비교한다.
- [Square 웹훅](https://developer.squareup.com/docs/webhooks/overview)은 순서가 뒤바뀔 수 있고 실패한 통지를 최대 24시간 재시도한다. [Events API](https://developer.squareup.com/docs/events-api/overview)는 이전 28일 안에 발생한 이벤트를 검색할 수 있으나 당시 권한이 있어야 하며 앱 운영자 측 인증이 필요하다. [과거 버전 일괄 조회](https://developer.squareup.com/reference/square/catalog-api/batch-retrieve-catalog-objects)는 알고 있는 객체와 버전을 대조할 수 있는 베타 기능이다. 카탈로그 통지만으로 어떤 가격과 재고가 그 시점에 사용자에게 적용됐는지 알 수 없다.
- 판매자 동기화와 사용자의 관심 등록을 분리한다. Square의 [권한표](https://developer.squareup.com/docs/oauth-api/square-permissions)에서 카탈로그 검색은 `ITEMS_READ`다. [판매자 권한 철회](https://developer.squareup.com/docs/oauth-api/overview)를 확인하면 해당 자료의 갱신과 새 표시를 중단한다. 사용자 취소는 기기에서 즉시 적용하고 재접속에도 유지한다. 매장 인증 정보와 운영 이력은 공개 파일에 넣지 않는다. 예산과 관심 목록도 구독 요청에 넣지 않는다. 접속 시각은 서버에 남을 수 있다.
- [Square의 지역 안내](https://developer.squareup.com/docs/international-development)에서 한국은 결제 지원·샌드박스 지역 목록에 들어 있지 않다. 국내 첫 시험에는 카페24 형식의 읽기 전용 자료와 매장의 독립 검산 기록을 쓴다. Square는 해외 연동의 비교 기준이다.

## 도입을 결정할 독립 비교

1. **기존 시스템에 유리한 기준을 둔다.** 같은 상품·기획·관측 시각·허용 요청 횟수로 기존 채널의 변경 조회와 복구 기능, 조건부 요청과 압축 전체판, 공개 증분과 전체 복구를 짝지어 재생한다. 기존 연동이 이미 한 번의 통지와 변경 조회로 충분하면 그 경로를 유지한다. 마지막 한 상품만 남기는 조건은 유실 진단에만 쓴다.
2. **원천과 전송 실패를 나눈다.** 동일 시각 일괄 변경, 페이지 중단, 같은 버전 삭제와 늦은 이전 수정, 게시 전 가격, 상품 편집 없는 예약 시작, 행사 중단, 중간에 끝난 행사, 매장 권한 철회와 사용자 취소를 시험한다. 공유 호스트 1개와 개별 비서가 각각 읽는 조건을 나눈다. 호스트가 모든 상품을 모아 읽을 수 없으면 관심 조건이 외부로 드러나는지도 별도로 점검한다.
3. **정답은 기획 담당자와 독립 검산자가 남긴다.** 무엇이 새 행사인지 기획 기록으로 확인하고 공개판을 만들지 않은 검산자가 같은 지점·채널·옵션의 총액과 재고를 대조한다. 해외 시험에서는 [가격 규칙 자동 적용](https://developer.squareup.com/docs/orders-api/apply-taxes-and-discounts/auto-apply-discounts)과 [주문 없이 금액을 계산하는 베타 기능](https://developer.squareup.com/reference/square/orders-api/calculate-order)을 후보로 먼저 검증한다. 향후 기기 시험은 동의한 사용자에게 한 조건만 표시하고 나머지는 무발송으로 재생한다.
4. **채택 여부를 따로 판단한다.** 주요 지표는 적격 관심·상품·회차 중 종료 전에 기기에서 정확히 한 번 보인 비율이다. 보류·누락도 분모에 둔다. 같은 행사 100개 상품을 독립 사례로 계산하지 않는다. 신규 매장 연결과 예외 처리 시간, 전체 복구 횟수, 첫 등록과 재시도를 포함한 실제 전송량, 취소 반영 지연도 함께 기록한다. 기존 방식보다 복구가 느리거나 중복이 늘면 증분 기본 적용을 보류한다. 취소 후 표시나 다른 지점의 가격 노출은 한 건이어도 중단한다. 압축 본문 10배 차이와 유효 알림률 10배 차이는 각각 입증해야 한다.
