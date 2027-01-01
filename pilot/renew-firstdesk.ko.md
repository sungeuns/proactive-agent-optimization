# WooCommerce 상품 하나로 비서 알림 시작하기

**화면으로 먼저 확인하려면** [매장 파일 실습](../docs/renew-firstdesk.ko.html)을 열고 **관심 등록하고 결과 보기**를 누르세요. 기본 스피커는 품절을 거친 뒤 한도를 1원 넘었다가 10만 원으로 돌아옵니다. 두 사유가 한 장에 뜹니다. 복귀 지연을 90초로 바꾸면 마감에 걸려 보류됩니다. 브라우저의 카트와 시계는 모의 입력입니다. 탭을 닫으면 실습 입력이 사라집니다.

## 파일 하나로 실행하기

Python 3.12 또는 3.14가 있는 환경에서 `OfferWatch-FirstDesk.zip`이 있는 폴더로 이동합니다. 실행용 ZIP을 풀 필요는 없습니다. 전체 미리보기에서는 최상위에, 개발 저장소에서 생성했다면 `artifacts`에 있습니다. 첫 명령은 설치나 네트워크 없이 세 가지 표현을 비교합니다.

```sh
python3 -I -B -S OfferWatch-FirstDesk.zip
```

현재 가격만 쓰면 후보가 없습니다. 이력을 담은 HTML과 요약 JSON은 둘 다 ITEM-0의 재할인, ITEM-1의 재입고, ITEM-3의 두 가지 사유를 찾습니다. `demo --intent restock`으로 재입고만 요청할 수 있습니다. 예시 전체 묶음 `examples/renew-firstdesk/products.json`은 화면에서 열 수 있습니다. 명령줄의 한 번 관측에는 한 시점의 배열 하나만 씁니다.

## 비서가 꺼졌다 돌아오는 상황 재현하기

아래는 POSIX 셸에서 전용 임시 폴더에 모의 상품을 넣는 예입니다. 실행할 때마다 별도 프로세스가 같은 비공개 DB를 엽니다. 고정 시각 1900000120은 예시 전용입니다.

```sh
set -eu
kit="$PWD/OfferWatch-FirstDesk.zip"
work=$(mktemp -d)
cd "$work"
firstdesk_demo() { python3 -I -B -S "$kit" "$@"; }
firstdesk_demo sample --edition 1 > products.json
firstdesk_demo start --db buyer.db --shop trial --file products.json \
  --fee 5000 --until 1900000120 --sku ITEM-3 --limit 100000 --intent either
for i in 2 3 4
do
  firstdesk_demo sample --edition "$i" > incoming.json
  mv incoming.json products.json
  firstdesk_demo step --db buyer.db
done
```

마지막에 `check_cart`, `both`, 100000이 나오면 카트를 확인할 차례입니다. 이 출력만으로 알림을 띄우지 마세요. `firstdesk_demo cancel --db buyer.db`로 철회합니다. 완료하거나 철회한 관심은 자동으로 되살리지 않습니다. 한 상품을 한 번 알리는 실험입니다.

### 판매자가 따로 실행하는 경우

위 임시 폴더에서 다음을 실행합니다. 판매자가 모든 판을 저장하면 비서는 중간 판을 건너뛰어도 나중에 변경 근거를 읽을 수 있습니다. 별도의 DB로 시작합니다. 개인 DB는 내보낼 수 없습니다.

```sh
firstdesk_demo sample --edition 1 > public.json
firstdesk_demo start --db shop.db --shop trial --file public.json \
  --fee 5000 --until 1900000120
for i in 2 3 4
do
  firstdesk_demo sample --edition "$i" > incoming.json
  mv incoming.json public.json
  firstdesk_demo step --db shop.db
done
firstdesk_demo export --db shop.db --mode proof > next.json
mv next.json board.json
firstdesk_demo mcp "$PWD/board.json"
```

마지막 명령은 로컬 MCP 표준 입출력 서버입니다. 실제 연결은 호스트에서 Python에 `-I -B -S`, ZIP 절대경로, `mcp`, 공개 파일 절대경로를 순서대로 전달합니다. 자원은 `offerwatch://local/board` 하나입니다. 지원하는 POSIX 환경에서 16 KiB 이하의 정규 파일로 제공하세요. 표준 입력을 닫으면 종료합니다. 서버는 상품을 수집하지 않습니다. 이후에는 새 관측마다 별도 프로세스에서 `step`과 `export`를 실행하고 같은 경로의 파일을 원자적으로 교체하세요. 일반 이력은 `--mode html` 또는 `--mode json`으로도 확인할 수 있습니다. 판매자 공개판을 읽는 호스트가 개인 관심 등록 때의 판과 비교해야 합니다. 위 개인 DB 예시는 상품 원본을 직접 관찰하는 별도 경로입니다.

## 자사 매장으로 바꾸기

- 판매자나 신뢰하는 수집기가 확인한 **현재** 공개 상품 배열을 사용합니다. 같은 매장·통화·배송 조건을 유지합니다. `--file`은 등록한 경로의 내용을 읽습니다. 매번 실제로 갱신된 파일인지 공급자가 확인해야 합니다. 파일 안의 오래된 가격을 자체 판별하지 못합니다. 한 시점의 여러 페이지를 서로 다른 판으로 넣지 마세요.
- 직접 조회는 운영자가 허용한 매장에 한해 `--file products.json` 자리에 `--store https://shop.example`을 넣고 실제 신뢰하는 호스트로 교체합니다. 이 옵션만 외부 GET을 수행합니다. 기본 경로는 `/wp-json/wc/store/v1/products`입니다. 리디렉션, 별도 포트, 하위 경로, 사용자 인증은 지원하지 않습니다. 외부 입력이 임의로 주소를 고르게 하지 마세요.
- 전체 목록을 쓰면 개인의 관심 ID를 보낼 필요가 없습니다. `--include 11 12`는 지정 ID를 매장과 접근 로그에 남길 수 있습니다. 해당 노출에 동의하거나 판매자가 공통 목록을 만들 때만 사용하세요. 최대 100개씩 요청하며 여러 요청이 필요하면 전체를 두 번 읽어 대조합니다. 동시 편집에 대한 완전한 일관성은 보장하지 않습니다.
- `--fee`는 검증한 배송료(원), `--until`은 판매자가 확인한 종료 시각(Unix 초)입니다. 모르면 등록을 미루세요. 배송료가 바뀌면 해당 판에 `step --db buyer.db --fee 5001`처럼 갱신합니다. 기한이 달라지면 기존 관심을 취소하고 새 동의로 시작합니다. 품절 후 가격 변화만으로 재할인을 확정하지 않습니다.
- 정해진 간격으로 읽으려면 `follow --db buyer.db --interval 300 --rounds 12`를 실행합니다. 첫 회는 즉시 읽으며 후보, 철회, 만료, 오류 또는 횟수 소진 시 끝납니다. 매장 조회 정책을 따르세요. 전원이 꺼진 동안 다른 수집기가 저장하지 않은 변화는 복구할 수 없습니다.
- 첫 판에서 ID와 SKU가 유일해야 하며, 이후 둘 중 하나가 달라지면 미상입니다. KRW 단품, 옵션 없음, 예약 판매 없음, 가격은 정수 원, SKU와 매장 이름은 영문·숫자·밑줄·붙임표 1~48자입니다. 최대 1,000개, 응답당 4 MiB, 한 번 순회 16 MiB입니다. 동일한 내용은 128판 한도를 소모하지 않습니다. 새 상품·한도 소진 시 새 실험을 시작합니다.

## 화면을 관리하는 비서의 책임

`review --db buyer.db`는 신뢰하는 비서 호스트의 표준 입출력 연동용입니다. 한 줄 JSON으로 요청을 받아 한 줄씩 답합니다. 비공개 로그, DB, 카트, 토큰을 판매자에게 보내지 마세요. 일반 채팅창에 카트를 붙여 넣지 마세요.

1. `cart`를 받으면 지정한 매장·상품·사용자 세션을 확인하고 같은 세션에서 방금 조회한 기존 카트의 JSON 본문을 보냅니다. 주문이나 담기를 실행하지 않습니다. 지금은 한국 04524, 선택된 단일 정액 배송, 원화 단품 1개, 쿠폰·세금·추가 비용 없음만 검증합니다. 상품 확인 후 2.5초 안이면서 행사 마감 전이어야 합니다. 호스트가 원본 출처를 보증해야 합니다.
2. `show`를 받으면 `before_ms` 전에 최신 동의와 기한을 다시 확인합니다. 같은 `ticket`을 두 번 표시하지 않도록 화면과 영수증을 관리합니다. 실제 표시가 확인된 경우에만 `ticket, sku, reason, total, seq, shown_ms` 여섯 필드를 돌려줍니다. 시각은 Unix 밀리초입니다. 응답이 불확실하면 `null`로 보류합니다.
3. 재시작 뒤 `lookup`이 오면 같은 표의 기존 영수증 또는 확인된 미표시라면 `null`을 답합니다. 기록을 확인할 수 없는 경우 자동 재표시하지 마세요. `done`이면 종료합니다. 철회와 표시가 경쟁하지 않도록 호스트가 순서를 관리해야 합니다.

실제 장치의 백그라운드 서비스, 알림 권한 획득, 로그인, 카트 변경과 푸시는 포함하지 않습니다. 예시는 화면 표시 전 단계까지 독립 실행됩니다.
