# 비서가 꺼져 있던 사이의 배송비 인상을 MCP로 확인하기

처음과 마지막에 본 책 가격이 모두 99,000원입니다. 중간에 배송비가 3,000원 올랐다가 돌아왔습니다. 이 실습에서는 로컬 MCP 서버를 계속 켜 두고 **가격을 동기화하는 Node.js 비서만 끕니다.** 비서가 돌아와 두 가격을 복구하면 MCP 서버가 한 번만 변경을 알립니다.

## 압축을 푼 폴더에서 실행하기

Linux, Python 3.12 또는 3.14, 표준 SQLite, Node.js 24, `openssl` 명령과 `/proc/self/fd`를 사용합니다. 같은 폴더에 `catch_signal_bridge.py`, `catch_signal_node.py`, `catch_signal_node.cjs`, `catch_signal_lab.py`, `OfferWatch-Sync.pyz` 다섯 파일이 필요합니다.

```sh
python3 -I -B -S catch_signal_bridge.py
```

약 3초 동안 임시 매장과 기기에서 과거 시각의 가상 데이터를 주고받습니다. 임시 HTTPS 서버는 127.0.0.1에서만 열립니다. 실제 계정, 모델 호출, 외부 접속, 화면 표시나 주문은 없습니다. 프로그램이 끝나면 임시 파일과 인증서를 지웁니다.

## 결과 읽기

`status`가 `checked`이면 다음 네 번의 읽기에서 매번 안내 정보와 실제 가격 이력을 대조했습니다. 출력의 `lines`는 순서대로 `[1,1,3,3]`입니다.

| 시점 | 매장 관측 수 | MCP로 읽은 관측 수 | 의미 |
|---|---:|---:|---|
| 비서가 최초 동기화를 마친 직후 | 1 | 1 | 상품가 95,000원과 배송비 4,000원을 확인했습니다. |
| 비서가 꺼진 동안 배송비가 7,000원으로 올랐다가 돌아온 뒤 | 3 | 1 | MCP 서버는 켜져 있어도 기기 사본에는 첫 가격만 있습니다. |
| 비서가 다시 켜지고 동기화를 마친 뒤 | 3 | 3 | MCP 클라이언트가 변경 통지를 한 번 받고 이력을 다시 읽어 102,000원과 99,000원을 확인했습니다. |
| MCP 서버도 재시작하고 다시 구독한 뒤 | 3 | 3 | 새 변경 통지가 없어도 기존 사본과 일치하는지 확인했습니다. |

- `sync=2`는 비서가 매장과 동기화한 횟수입니다. `subscriptions=2`는 두 MCP 프로세스가 구독을 승인한 횟수입니다. `updates=1`은 기기 사본 변경 통지 수, `added=2`는 새 관측 수입니다.
- `totals=[99000,102000,99000]`은 복구한 이력에서 읽은 책의 배송 포함 총액입니다. 매장 원본, 비서의 사본, MCP가 돌려준 본문을 독립적으로 작성한 예시 바이트와 대조합니다. 마지막 SHA-256은 `93029f09d182a350b411181ccdc0aa2f1d53d5f745f73b7e8042cf269d83581c`입니다. 이 실습은 동봉된 `Store.jsonl`과 관측 시각이 다릅니다.
- 같은 기기의 별도 가상 감시에서 한도를 10만 원으로 정하고 인하 전에 철회합니다. 철회 확인에는 예시용 시계를 씁니다. 복구와 MCP 재시작 후에도 `withdrawal=withdrawn`, `checkouts=0`, `displayed=false`입니다. 과거 가격은 현재의 할인 근거로 쓸 수 없습니다.

`hold permission`이 나오면 파일 접근과 로컬 통신 권한을 확인하세요. `hold`와 종료 코드 2는 필수 파일이나 프로그램 누락, 응답 지연, 이력 불일치 등으로 실습을 보류했다는 뜻입니다. 비서 프로세스 하나의 동작 시간을 1초로 제한하므로 느린 컴퓨터에서는 시간을 넘길 수 있습니다.

## 자체 비서에 적용할 때의 경계

1. 비서가 미리 신뢰한 매장과 동기화한 뒤, 기기 폴더에 저장한 `.prices.jsonl`과 수신 영수증을 대조합니다. 실습은 `OfferWatch-Sync.pyz mcp Store` 뒤에 이 사본의 절대 경로만 지정합니다. 기기 폴더 전체, 감시 DB, 개인 예산과 인증서를 공개하지 않습니다. 이 예제에는 도구 호출이 없습니다.
2. [MCP 2026-07-28 표준 입출력](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/stdio)에서 `server/discover`로 리소스 구독 지원을 확인합니다. [구독 요청](https://modelcontextprotocol.io/specification/2026-07-28/basic/patterns/subscriptions)은 `subscriptions/listen`의 `notifications.resourceSubscriptions`에 `offerwatch://local/latest`만 넣습니다. 승인된 필터와 구독 ID를 확인하고 같은 ID의 변경만 받습니다. 서버를 다시 띄울 때마다 재구독합니다.
3. 승인 직후와 변경 통지 직후에 [리소스 읽기](https://modelcontextprotocol.io/specification/2026-07-28/server/resources)로 `offerwatch://local/latest`, `offerwatch://local/journal`, 다시 `offerwatch://local/latest`를 읽습니다. 두 안내가 일치해야 하며 매장 코드, 마지막 관측 초, 행 수, 바이트 수와 지문이 본문과 일치해야 합니다. 읽는 도중 변경되면 이 실습은 멈춥니다.
4. 서버를 재시작하면 그 서버가 이전에 읽은 내용을 기억하지 않습니다. 비서가 마지막으로 검증한 이력을 보관하고 새 본문의 앞부분과 직접 대조해야 합니다. 실제 매장에서도 시각과 내용이 같았는지, 새 가격으로 결제할 수 있는지는 별도 검증 대상입니다. 이 실습은 합성 예시 전용이며 실제 고객 알림이나 구매를 승인하지 않습니다.

저장소에서는 `optional` 폴더에서 같은 명령을 실행할 수 있습니다. 루트에서 `python3 -B -m unittest tests.test_catch_signal_bridge`를 실행하면 구독, 변경된 과거 행, 잘못된 본문과 철회를 확인합니다. 기기 안에서 임시 HTTPS 사용이 가능하면 환경 변수 `CATCH_STORE_SCALE=1`을 설정해 압축 해제 환경의 전체 실습도 포함하세요.
