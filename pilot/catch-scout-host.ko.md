# OpenClaw가 다시 연결됐을 때 놓친 할인을 확인하는 법

**공개 가격표는 OpenClaw에서 읽고 관심 조건과 마지막으로 확인한 이력은 기기에서 보관합니다.** 99,000원이던 책이 연결이 끊긴 사이에 120,000원으로 올랐다가 99,000원으로 돌아왔습니다. 복귀 전후의 가격만 보면 변화가 없습니다. 세 행을 모두 읽은 기기는 사용자가 정한 100,000원 한도를 다시 통과했다는 사실을 찾았습니다.

## 어떤 경로를 쓸까요

| 필요한 동작 | 실행할 곳과 방법 |
| --- | --- |
| 설치나 설정 없이 먼저 시험 | Linux, Python 3.11 이상에서 `python3 -I -B -S OfferWatch-Scout.pyz demo`를 실행합니다. 가상 가격표의 변경 신호를 일부러 무시하고 파일로 복구하는 실습입니다. |
| 비서가 요청할 때마다 공개 자료 읽기 | OpenClaw에 아래 표준 입출력 서버를 연결합니다. 가격표만 조회합니다. |
| 짧은 할인도 계속 감시 | 신뢰하는 기기 앱이 `scout`을 직접 실행합니다. 자체 MCP 구독과 약 300ms 간격의 파일 상태 확인을 함께 사용합니다. |
| 기기의 공개 파일만으로 감시 | 같은 기기에서 `local`을 실행합니다. MCP 없이 약 300ms 간격으로 파일 상태를 확인합니다. |

파일을 실제 매장과 동기화하는 과정은 별도로 필요합니다. 300ms는 상태 확인 간격입니다. 기기나 파일 동기화가 멈추면 제때 발견할 수 없습니다.

## 공개 가격표 연결

1. 공개 자료만 놓는 전용 폴더를 만듭니다. 판매자가 검증한 같은 배송 조건의 전체 가격표를 사용하세요. 아래 명령은 빈 실습 폴더에서 합성 가격표를 한 번 만드는 예입니다.
2. [OpenClaw MCP 연결 안내](https://docs.openclaw.ai/tools/mcp)에 따라 설정 화면에서 Stdio를 선택합니다. 아래는 실습용 설정의 형태입니다. 실제 실행 파일과 가격표의 절대 경로로 바꾸고 허용할 세션만 선택하세요. 개인 DB, 관심 상품, 한도, 토큰을 서버 인자에 넣지 않습니다.
3. `shop`의 리소스 목록에 `offerwatch://local/latest`와 `offerwatch://local/journal`이 있는지 확인합니다. 공개 도구 수는 0입니다. 호스트의 권한 정책이 리소스 조회를 허용해야 합니다.

```sh
umask 077
printf '%s\n' '{"BOOK":99000}' | python3 -I -B -S OfferWatch-Scout.pyz post Store public.jsonl
```

```json
{
  "mcp": {
    "servers": {
      "shop": {
        "command": "/usr/bin/python3",
        "args": ["-I", "-B", "-S", "/opt/shop/OfferWatch-Scout.pyz", "mcp", "Store", "/opt/shop/public.jsonl"],
        "enabled": true
      }
    }
  }
}
```

[OpenClaw 연결 수명과 필터](https://docs.openclaw.ai/cli/mcp/registry)에 따르면 서버 연결은 세션 동안 유지될 수 있고 유휴 만료를 설정할 수도 있습니다. 세션이 살아 있어도 가격 갱신 구독 여부를 별도로 확인하세요. [MCP 2025년 리소스 구독](https://modelcontextprotocol.io/specification/2025-11-25/server/resources)은 선택 기능입니다. [2026년 표준 입출력 재연결 규칙](https://modelcontextprotocol.io/specification/2026-07-28/basic/patterns/subscriptions)에 따라 연결을 다시 열면 `subscriptions/listen`도 다시 보내야 합니다.

## 기기에서 감시하기

신뢰하는 호스트가 사용자의 명시적 동의로 이미 `enroll`한 감시 하나를 30초간 실행하는 예입니다. 두 명령 중 하나만 사용하세요. 기기 DB는 공개 폴더 밖에서 소유자만 읽고 쓰도록 보관합니다.

```sh
python3 -I -B -S OfferWatch-Scout.pyz scout Store public.jsonl 30 "$HOME/private/BOOK.db"
```

```sh
python3 -I -B -S OfferWatch-Scout.pyz local Store public.jsonl 30 "$HOME/private/BOOK.db"
```

- [OpenClaw의 백그라운드 실행 안내](https://docs.openclaw.ai/gateway/background-process)에 따르면 명령이 출력 한 줄을 쓸 때마다 새 비서 대화가 시작되지는 않습니다. 종료 시 후속 대화가 시작될 수 있고 출력 일부가 전달될 수 있습니다. 따라서 개인 출력은 신뢰하는 기기 앱이 직접 즉시 읽으세요. 짧은 할인이라면 명령이 끝날 때까지 기다리는 사이에 마감될 수 있습니다.
- 새 연결에서는 최신 안내 → 공개 원문 → 최신 안내 순서로 읽습니다. 매장과 마지막 시각, 행 수, 마지막 LF 포함 바이트 길이와 SHA-256을 확인하고, 기기가 기억한 앞부분이 그대로인지 대조합니다. 앞부분이 바뀌거나 짧아졌으면 보류합니다. 파일 일치 여부만으로 매장의 신원이나 가격의 최신성을 확인할 수는 없습니다.
- `fetch`는 원문을 새로 대조할 한 번의 기회입니다. 즉시 실제 매장 저장 시각, 행사 종료, 최신 원문과 동의를 확인합니다. `verify`가 `checkout`을 반환할 때만 새 장바구니를 확인합니다. `finish`가 반환하는 후보도 표시 직전 재검증이 필요합니다. 철회하면 기기의 감시와 대기 중인 표시를 함께 취소합니다.

## 설치본에서 실제로 확인한 범위

OpenClaw 2026.12.12와 내장 MCP SDK 2.4.0에서 새 Node 프로세스 네 개로 세션을 각각 열었습니다. 총 15회 리소스를 읽었습니다. 원문을 기기에 넘겨 기기별 SQLite 감시를 별도 Python 프로세스에서 복원했습니다. 호스트의 내부 런타임을 쓴 호환성 실험이며 독립적인 비서의 판단, 모델 호출, 개인 설정, 실제 알림을 포함하지 않습니다.

| 같은 파일 경로를 새 세션에서 읽은 조건 | 기기 결과 |
| --- | --- |
| 첫 행의 책과 둘째 행에 처음 등장한 상품 | 각각 한 번씩 `fetch` |
| 같은 책의 조회권을 다시 요청 | `claimed` |
| 사용자가 철회했거나 기한을 놓쳤거나 하락 뒤 등록 | 각각 `withdrawn`, `too_late`, `waiting` |
| 첫 가격만 바꾼 자료를 제공하고 이후 원래 기록으로 복원 | 두 번 모두 `conflict` |

네 번째 세션에서는 리소스 조회 후 파일을 두 번 교체하고 매번 300ms 기다렸습니다. 직접 다시 읽기 전까지 3회였던 읽기 수는 다시 읽은 뒤 6회가 됐습니다. 중계기에서 센 `resources/subscribe`와 `subscriptions/listen` 요청은 각각 0회였습니다. 이 결과는 이 버전의 목록·조회 경로에 한정됩니다.

기록된 실험은 Scout가 사용하는 Wake 실행 파일을 고정했습니다. 가상 시계와 합성 가격으로 판정 순서를 확인했습니다. 프로젝트 폴더에서 `python3 -B -S -m optional.catch_scout_host`로 저장 결과를 검증할 수 있습니다. 같은 버전의 OpenClaw와 Node, Bubblewrap이 설치된 Linux에서 `--replay`를 붙이면 네트워크와 개인 설정을 분리한 상태로 실험을 반복합니다.
