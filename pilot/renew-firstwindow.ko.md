# 재할인 알림을 내 가격표로 시험하기

실험용 단품 하나와 비회원 장바구니 하나를 연결한다. 사용자가 이미 본 가격에서 잠시 한도 밖으로 나갔다가 다시 들어온 경우를 찾는다. 할인 행사 하나를 처음 보고 싶은 경우와 매번 재할인을 받고 싶은 경우는 수신 규칙이 다르다. 여기서는 한 번 더 받고 멈추는 선택을 먼저 권한다.

## 설치 없이 화면에서 해보기

[놓친 할인 찾기](../docs/renew-firstwindow.ko.html)를 브라우저에서 연다. 10만 원으로 등록한 뒤 연속 인하 횟수를 15회와 16회로 바꾸어 본다. 마지막 확인 이후의 최고액을 돌려주는 방식과 공개 최고점 16개를 비교한다. 입력값은 파일을 직접 내려받을 때만 저장한다. 모의 카드는 기기 알림으로 전송되지 않는다.

## 가격표를 가진 판매자

실험 키트 파일 이름은 `OfferWatch-FirstWindow.zip`이다. 전체 미리보기 ZIP을 풀면 최상위에 있다. 저장소에서는 `python3 -B -S -m optional.catch_renew_firstwindow_kit --write`로 처음 한 번 만들 수 있다. 기존 파일을 덮어쓰지 않는다. 예시는 Python 3.12 또는 3.14와 POSIX 환경에서 키트를 둔 디렉터리에서 실행한다. 키트 자체는 풀지 않아도 된다.

```sh
set -eu
kit="$(pwd -P)/OfferWatch-FirstWindow.zip"
work="$(mktemp -d)"
python3 -I -B -S "$kit" replay
python3 -I -B -S "$kit" csv example > "$work/prices.csv"
python3 -I -B -S "$kit" csv audit --seen 2 --limit 100000 < "$work/prices.csv"
python3 -I -B -S "$kit" csv store < "$work/prices.csv" > "$work/store.json"
```

- `replay`는 임시 SQLite에 등록하고 비서를 다시 열어 본다. 공개 요약이 완전히 같은 `hidden`과 `twin`은 모두 추가 동의를 요청한다. 가상으로 허용한 뒤 한 쪽에서만 후보가 나온다. 이 예시의 동의와 화면 영수증은 모의 값이다.
- `csv audit`는 마지막 판에서 조건에 다시 들어왔는지 과거 이력만으로 비교한다. 예시에서 `currentOnly`는 거짓, `window`는 참이다. `firstCrossingSeq`는 첫 재진입 순번, `dropSignals`는 합계가 내린 횟수다. `publicRoute`는 공개 정보만으로 내린 판단이다. 이력 감사는 재고·현재 시각·실제 할인 마감과 카트 일치 여부를 증명하지 않는다.
- 실제 파일은 방금 만든 `prices.csv`와 같은 다섯 열을 쓴다. `seq,at,price,shipping,until` 순서로 1부터 끊김 없는 확정 순번, 변경 시각과 마감 시각은 유닉스 초, 단가와 배송비는 정수 원이다. 첫 줄 포함 256 KiB 이하, 데이터 1~1,024줄이며 재생에는 두 줄 이상 필요하다. 시각은 감소할 수 없고 마감 순간부터 무효다. 마지막으로 본 판과 가상 한도는 자신의 자료에 맞게 바꾼다. 관심상품·배송 조건이 달라지면 새 파일로 시작한다.
- `store.json`을 화면의 파일 선택기로 열면 된다. 공개 예시용 상품명은 `INBOX-0`으로 고정된다. 모든 가격은 한 가지 배송 조건의 확정 합계여야 한다. 고객 정보, 주소, 로그인 데이터나 개인별 할인 내역을 입력하지 않는다. 실제 개인의 예산은 판매자에게 보내지 않는다.

## 비서와 연결하기

판매자가 공개해도 되는 자료만 별도 디렉터리에 준비한다. 다음 명령은 실험용 파일 하나를 읽는 로컬 MCP 서버를 표준 입출력으로 구동한다. 서버가 입력을 기다리는 동안 비서가 연결한다. 호스트 앱에는 마지막 줄의 명령과 인수를 등록하되 셸 변수는 실제 절대 경로로 바꾼다.

```sh
python3 -I -B -S "$kit" csv public < "$work/prices.csv" > "$work/next.json"
mv "$work/next.json" "$work/public.json"
python3 -I -B -S "$kit" mcp "$work/public.json"
```

1. 비서는 `offerwatch://local/board`를 구독하고 승인 직후 한 번 읽는다. 갱신 통지가 올 때마다 다시 읽고 재연결 시에도 반복한다. 읽기 오류나 역행이 있으면 보류한다. 게시할 때는 같은 디렉터리에서 완성본으로 원자적 교체를 한다. 과거 파일은 연습용으로만 사용한다.
2. 신뢰하는 호스트가 비공개 디렉터리 안에 매장과 사용자별로 하나씩 SQLite를 둔다. `register --db PATH`에는 `{"watch": …, "cart": …}` 형태로, 등록 때 사용자가 허용한 조건과 현재 확인한 견적을 표준 입력으로 보낸다. watch에는 shop, sku, enabled, limit, until이 필요하다. 호스트는 매장과 사용자를 먼저 인증하고 연결한다. CLI 자체에는 통신 기능이 없다.
3. `signal check --db PATH`에 `{"hint": …}`를 준다. `quiet`이면 종료하고 `check`이면 반환된 헤더만 기존 카트 GET에 보탠다. `ask_permission`이면 마지막 확인 순번을 매장에 공유해도 될지 묻는다. 사용자가 이번 조회를 허용했을 때만 해당 요청과 응답에 `--share-after`를 쓴다. 별도로 직전과 현재의 두 합계만 알리는 발행기에서는 연속된 두 판을 `drop publish`에 넣는다. 하락이 없으면 null이며 하락 시 `drop check --db PATH`에 `{"note": …}`를 줄 수 있다. 두 경로는 별개다.
4. 호스트가 인증된 카트 전체 응답을 `extract --shop trial --sku INBOX-0 --checked-ms TIME`의 표준 입력에 넣는다. TIME은 실제 응답 수신 시각의 유닉스 밀리초다. 결과의 cart만 3단계 입력에 보태 똑같은 명령으로 재검증한다. 카트 토큰이나 전체 응답은 기록하지 않는다. 응답 확인 후 최대 2.5초, 사용자 기한, 매장 마감 중 가장 이른 시각 전에만 표시한다.
5. `candidate`를 받은 호스트는 동일한 매장·상품·순번에 이미 표시한 카드가 있는지 확인하고 기기 화면에 실제 표시된 뒤에만 `shown --db PATH`에 seq와 shown_ms를 담은 JSON을 보낸다. 단 한 번만 요청했다면 성공 후 `cancel --db PATH`로 종료하고 구독도 해제한다. 철회 시에는 즉시 취소한다. 미확인 카드는 다음 호출에서도 후보가 될 수 있다. 화면 표시와 로컬 영수증 저장 사이에 종료되면 중복을 완전히 막지 못한다.

비서가 오랫동안 꺼져 있었고 사용자가 매장에 순번을 보내도록 허용한 경우 `next --db PATH`로 헤더를 확인한 뒤 같은 카트 조회를 한다. 이때는 `resume --db PATH`에 cart만 보낸다. 신호나 최고액으로는 이미 끝난 행사를 되살릴 수 없다.

## 운영 경계

키트의 PHP 파일은 격리 CLI 실험실에만 연결된다. 실제 사이트에 설치할 플러그인이 아니다. [WooCommerce Cart API](https://developer.woocommerce.com/docs/apis/store-api/resources-endpoints/cart/)와 [확장 등록 방식](https://developer.woocommerce.com/docs/apis/store-api/extending-store-api/extend-store-api-add-data/)에 실험용 `OfferWatch-After` 헤더와 `offerwatch-firstwindow` 확장을 추가했다. 외부에 배포할 때는 캐시 분리, 헤더 전달, 순번 초기화, 판매자 기록의 진위와 누락, 동시 갱신 및 쇼핑몰별 개인정보 처리를 별도로 검증해야 한다. 이 예시는 한 공급자와 한 작성자, 한국 내 동일 배송권, 비회원 단품 한 개, 쿠폰·세금 없는 합계만 처리한다. 실제 전송·결제·주문은 수행하지 않는다.
