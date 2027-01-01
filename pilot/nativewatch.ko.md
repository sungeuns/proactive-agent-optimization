# WooCommerce 상품 변경으로 새 할인 확인하기

Linux와 Python 3.12 이상에서 파일을 받은 폴더를 열어 실행합니다. 별도 계정이나 인터넷이 필요 없습니다.

    python3 -I -B OfferWatch-Native.zip demo

시계와 매장 응답을 고정한 실습입니다. 새 할인을 두 번 알려도 같은 가격을 반복 조회하지 않습니다. 출력에서 첫 정상가 확인 뒤 reads가 1이고, 새 소식을 반영한 뒤 next가 처음보다 앞서야 합니다. 실제 상품 가격과 카트를 모사한 확인 뒤 reads는 2, spent는 1, alerts에는 배송비 포함 100,000원이 한 번 들어갑니다. 다음 확인과 중지 후에는 비어 있습니다. 데스크톱 알림이나 주문은 발생하지 않습니다.

## 판매자와 에이전트를 나누는 방법

이 실험은 상점과 감시 폴더를 모두 통제하는 단일 운영자의 격리 호스트에서만 사용합니다. 실제 사용자, 외부 주소로의 전송, 실제 비밀 키는 사용하지 마세요. 원격 수신 서비스나 사용자 기기 자동 실행 기능은 포함하지 않습니다.

- 매장은 단일 사이트 WooCommerce의 기본 product.updated를 사용합니다. 웹훅에 상품의 민감한 필드가 포함될 수 있어 원문은 관리자 전용 프로세스에서 끝냅니다. 이 실습은 수신을 HTTP 호출 직전 차단한 환경에서 처리합니다. WordPress의 웹훅 등록과 전송 작업 자체는 실제 코드를 실행합니다.
- 상품 저장 알림을 다루는 tools/nativewatch.py의 receive 함수에는 원래 본문 바이트와 전용 키, 서명과 출처, 주제, 미리 승인한 HTTPS 매장·상품 번호·SKU, 현재 Unix 밀리초를 줍니다. 키와 승인 목록은 요청 바깥에서 가져옵니다. 별도 매장과 주제에 같은 키를 사용하지 마세요. 서명이 본문에만 걸립니다. 헤더와 도착 시각은 진위를 보장하지 않습니다.
- 매장과 에이전트가 모두 일정을 허용한 경우에만 disclose=True와 --schedule을 사용합니다. 미래 할인은 시작 시각만 알려줍니다. 시작한 할인은 단가와 기간을 알려줍니다. 실험은 공개·재고 있음·예약 주문 없음·원화 정수인 단순상품 하나, 30일 이내 기간과 명시된 시작 및 종료, 고정 배송비, 비과세·쿠폰 없음, 한국 비회원 1개 조건입니다. 통화와 상점 공개 설정, 비밀번호가 없는 상품인지 운영자가 별도로 검증합니다. 공개 권한이 취소되면 감시도 중지합니다.
- 현재 할인 증거를 카트에서 얻기 위해 ZIP의 offerwatch-agenda 폴더를 테스트 매장 wp-content/plugins 아래에 설치하고 wp-config.php에 define('OFFERWATCH_AGENDA', [11]); 을 둡니다. local 환경 전용입니다. 같은 이름의 다른 플러그인과 중복 설치하지 않습니다. Google 계정이나 Google for WooCommerce는 필요 없습니다.

## 호스트 연결

사용자가 한 상품의 새 할인 알림 1회, 상품 조회 2회, 비회원 카트 1회, 일정 변경 최대 4회를 허용한 경우의 예시입니다. grant.json의 until을 현재 시각부터 30일 이내의 Unix 초로 설정합니다. until까지 cadence보다 최소 4초 더 남아 있어야 합니다. 초기 상품이 할인 중이면 기존 할인을 새 할인으로 알리지 않습니다.

    {"origin":"https://offerwatch.invalid","item":[11,"LEAD-B",100000],"shipping":2500,"budget":1,"reads":2,"interval":1,"cadence":3600,"until":1956619000}

    python3 -I -B OfferWatch-Native.zip begin watch --guest-cart --recheck --updates --moves 4 --schedule < grant.json
    python3 -I -B OfferWatch-Native.zip tick watch
    python3 -I -B OfferWatch-Native.zip notice watch < filtered.json
    python3 -I -B OfferWatch-Native.zip pending watch
    python3 -I -B OfferWatch-Native.zip tick watch
    python3 -I -B OfferWatch-Native.zip stop watch

예시의 .invalid 주소는 설명용으로 인터넷에서 열리지 않습니다. 일반 tick에는 직접 통제하는 테스트용 HTTPS 주소와 인증서가 필요합니다. 격리 매장 실행기는 tick watch --lab 공개포트 공개CA파일 카트포트 카트CA파일 형식으로 .invalid 매장의 가상 경로를 루프백 포트에 연결합니다. 별도 서버가 없다면 demo 또는 fixture만 사용하세요.

호스트가 tick을 처음 한 번 실행하고, 신뢰한 같은 호스트의 receive 반환값만 filtered.json으로 전달합니다. notice는 일정만 바꿉니다. 호스트가 next에 맞춰 다시 tick을 실행합니다. next는 Unix 밀리초입니다. next가 null이면 종료합니다. 외부 입력을 명령으로 실행하지 마세요. 개인 상한과 사용자 허용은 매장에 보내지 않습니다. 표시 직전 동의와 hide_by를 재확인하고 기한 내 닫습니다. stop은 감시를 철회하며 화면 정리는 호스트가 맡습니다. 이미 끝난 행사, 신호 누락, 날짜 없는 할인, 같은 초 안의 서로 다른 정정, 마지막 검사 뒤 취소를 놓칠 수 있습니다. 최초 조회와 같은 초의 변경과 발행 기준이 되는 상품 수정 시각이 60초 이상 지난 웹훅은 보류합니다. 서버 시계 차이와 백그라운드 작업 지연도 확인하세요.

독립 호스트 시험용 fixture 명령은 생성 전인 별도 임시 폴더 경로에 begin, notice, tick, stop 단계만 받습니다. 시험 시계와 응답을 사용하며 이 폴더는 실제 감시 명령과 호환되지 않습니다.
