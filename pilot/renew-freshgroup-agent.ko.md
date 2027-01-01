# 여러 비서가 같은 공개 가격표를 한 번만 읽기

두 사람이 같은 매장 상품을 같은 시각에 확인해도 예산, 필요한 수량, 쿠폰 자격과 동의는 다릅니다. FreshGroup은 한 Node 프로세스 안에서 **아직 끝나지 않은 공개 묶음 조회**만 합칩니다. 이미 끝난 응답은 저장해 두지 않습니다. 표시 후보 장부와 표시 권한은 각 사용자의 QueueOnce가 관리합니다.

## 1. 함께 읽을 수 있는 자료의 범위

비서가 별도 경로로 확인한 최신 공개판 `head`에는 다음 네 값만 둡니다. 모두 일치하고 묶음 전체의 상품 배열과 순서도 같을 때에만 한 조회를 기다립니다.

| 필드 | 의미 |
| --- | --- |
| `scope` | 매장과 공개 가격 조건, 고정 상품 묶음을 구분하는 별칭입니다. 통화, 세금, 판매 조건, 상품 순서가 달라지면 새 값을 사용합니다. |
| `zone` | 모든 사람에게 동일한 배송비와 공급 조건을 적용하는 공개 구역입니다. 개인 주소를 넣지 마세요. |
| `seq` | 1 이상의 안전한 정수 판번호입니다. |
| `at` | 해당 판의 신뢰할 수 있는 관측 시각입니다. Unix 밀리초로 표시하며 3초 미만일 때만 사용합니다. |

판매처에서 읽은 공개 응답은 `{head, items}`입니다. `items`에는 사전에 정한 상품 1~64개를 매번 같은 순서로 모두 넣습니다. 각 항목에는 `sku`, 단가 `unit`, 주문당 배송료 `shipping`, 주문당 수수료 `fee`, 재고 `stock`, 선점 수량 `held`, 공개 행사 유효 여부 `promo`만 둡니다.

가격은 정수 원화이며 단가 1~999,999,999원, 배송료와 수수료 0~999,999,999원입니다. 재고와 선점은 0~9,999이고 선점이 재고를 넘지 않아야 합니다. `promo`는 참 또는 거짓입니다. 모든 상품 코드와 별칭은 영문자나 숫자로 시작하는 영문자, 숫자, 점, 밑줄, 붙임표 조합 1~64자입니다. 대소문자만 다른 상품 코드의 중복도 피하세요.

**로그인, 개인 할인액, 주소나 개별 배송 조합에 따라 원본 자체가 다르면 이 경로를 사용하지 마세요.** 그런 상품은 기기별로 `queueonce.cjs`의 `present`에서 직접 검산합니다. 개별 사용자에게만 보이는 응답에 다른 별칭을 붙여 공유하면 안 됩니다.

## 2. 기기 두 개 준비하기

Linux와 Python 3.10 이상이 필요합니다. 실험은 Node 24.19.0과 OpenClaw 2026.12.12에서 진행했습니다. ZIP을 푼 폴더에서 `freshgroup.cjs`, `queueonce.cjs`, `openclaw.cjs`, `dispatch.py`, `share.py`, `lease.py`, `wait.py`, `agent.py`, `review.py`를 함께 사용합니다.

```bash
mkdir -m 700 fresh-demo && (
  umask 077
  set -C
  for user in first second
  do
    mkdir -m 700 "fresh-demo/$user" &&
      /usr/bin/python3 -I -B -S agent.py example > "fresh-demo/$user/w.json"
  done
)
```

OW-A의 등록은 생성 직후부터 10분 동안 검토할 수 있습니다. 다시 실습할 때는 빈 폴더에서 시작하세요. 각 계정은 본인 소유의 비공개 폴더 0700과 장부 0600을 사용합니다. 다른 사용자의 등록, 선호, 장부, MCP 서버를 섞지 마세요. 예시의 두 폴더는 같은 운영체제 계정 안에 만든 모의 기기입니다.

## 3. 같은 상품, 1원 다른 예산으로 시험하기

CommonJS 예제입니다. `config("first")`와 `config("second")`를 각기 다른 세션에 지정한 뒤 `readResource(name, uri)`가 있는 두 런타임으로 `await demo(firstRuntime, secondRuntime)`을 실행하세요. 로컬 모의 가격표만 사용합니다. 실제 게이트웨이 설정을 바꾸지 않습니다.

```js
const { resolve } = require("node:path");
const fs = require("node:fs");
const { setTimeout: wait } = require("node:timers/promises");
const q = require("./queueonce.cjs");
const fg = require("./freshgroup.cjs");
const file = id => resolve("fresh-demo", id, "w.json");
const db = id => resolve("fresh-demo", id, "queue.sqlite");
const config = id => ({mcp: {servers: {[id]: q.server(file(id))}}});
const skus = ["OW-A", "OW-B"];
let reads = 0;
const source = fg.create(async (head, signal) => {
  reads++;
  await wait(600, undefined, {signal});
  return {
    head,
    items: skus.map(sku => ({
      sku, unit: 98000, shipping: 4000, fee: 0, stock: 5, held: 2, promo: true
    }))
  };
}, {timeoutMs: 1500, maxPending: 32});

async function candidate(runtime, id, cap) {
  const row = JSON.parse(fs.readFileSync(file(id), "utf8")).watches
    .find(w => w.sku === "OW-A");
  const event = "store-sale7";
  const item = {sku: row.sku, event, receivedAt: row.receivedAt};
  const initial = await q.stage(runtime, file(id), db(id), item,
    () => 70000 * 2 + 4000 <= cap ? "accept" : "reject", {name: id});
  if (initial.state !== "queued") throw new Error("새 실습 후보가 없습니다");
  const list = await q.pending(file(id), db(id));
  const next = list.items.find(i => i.sku === item.sku && i.event === event);
  if (!next) throw new Error("후보를 다시 확인하세요");
  return {runtime, id, cap, event, next};
}

async function demo(firstRuntime, secondRuntime) {
  const users = await Promise.all([
    candidate(firstRuntime, "first", 200000),
    candidate(secondRuntime, "second", 199999)
  ]);
  // 실습 전용 합성 판입니다. 실제 앱은 별도 경로에서 현재 판을 읽습니다.
  const head = {scope: "store-pack7", zone: "north", seq: 12, at: Date.now()};
  const results = await Promise.all(users.map(({runtime, id, cap, event, next}) =>
    fg.present(runtime, file(id), db(id), next, source, {
      current(req) {
        return {
          head, skus, sku: req.sku, event, guard: "rules-v1",
          want: 2, cap, eligible: true
        };
      },
      onDisplay(req, quote) {
        if (req.signal.aborted || Date.now() >= req.until) throw new Error("취소");
        console.log(id, req.sku, quote.want, quote.total);
      }
    }, {name: id, ttlMs: 2500, timeoutMs: 5000})
  ));
  return {reads, states: results.map(r => r.state)};
}
```

먼저 기기마다 최초 가격 70,000원을 검산합니다. 이후 새 단가 98,000원에 두 개를 사고 배송료를 더하면 정확히 200,000원입니다. 첫 세션은 `won`, 두 번째는 `rejected`입니다. 두 세션의 요청이 겹치면 `reads`는 1입니다. 첫 조회가 끝난 뒤 두 번째 요청이 들어오면 각자 다시 읽으므로 2가 됩니다.

## 4. 실제 앱과 연결할 때

1. **앱이 시작할 때 계정이나 개인 요청 문맥이 없는 곳에서** `fg.create(load, options)`를 호출하세요. 공개 출처별로 하나씩 만들고 같은 프로세스의 신뢰하는 세션끼리 사용합니다. 공개 함수는 생성 시점의 Node `AsyncLocalStorage` 문맥에서 실행됩니다. 로그인 요청 안에서 만들면 그 계정 정보가 남을 수 있습니다. `load(head, signal)`에는 네 가지 공개 필드와 조회 전용 취소 신호만 전달합니다. 함수가 별도로 보관하는 쿠키나 계정 정보도 없어야 합니다. 실제 응답에 담긴 판을 검증하세요. 예제처럼 요청 판을 그대로 붙이는 것은 모의 데이터에서만 가능합니다.
2. `current`는 호출할 때마다 해당 기기의 최신 조건을 동기적으로 반환해야 합니다. 동의가 없거나 기기 상태를 검증할 수 없으면 `null`을 반환하고 철회된 등록은 원장에도 반영하세요. `skus`는 전체 공개 상품 순서입니다. `sku`는 현재 기기의 관심 상품이고 `event`는 해당 매장의 실제 행사 회차입니다.
3. `want`는 1~9,999개, `cap`은 1~999,999,999원입니다. `eligible`은 개인 자격을 검증한 참 또는 거짓입니다. `guard`에는 동의, 계정, 쿠폰 등 나머지 조건의 변화를 반영하는 기기 내부 버전을 넣습니다. 앱은 공개판을 별도로 갱신해야 합니다. 오래된 판의 시각만 현재로 교체하면 안 됩니다.
4. `fg.present`는 사용자별 QueueOnce 권한을 얻은 뒤 공개 원본을 읽고, `단가 × 수량 + 배송료 + 수수료`와 `재고 − 선점`을 해당 사용자의 조건으로 계산합니다. 조회 전후와 표시 직전에 원본 판과 개인 조건을 대조합니다. `onDisplay`에서 해당 사용자 화면에만 출력하세요.
5. 공개 조회 시간 한도는 1~3,000ms이며 기본 1,500ms입니다. 동시에 진행할 서로 다른 공개 조회 수는 1~256개이며 기본 32개입니다. 개별 작업을 취소하려면 `fg.present`의 마지막 인자에 `signal`을 넣으세요. 다른 세션이 아직 기다리고 있으면 공개 조회는 유지됩니다. 아무도 기다리지 않으면 취소 신호를 보냅니다. 원본 함수도 취소 요청을 따라야 합니다.
6. 조회 오류나 공개판 변경으로 `retry`가 오면 최신 상태와 남은 기한을 확인한 뒤 `q.pending`을 다시 읽으세요. 재시도 간격을 두고 무한 반복을 피하세요. `stale`, `hold`, `cancelled`, `timeout`이면 표시를 보류합니다. 같은 판에서 `rejected`이거나 이미 표시권을 얻은 회차는 재요청 시 `done`이 됩니다.

`won`은 한 번의 표시 권한을 소모했다는 뜻입니다. `display: "skipped"`는 직전 확인에서 표시를 생략했고, `"unconfirmed"`는 화면 함수 완료를 확인하지 못했으며, `"returned"`는 정상 반환했다는 뜻입니다. 반환을 보고 다시 표시하지 마세요. 사용자 열람을 보장하지 않습니다.

이 예제는 같은 프로세스 안에서 동작합니다. 서로 독립된 기기나 프로세스 사이에서 자동으로 요청이 합쳐지지 않습니다. 한 프로세스를 신뢰할 수 없는 사용자 코드와 공유하면 계정 격리도 보장하지 못합니다. 개인별 결제나 쿠폰에 맞춘 상품은 원본 확인부터 분리하세요.
