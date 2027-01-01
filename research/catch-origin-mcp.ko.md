# 비서가 같은 가격의 새 행사 소식을 받는 방법

2026년 12월 29일 · [판매자 실습](../pilot/catch-origin.ko.md) · [MCP 서버](../tools/offerwatch_catch_origin_mcp.py) · [표준 라이브러리 검사](../tests/test_catch_origin_mcp.py) · [SDK 검사](../tests/catch-origin-mcp.cjs) · [회차 판정의 한계](catch-origin-adoption.ko.md)

**판매자가 공개한 행사 JSON 한 개를 비서가 로컬에서 구독할 수 있다.** 상품의 가격이 99,000원으로 같아도 새 관측과 함께 회차가 E1에서 E2로 바뀌면 비서가 갱신 신호를 받고 게시판을 다시 읽는다. 알림을 요청한 상품, 예산과 지난 처리 기록은 기기에서만 대조한다. 판매자가 바꾼 회차 자체로는 표시를 승인하지 않는다.

## 가상 매장에서 연결하기

Python 3.11 이상의 POSIX 환경에서 저장소 최상위 폴더를 사용한다. 아래 명령은 판매자의 기록과 공개 파일을 서로 다른 폴더에 만든다. `native`는 이 가상 매장이 처음 쓰는 혜택 번호마다 별도 행사를 연다는 가정이다.

```sh
work=$(mktemp -d)
work=$(cd "$work" && pwd -P)
mkdir "$work/seller" "$work/public"
python3 -B -S -m tools.offerwatch_catch_origin sample first > "$work/seller/first.json"
python3 -B -S -m tools.offerwatch_catch_origin sample second > "$work/seller/second.json"
python3 -B -S -m tools.offerwatch_catch_origin open "$work/seller/shop.db" native "$work/seller/first.json" > "$work/seller/initial.json" &&
  python3 -B -S -m tools.offerwatch_catch_origin export "$work/seller/shop.db" "$work/public/board.json"
printf '%s\n' "$work/public/board.json"
```

MCP 호스트에서 작업 폴더를 저장소 최상위로 지정하고 다음 두 형식 중 하나로 실행한다. `PUBLIC_FILE`에는 위 명령이 출력한 절대 경로를 넣는다. 경로에 심볼릭 링크가 있으면 연결을 거부한다. 배포 파일을 사용한다면 두 번째 형식의 `OfferWatch-Origin.zip`을 해당 파일의 절대 경로로 바꾼다. **서버에는 공개 파일만 읽을 수 있는 환경을 제공한다.** 이 프로그램 자체가 운영체제의 파일 접근 권한을 나누지는 않는다.

```sh
python3 -B -S -m tools.offerwatch_catch_origin mcp PUBLIC_FILE
python3 -I -B -S OfferWatch-Origin.zip mcp PUBLIC_FILE
```

1. 호스트가 `resources/list`로 유일한 리소스 `offerwatch://local/board`를 찾는다. 2025-11-25 연결에서는 초기화 후 `resources/subscribe`, 2026-07-28 연결에서는 `subscriptions/listen`의 `resourceSubscriptions`로 해당 URI를 구독한다. 구독 직후 `resources/read`로 기준 자료를 읽는다.
2. 판매자는 첫 번째 셸에서 아래 명령으로 검증된 다음 자료를 같은 디렉터리에서 교체한다. 변환이 실패하면 갱신을 멈추고 기존 자료의 신선도를 다시 판단한다.

```sh
python3 -B -S -m tools.offerwatch_catch_origin publish "$work/seller/shop.db" "$work/seller/second.json" > "$work/seller/latest.json" &&
  python3 -B -S -m tools.offerwatch_catch_origin export "$work/seller/shop.db" "$work/public/board.json"
```

3. `notifications/resources/updated`에는 URI와 해당되는 경우 구독 ID만 들어간다. 비서는 다시 읽은 공개 자료에서 관심 등록 이후의 새 회차인지 확인한다. 동의 철회, 마감, 재고, 배송비 포함 총액과 직전 처리 여부는 별도로 확인한다. 해제할 때는 구형 연결의 `resources/unsubscribe` 또는 신형 연결의 구독 취소를 사용한다.

## 실제로 확인한 범위

```sh
python3 -B -m unittest discover -s tests -p 'test_catch_origin_mcp.py'
node tests/catch-origin-mcp.cjs
```

표준 라이브러리 검사 9건을 통과했다. 설치돼 있던 `@modelcontextprotocol/client` 2.6.0과 Node.js 24.19.0으로 소스 실행과 임시 Python zipapp 실행을 각각 확인했다. SDK가 없으면 두 번째 명령은 설치 없이 건너뛴다. 명령의 마지막 인자로 배포 파일 경로를 추가하면 그 파일을 검사한다.

| 한 번의 SDK 실행에서 확인한 값 | 2025-11-25 | 2026-07-28 |
| --- | ---: | ---: |
| 정상 읽기 | 4 | 4 |
| 개인 필드가 추가된 자료 거부 | 1 | 1 |
| 같은 가격의 새 회차 갱신 신호 | 1 | 1 |
| 같은 자료 재게시 또는 구독 취소 후 추가 신호 | 0 | 0 |

구독 중 0.1초 간격으로 파일 변화를 확인한다. 같은 연결 안에서 상점·채널 변경, 과거 자료, 같은 관측 시각의 다른 내용은 거부한다. 허용된 공개 코드에 개인정보를 넣었는지까지 판별할 수는 없다. 운영자는 공개 전 코드와 게시 권한을 확인해야 한다.

이 리소스는 최신 한 판만 제공한다. 빠른 연속 교체 사이의 중간 행사, 연결이 끊긴 동안의 변경 이력, 프로그램 재시작 이전의 시각은 복원하지 않는다. 새로 연결한 비서는 최신 자료를 읽고 기기에 보관한 시각과 비교해야 한다. 실패하거나 오래된 자료는 표시를 보류한다. 이번 검사는 로컬 비서 클라이언트까지의 신호와 읽기를 측정했다. 실제 고객에게 표시하거나 주문을 진행하지 않았다.
