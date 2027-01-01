# 비서 여러 개가 같은 할인을 확인할 때

한 기기에서 같은 상품과 행사 회차를 감시하는 비서들이 검산 권한을 나눠 씁니다. 먼저 권한을 얻은 작업자만 현재 재고와 가격을 확인합니다. 다른 작업자는 기다렸다가 등록과 권한 상태를 다시 읽습니다.

이 도구는 **로컬에서 검산 결과를 한 번 채택할 권한**을 관리합니다. 기기가 꺼져 있을 때 켜 주거나, 검산과 화면 표시를 한 번에 보장하거나, 주문을 실행하는 기능은 없습니다.

## 1. 기기 안에 예시 원장 준비하기

Linux와 Python 3.10 이상이 필요합니다. 압축을 풀고 `agent.py`, `review.py`, `wait.py`, `lease.py`, `share.py`, `openclaw.cjs`, `shared.cjs`를 같은 폴더에 두세요. 아래는 Bash에서 비어 있는 실습 폴더를 새로 만드는 예입니다.

```bash
mkdir -m 700 onecheck-demo && (
  umask 077
  set -C
  /usr/bin/python3 -I -B -S agent.py example > onecheck-demo/w.json
)
/usr/bin/python3 -I -B -S agent.py check onecheck-demo/w.json
```

생성 직후에는 OW-A가 대상이고 1분 뒤에는 OW-B도 포함됩니다. 예시는 10분 뒤에 마감합니다. 다시 실습할 때는 새 폴더를 쓰세요. `work.db`는 첫 검산 요청 때 자동으로 만듭니다. 각 사용자의 개인 폴더를 분리하고, 같은 사용자와 감시 조건을 공유하는 세션은 **동일한 DB와 등록 파일**을 가리키도록 하세요. DB 폴더는 본인 소유이며 권한은 0700, DB 파일은 0600으로 유지하세요. 심볼릭 링크나 공유 드라이브를 사용하지 마세요.

## 2. 행사와 등록의 기준 맞추기

| 값 | 기기에서 정할 규칙 |
| --- | --- |
| `sku` | 해당 기기 안에서 상품을 구분하는 고유 코드입니다. |
| `event` | 매장과 행사 회차를 구분하는 별칭입니다. 가격표를 다시 받거나 세션을 재시작해도 같은 행사라면 유지합니다. 새 회차에만 새 값을 넣습니다. |
| `receivedAt` | 해당 등록 정보가 수신된 Unix 밀리초입니다. 행사 별칭과 함께 기록하고, 등록을 교체할 때 이전과 다른 실제 수신 시각을 사용합니다. |

두 코드는 영문자나 숫자로 시작하는 1~64자의 영문자, 숫자, 점, 밑줄, 붙임표 조합입니다. 판매자와 회차를 신뢰하는 로컬 앱이 연결해야 합니다. 재시도마다 임의의 별칭을 만들면 중복 억제가 작동하지 않습니다. 다른 사용자의 관심사를 같은 키로 묶으면 필요한 확인까지 막을 수 있습니다.

등록 파일은 `agent.py example`과 같은 UTF-8 JSON입니다. `format`은 `OfferWatch-Recheck-1`, `watches`는 0~128개 항목의 배열이며 전체 64KiB 이내입니다. 상품마다 위의 `sku`, `receivedAt`과 다음 값을 넣습니다. 행사 별칭은 등록 파일에 추가하지 않고 기기의 별도 정보로 관리합니다.

- `state`에는 등록 시 `active`, 철회 시 `revoked`, 확인을 마치면 `checked`를 넣습니다.
- `until`은 마감 Unix 밀리초이고 `cost`는 확인에 걸리는 예상 시간 0~60,000ms입니다. 지금부터 시작해 마감과 동시에 끝나는 경우는 늦습니다.
- `hint`에는 판매자가 공개한 `reviewAt` 필드 하나만 둡니다. 절대 시각인 Unix 밀리초 또는 아직 모르면 `null`을 사용하세요. 선점 명세는 넘기지 않습니다.

등록을 수정할 때는 새 파일을 완성한 뒤 원래 파일과 한 번에 교체하세요. 여러 작업자가 임의로 등록 파일을 덮어쓰지 않도록 쓰기 담당을 한 곳에 두세요. 이 도구는 시계, 판매자 인증, 행사 별칭, 원장의 갱신 순서를 기기 앱에 의존합니다.

## 3. OpenClaw 세션에 연결하기

Node 24.19.0과 OpenClaw 2026.12.12의 세션 MCP 런타임에서 확인했습니다. 아래 CommonJS 예제에서 `cfg`의 서버를 세션 생성 전에 등록하세요. 이미 세션이 있다면 세션의 `prices` 서버가 같은 파일을 읽는지 확인하세요. `shared.cjs`는 호스트에서 불러 쓰는 모듈입니다. 실제 게이트웨이 설정을 바꾸지 않습니다.

```js
const fs = require("node:fs");
const { resolve } = require("node:path");
const { setTimeout: delay } = require("node:timers/promises");
const one = require("./shared.cjs");
const file = resolve("onecheck-demo/w.json");
const db = resolve("onecheck-demo/work.db");
const cfg = { mcp: { servers: { prices: one.server(file) } } };

// 실습 전용 고정 회차입니다. 실제 앱은 등록 정보와 이 대응표를 함께 갱신합니다.
const aliases = new Map(
  JSON.parse(fs.readFileSync(file, "utf8")).watches.map(row => [
    row.sku, { event: "demo-sale-1", receivedAt: row.receivedAt }
  ])
);

function watchSession(runtime, signal) {
  return one.listen(runtime, file, db, {
    name: "prices",
    limitMs: 15000,
    ttlMs: 2000,
    timeoutMs: 8000,
    waitMs: 500,
    signal,
    eventFor: sku => aliases.get(sku),
    async verify({ sku, event, until, signal }) {
      // 합성 예시입니다. 실제로는 이곳에서 읽기 전용 검산만 하세요.
      await delay(250, undefined, { signal });
      if (Date.now() >= until) return "retry";
      const available = 5 - 2;
      const total = 3 * 96000 + 4000;
      return available >= 3 && total <= 292000 ? "accept" : "reject";
    },
    onResult(result) {
      console.log(result.state, result.sku);
    }
  });
}
```

설정으로 만든 각 세션 런타임을 `watchSession`에 넘깁니다. 선택적으로 두 번째 인자에 `AbortController`의 신호를 전달할 수 있습니다. 각 런타임은 `readResource(name, uri)`를 제공해야 합니다. 기기가 재확인을 요청하면 어댑터는 `offerwatch://local/recheck`를 다시 읽고 검산 권한을 요청합니다. MCP는 읽기 전용입니다. 권한 DB는 로컬 하위 프로세스가 관리합니다.

- `eventFor`는 현재 행사 별칭과 수신 시각을 즉시 반환하는 함수입니다. 매핑이 없거나 자료가 일치하지 않으면 확인을 보류합니다.
- `verify`는 부작용 없는 검산만 수행하세요. `until`은 현재 작업자 권한이 끝나는 절대 시각입니다. `signal`이 취소되면 실행을 중단하도록 구현하세요. 이 함수에서 구매나 알림을 시작하면 작업자 인계로 중복이 생길 수 있습니다.
- `ttlMs`는 50~60,000ms입니다. 검산과 결과 저장에 걸리는 시간을 모두 고려하세요. 권한은 행사 마감 너머로 연장되지 않습니다. `waitMs`는 50~60,000ms입니다. 다른 작업자가 수행 중이면 권한 만료와 설정한 대기 간격 중 먼저 오는 시각에 다시 확인합니다.
- `timeoutMs`는 상품 하나의 대기와 검산, 결과 확정에 허용하는 시간입니다. `limitMs`는 기상 요청을 감시하는 시간입니다. 이미 시작한 검산은 나중에 끝날 수 있습니다. 동시에 처리하는 상품 수 `concurrency`는 1~8, 기본 2입니다.

## 4. 검산 결과와 처리 권한 구분하기

| 검산 함수의 반환 | 기기의 결과 | 다음 동작 |
| --- | --- | --- |
| `accept` | `won` | 해당 회차에서 한 번 얻는 처리 권한입니다. 실제 표시 직전에도 동의, 최신 결제 조건과 남은 시간을 확인하세요. |
| `reject` | `rejected` | 현 등록 상태에서는 반복하지 않습니다. 새 등록 정보에서는 다시 확인할 수 있습니다. |
| `retry` | `retry` | 다른 작업자가 다시 시도할 수 있게 권한을 놓습니다. 즉시 재실행이 필요하면 기기 앱이 새 요청을 시작하세요. |

`done`은 이미 처리 권한을 얻은 회차 또는 같은 상태에서 거절한 건입니다. `stale`은 철회나 등록 변경, 만료 등으로 더는 처리할 수 없는 경우입니다. `hold`, `timeout`, `cancelled`도 행동을 보류하세요. 한 건만 다시 확인할 때는 `one.check(runtime, file, db, sku, event, verify, { receivedAt })`에 같은 회차와 수신 시각을 전달할 수 있습니다.

같은 DB에 `won`이 저장되면 아직 `checked`를 쓰지 못하고 재시작해도 그 회차의 처리 권한은 다시 나오지 않습니다. 반대로 저장 직후 실제 표시 전에 앱이 종료되면 사용자가 보지 못했을 수 있습니다. 별도 수신 기록이 없으면 전달 성공으로 집계하지 마세요. 검산 도중 작업자가 사라지면 만료 뒤 다른 작업자가 같은 검산을 재수행할 수 있습니다.
