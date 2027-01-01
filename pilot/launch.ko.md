# Google 상품 파일에서 알림 실습까지

**먼저 인터넷 없이 시험하세요.** docs/launch.ko.html을 열고 ‘예시 5건 검사’를 누릅니다. 에이전트 항목의 ZIP은 Linux와 Python 3.12 이상에서 실행합니다.

    python3 -I -B OfferWatch-Launch.zip demo

세 실험에서 같은 상품을 두 번 읽습니다. 10분 뒤부터 5분 동안 할인하는 예시입니다. 한 시간 뒤에 재조회하면 놓칩니다. HTML이나 JSON으로 다음 시각을 알면 601초에 배송비를 포함한 10만 원을 모의 카트에서 확인합니다. 한 번 더 실행해도 알림은 늘지 않습니다. 실제 화면을 띄우거나 주문하지 않습니다.

## 내가 보유한 파일로 진단하기

UTF-8 CSV, TSV 또는 JSON 파일 한 장을 선택합니다. 각 4 MiB, 2,000건까지입니다. 브라우저 안에서만 읽습니다. 고객 정보, 관리자 키, 쿠키는 넣지 마세요. 이 페이지를 신뢰할 수 있는 로컬 환경에서 열고 끝내면 초기화합니다.

- 표는 id와 sale_price_effective_date가 필요합니다. 한 셀에 시간대를 명시한 시작과 끝을 슬래시로 구분합니다. 예를 들어 2032-01-02T10:02:17+09:00/2032-01-02T12:04:59+09:00입니다. 날짜만 있는 경우, 이미 시작한 경우와 30일을 넘긴 시작은 보류합니다.
- JSON은 단일 Merchant ProductInput 또는 products 배열을 담은 객체입니다. 페이지 토큰이 있으면 중단합니다. 전체 매장에서 선택한 범위의 완전성은 파일 자체로 확인할 수 없습니다. 임의 페이지를 완전한 내보내기로 취급하지 마세요.
- 내보낼 때는 같은 시점과 언어·피드 라벨의 상품만 사용합니다. 표에는 link, price, sale_price, availability, feed_label, content_language도 있어야 합니다. 공개 유예와 GTIN이 있다면 disclosure_date와 gtin을 보존합니다. 금액은 97500 KRW처럼 원 단위이며 재고 값은 in_stock 또는 in stock입니다. JSON은 productAttributes의 link, price, salePrice, salePriceEffectiveDate, availability와 해당되는 disclosureDate, gtins를 사용합니다. 통화는 KRW입니다.
- 두 번째 입력은 이미 관리 권한이 있는 사람이 별도로 보유한 WooCommerce 관리자용 REST v3 products 응답 배열입니다. 필요한 필드만 남깁니다.

      id,permalink,sku,type,status,parent_id,catalog_visibility,regular_price,sale_price,date_on_sale_from_gmt,date_on_sale_to_gmt,stock_status,global_unique_id

사이트 주소는 경로 없는 소문자 HTTPS 주소입니다. 지역 시각 대신 GMT 필드의 초까지 일치해야 합니다. 기본 Google for WooCommerce 변환 규칙인 gla_와 상품 번호를 결합한 ID, 동일한 링크, 공개 단순상품, 유일한 SKU, 정상가와 더 낮은 할인가, 재고와 시작·종료가 필요합니다. GTIN이 있으면 양쪽의 단일 값이 일치하고 8·12·13·14자리 검증 숫자가 맞아야 합니다. 변형·주문 후 입고·변환 필터·회원가·세금 변경·다른 통화는 이 실험 범위에서 제외합니다.

양쪽이 같은 오류를 가진 경우와 다른 상품으로 ID와 링크가 동시에 바뀐 경우는 탐지하지 못할 수 있습니다. **변환 규칙, 공개 권한, 해당 상품 번호와 SKU, 로그아웃 상태에서 비밀번호 없이 공개되는지를 직접 확인하세요.** 관리자 필드만으로 비밀번호 보호를 배제할 수 없습니다. 표시된 전체 일정을 공개할 수 있을 때만 로컬 파일을 저장합니다. 한 건이라도 공개할 수 없다면 입력 범위를 줄여 새로 검사하세요. 업로드 기능은 없습니다. 이 파일은 매장 주소와 작성 시각, 확인할 시각, 번호, SKU를 포함합니다. 시작 시각도 영업 정보입니다.

## 에이전트에서 파일만 확인하기

사용자 본인이 독립적으로 허용한 매장, 상품, 상한과 기간으로 grant.json을 작성합니다. 예시는 가상의 상품입니다. until은 현재부터 30일 이내의 유효한 Unix 초로 바꿉니다. 판매자가 전달한 파일에서 권한을 만들지 않습니다.

    {"origin":"https://offerwatch.invalid","item":[11,"LEAD-B",100000],"shipping":2500,"budget":1,"reads":2,"interval":1,"cadence":3600,"until":1956619000}

    python3 -I -B OfferWatch-Launch.zip plan --schedule starts.json < grant.json

plan은 네트워크에 접속하지 않습니다. starts.html도 지원합니다. 두 파일 모두 직접 확인한 원본만 사용합니다. 파일에 서명과 자동 갱신은 없습니다. 15분 이내에 새로 만든 파일을 처음 조회할 때만 전달합니다. start가 null이면 예약할 적합한 시각이 없습니다. 상품, 주소나 데이터에 오류가 있으면 종료 코드 2입니다. 보류 후 재검토하세요.

## 선택 실습용 임시 매장

사용자가 새 할인에 대한 한 번의 알림, 재조회, 한국 04524로 시험 배송지를 입력하는 비회원 카트 한 건을 각각 허용했을 때만 진행합니다. 등록된 호스트가 요청을 실행합니다. 실서비스와 고객용 계정은 사용하지 않습니다.

1. local 환경인 단일 WordPress와 WooCommerce 시험 매장에 단순상품 11번, SKU LEAD-B를 만듭니다. 정상가 111,000원, 할인가 97,500원, 고정 배송 2,500원, 세금과 쿠폰이 없는 한국 원화 한 개 조건을 사용합니다. 기존 WooCommerce 작업이 제때 실행되어야 합니다.
2. ZIP의 offerwatch-agenda 폴더를 wp-content/plugins에 복사하고 wp-config.php에 아래 설정을 넣어 해당 상품만 선택한 다음 활성화합니다. 원래 Agenda 플러그인과 동시에 설치하지 않습니다. 이 버전은 카트에 현재 할인 증거만 더하며 공개 상품에 미래 일정을 추가하지 않습니다.

       define('OFFERWATCH_AGENDA', [11]);

3. 개인 기기의 빈 폴더 이름과 위에서 검토한 파일로 실행합니다. 사용자가 등록한 실제 시험 호스트로만 연결해야 합니다. 예시 도메인은 외부 접속용 주소가 아닙니다.

       python3 -I -B OfferWatch-Launch.zip begin watch --guest-cart --recheck < grant.json
       python3 -I -B OfferWatch-Launch.zip tick watch --schedule starts.json
       python3 -I -B OfferWatch-Launch.zip pending watch
       python3 -I -B OfferWatch-Launch.zip tick watch
       python3 -I -B OfferWatch-Launch.zip stop watch

4. pending의 next는 다음 호출의 Unix 밀리초입니다. 기기의 기존 타이머가 그 시각에 두 번째 tick을 호출합니다. 시작 시각만으로 표시할 수 없습니다. 공개 재조회, 직전 정상가 관측, 현재 카트에서 확정된 재고·금액·기간과 사용자 요청이 모두 필요합니다. 일회성 알림을 전달하기 전에 기기에서도 만료·철회를 확인합니다. 응답의 alerts에 든 hide_by까지 기기에서 지우고, stop은 타이머를 취소하고 현재 표시도 닫는 동작과 연결합니다. 임시 폴더와 다운로드는 기기에 남으므로 직접 관리합니다.

화면 소유자와 예약 실행기는 이 CLI가 설치하지 않습니다. 요청 후 일정이 변경되면 이미 예약한 시각은 자동으로 갱신되지 않습니다. 누락이나 품절, 마지막 확인 직후의 가격 변경 가능성이 남아 있습니다.

## 일정이 정정될 때 남은 조회를 한 번 옮기기

사용자가 시각 변경까지 미리 허용한 경우에만 begin에 `--one-change`를 추가합니다. 첫 tick에서 정상가를 확인하고, 남은 조회가 한 번이며 아직 카트를 쓰지 않은 경우에만 가능합니다. 호스트가 독립적으로 확인한 같은 매장의 새 파일로 이전 예약이 되기 전에 실행합니다.

    python3 -I -B OfferWatch-Launch.zip revise watch --schedule corrected.json
    python3 -I -B OfferWatch-Launch.zip pending watch

HTML 일정도 받습니다. 이전 조회 완료 이후 초 단위로 새로 작성한 파일이어야 합니다. 매장·번호·SKU가 동일하고 요청 기간과 최소 간격이 허용할 때만 바꿉니다. 기존 타이머를 취소하고 새 next로 바꾸는 일은 호스트가 합니다. 파일로 사용자 권한이나 조회 수, 카트 한도를 늘릴 수 없습니다. 누락된 상품만으로 취소를 추정하지 않습니다. 정정이 늦거나 전달되지 않으면 원래 시각을 유지합니다.
