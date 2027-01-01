# 앞당긴 할인 예약을 기기에 알려 주기

Linux, Python 3.12 이상에서 ZIP 그대로 실행한다. 이 도구는 로컬 매장 실습용이다. 모의 시계와 카트를 이용한 아래 예시는 매장이나 인터넷이 필요 없다.

    python3 -I -B OfferWatch-Retime.zip demo

등록 8초 뒤로 잡힌 조회가 4초 뒤로 바뀐다. 같은 신호를 두 번 전달해도 상품 두 번과 카트 한 번으로 배송 포함 10만 원을 확인한다.

## 매장과 호스트

1. ZIP 안 Agenda.ko.md의 매장 조건을 따른다. 로컬 단일 WooCommerce 매장의 공개 단순 상품, 한국 비회원 한 개, 고정 배송비 2,500원과 원 단위로 제한한다. 두 플러그인 폴더를 wp-content/plugins에 넣고 다음 설정을 wp-config.php에 추가한다. WooCommerce, Agenda, Retime 순으로 켠다.

       define('OFFERWATCH_AGENDA', [11]);
       define('OFFERWATCH_RETIME', [11]);

2. 허용한 관리자가 시작일이 미래인 상품을 더 이른 미래로 바꾸고 저장한다. 발행 상태, 재고, 상품과 SKU, 저장 값이 조건을 만족할 때만 wc_offerwatch_retime_earlier 동작이 발생한다. 새 확인 시각과 기존 시각이 공개되면 판촉 일정을 유추할 수 있다. 취소·연기·소급 변경·실제 행사 시작을 알려 주는 경로는 별도다.
3. 이미 신뢰하는 매장과 호스트가 있을 때만 연결한다. 매장마다 전용 HTTPS 수신 경로와 서로 다른 32바이트 난수의 소문자 16진수 64자리 문자열을 설정한다. WooCommerce 웹훅의 Action Event에 위 동작 이름을, Secret에 이 문자열 자체를 지정한다. 모든 고객 기기에 매장 키를 배포하면 안 된다. 실습은 키를 관리하는 신뢰된 단일 로컬 호스트에서만 한다. 기본 웹훅은 대기열이 밀리면 늦게 도착할 수 있다. 공개 서버와 원격 발송 기능은 포함하지 않았다.
4. 호스트 전용 새 디렉터리에서 아래 예제로 키 파일을 만든다. 예시 주소를 사전 승인한 실습 매장 주소로 바꾸고 키는 별도 안전한 방식으로 매장에 설정한다. 키 파일은 일반 파일 권한 0600, 상위 디렉터리는 0700이다. 시작할 때 키와 매장 주소를 고정하므로 키 교체 시 기존 감시를 중단하고 다시 등록한다.

       umask 077
       python3 -c 'import json,secrets; json.dump(dict(origin="https://shop.example",secret=secrets.token_hex(32)),open("store.json","x"))'

## 사용자 승인과 일정

사용자가 새 할인을 한 번 알리도록 요청하고 공개 조회, 비회원 카트와 예약 정정 사용에 개별 동의한 뒤에만 진행한다. 매장 주소와 상품 번호·SKU·한도·조회 주기·기한을 확인한다. 아래는 24시간 동안 최초 포함 3회와 카트 한 번의 예시다.

    printf '{"origin":"https://shop.example","item":[11,"LEAD-B",100000],"shipping":2500,"until":%s,"reads":3,"cadence":3600,"interval":60,"budget":1}\n' "$(( $(date +%s) + 86400 ))" | python3 -I -B OfferWatch-Retime.zip begin watch --guest-cart --recheck --corrections --store-key store.json
    python3 -I -B OfferWatch-Retime.zip run watch

신뢰된 호스트는 웹훅에서 X-WC-Webhook-Signature 하나를 signature 문자열로, 변환 전 UTF-8 본문을 body 문자열로 담은 JSON 객체를 다음 명령의 표준 입력에 준다. 원문을 파싱해 재직렬화하지 않는다. 호스트가 수신 크기와 요청 속도를 제한하고 헤더 중복, 잘못된 경로, 시험용 ping을 미리 분리한다. Python 함수 tools.retime.receive는 본문을 bytes로 받는다. 매장 결정에 외부 헤더나 본문의 주소를 사용하지 않는다.

    python3 -I -B OfferWatch-Retime.zip receive watch --store-key store.json < packet.json

- 기본은 정상가와 예약을 관측하고 추가 조회가 두 번 이상 남아 있을 때만 바뀐 미래 시각으로 앞당긴다. 서명, 60초 미만의 나이, 기존 시작 시각 일치, 마지막 공개 조회 시작 초보다 뒤인 수정 시각을 요구한다. 같은 초 수정이나 순서가 뒤바뀐 신호는 놓칠 수 있다. 시계 동기화가 필요하다.
- begin에서 --grace를 추가하면 변경한 시작이 지난 지 최대 2초인 경우도 조회 두 번 이상이 남아야 처리한다. --last-read는 한 번만 남아도 미래 변경에 쓰도록 별도 허용한다. 원래 시각으로 복원되면 기회를 잃을 수 있다. 정기 확인 자체가 새 예고를 읽으면 Agenda의 규칙에 따라 다음 시각이 다시 바뀐다.
- --activations는 인증된 로컬 호스트가 직접 관측한 Agenda의 시작 작업용이다. wake는 서명 검증이 없는 내부 호출이므로 외부 요청을 연결하지 않는다. receive와 wake는 카트나 상품을 요청하지 않는다.
- run은 최장 0.25초 간격으로 로컬 예약을 확인한다. 기기가 다시 켜지면 같은 명령으로 재개한다. 직접 타이머를 관리하는 호스트는 pending과 tick을 사용한다. 활성 감시 폴더는 이 ZIP으로만 연다. 표시와 기한, 결제 전 검증, 중단 조건은 Agenda.ko.md와 같다. 아래 명령으로 중단하고 호스트의 표시도 닫는다. 당장 필요 없는 키나 감시 정보를 보관하지 않는다.

    python3 -I -B OfferWatch-Retime.zip stop watch
