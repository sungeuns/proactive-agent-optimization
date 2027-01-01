# FirstBasket · 같이 사려는 상품의 배송 포함 한도

[오프라인 실습 열기](../docs/renew-firstbasket.ko.html) · 압축을 풀면 같은 폴더의 `renew-firstbasket.ko.html`을 브라우저로 열 수 있다. 예제로 시작하거나 판매자가 내보낸 `board.json`을 넣는다. 한도와 관심 상품을 바꿔도 이 화면은 외부에 요청하지 않는다. 개인 장바구니와 로그인 정보는 넣지 않는다.

## 1. 개인 비서에서 한 번 실행

Linux와 Python 3.12 또는 3.14에서 추가 패키지 없이 아래 예를 실행한다. 실행 파일 이름은 `OfferWatch-FirstBasket.zip`이다. 압축을 풀지 않아도 된다.

```sh
basket() { python3 -I -B -S ./OfferWatch-FirstBasket.zip "$@"; }
basket
basket demo --edition 2
basket demo --register 3
basket demo --delay 90
basket demo --board > basket-demo.json
```

첫 실행은 한도 11만 원에 두 상품을 함께 담는 고정 시계 예다. 상품 합계가 1원 내려가자 무료배송이 사라져 114,999원이 됐다. 이후 품절을 거쳐 다시 배송 포함 11만 원이 됐다. `both`는 한도 초과와 품절을 모두 확인했다는 뜻이다. 3판에 처음 등록하려고 하면 당시 품절이라 대상이 되지 않는다. 4판 기준 90초 뒤에는 마감과 같아 후보가 사라진다. 이 예제의 고정 시각은 아래의 실제 시계와 분리한다.

## 2. 판매자가 이력을 남기고 비서가 복귀하기

빈 작업 폴더에 ZIP을 두고 위의 셸 함수를 정의한다. 다음은 같은 컴퓨터의 분리된 두 디렉터리로 판매자와 구매자를 재현한다. 판매자가 비서의 한도나 관심 목록을 읽지 않는다. 실험 중 매장을 방문하거나 카트에 상품을 넣는 동작은 없다.

```sh
set -eu
umask 077
mkdir seller device
until_epoch=$(( $(date +%s) + 600 ))
publish_snapshot() {
  basket sample --edition "$1" > seller/products.json
  basket publish --board seller/store.json --file seller/products.json \
    --shop trial --series winter --until "$until_epoch" --fee 5000 --free-at 110000
}
publish_snapshot 1
basket start --db device/buyer.db --file seller/store.json \
  --skus ITEM-0 ITEM-1 --limit 110000 --intent either
publish_snapshot 2
publish_snapshot 3
publish_snapshot 4
basket pack --board seller/store.json --after 1 > seller/changes.gz
basket sync --db device/buyer.db --file seller/changes.gz
basket status --db device/buyer.db
basket export --board seller/store.json --html > seller/history.html
basket export --board seller/store.json > seller/board.json
```

`check_cart`는 비서가 확인할 차례다. 재할인만 원하면 등록할 때 `--intent discount`, 재입고만 원하면 `--intent restock`을 쓴다. 재할인의 기준은 재고가 있는 묶음이 한도를 초과했다가 한도 안으로 돌아온 것이다. 판매자가 할인율을 공지했다는 뜻은 아니다. 철회는 `basket cancel --db device/buyer.db`로 한다. 등록은 새 DB 파일로 시작한다. 비서가 표시를 확인한 뒤에는 한 번의 요청을 마친다.

- 판매자는 별도의 완전한 WooCommerce Store API 상품 배열을 `--file`에 넣을 수 있다. 허가받은 매장이라면 `--file seller/products.json` 자리에 `--store https://shop.example`처럼 HTTPS 원점을 지정할 수 있다. 이 옵션은 공개 목록을 직접 조회한다. 100개 초과 시 전체를 두 번 대조하며 최대 1,000개다. 실제 배송비·문턱·마감은 운영자가 확인해서 넣는다. 이력은 한 시리즈당 128판, 16 MiB 이내다. 판 사이에 생겼다가 사라진 변화는 알 수 없다.
- 압축 없이 `basket export --board seller/store.json --after 1 | basket receive --db device/buyer.db`로 갱신해도 된다. 처음 등록할 때는 전체 판을 쓴다. 다시 접속하면 마지막 보관 판부터 이어 받는다. 같은 파일을 중복으로 받아도 된다. 이전 판과 맞지 않는 이력은 보류한다. 지문은 발행자의 신원을 인증하지 않으므로 신뢰하는 경로로만 수신한다.
- `basket follow --db device/buyer.db --board seller/store.json --interval 5 --rounds 60`은 로컬 파일을 관찰한다. MCP 클라이언트에서 표준 입출력 서버로 실행할 때는 `basket mcp --board "$PWD/seller/store.json"`을 쓴다. 실제 등록에는 Python 실행 파일과 ZIP 절대 경로를 사용한다. 공통 자료는 `offerwatch://local/board`, 변경분은 `offerwatch://local/board?after=1`이다. 갱신 신호 후에 다시 읽는다. 개인 정보는 MCP 리소스에 넣지 않는다.

## 3. 개인 비서 호스트가 연결할 부분

`basket confirm --db device/buyer.db`를 실행한 호스트가 표준 출력에서 한 줄씩 JSON 요청을 읽고 표준 입력으로 한 줄씩 응답한다. 호스트가 매장·시리즈와 신뢰할 수 있는 원점을 연결하고 현재 권한·세션·시계를 관리해야 한다. ZIP만으로 실제 푸시를 보내거나 구매하지 않는다.

1. `products`에는 요청된 공개 상품 경로의 최신 응답 배열을 보낸다. 기본은 공통 첫 100개에서 필요한 필드를 읽는다. 대상이 없으면 보류한다. `--share-ids`는 선택 상품 ID가 공개 요청에 포함되므로 사용자가 동의할 때만 쓴다. 첫 요청은 최대 4 MiB다.
2. `cart`와 `final_cart`에는 같은 사용자의 기존 카트를 각각 새로 GET해서 반환한 JSON 원문을 보낸다. 각 줄은 개행 포함 256 KiB 이내다. 응답을 재사용하지 않는다. 세션과 토큰은 호스트만 보유한다. `review`는 두 번째 카트 확인을 생략하는 비교 경로다.
3. `show` 직전에는 호스트가 철회 여부와 `before_ms`를 다시 점검하고 같은 `ticket`은 한 번만 표시한다. 상품 조회 시작 후 2.5초와 행사 마감 중 이른 시점 **전**에 표시해야 한다. 표시가 확인되면 요청의 `ticket, seq, skus, total, reason`에 실제 `shown_ms`를 더한 객체를 영속 저장하고 회신한다. 불확실하면 표시 성공으로 처리하지 않는다.
4. 마지막 카트 확인 실패나 응답 중단 뒤에는 미결 상태가 남을 수 있다. 재실행 시 `lookup`에 해당 티켓의 기존 표시 기록을 반환한다. 표시가 없었다고 확정할 때만 `null`을 보낸다. 기록이 유실되어 모르면 재발행을 중지한다. 호스트의 표시와 DB 간 완전한 원자성은 보장하지 않는다.

지원 범위는 대한민국 04524 배송지, KRW 단순 상품 2~10종 각 1개, 단일 배송 묶음과 정액 또는 무료 배송이다. 카트의 다른 품목·쿠폰·세금·수수료·옵션·예약 주문·오류 등 검증 범위를 벗어난 경우는 보류한다. 사용자별 가격, 재고 예약, 실제 결제 가격 보장은 지원하지 않는다. 최종 확인 직후에도 조건이 달라질 수 있다. 카드에는 확인 시각과 결제 전 재확인 안내를 함께 표시하는 것이 좋다.
