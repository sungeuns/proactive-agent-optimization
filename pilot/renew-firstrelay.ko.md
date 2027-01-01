# 비서가 꺼져 있던 동안의 가격과 품절을 복구하기

**브라우저로 확인하려면** [관심 상품 실습](../docs/renew-firstrelay.ko.html)을 여세요. 처음과 끝에 10만 원이었던 상품의 중간 품절과 100,001원 기록을 확인할 수 있습니다. **2판 빼 보기**를 누르면 보류되고 **빠진 기록 복구**로 다시 확인할 수 있습니다. **새 상품도 같은 조건으로 찾기**에서 `ITEM-8`을 입력하면 등록 당시 매장에 없던 상품이 어떻게 포함되는지 보입니다. 계산은 기기에서 끝납니다.

## 첫 실행

Python 3.12 또는 3.14 환경에서 실행 ZIP이 있는 폴더로 이동합니다. 전체 미리보기에서는 최상위, 개발 저장소에서 생성하면 `artifacts` 폴더입니다. 설치하거나 풀 필요가 없습니다.

```sh
python3 -I -B -S OfferWatch-FirstRelay.zip
```

기본 예시는 상품 9개 중 4개가 카트 확인 대상입니다. ITEM-0은 재할인, ITEM-1은 재입고, ITEM-3과 2판에 등장한 ITEM-8은 두 사유 모두에 해당합니다. `demo --delay 90`은 기한이 끝나 빈 결과가 나옵니다. ZIP에 포함된 `board.json`을 실습 화면에서 읽을 수 있습니다. `history.html`은 같은 관측을 모두 보여 줍니다.

## 매장과 비서를 각각 실행하기

아래는 Linux와 POSIX 셸에서 실행하는 예시입니다. 명령마다 프로세스가 종료됩니다. 예시 종료 시각 1900000120은 실험에만 쓰세요.

```sh
set -eu
kit="$PWD/OfferWatch-FirstRelay.zip"
work=$(mktemp -d)
cd "$work"
offerwatch_relay() { python3 -I -B -S "$kit" "$@"; }
publish_relay_example() {
  offerwatch_relay sample --edition "$1" > products.json
  offerwatch_relay publish --board store.json --file products.json \
    --shop trial --series winter --fee 5000 --until 1900000120
}
publish_relay_example 1
offerwatch_relay start --db buyer.db --file store.json --prefix ITEM- --limit 100000
publish_relay_example 2
publish_relay_example 3
publish_relay_example 4
offerwatch_relay pack --board store.json --after 1 > changes.gz
offerwatch_relay sync --db buyer.db --file changes.gz
offerwatch_relay status --db buyer.db
```

판매자는 한 경로에 공개 기록을 이어 쓰고 비서는 초기 등록 뒤 2·3판을 읽지 않았습니다. 마지막에 1판 이후 변경을 한 번에 받았습니다. 한 상품만 원하면 등록할 때 `--prefix ITEM-` 대신 `--sku ITEM-3`을 쓰세요. 사유 선택은 `--intent either`, `discount`, `restock`입니다. 등록판보다 과거의 변화를 소급 적용하지 않습니다. 접두어는 앞으로 등장할 상품까지 포함한다는 동의를 받은 경우만 사용합니다.

- 공개 파일을 직접 볼 수 있는 비서는 `offerwatch_relay follow --db buyer.db --board store.json --interval 5 --rounds 60`으로 즉시 한 번 읽고 이후 5초 간격으로 총 60회까지 확인합니다. 첫 후보, 미확인 영수증, 마감, 취소 또는 마지막 회차에서 끝납니다. 파일 오류가 나면 보류하고 다음 회차에 다시 확인합니다. 상태가 바뀔 때만 출력합니다. 실행 중단 뒤 같은 DB로 재개합니다.
- 전체 기록이나 일반 JSON 변경분을 받으려면 `offerwatch_relay export --board store.json --after 1 | offerwatch_relay receive --db buyer.db`를 실행합니다. 1은 비서가 마지막으로 검증한 순번입니다. 변경분을 놓쳤으면 `--after 0`으로 전체를 받아 저장된 앞부분과 대조합니다. 공개 HTML은 `offerwatch_relay export --board store.json --html > history.html`로 생성합니다.
- 철회는 `offerwatch_relay cancel --db buyer.db`입니다. DB의 현재 관심 상태와 보관된 기록을 비활성 상태로 교체합니다. 파일을 안전 삭제하는 명령은 아닙니다. 취소한 DB는 재사용하지 않습니다. 다른 조건이나 새 캠페인에는 새 DB와 명시적인 동의가 필요합니다.

## 실제 상품을 읽는 판매자

`publish`에 한 시점의 WooCommerce Store API 상품 JSON **배열 전체**와 당시 배송료, 판매자가 확인한 캠페인 종료 시각(Unix 초)을 제공합니다. `--file`은 파일 내용이 현재인지 판단할 수 없습니다. 판매자가 새로 확인한 파일로 교체한 뒤 매번 실행합니다. 같은 시점의 여러 페이지를 여러 판으로 처리하지 마세요. 빈 관측은 기존 상품을 모두 미상으로 바꿉니다.

매장 운영자가 허용한 경우 `--file products.json`을 `--store https://shop.example`로 바꾸고 실제 신뢰하는 루트 주소를 지정합니다. 이 선택만 외부에 접속합니다. 경로는 `/wp-json/wc/store/v1/products`입니다. 100개 단위로 전체를 읽고 여러 페이지면 두 번 대조합니다. 편집 중인 매장의 원자적 읽기를 보장하지 않습니다. 신뢰하지 않는 입력이 주소를 선택하게 하지 마세요.

- 판매자는 약속된 관측 시각마다 `publish`를 한 번 실행합니다. 상품 편집이 없어도 배송비가 바뀌거나 예약 시각이 지나면 재확인이 필요합니다. 변경이 없어도 한 판을 씁니다. 실험용 저장 이벤트 수집기는 이 ZIP에서 실행되지 않습니다.
- 원화 단품, 옵션·예약 판매 없음, 정수 원, 매장·기간 이름과 SKU는 영문·숫자·밑줄·붙임표 1~48자입니다. 같은 ID·SKU 한 쌍이 유지돼야 합니다. 중복, 행 부재, 신원 교체, 지원하지 않는 상품은 품절 근거가 되지 않습니다. 이미 생긴 근거는 보존합니다.
- 한 시리즈에서 단일 배송료와 종료 시각을 사용합니다. 배송료는 판마다 바꿀 수 있습니다. 종료 시각이 변경되면 기존 알림을 중지하고 다른 파일과 기간 이름으로 다시 시작하세요. 1,000개 고유 상품, 128판, 기록 16 MiB까지 지원합니다. 매장 수집과 공개판 배포는 운영자가 관리합니다.
- 공개판은 신뢰하는 전용 디렉터리에 두세요. 비서에게는 공개 파일만 제공합니다. 변경분 지문은 다른 과거에 잘못 이어 붙이는 것을 검출합니다. 파일의 발행자나 현재 상품을 인증하지 않습니다. 개인 DB, 카트, 토큰과 접근 로그를 공유하지 마세요.

## MCP로 받기

호스트의 로컬 표준 입출력 서버 명령을 `python3`로 두고 인자를 `-I`, `-B`, `-S`, ZIP 절대경로, `mcp`, `--board`, 공개 JSON 절대경로 순서로 지정합니다. 서버는 구독 중인 공개 파일의 변경을 알립니다. 이 서비스는 매장 정보를 자동으로 수집하지 않습니다.

| 읽을 자원 | 받은 뒤 할 일 |
|---|---|
| `offerwatch://local/board` | 최초 전체 JSON으로 등록하거나 기존 DB에서 `receive` 실행 |
| `offerwatch://local/board?after=1` | 순번 1 이후 일반 JSON을 `receive`에 전달 |
| `offerwatch://local/board?packed=1` | MIME `application/gzip`인 blob의 base64를 해제한 뒤 gzip 바이트 그대로 `sync`에 전달 |

구독은 첫 번째 자원 하나로 합니다. 통지가 중복돼도 순번과 기준 이력을 확인합니다. 재연결 직후에는 통지를 기다리지 말고 마지막 순번부터 한 번 읽으세요. 큰 파일은 클라이언트의 메시지 크기 제한을 먼저 확인합니다. 기기 내 관심이나 예산을 URI에 넣지 않습니다.

## 후보에서 실제 화면 표시까지

`review --db buyer.db --sku ITEM-3`는 비공개 비서 호스트용입니다. 표준 출력의 요청마다 표준 입력으로 JSON 한 줄을 반환합니다. 카트를 채팅창에 입력하지 마세요.

1. `products` 요청 후 해당 매장에서 지금 확인한 공개 상품 배열을, 이어지는 `cart` 요청 후 동일한 사용자 세션에서 방금 읽은 카트 본문을 전달합니다. 매장과 인증 세션 연결은 호스트가 보증합니다. 한국 04524, 선택된 정액 배송 1개, 원화 단품 1개, 세금·쿠폰·추가 요금 없는 경우에 한정됩니다.
2. `show`에서는 최신 동의와 기한을 다시 확인하고 같은 `ticket`은 한 번만 표시합니다. 상품 확인에서 2.5초 이내이면서 `before_ms` 직전까지입니다. 표시된 경우에만 `ticket, sku, reason, total, seq, shown_ms`를 답합니다. 시각은 Unix 밀리초입니다. 불확실하면 `null`로 보류합니다.
3. 표시 직후 중단됐다면 재시작 때 `lookup`으로 기존 영수증을 확인합니다. 표시되지 않았음이 확인된 경우에만 `null`을 반환합니다. 화면의 기록을 잃었을 때는 자동 재표시를 중지하세요. 철회와 화면 표시는 호스트가 직렬화합니다. 한 번 완료한 상품은 같은 등록에서 재발송하지 않습니다.

운영체제 푸시와 구매, 실제 매장용 로그인은 포함하지 않습니다. 예시만으로 확인할 수 있는 독립 실행 범위는 알림 후보까지입니다.
