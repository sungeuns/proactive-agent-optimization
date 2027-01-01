# 검산과 화면 표시를 나누는 QueueOnce

같은 기기에서 할인 조건을 확인하는 비서와 사용자 화면을 담당하는 비서를 분리합니다. 검산 담당이 후보를 남기고 즉시 종료돼도 표시 담당은 기기에서 그 후보를 다시 찾을 수 있습니다. 여러 표시 세션에 같은 후보가 보여도 **새 검산을 통과하고 표시 권한을 얻은 한 곳에서만** 화면 함수를 호출합니다.

`queued`는 검산 후보 저장, `won`은 한 번의 표시 시도를 허용하는 기기 기록입니다. 사용자가 실제로 보았다는 영수증은 어느 쪽에도 없습니다. 자동 주문이나 메시지 전송은 지원하지 않습니다.

## 1. 새 기기 장부 준비하기

Linux와 Python 3.10 이상이 필요합니다. OpenClaw 2026.12.12와 Node 24.19.0에서 검증했습니다. 압축을 푼 폴더에서 `agent.py`, `review.py`, `wait.py`, `lease.py`, `share.py`, `dispatch.py`, `openclaw.cjs`, `queueonce.cjs`를 함께 사용합니다.

```bash
mkdir -m 700 queue-demo && (
  umask 077
  set -C
  /usr/bin/python3 -I -B -S agent.py example > queue-demo/w.json
)
/usr/bin/python3 -I -B -S agent.py check queue-demo/w.json
```

실습 파일은 생성 직후 OW-A가 검토 대상입니다. OW-B는 1분 후에 추가되며 예시 마감은 10분 뒤입니다. 새 실습은 다른 빈 폴더에서 시작하세요.

- `queue-demo/queue.sqlite`는 첫 검산 요청 때 생성됩니다. **이전 도구의 DB를 재사용하지 마세요.** 파일이 생기기 전 목록 조회는 `hold`입니다. 기기 내 본인 소유 비공개 폴더 0700과 DB 0600을 사용하세요.
- 같은 사용자와 감시 조건에 속한 모든 세션은 같은 등록 파일과 장부를 가리켜야 합니다. 계정이나 조건이 다르면 분리하세요. 네트워크 드라이브나 심볼릭 링크는 피하세요.
- 기기에서 `sku`는 상품, `event`는 판매처와 행사 회차를 구분하는 별칭입니다. 둘 다 영문자나 숫자로 시작하고 영문자, 숫자, 점, 붙임표, 밑줄만 쓰는 1~64자 문자열입니다. 같은 행사 내의 갱신과 재시작에서 회차 별칭을 유지하세요. 판매처, 쿠폰, 회차의 대응은 신뢰하는 앱이 검증해야 합니다.
- 등록 파일은 `agent.py example` 형식의 UTF-8 JSON이며 64KiB, 상품 128개 이내입니다. `receivedAt`은 기기 수신 시각, `hint.reviewAt`은 판매자가 제안한 검토 시각, `until`은 마감입니다. 모두 Unix 밀리초이며 미정인 검토 시각은 `null`입니다. `cost`는 검토 소요 예상치 0~60,000ms입니다. 마감과 동시에 끝나는 경우에는 시작하지 않습니다.
- 등록 상태는 `active`, 철회는 `revoked`, 확인 완료는 `checked`입니다. 쓰기 담당 한 곳이 완성한 파일을 한 번에 교체하세요. 새 등록판을 받을 때는 더 늦은 실제 `receivedAt`을 사용합니다. 행사 대응표도 함께 관리합니다.

## 2. 비서 두 역할 연결하기

아래 CommonJS 예제는 임시 실습 파일을 사용합니다. `cfg`에 정의한 서버를 각 세션 생성 시 등록하고 `readResource(name, uri)`가 있는 런타임을 함수에 넘기세요. 기존 게이트웨이 설정을 바꾸지 않습니다.

```js
const fs = require("node:fs");
const { resolve } = require("node:path");
const { setTimeout: delay } = require("node:timers/promises");
const q = require("./queueonce.cjs");
const file = resolve("queue-demo/w.json");
const db = resolve("queue-demo/queue.sqlite");
const cfg = { mcp: { servers: { prices: q.server(file) } } };
const opts = { name: "prices", ttlMs: 2000, waitMs: 400, timeoutMs: 8000 };
const rows = JSON.parse(fs.readFileSync(file, "utf8")).watches;
const aliases = new Map(rows.map(row => [
  row.sku, { event: "demo-sale", receivedAt: row.receivedAt }
]));

// 두 역할 모두 호출 때마다 최신 조건을 새로 확인합니다.
// 실습용 고정 가격입니다. 실제 앱은 신뢰하는 기기 자료를 읽어 검증하세요.
async function verify({sku, event, until, signal}) {
  await delay(100, undefined, {signal});
  if (signal.aborted || Date.now() >= until) return "retry";
  const price = {unit: 96000, shipping: 4000, fee: 0, promo: true, stock: 5, held: 2};
  const total = price.unit * 3 + price.shipping + price.fee;
  const valid = aliases.get(sku)?.event === event && price.promo;
  return valid && price.stock - price.held >= 3 && total <= 292000
    ? "accept" : "reject";
}

// 검산 담당은 기상 신호를 받아 후보만 남깁니다.
function runChecker(runtime, signal) {
  return q.listen(runtime, file, db, {
    ...opts, signal, limitMs: 15000, guardMs: 5000,
    eventFor: sku => aliases.get(sku),
    verify,
    onResult: result => console.log("검산", result.state)
  });
}

// 표시 담당은 세션 시작 시, 새 후보가 생겼을 때, 복귀 시 호출합니다.
async function refreshScreen(runtime, signal) {
  const options = {...opts, signal};
  const pending = await q.pending(file, db, options);
  if (pending.state !== "ready") return pending;
  const outcomes = [];
  for (const item of pending.items) {
    if (signal?.aborted) break;
    outcomes.push(await q.present(runtime, file, db, item, verify,
      ({sku, until, signal}) => {
        if (signal.aborted || Date.now() >= until) throw new Error("표시 취소");
        console.log("화면에 한 번 표시", sku);
      }, options));
  }
  return {state: "ready", outcomes};
}
```

실습에서는 검산 세션에서 `await runChecker(runtime)`를 실행한 뒤, 다른 세션에서 `await refreshScreen(runtime)`을 두 번 호출해 보세요. 첫 조회에서만 표시 함수가 실행되고 다음 조회에는 처리된 항목이 사라집니다. 첫 세션의 결과 통지를 놓쳐도 다음 표시 세션을 시작할 때 복구할 수 있습니다. 앱이 다시 실행되지 않으면 화면이 저절로 켜지지 않습니다.

## 3. 앱에서 확인할 경계

- `q.listen`은 실제 타이머와 원장 변경을 기다리고 읽기 전용 MCP 리소스 `offerwatch://local/recheck`를 다시 조회합니다. 이미 실행할 상품을 안다면 `q.stage(runtime, file, db, {sku, event, receivedAt}, verify, opts)`로 한 건만 검산할 수 있습니다. 이 역할은 표시 권한을 받지 않습니다.
- `q.pending`은 기기 DB에서 현재 판에 해당하는 후보를 읽습니다. 다른 세션이 검산 중인 항목도 나올 수 있습니다. 목록 자체로 표시하거나 검산을 건너뛰지 마세요.
- `q.present`는 검산을 맡을 권한을 얻은 뒤에만 `verify`를 호출합니다. 대기하면 일정 간격이나 권한 만료 때 MCP와 장부를 다시 확인합니다. `verify`에서는 총액, 수량, 판매처, 할인 코드와 행사 유효성, 사용자 동의를 최신 조건으로 확인하세요. 주문이나 알림 같은 부작용은 두지 마세요.
- `verify`는 `accept`, `reject`, `retry` 중 하나를 반환합니다. 일시 장애로 `retry`를 선택하면 다른 담당자가 재시도할 수 있습니다. `reject`는 현 판에서 반복하지 않습니다. 아직 표시권을 쓰지 않은 회차라면 더 최신 등록판으로 처음부터 검산할 수 있습니다. 이미 `won`인 회차는 새 판에서도 `done`입니다.
- `limitMs`는 기상 감시 기간입니다. `ttlMs`는 한 작업자의 권한 시간, `waitMs`는 대기 후 재확인 간격이며 둘 다 50~60,000ms입니다. `timeoutMs`는 한 상품을 처리하는 전체 시간 한도 1~86,400,000ms입니다. 두 검산은 각각 별도 시간이 걸립니다. `AbortSignal`이 취소되면 즉시 작업을 중단하세요.

## 4. 표시권과 표시 결과 해석하기

| 결과 | 앱이 해석할 내용 |
| --- | --- |
| `queued` | 최초 검산을 통과해 후보가 남았습니다. |
| `won`과 `display: returned` | 로컬 표시 함수가 정상 반환했습니다. |
| `won`과 `display: skipped` | 표시권이 소모됐지만 마지막 확인에서 표시를 건너뛰었습니다. |
| `won`과 `display: unconfirmed` | 표시 함수가 시작됐고 오류나 시간 초과 등으로 완료를 확인하지 못했습니다. |
| `done`, `stale`, `rejected` | 처리된 회차, 효력이 사라진 등록 또는 부적합한 조건입니다. |
| `hold`, `timeout`, `cancelled` | 결과가 불확실하거나 중단됐습니다. 화면을 띄우지 않습니다. |

**표시는 오직 `q.present`의 콜백에서만 실행하세요.** 반환값을 보고 직접 다시 표시하지 마세요. 최종 승인 후에는 MCP 재조회와 파일의 장치 번호, 아이노드, 크기, 수정·변경 시각을 확인합니다. 그 짧은 구간에 원장이 교체되면 다른 상품의 변경이어도 표시가 생략될 수 있습니다.

등록 확인, 표시권 기록, 화면 출력은 하나의 원자적 동작이 아닙니다. 마지막 확인 직후에도 조건이 바뀔 수 있습니다. 앱은 표시 직전 동의와 조건을 점검하고 표시 중 철회되면 닫아야 합니다. 권한 소모 후 앱이 중단되면 표시가 누락될 수 있습니다. 실패해도 같은 회차를 다른 별칭으로 다시 보내지 마세요.
