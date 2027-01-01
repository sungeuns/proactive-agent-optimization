# 저녁에 확인하되 일찍 끝나는 할인만 앞당기기

“14초 뒤 한 번 확인해 줘. 그때 마감까지 8초가 안 남을 경우만 앞당겨도 돼. 7초 전에는 안 돼.” 시간 단위를 줄인 연습이다. 실제 시각·시간대와 구매 여유, 앞당김 여부는 사용자가 결정한다.

    python3 -I -B OfferWatch-Evening.zip demo

Linux와 Python 3.12 이상이 필요하다. 위 명령은 매장에 연결하지 않는다. 같은 행사의 마감이 24초에서 16초로 줄었다가 24초로 돌아오면 확인 시각은 14초 → 8초 → 14초가 된다. 8초에는 카트를 열지 않고 14초에 배송 포함 100,000원을 확인한다.

## 로컬 매장

- 단일 사이트 WooCommerce 시험용이다. 로컬 환경, 루트 경로에 설치한 HTTPS 호스트, 로그인 없는 단순 공개 상품, SKU LEAD-B와 상품 번호 11, 원화 정수, 수량 1, 한국 04524, 배송 2,500원, 세금·쿠폰·회원 조건 없는 예를 사용했다. 매장과 기기의 시각을 맞춘다.
- ZIP 안 offerwatch-window, offerwatch-sprint, offerwatch-evening 폴더를 wp-content/plugins에 복사한다. 선택한 상품만 wp-config.php에 아래처럼 설정하고 WooCommerce, Window, Sprint, Evening을 순서대로 활성화한다. Window는 상품에 행사 식별자를 저장한다. Sprint는 식별값을 넣어 다시 조회한 카트에서 배송료 재계산을 확인한다.

      define('OFFERWATCH_WINDOW', [11 => 'lead-b']);
      define('OFFERWATCH_EVENING', [11]);

- WooCommerce의 Action 웹훅에 wc_offerwatch_evening을 쓴다. 상품 관리자가 정상가에서 즉시 시작하는 할인으로 바꾸고 시작과 종료를 함께 저장해야 한다. 이후 같은 상품·가격·시작과 같은 행사에서 종료만 바꾼 저장도 받는다. 관리자 화면의 날짜 단위와 API에서 초 단위로 입력하는 경우를 구분한다. 미래 예약 자동 실행, 품절·취소·새 회차 대체 공지는 제공하지 않는다.
- 기존 인증된 HTTPS 수신기를 가진 신뢰된 로컬 호스트가 있어야 한다. 외부 수신 서버나 발송 서비스는 포함하지 않는다. 매장 전용 호스트 경로와 별도 비밀값을 사용한다. 다음 예시의 주소를 교체하고 소유자만 접근하는 새 디렉터리에 파일을 만든다. secret 값 자체를 해당 웹훅의 Secret에 별도로 안전하게 설정한다. 일반 고객 기기에 비밀값을 전달하지 않는다.

      umask 077
      python3 -c 'import json,secrets; json.dump(dict(origin="https://shop.example",secret=secrets.token_hex(32)),open("store.json","x"))'

## 단일 상품 감시

별도 승인한 사용자의 가격 한도와 조회 시각만 등록한다. 한 감시에 등록 이후 수신한 새 행사 하나와 알림 한 번이다. 시작 전 할인이나 기기가 놓친 과거 행사를 추론하지 않는다. 예시는 등록 한 시간 뒤를 선호하며 종료까지 10분을 남기고 확인을 시작하려 한다. 일찍 확인할 수 있는 첫 시각은 10분 뒤다. 선호 시간 이후에도 개인 허용 기한 until을 넘겨 표시하지 않는다. 모두 Unix 초이고 30일 이내다.

    now=$(date +%s)
    printf '{"origin":"https://shop.example","item":[11,"LEAD-B",100000],"shipping":2500,"earliest":%s,"prefer":%s,"lead":600,"until":%s}\n' "$((now + 600))" "$((now + 3600))" "$((now + 7200))" | python3 -I -B OfferWatch-Evening.zip begin watch --store-key store.json --guest-cart

기본은 선호 시각에만 확인한다. 일찍 확인해도 된다는 동의를 직접 받은 경우에만 begin에 --allow-early를 추가한다. 마감에서 lead를 뺀 시각을 earliest와 prefer 사이로 제한한다. 기기나 신호가 늦으면 허용 기한 안에 남은 확인을 실행한다. lead는 조회를 시작하려는 여유이며 사용자에게 그만큼 남는다는 보장은 없다. --extension-retry까지 허용하면 같은 행사 마감이 실제로 연장된 것을 카트에서 처음 확인하고 예정 시각이 아직 남은 경우에만 카트 한 번을 더 쓸 수 있다.

## 수신과 표시

신뢰된 호스트가 원본 UTF-8 본문을 body 문자열, 하나의 X-WC-Webhook-Signature 값을 signature 문자열로 담은 JSON을 전달한다. 원문을 파싱해 다시 만들면 서명이 맞지 않는다. 중복 헤더, 시험 연결과 잘못된 매장 경로를 분리하고 수신 용량과 호출 빈도를 제한한다. 호스트가 받은 원문을 보관할 필요가 없으면 직접 표준 입력으로 보낸다. 키 파일은 소유자 권한 0600으로 보관한다.

    python3 -I -B OfferWatch-Evening.zip receive watch --store-key store.json < packet.json
    python3 -I -B OfferWatch-Evening.zip pending watch
    python3 -I -B OfferWatch-Evening.zip run watch

- 새 감시를 등록해도 웹훅을 자동 생성하지 않는다. 첫 신호를 수용한 뒤 run을 실행하거나 호스트가 next에 맞춰 tick을 호출한다. run은 대기 중 최대 0.25초 간격으로 로컬 일정을 확인한다. 기기 재시작 뒤에도 같은 경로로 재개한다. next, checked, expires, hide_by는 밀리초다. 이후 수정 신호도 별도 프로세스에서 receive로 전달한다. 비밀값·매장·상품·회차·최초 시작·기존 종료와 순서가 맞아야 한다. 수신 나이는 60초 미만이다. 변경 누락이나 같은 초에 여러 차례 저장하면 놓칠 수 있다.
- 카트는 매번 비어 있는 새 비회원 세션으로 최대 네 요청을 한다. 지출 횟수는 첫 요청 전에 차감한다. 새 세션의 단가, 수량, 배송료, 최종 금액과 실제 회차·기한을 다시 확인한다. 연장으로 인해 너무 이른 확인이면 금액이 맞아도 보류한다. 장애 후 같은 횟수를 자동 복구하지 않는다. 주문을 생성하지 않는다.
- 화면은 호스트 소유다. tools/cutoff_screen.py의 Owner를 감시마다 하나씩 두고 모든 receive와 tick 또는 run의 결정을 순서대로 deliver에 준다. 독립적으로 poll을 호출한다. 한 번 표시한 알림은 연장만으로 되살리지 않는다. 더 이른 종료 신호로 기존 표시 기한이 무효가 되면 hide 지시를 보낸다. 사용자 철회나 오류가 있으면 호스트가 즉시 닫는다. 전송이나 표시 뒤 취소를 알 수 없는 상황에서는 이미 읽은 문구를 되돌릴 수 없다.
- 아래처럼 중단한 후 호스트의 타이머도 해제한다. 감시 폴더에 개인 한도와 관심 상품이 있으므로 별도 동의 없이 공유하지 않는다. 계정과 기기 간에 복사하지 않는다.

      python3 -I -B OfferWatch-Evening.zip stop watch
