# 놓친 첫 할인과 다음 할인 구별하기

[설치 없이 모의 시간표 열기](../docs/renew-firstecho.ko.html) · [비서용 호스트 연결 예시](../research/catch-renew-firstecho-host.ko.md)

관심 상품이 배송 포함 100,000원으로 돌아올 때 한 번 더 알려 달라고 했다. 100,001원으로 올랐다가 다시 100,000원이 됐는데 변경 통지를 놓쳤다. 현재 가격만 보면 이전과 같다. 판매자가 변경 근거를 공개하면 비서는 중간의 1원 초과를 찾아 현재 카트를 다시 확인할 수 있다.

## 1. 가격표 하나로 다섯 방법을 비교한다

실험용 `OfferWatch-FirstEcho.zip`을 둔 디렉터리에서 실행한다. 저장소에서는 `python3 -B -S -m optional.catch_renew_firstecho_kit --write`로 처음 한 번 만들 수 있다. 기존 파일이 있으면 `--write`를 빼고 검사한다. Python 3.12와 3.14로 시험했다. 표준 라이브러리만으로 실행하는 다음 명령에는 로그인이나 외부 전송이 없다.

```sh
set -eu
kit="$(pwd -P)/OfferWatch-FirstEcho.zip"
work="$(mktemp -d)"
python3 -I -B -S "$kit" demo
python3 -I -B -S "$kit" sample > "$work/prices.csv"
python3 -I -B -S "$kit" audit --seen 1 --limit 100000 --every 3 --lost 3 < "$work/prices.csv"
```

`--seen`은 이미 확인한 판, `--limit`은 한도, `--every`는 확인 간격을 가격표의 판 수로 표시한다. `--lost 3`은 3판의 하락 통지를 잃는 조건이다. `--asleep 4 --asleep 5`를 추가하면 두 판을 건너뛰며, 신호 전용을 제외한 비서는 다시 켜질 때 바로 확인한다. 판 수는 실제 경과 시간과 다르다. 이 분석은 각 판이 발행되는 순간을 확인 기회로 두고 그 시각에 카트와 화면이 준비되어 있다고 가정한다.

예시에서는 3판에 시작한 첫 재할인을 `html`과 `json`이 4판에서 확인한다. `direct`는 비공개 마지막 확인판으로 카트를 읽어 같은 결과를 얻는다. 하락 통지만 받는 `event`와 공개 현재가를 기억하는 `price`는 7판에서 다음 할인을 찾는다. `first`는 첫 재할인 구간, `later`는 뒤의 다른 할인 구간, `miss`는 놓친 경우다. `no_opportunity`는 목표 금액을 벗어났다가 돌아온 적이 없다는 뜻이다.

## 2. 판매자가 공개할 자료를 만든다

상품 하나와 한 가지 배송 조건을 고정한다. CSV의 첫 줄은 `seq,at,price,shipping,until`이다. 1부터 연속된 확정 순번, 유닉스 초 단위의 확정 시각, 상품가와 배송비의 정수 원, 판의 마감 시각을 쓴다. 256 KiB 이하, 1~1,024판이다. 비교할 때는 처음부터 마지막에서 한 판 전까지 이미 한도 안에서 본 판을 골라야 한다. 순번이 다시 시작되면 워치를 새로 만든다. 고객별 가격, 주소와 토큰은 입력하지 않는다.

```sh
python3 -I -B -S "$kit" price < "$work/prices.csv" > "$work/current.html"
python3 -I -B -S "$kit" page < "$work/prices.csv" > "$work/offer.html"
python3 -I -B -S "$kit" public < "$work/prices.csv" > "$work/next.json"
mv "$work/next.json" "$work/public.json"
```

`current.html`에는 현재 가격 조건이 들어간다. `offer.html`과 `public.json`에는 같은 공개 최고점들이 들어간다. 두 파일 모두 제어된 판독 형식이다. 매장이 볼 수 있는 조건의 모든 변경을 순서대로 확정해야 한다. 공개 자료가 늦거나 빠진 경우에는 한도 통과를 증명하지 못한다. `store` 명령은 공개 요약을 만들기 전의 전체 이력을 출력하므로 내부 검산용으로 쓴다.

## 3. 비서에서 구독하고 카드를 한 번만 표시한다

POSIX 환경에서 원본 ZIP을 유지한 채 별도 디렉터리에 풀면 Node 호스트와 MCP 구독기, 한국어 설명서를 읽을 수 있다. `@modelcontextprotocol/client` 2.6.0이 설치된 환경에서 시험했다. 예제 가격표는 고정된 시각을 사용하므로 실시간 연동에는 현재 유효한 판을 써야 한다.

- 운영자가 지정한 절대 경로 한 곳에 공개 자료만 원자적으로 교체한다. 로컬 MCP 서버 실행 명령은 `python3 -I -B -S "$kit" mcp "$work/public.json"`이다. 같은 키트의 Node 호스트가 이 프로세스를 직접 시작할 수 있다. 구독 URI는 `offerwatch://local/board`다.
- 비공개 워치마다 별도의 SQLite 파일을 사용한다. 등록 시 사용자 동의와 기한을 받고, 비서는 구독 승인 직후와 변경 시, 정해 둔 주기에 다시 읽는다. 개인 한도와 카트는 로컬 호스트에서만 처리한다. `extract --shop trial --sku INBOX-0 --checked-ms TIME`은 실험에 맞는 WooCommerce 카트 원문을 표준 입력으로 받아 견적을 추린다. TIME은 호스트가 직접 기록한 실제 수신 시각의 유닉스 밀리초다. 인증과 카트 요청은 호스트가 담당한다.
- 사용자에게 표시하기 직전에 상품, 수량, 재고, 배송비, 최종 금액과 기한을 다시 확인한다. 명시적으로 일시 불가를 뜻하는 null 응답만 추가 재시도 대상으로 둘 수 있다. `retryMs` 기본값은 0이다. 한 번 더 조회하더라도 권한과 기한이 남아 있어야 한다.
- 약속한 금액과 시각에 표시한 뒤에만 영수증을 저장한다. 호스트는 같은 표식으로 두 번 표시하지 않고 재시작 시 기존 영수증부터 돌려줘야 한다. 저장 자체가 실패하면 중복 방지를 보장할 수 없다. `stop()`은 연결을 끊고, `cancel()`은 워치도 삭제한다. 앱 종료와 사용자 철회를 구별한다.
- 한 운영자가 동일한 매장·상품·배송 조건의 공개 자료를 동시에 여러 워치에 전달할 때는 `tools/offerwatch_renew_firstecho_share.py`의 Resource를 별도로 사용할 수 있다. 한 번의 확인 주기에서만 공유한다. 개인별 카트, 영수증, 취소 상태와 인증은 절대 공유하지 않는다. Node 호스트는 기본적으로 워치별 구독이다.

고정된 한국 비회원 카트 한 종류를 다루는 연구 키트다. WooCommerce 실험 코드에는 격리 환경 제약이 있다. 설치형 상용 플러그인, 스마트폰 푸시 서비스, 자동 주문 기능을 제공하지 않는다.
