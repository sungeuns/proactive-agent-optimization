# 매장을 떠난 뒤 첫 할인 기회를 잡으려면

2026년 12월 27일 · [측정 전 계획](doorway-plan.ko.md) · [로컬 매장 기록](../results/measured/doorway.json) · [재검산](../optional/doorway.py) · [오프라인 실습](../pilot/doorway-start.ko.md)

**첫 제품은 WooCommerce 기본 API로 동작하는 개인 에이전트용 판독기가 적합하다.** 매장이 추가 플러그인을 설치할 이유는 두 번째로 검증한다. 판매자가 행사 목록을 직접 선별하거나, 에이전트가 공개 가격을 읽을 때 관심 상품 목록을 매장에 보내지 않아도 되는 경우다.

## 경쟁 제품과 겹치는 부분

[Adobe의 Personal Agent Optimization 발표](https://news.adobe.com/news/2026/12/adobe-unveils-new-tools)는 에이전트 방문과 과제 수행을 분석하고, 쇼핑 중인 에이전트에 동의를 받아 상품·가격·프로모션을 제공하는 기능을 설명한다. [AEM 릴리스 노트](https://experienceleague.adobe.com/en/docs/experience-manager-sites-optimizer/content/documentation/release-notes)에는 에이전트별 트래픽 집계와 사이트 준비 상태 점검도 있다. 이 두 자료에서 같은 할인과 조회 한도 아래 페이지를 닫은 뒤 기한 내 정확히 표시한 비율을 비교한 결과는 찾지 못했다.

목표가 알림은 이미 소비자가 쓰는 기능이다. [Google Shopping](https://support.google.com/googleshopping/answer/13971184?hl=en)은 지원 지역에서 상품 옵션과 목표가를 지정해 앱 알림과 이메일을 받을 수 있다. 판매자는 [Merchant Center](https://support.google.com/merchants/answer/6324460?gl=US&hl=en)에 할인 시작·종료 시각과 시간대를 명시할 수 있다. [Amazon의 Alexa for Shopping](https://www.aboutamazon.com/news/retail/amazon-rufus-ai-assistant-personalized-shopping-features)도 목표가 도달 알림을 안내한다. 이 서비스들이 Doorway 링크를 읽는다는 근거는 확인하지 못했다.

여기서 판매자에게 제공할 결과는 **사용자가 미리 요청한 상품의 쿠폰·배송료 포함 총액을 행사 중 다시 확인한 뒤, 첫 기회에 정확히 한 번 보여 준 비율**이다. 실패하면 발견, 공개 목록 누락, 품절, 카트 총액 불일치, 표시 지연 중 어디에서 놓쳤는지 구분한다.

## 로컬 매장 두 곳에서 확인한 차이

매장마다 단순 상품 12개를 지정하고 가격표가 닫힌 상태에서 첫 방문을 마쳤다. 브라우저와 프로세스를 닫은 뒤 할인 상품의 위치를 바꿔 가며 24개 정상 행사를 재생했다. 확인 기회는 두 번이고 회차마다 공개 조회 한 번과 별도 비회원 카트 한 개를 허용했다. 상품 코드와 총액 90,000원이 Chromium에서 500ms 이상 함께 보이면 성공이다.

| 첫 방문 뒤 사용할 수 있는 정보 | 3.6초 안에 표시 | 7.2초 안에 표시 | 공개 응답 본문 합계 |
| --- | ---: | ---: | ---: |
| 개별 상품 HTML | 2/24 | 4/24 | 6,800,340바이트 |
| 같은 페이지의 기본 JSON-LD | 2/24 | 4/24 | 6,800,340바이트 |
| 재방문 후 가격표 주소를 발견 | 2/24 | 24/24 | 3,408,810바이트 |
| 설명 링크만 미리 확보 | 0/24 | 24/24 | 14,160바이트 |
| Doorway에서 가격표 주소까지 확보 | 24/24 | 24/24 | 17,280바이트 |
| 기본 Store API 묶음 주소와 ID를 이미 알고 있음 | 24/24 | 24/24 | 222,384바이트 |

첫 회차에서 개별 페이지 대비 12배, 종료 전까지는 6배였다. 같은 상품 페이지의 HTML과 JSON-LD는 결과가 같았다. 첫 조회에서 **여러 상품을 함께 읽을 수 있었는지**가 중요했다. 각 경로에서 공개 조회는 48회였다. Doorway 본문은 [필요한 필드만 요청한 기본 API](../optional/woo/prices.php)의 약 1/12.9 크기였고, 두 방식 모두 카트를 24회 확인했다. 본문 합계는 최초 방문·카트·헤더·압축 비용을 제외한다. 실제 통신비, 운영체제 알림 도달률이나 사용자 행동은 측정하지 않았다.

행사 상품을 판매자 공개 목록에서 뺀 별도 4건에서는 Doorway가 0건, 기본 API가 4건을 표시했다. **기본 API를 알던 에이전트가 Doorway로 일괄 전환하면 기회를 잃을 수 있다.** 목록 제외가 감시 금지를 뜻하는 매장에서는 다른 경로로 재조회하지 않는다.

## 도입할 때의 선택 순서

1. **기본 API부터 연결한다.** [WooCommerce Store API](https://developer.woocommerce.com/docs/apis/store-api/)의 공개 상품 조회에는 API 키가 필요 없다. [Products API의 `include`](https://developer.woocommerce.com/docs/apis/store-api/resources-endpoints/products/)로 관심 상품 ID를 묶어 보낸다. 서버에 요청한 ID 목록이 전달된다는 점을 사용자에게 알린다. 개인 한도와 알림 일정은 기기에 둔다.
2. **이미 UCP를 쓰는 매장은 기존 연동을 활용한다.** [WooCommerce UCP](https://developer.woocommerce.com/docs/apis/store-api/ucp/)에서 `/.well-known/ucp`의 주소와 기능을 확인하고, 지원하면 `POST /catalog/lookup`에 ID 목록을 보낸다. 판매 가능과 즉시 재고를 구분하고 카트에서 확인한다. UCP는 위 24건의 성능 비교 대상에 포함되지 않았다.
3. **가격표 선별과 관심 목록 보호가 필요하면 Doorway를 시험한다.** 판매자가 조회 방법을 먼저 알리고, 행사 때 별도로 목록을 연다. [Prices](../woocommerce/offerwatch-prices/offerwatch-prices.php)는 매장이 고른 목록 전체를 반환하므로 기기에서 상품을 고른다. 공개 조회에 관심 상품 ID나 예산을 붙일 필요가 없다. 최초 상품 방문과 개별 카트 확인에서는 해당 상품이 매장에 드러난다. [실험 플러그인](../woocommerce/offerwatch-doorway/offerwatch-doorway.php)은 로컬 전용이다.

## 현장 시험과 중단 기준 제안

판매자와 참여자가 각각 동의한 시험 매장에서 시작한다. 사용자는 상품·배송 조건·한도·기한·알림 횟수와 허용 조회 경로를 직접 정한다. 판매자는 행사 대상과 예상 종료 시각을 기록한다. 철회하면 예약 조회와 표시를 중단한다.

동일한 행사에서 기본 API와 Doorway를 같은 주기·요청 한도로 비교한다. 참여자별로 실제 알림을 보낼 경로 하나만 무작위 배정하고, 다른 경로는 동의한 범위에서 표시 직전까지만 검산한다. 다음 행사에는 배정을 교차한다. 실제 표시는 기기의 확인 기록으로만 센다. 행사마다 기준 카트에서 한도를 충족한 사전 등록 전부를 분모로 쓰고, 발견 실패와 공개 목록 누락도 포함한다. 매장에는 상품별 집계만 제공한다.

오표시·중복·철회 후 조회가 나오면 해당 경로를 즉시 중지한다. 기본 API보다 유효 알림이 줄거나, 동률인데도 전송량 절감과 관심 목록 비공개에 대한 매장·사용자 수요가 확인되지 않으면 추가 플러그인 배포를 접는다. 이때 기본 판독기와 실패 원인 보고서는 그대로 남긴다.
