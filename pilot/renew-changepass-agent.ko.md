# 두 번째 가격 확인이 꼭 필요한 상품 고르기

한 번 승인한 할인 후보를 나중에 표시할 때 판매자의 공개 변경표를 참고합니다. 기준판부터 지금까지 변경이 없었다는 근거가 있고 개인 조건도 그대로라면 최초 검산을 재사용합니다. 가격이나 재고가 한 번이라도 바뀌었거나 근거가 부족하면 판매처의 최신 조건을 다시 검산합니다.

QueueOnce의 기기 등록 확인, 철회 처리, 표시권 제한은 그대로 적용합니다. 변경표만 읽고 화면을 열면 안 됩니다.

## 1. 어떤 자료를 신뢰할 수 있나요?

| 입력 | 준비할 곳과 내용 |
| --- | --- |
| `base` | 기기가 최초 검산 시 보관한 매장 범위 `scope`, 고정 순서의 상품 목록 `skus`, 판번호 `seq`, 해당 시각 `at`, 승인 근거 만료 `until` |
| `head` | 변경표와 별도로 기기가 방금 확인한 신뢰할 수 있는 매장 최신판의 `scope`, `seq`, `at` |
| `signal` | 판매자가 묶음 전체에 동일하게 공개하는 `scope`, `from`, `to`, `through`, `bits`, `complete` |
| `watch` | 묶음 중 기기가 재검토할 상품 코드 배열. 판매자에게 보내지 않음 |

- 시간은 모두 Unix 밀리초입니다. 최신판은 `head.at`부터 3,000ms 미만, 승인 근거는 `base.until` 직전까지 유효합니다. 다음 판이면 시각도 증가해야 합니다. 같은 판이면 시각도 같고 변경 비트는 모두 0이어야 합니다.
- 묶음은 1~64개 상품입니다. 0번째 상품이 최하위 비트입니다. 16진수 소문자로 쓰고 왼쪽에 0을 채워 길이를 상품 수의 4분의 1을 올림한 값에 맞춥니다. 상품 4개 중 세 번째만 바뀌면 `4`, 첫 번째도 바뀌면 `5`입니다.
- 판매자는 기준판 다음부터 최신판까지 **각 판에서 바뀐 비트를 합쳐서** 제공해야 합니다. 잠시 품절됐다가 복귀한 상품도 표시합니다. 누락된 판이 있으면 `complete: false`로 보냅니다. `from`은 기준판, `to`는 최신판, `through`는 최신판 시각입니다.
- 매장, 상품 배열 또는 포함하는 가격 조건이 바뀌면 `scope`도 바꿉니다. 상품 코드와 범위 별칭은 영문자나 숫자로 시작하며 영문자, 숫자, 점, 밑줄, 붙임표만 쓰는 1~64자 문자열입니다. 대소문자만 다른 상품 코드는 함께 쓰지 않습니다.
- 변경표가 없거나 신뢰할 수 없으면 `signal: null`을 전달합니다. 이 도구는 판매자 신원, 서명, 실제 판의 누락 여부를 입증하지 않습니다. 판매자가 거짓으로 완전성을 선언하거나 변경 비트를 숨기면 형식 검사를 통과할 수 있습니다. `head`를 변경표에서 복사하면 지연된 표를 걸러낼 수 없습니다.

## 2. 비공개 실습 폴더 만들기

Linux와 Python 3.10 이상이 필요합니다. 압축을 푼 폴더에 `change.py`, `changepass.cjs`, `queueonce.cjs`, `openclaw.cjs`, `dispatch.py`, `share.py`, `lease.py`, `wait.py`, `agent.py`, `review.py`를 함께 두세요. 아래는 Bash 명령입니다.

```bash
mkdir -m 700 change-demo && (
  umask 077
  set -C
  /usr/bin/python3 -I -B -S agent.py example > change-demo/w.json
)
/usr/bin/python3 -I -B -S agent.py check change-demo/w.json
```

OW-A가 등록된 예시는 생성 후 10분 동안 유효합니다. 새 실습에는 새 폴더를 사용하세요. 한 사용자의 같은 감시 조건을 공유하는 세션끼리만 같은 QueueOnce 장부와 등록 파일을 사용합니다. OneCheck 장부는 재사용할 수 없습니다. 개인 장부와 승인 근거 파일은 본인 소유의 0700 폴더에 0600 권한으로 보관하세요.

## 3. OpenClaw에 연결하기

Node 24.19.0, OpenClaw 2026.12.12에서 검증했습니다. 아래 CommonJS 예제의 `cfg`로 두 세션에 읽기 전용 기기 리소스를 등록하세요. `readResource(name, uri)`를 제공하는 두 세션을 `await demo(checker, presenter)`에 넘깁니다. 실습은 합성 가격과 기기 내 화면 출력을 사용합니다. 기존 게이트웨이 설정은 바꾸지 않습니다.

```js
const fs = require("node:fs");
const { resolve } = require("node:path");
const q = require("./queueonce.cjs");
const cp = require("./changepass.cjs");
const file = resolve("change-demo/w.json");
const db = resolve("change-demo/queue.sqlite");
const receipt = resolve("change-demo/approval.json");
const cfg = { mcp: { servers: { prices: q.server(file) } } };
const opts = { name: "prices", ttlMs: 2500, timeoutMs: 8000 };

async function demo(checker, presenter) {
  const sku = "OW-A", event = "shop-7";
  const row = JSON.parse(fs.readFileSync(file, "utf8")).watches
    .find(w => w.sku === sku);
  const item = {sku, event, receivedAt: row.receivedAt};
  const base = {
    scope: "store-pack-v1", skus: ["OW-A", "OW-B", "OW-C", "OW-D"],
    seq: 11, at: Date.now(), until: row.until
  };
  const guard = "guest-quantity3-v1";
  const offer = {unit: 96000, shipping: 4000, fee: 0, stock: 5, held: 2, promo: true};
  function verify(req) {
    if (req.signal.aborted || Date.now() >= req.until) return "retry";
    const total = 3 * offer.unit + offer.shipping + offer.fee;
    const valid = req.sku === sku && req.event === event && offer.promo;
    return valid && total <= 292000 && offer.stock - offer.held >= 3
      ? "accept" : "reject";
  }

  const first = await q.stage(checker, file, db, item, verify, opts);
  if (first.state !== "queued") return first;
  fs.writeFileSync(receipt, JSON.stringify({...item, guard, base}),
    {flag: "wx", mode: 0o600});

  // 실습에서는 두 입력을 직접 만듭니다. 실제 앱은 별도의 최신판을 확인합니다.
  const head = {scope: base.scope, seq: 14, at: Date.now()};
  const signal = {
    scope: base.scope, from: 11, to: 14, through: head.at,
    bits: "4", complete: true
  };
  const pending = await q.pending(file, db, opts);
  if (pending.state !== "ready") return pending;
  const candidate = pending.items.find(i => i.sku === sku && i.event === event);
  if (!candidate) return pending;
  const plan = await cp.plan({base, head, signal, watch: [sku]}, opts);

  return cp.present(presenter, file, db, candidate, plan, {
    current() {
      const approved = fs.existsSync(receipt)
        ? JSON.parse(fs.readFileSync(receipt, "utf8")) : null;
      return {head, guard, approved};
    },
    verify,
    onDisplay(req) {
      if (req.signal.aborted || Date.now() >= req.until) throw new Error("표시 취소");
      console.log("기기 화면에 표시", req.sku);
    }
  }, opts);
}
```

예시에서 바뀐 상품은 OW-C입니다. OW-A는 `route: "reuse"`, `liveCalls: 0`으로 표시할 수 있습니다. 새 실습에서 `bits`를 `"5"`로 바꾸면 OW-A도 포함돼 `route: "live"`, `liveCalls: 1`이 됩니다. `liveCalls`는 최종 단계의 판매처 검산 횟수만 셉니다.

## 4. 실제 앱에서 바꿀 부분

1. `verify`는 합성 가격 대신 현재의 판매처, 상품, 행사, 할인 조건, 재고, 수량별 결제 총액과 동의를 확인하세요. 검산만 실행하고 `accept`, `reject`, 일시 장애 시 `retry`를 반환합니다. `AbortSignal`을 받으면 멈추세요.
2. 최초 `queued` 응답을 얻은 상품만 승인 근거를 보관하세요. 최초 승인과 파일 저장 사이에 꺼졌거나 근거가 사라졌다면 `approved: null`로 넘깁니다. 판매처의 현재 조건을 직접 확인할 수 없다면 보류하세요.
3. `current`는 호출할 때마다 최신 상태를 **동기적으로** 읽어야 합니다. 예제의 고정 `head`, `guard`는 실습용입니다. 앱에서는 별도로 갱신한 신뢰할 수 있는 최신판과 개인 조건의 현재 버전을 반환하세요. 최신판이 없으면 `head: null`로 재검산합니다. 동의가 철회됐거나 기기 상태를 모르면 `current` 전체가 `null`을 반환하도록 하고 등록 파일도 갱신하세요.
4. `guard`는 공개표가 다루지 않는 개인 조건의 버전입니다. 수량, 한도, 배송지, 회원 자격, 개인 쿠폰처럼 결과를 바꾸는 조건이 하나라도 달라지면 반드시 갱신하세요. 상품 코드와 같은 형식의 로컬 별칭을 사용합니다. 이를 보장할 수 없으면 승인 근거를 재사용하지 마세요.
5. `cp.plan`은 기기 안에서 공개표와 관심 목록을 비교합니다. `matched`여도 바뀐 상품은 검산합니다. `fallback`이면 전건을 다시 검산하고 `hold`이면 표시를 중단합니다. 같은 판과 묶음의 후보끼리 한 번 계산해 공유할 수 있습니다. 결과 객체는 현재 프로세스 안에서만 사용하며 재시작 후에는 다시 계산하세요.
6. `cp.present`는 QueueOnce가 최종 검산 권한을 맡긴 시점에만 재사용을 결정합니다. 기기의 실제 수신 시각과 승인 근거를 대조하고, 표시 직전에도 최신 조건을 확인합니다. 검산 도중 조건이 바뀌면 `retry` 또는 `stale`이 될 수 있습니다.

화면 출력은 `onDisplay`에서만 실행하세요. `won`은 표시 시도 권한이 소모됐다는 뜻입니다. `display: "skipped"`는 늦은 변경 등으로 생략, `"unconfirmed"`는 콜백 완료 미확인, `"returned"`는 정상 반환입니다. 어느 경우에도 반환값을 보고 다시 표시하지 마세요. 표시와 최종 확인 사이에는 여전히 작은 시간차가 있으므로 앱은 철회된 화면을 닫아야 합니다. 사용자 열람과 외부 전달은 별도 확인이 필요합니다.
