# OfferWatch 최신판 확인 키트

시험 매장에 공개한 쿠폰 한 건을 개인 비서가 언제 다시 확인할지 정하는 실험 도구다. 지원 범위는 웹, 원화, 단일 상품, 1~4개, 고정 배송비, 한 종류의 할인이다. 운영 설치나 주문, 백그라운드 알림을 자동으로 실행하지 않는다.

## 먼저 1분 안에 확인하기

오프라인 실습 페이지에서 받은 `OfferWatch-FreshCheck.zip`을 Python 3.11 이상이 설치된 리눅스에서 실행한다. 외부 패키지와 계정은 필요 없다.

```sh
python3 -I -B OfferWatch-FreshCheck.zip demo
```

처음에는 배송비를 포함해 99,000원으로 보인다. 검산 도중 94,000원으로 바뀌므로 장바구니를 두 번 확인한다. 모의 표시 영수증은 한 번만 인정한다. `simulation`은 참, `receipts`는 `["confirmed","spent"]`가 되어야 한다. 이 시험은 실제 알림을 보내지 않는다.

- **판매자**는 압축 파일의 `WOO.ko.md`를 따라 폐기용 WooCommerce 복제본에 `offerwatch_catch_beacon_woo.php`를 설치한다. 공개에 동의한 가상 쿠폰만 지정한다. 누구나 코드를 볼 수 있다. 조건 정정은 행사 번호를 유지하고 실제 새 행사일 때만 번호를 바꾼다. 이름만 교체할 때는 이전 판을 철회하고 새로 공개한다.
- **비서 개발자**는 `MCP.ko.md`의 표준 입출력 시험부터 실행한다. 압축을 푼 폴더의 `head.json`과 `offer.json`은 설명용 장기 만료 자료다. 예산·동의·표시 권한이 없는 모델에 제공하는 기능은 이 예상 합계 조회 하나다.
- **호스트 개발자**는 별도의 신뢰하는 프로그램에서 아래 상태 관리 명령을 호출한다. 실제 매장 접속, 구매자별 장바구니와 화면 제어는 호스트가 제공해야 한다. 키트에는 운영용 자격 증명이나 원격 서버가 없다.

## 호스트 연결

파일을 풀어 예시 JSON과 ZIP이 함께 있는 디렉터리에서 실행한다. 아래는 가상 사용자와 정해진 자료만 쓰는 예시다. 실험 종료 시 등록을 취소한다.

```sh
dir=$(mktemp -d)
db="$dir/watch.db"
python3 -I -B OfferWatch-FreshCheck.zip start "$db" < policy.json
python3 -I -B OfferWatch-FreshCheck.zip plan "$db" < plan.json
python3 -I -B OfferWatch-FreshCheck.zip status "$db"
python3 -I -B OfferWatch-FreshCheck.zip cancel "$db"
```

각 명령은 표준 입력의 JSON 객체 하나를 읽고 한 줄로 답한다. `status`와 `cancel`에는 입력이 없다. 계속 실행하려면 `serve "$db"`에 한 줄씩 `{"op":"status","data":null}`과 같은 객체를 넣는다. 명령마다 기기의 0700 폴더와 0600 파일을 검사하고 상태를 저장한다. 한 등록당 새 파일을 사용한다. JSON은 16 KiB 이내로 제한하며 시각 단위는 Unix 밀리초다. 기기 시각과 일치하는 호스트가 실행한다.

1. `start`는 호스트가 명시적으로 받은 동의와 만료 시각을 `policy.json` 형식으로 기기에 기록한다. `campaign`은 행사별 최초 한 번이며 `step`은 0이다. `saving`은 직전 확인 합계보다 `step`원 이상 더 저렴해졌을 때만 알린다. 예산과 수량은 전체 주문 기준이다. 파일에 든 동의나 긴 종료일을 실제 사용자에게 재사용하지 않는다.
2. 등록이 살아 있을 때만 기기에 고정한 매장 원본에서 읽는다. 작은 공개판은 직접 읽고 다섯 필드를 추려 `head`로 쓴다. 같은 자료를 자주 읽을 때만 번호를 먼저 확인해 본다. 앱 캐시를 우회한다. `plan`은 `{"head":H,"payload":O}`를 받는다. 여기서 H는 현재 번호 응답이고 O는 공개판 전체 또는 null이다. `refresh`면 최신 자료로 한 번 다시 확인한다. 매장 또는 번호가 불확실하면 보류한다.
3. `check`일 때만 별도 허가를 받은 비회원 시험 장바구니에서 같은 상품·수량·코드의 실제 적용 여부와 배송비 포함 합계를 읽는다. `quote`에는 새 H와 함께 `payload`에 `request, sku, qty, code, checked_ms, total, stock, applied`를 넣는다. `request`는 직전에 받은 값이다. 시간·재고·적용 여부·금액을 추정치로 채우면 안 된다. 매장이 장바구니 호출에서 상품과 수량을 알 수 있다.
4. `candidate`가 오면 호스트는 매번 새 H를 받아 `begin`의 `payload`에 원래 `card`를 그대로 넣는다. `ready`일 때만 정해진 시간 안에 표시한다. 시작과 종료는 각각 `start_before_ms`와 `finish_before_ms`보다 빨라야 한다. 재시작 시 `resume`, 표시 중 `guard`는 새 H와 null을 받는다. `awaiting_receipt`이면 재표시하지 않는다. `retire`가 오면 해당 화면을 닫고 이번 주기를 끝낸다. 새 H를 못 얻거나 상태가 불확실해도 즉시 닫는다.
5. `receipt`에 새 H와 `{"outcome":"shown","card":C,"start_ms":A,"stop_ms":B}`를 `payload`로 보낸다. C는 보관한 카드, A와 B는 실제로 연속 표시를 확인한 시각이다. 3초 이상 표시하고 마지막 관측 후 1초 안에 접수해야 한다. 명백한 실패라면 `{"outcome":"failed","card":C}`를 쓴다. 알림 API의 성공 응답만으로 표시를 인정하지 않는다. `cancel` 시 화면과 이후 조회를 멈춘다. 파일 접근과 백업 관리는 호스트 책임이다.

파이썬으로 연결할 때는 `tools.offerwatch_catch_beacon_retry.check(path, vendor)`를 사용할 수 있다. `vendor.offer()`와 `vendor.head()`는 신뢰한 고정 주소에서 읽고 `vendor.cart(sku, qty, code)`는 위 검산 자료에서 request를 뺀 객체를 돌려준다. 장바구니 중 번호가 앞서면 한 번만 재시도한다. `recheck_negative=True`는 한도 밖 후보도 번호를 다시 확인하므로 호출이 늘어난다. 결제나 기존 장바구니 변경이 발생하는 작업에 쓰지 않는다. `tools.offerwatch_catch_beacon_flow.begin`과 `receipt`가 표시 전후 확인을 돕는다. 오류 시 호스트는 표시를 보류하고 중복 실행을 막는다.

두 조회가 동시에 늦거나 확인 직후 조건이 바뀌면 잘못된 화면이 잠시 남을 수 있다. 키트는 사용자 열람과 구매를 증명하지 않는다. 제3자에게 기기 데이터베이스나 영수증을 전송하지 않는다.
