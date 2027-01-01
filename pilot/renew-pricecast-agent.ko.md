# 관심 상품이 다시 예산 안에 들어오면 알려주기

판매자가 여러 상품의 배송 포함 원화 합계를 하나의 공개 스트림으로 발행합니다. 같은 매장, 가격 조건과 구역을 쓰는 비서들은 이 자료를 함께 읽고 각자의 기기에서 관심 상품과 한도를 적용합니다. 아래 실습은 판매처와 연결하지 않고 Python으로 만든 실제 SSE 프레임을 메모리에서 전달합니다.

## 어떤 할인을 표시하나요?

연속으로 확인한 **직전 판의 합계가 한도 초과이고 이번 판은 한도 이내**일 때 한 번만 표시를 시도합니다. 한도가 100,000원인 예입니다.

| 판 | 배송 포함 합계 | 결과 |
| ---: | ---: | --- |
| 1 | 110,000원 | 처음 본 가격을 기준으로 저장 |
| 2 | 100,000원 | 한도와 일치해 표시 |
| 3 | 98,000원 | 이미 한도 안이므로 유지 |
| 4 | 125,000원 | 한도 초과로 돌아감 |
| 5 | 99,000원 | 새로 한도 안에 들어와 표시 |

첫 관측부터 저렴한 상품에는 이전 할인 사실을 추정하지 않습니다. 금액이 `null`이면 구매 가능한 가격을 확인할 수 없습니다. 그다음 판에서 가격이 돌아온 것만으로도 표시하지 않습니다. 관심 철회 후 재등록, 한도나 사용자 조건 변경, 연결 복구 후에는 기준부터 다시 잡습니다.

## 1. 실습 준비

Linux와 Python 3.10 이상을 사용하세요. Node 24.19.0과 OpenClaw 2026.12.12에서 시험했습니다. ZIP을 푼 폴더에서 `pricecast.cjs`, `cast.py`, `group.py`, `queueonce.cjs`, `openclaw.cjs`, `dispatch.py`, `share.py`, `lease.py`, `wait.py`, `agent.py`, `review.py`를 함께 둡니다.

```bash
mkdir -m 700 cast-demo
```

비어 있는 새 실습 폴더를 쓰세요. 등록 파일과 SQLite 장부는 같은 사용자와 관심 조건의 세션끼리만 공유합니다. 다른 사용자에게는 각자 폴더, 등록 파일, 장부, MCP 설정을 따로 만드세요. 폴더는 0700, 파일은 0600을 권장합니다.

## 2. 로컬 예제 실행

아래 CommonJS 예제의 `cfg`로 읽기 전용 MCP 리소스를 세션에 등록한 뒤, `readResource(name, uri)`를 지원하는 런타임으로 `await demo(runtime)`을 호출하세요. `queueonce.cjs`가 기기의 등록을 다시 읽고 해당 회차의 표시 권한을 확인합니다. 실제 게이트웨이 설정과 메시지 송신 기능은 사용하지 않습니다.

```js
const fs = require("node:fs");
const { resolve } = require("node:path");
const { execFileSync } = require("node:child_process");
const cast = require("./pricecast.cjs");
const queue = require("./queueonce.cjs");
const file = resolve("cast-demo/w.json");
const db = resolve("cast-demo/queue.sqlite");
const cfg = {mcp: {servers: {prices: queue.server(file)}}};

// 이 생산자는 실습 전용입니다. 공개된 매장 판만 입력합니다.
function publicFrame(until, previous, current) {
  const source = [
    "import json,runpy,sys",
    "api=runpy.run_path('cast.py')",
    "fg=api['fg']",
    "until,p,q=json.loads(sys.argv[1])",
    "m=fg.Market('store','north','single',('OW-A',),until)",
    "make=lambda x: fg.Quote(m,x[0],x[1],(x[2],))",
    "emit=api['event']; sys.stdout.buffer.write(emit(make(q),make(p) if p else None))"
  ].join("\n");
  return execFileSync("/usr/bin/python3",
    ["-I", "-B", "-S", "-c", source, JSON.stringify([until, previous, current])],
    {timeout: 3000, env: {}, stdio: ["ignore", "pipe", "inherit"]});
}

async function demo(runtime) {
  const market = {
    shop: "store", zone: "north", block: "single",
    codes: ["OW-A"], until: Date.now() + 60000
  };
  const feed = cast.create(market);
  const interest = cast.follow(feed, "OW-A", "north-sale");
  const outcomes = [];
  let previous = null;
  fs.writeFileSync(file, JSON.stringify({format:"OfferWatch-Recheck-1",watches:[]}),
    {flag:"wx",mode:0o600});
  for (const [i, total] of [110000,100000,98000,125000,99000].entries()) {
    const current = [i+1, Date.now(), total];
    const bytes = publicFrame(market.until, previous, current);
    await feed.push(bytes.subarray(0, 3));
    const update = await feed.push(bytes.subarray(3));
    if (update.state !== "ready") throw new Error("공개판 확인 실패");
    previous = current;

    // 단일 사용자, 단일 등록을 다루는 실습용 원장 쓰기입니다.
    const row = {
      sku:"OW-A", state:"active", receivedAt:Date.now(),
      until:market.until, cost:25, hint:{reviewAt:update.at}
    };
    fs.writeFileSync(file+".next",
      JSON.stringify({format:"OfferWatch-Recheck-1",watches:[row]}), {mode:0o600});
    fs.renameSync(file+".next", file);

    const result = await interest.review(runtime, file, db, {
      current(sku) {
        const saved = JSON.parse(fs.readFileSync(file,"utf8")).watches
          .find(w => w.sku === sku);
        if (saved?.state !== "active") return null;
        return {sku, active:true, guard:"interest-v1", cap:100000,
          receivedAt:saved.receivedAt};
      },
      onDisplay(req, offer) {
        if (req.signal.aborted || Date.now() >= req.until) throw new Error("취소");
        console.log(req.sku, offer.revision, offer.total);
      }
    }, {name:"prices", ttlMs:2300, timeoutMs:5000});
    outcomes.push(result.state);
  }
  feed.disconnect();
  return outcomes;
}
```

예상 반환값은 `["baseline","won","quiet","quiet","won"]`입니다. 로컬 출력에는 2판의 100,000원과 5판의 99,000원만 나타납니다. 이 예제는 매 판마다 검증을 마친 뒤 다음 판을 생성합니다. 실시간 스트림에서는 후속 판이 먼저 도착해 기존 표시가 생략될 수 있습니다.

## 3. 실제 스트림 연결 규칙

- **공개 수신기는 개인 요청 문맥이 없는 앱 시작 단계에서 만드세요.** `cast.create(market)`은 당시의 Node 실행 문맥을 저장합니다. 같은 프로세스의 비서가 같은 공개 스트림을 공유할 수 있습니다. 출처나 구역, 세금, 수량 기준, 배송 조건 또는 고정된 상품 순서가 바뀌면 새 묶음과 새 수신기를 사용하세요.
- `market`에는 `shop`, `zone`, `block`, `codes`, `until`만 둡니다. 상품은 중복 없는 1~64개입니다. 별칭은 영문자 또는 숫자로 시작하며 영문자, 숫자, 점, 밑줄, 붙임표만 쓰는 1~64자입니다. 가격은 1~3,000,000,000원 또는 `null`, 시각은 Unix 밀리초입니다. 개인 쿠폰이나 주소에 따라 합계가 달라지는 경우에는 사용자별로 별도 검산하세요.
- 판매자는 연결을 시작할 때 `event(quote)`로 전체판을 보냅니다. 이후 `event(quote, previous)`로 판번호가 1씩 커지고 관측 시각도 증가하는 프레임을 보냅니다. 공식 수신기인 `cast.py`가 원문을 검증합니다. 판과 값의 일관성 검사는 판매자 인증을 대신하지 않습니다. 인증된 출처를 앱이 별도로 확인해야 합니다.
- `await feed.push(buffer)`로 원본 바이트를 순서대로 전달하세요. 동시에 여러 번 호출하지 마세요. 한 입력은 최대 65,536바이트, 한 프레임은 최대 32,768바이트이고 한 번에 최대 128개 프레임을 검증합니다. 완전한 프레임이 있는 입력마다 로컬 Python 검증기를 실행합니다. 원문에서 `id`와 줄바꿈을 잃지 않도록 하세요.
- `ready`는 검증한 최신판이 있다는 뜻이고 `count`는 이번 입력에서 읽은 가격판 수입니다. 프레임 조각이 남으면 `waiting`입니다. 한 번에 여러 판을 받으면 최신판만 판단에 사용합니다. 관측하지 못한 중간 판을 보충해 할인을 추정하지 않습니다. 모든 판을 각각 판단하려면 완전한 프레임 단위로 전달하고 각 수신 뒤 비서를 실행하세요.
- 판이 3초 이상 오래됐거나 매장 만료 시각에 이르면 표시할 수 없습니다. 연결 유지 프레임으로 가격 시각은 갱신되지 않습니다. 연결 중단이나 장시간 침묵을 감지하면 즉시 `feed.disconnect()`를 실행합니다. `hold`나 검증 오류에서는 이전 가격으로 행동하지 마세요.
- 재접속 시 `feed.reconnect()`를 부르고 새 연결의 첫 **전체판**을 전달하세요. 같은 수신기는 마지막으로 본 판보다 과거로 돌아가는 입력을 거절합니다. 수신기 객체를 새로 만들면 이 기억도 사라집니다. 재시작 시 앱에서 최신판을 별도로 확인하고 첫 관측은 기준으로만 사용하세요.

## 4. 사용자별 확인과 표시

`cast.follow(feed, sku, series)`는 사용자와 관심 상품마다 따로 유지합니다. `series`는 1~40자인 고정 행사 계열 별칭입니다. 실제 회차는 이 별칭에 판번호를 붙여 구분합니다. 같은 행사를 처리하는 세션끼리는 같은 별칭과 같은 기기 장부를 사용하세요. 새 매장이나 판번호 초기화 시에는 이전 계열과 겹치지 않게 정합니다.

원장 쓰기는 계정별로 한 곳에서 맡으세요. 이번 판을 받은 기기의 `receivedAt`과 매장 판의 `hint.reviewAt`을 구분하고, 수신 시각은 매장 시각 이상이어야 합니다. 실제 앱은 기존 등록과 철회, 사용자 기한을 보존한 채 해당 항목만 갱신합니다. 예제의 고정 `active` 설정을 그대로 적용하면 사용자의 철회를 덮어쓸 수 있습니다.

`current`는 호출할 때마다 현재 동의, 구매 가능 조건, 개인 한도와 등록 상태를 동기적으로 확인합니다. 확인할 수 없거나 철회됐을 때는 `null`을 반환하고 원장도 갱신하세요. `guard`는 해당 사용자의 관심 조건 버전입니다. 재등록하거나 개인 조건이 바뀌면 변경합니다. 매장 가격만 바뀌었을 때는 유지하세요. 수신이 중단된 경우와 관심 철회 시에도 비서에 변경을 알리세요.

`baseline`은 기준 가격 저장, `quiet`는 새 할인 조건 불충족, `inactive`는 관심 중단 또는 개인 조건 확인 불가, `seen`은 이미 처리한 판입니다. `retry`는 같은 판이 여전히 유효할 때만 재검토합니다. `stale`, `hold`, `cancelled`, `timeout`에는 표시하지 않습니다.

표시는 `onDisplay`에서만 시도합니다. `won`은 표시권 소모를 뜻하며, 직전에 철회되면 `display: "skipped"`일 수 있습니다. `"returned"`는 함수의 정상 반환, `"unconfirmed"`는 완료 미확인입니다. 반환값으로 직접 재표시하지 마세요. 화면이 열린 뒤에도 철회되면 앱이 닫아야 합니다. 실제 열람이나 주문은 이 도구가 확인하지 않습니다.
