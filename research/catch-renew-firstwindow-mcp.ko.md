# 비서가 꺼져 있던 사이의 변경은 재구독 직후에 읽는다

2026년 12월 31일 UTC · [로컬 MCP 서버](../tools/offerwatch_renew_firstwindow_mcp.py) · [공개 신호](../tools/offerwatch_renew_firstwindow_signal.py) · [실제 SDK 시험](../tests/renew-firstwindow-mcp.cjs) · [단위 시험](../tests/test_catch_renew_firstwindow_mcp.py)

**판매자가 공개한 상품 한 개를 구독하고, 연결할 때마다 구독이 승인된 직후 현재 값을 한 번 읽는다.** 비서가 종료된 사이에 판매자가 21판을 22판으로 바꿨다. 두 프로토콜 모두 재접속 시 과거 변경 알림은 0건이었다. 즉시 읽으니 22판을 확인했고 다음 23판으로 바뀌자 갱신 통지 한 건을 받았다.

| 실측한 SDK 2.6.0의 프로토콜 | 최초 판 | 재연결 직후 읽은 판 | 과거 통지 | 다음 판 | 새 통지 |
|---|---:|---:|---:|---:|---:|
| [2025-11-25](https://modelcontextprotocol.io/specification/2025-11-25/server/resources) | 21 | 22 | 0 | 23 | 1 |
| [2026-07-28](https://modelcontextprotocol.io/specification/2026-07-28/server/resources) | 21 | 22 | 0 | 23 | 1 |

판매자의 확정 시각을 세 판 모두 같은 초로 맞췄다. 합계는 배송비 변동으로 100,000원 → 100,001원 → 100,000원이었다. 같은 23판을 한 번 더 교체했을 때 추가 통지는 없었다. 예산과 장바구니 필드를 붙인 잘못된 23판은 조회 오류가 났고 두 구독 모두 깨우지 않았다. 정정한 23판은 정상 수신했다. 고객 화면 표시나 실제 휴대전화 알림을 측정한 결과로 해석할 수 없다.

## 연결 순서

1. 비서가 로컬 표준입출력으로 서버를 시작한다. 서버는 판매자가 선택한 절대 경로의 공개 JSON 파일 한 개만 읽는다. 리소스 URI는 `offerwatch://local/board`다.
2. 구버전은 `resources/subscribe`, 신버전은 `subscriptions/listen`의 `resourceSubscriptions`에 이 URI를 지정한다. 승인 직후 `resources/read`로 같은 URI를 읽는다. `notifications/resources/updated`를 받을 때도 다시 읽는다.
3. 응답 본문은 `sku`, `currency`, `now`, `recent`, `ends` 다섯 필드다. 공개 대상은 테스트 단품 `INBOX-0`과 KRW다. 개인의 예산, 감시 동의, 마지막으로 본 순번, 비공개 장바구니와 인증값은 비서 쪽에 둔다.
4. [비서의 신호 판단](../tools/offerwatch_renew_firstwindow_signal.py)에서 유효 시각과 한도를 다시 검사한다. 알림 후보는 새 장바구니와 일치해야 한다. 과거 기록을 더 봐야 한다면 마지막 순번을 판매자와 공유할지 먼저 결정한다. 이 MCP 서버는 공개 파일 읽기와 갱신 통지만 맡는다.

서버는 구독 중 약 0.1초마다 파일 변경 여부를 확인한다. 빠른 여러 변경은 한 번의 읽기로 합쳐질 수 있다. 파일을 생성하는 판매자는 신뢰하는 로컬 폴더에서 완성된 파일을 같은 파일시스템 안에서 원자적으로 교체한다. 최대 16,384바이트이고 링크와 중복 JSON 키를 허용하지 않는다. 프로세스가 살아 있는 동안 순번 감소, 확정 시각 역행, 같은 순번에서 내용 변경을 거절한다. 같은 내용의 JSON 키 순서 변경은 허용한다.

서버를 다시 시작하면 이전 순번을 기억하지 않는다. 비서가 보관한 마지막 확인판과의 비교도 필요하다. 읽기에 실패하면 알림을 보류하고 재시도한다. 오류 상태에서 같은 판으로 복구해도 새 갱신 통지가 보장되지 않는다. 원본 판매자 확인, 원격 파일 배포, 고객 알림의 전송과 수신 확인은 이 시험 범위 밖이다.

## 실행 예시

다음 예시는 신뢰하는 실험 키트가 있는 디렉터리에서 합성 데이터를 만든다. 시각은 예시로 고정되어 있다. MCP 클라이언트는 마지막 줄을 서버 실행 명령으로 사용하고 두 파일 경로에 실제 절대 경로를 넣는다.

```sh
set -eu
kit="$(pwd -P)/OfferWatch-FirstWindow.zip"
dir="$(mktemp -d)"
dir="$(cd "$dir" && pwd -P)"
python3 -I -B -S "$kit" csv example > "$dir/example.csv"
python3 -I -B -S "$kit" csv public < "$dir/example.csv" > "$dir/next.json"
mv "$dir/next.json" "$dir/public.json"
python3 -I -B -S "$kit" mcp "$dir/public.json"
```

저장소에서 아래와 같이 검산한다. SDK 시험은 `artifacts/mcp`에 설치한 `@modelcontextprotocol/client` 2.6.0을 쓴다. 설치 위치는 `OW_MCP_DIR`로 바꿀 수 있다.

```sh
python3 -B -S -m unittest tests.test_catch_renew_firstwindow_mcp
node tests/renew-firstwindow-mcp.cjs
node tests/renew-firstwindow-mcp.cjs /absolute/OfferWatch-FirstWindow.zip
```
