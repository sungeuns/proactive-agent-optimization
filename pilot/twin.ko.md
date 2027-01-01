# Shopify에서 새로 싸진 옵션 찾기

[상품 CSV 비교 열기](../docs/twin.ko.html) · [하루 한도 실험](../docs/twin.ko.html#budget) · [기존 실습으로 돌아가기](../docs/launch.ko.html)

## 배송비가 내려간 날에도 재확인하기

[어제 상황을 골라 보세요](../docs/twin.ko.html#since). 관심 등록가는 11만원, 총액 상한은 10만원입니다. 어제 98,000원 상품의 배송비가 3,000원이어서 사지 못했다면 오늘 같은 가격에서도 다시 확인합니다. 오늘은 배송비가 2,000원이라 총액이 상한에 맞습니다. 장바구니 응답이 끊겼을 때도 같은 처리가 필요합니다.

### 매장이 만드는 한 파일

처음에는 [가상 설정](../examples/twin/pricewindow.json)과 [그제](../examples/twin/pricewindow-first.csv)·[어제](../examples/twin/pricewindow-second.csv)·[오늘](../examples/twin/pricewindow-third.csv) 파일로 본문 길이만 확인하세요. Node.js 20 이상에서 외부 전송 없이 실행합니다.

```sh
node tools/pricewindow_agent.cjs range-audit examples/twin/pricewindow.json examples/twin/pricewindow-first.csv examples/twin/pricewindow-second.csv examples/twin/pricewindow-third.csv
```

- `commonBytes`는 기존 공통 인하 목록, `fullBytes`는 현재 가격표 전체입니다. 묶음의 `manifest.head`는 어제 조건을 확인한 기기가 받을 앞부분, `manifest.bytes`는 묶음 전체 길이입니다. 같은 상품을 두 번 넣지 않습니다. 어제 가격이 비어 있던 상품도 포함될 수 있습니다.
- `minPrefixPer10000`은 공통 목록과 전체 가격표 중 작은 쪽보다 본문 합계가 작아지려면 전송 1만 건 중 앞부분만 성공적으로 받은 건이 최소 몇 건이어야 하는지 나타냅니다. `null`이면 본문 절감이 불가능합니다. 파일별 길이가 다르면 회차별로 다시 계산하세요. 응답 헤더, 파일 정보, 실패 후 재시도와 캐시 비용은 따로 재세요.
- 작은 가상 파일에서 공통 목록은 168바이트, 앞부분은 165바이트, 묶음은 204바이트였습니다. 이 환경에서 1만 건 중 9,231건 이상이 앞부분만 받아야 본문이 줄어듭니다. 일반 요청이 많으면 공통 목록부터 쓰세요. 압축기 버전에 따라 값이 달라집니다.
- 공개 승인 뒤 `range-export-approved`로 바꾸면 두 gzip 멤버를 잇는 파일을 표준 출력으로 내보냅니다. 일반 터미널에는 바이너리를 출력하지 않습니다. 별도의 새 파일로 저장하세요. 매장은 회차마다 내용이 고정된 주소에 이 바이트를 그대로 둘 수 있습니다. 서버에서 추가 압축을 끄고 `application/octet-stream`과 정확한 길이를 제공합니다. 부분 요청을 처리하지 못하면 전체 응답도 허용합니다.
- 특정 기준 회차의 독립 파일이 필요하면 `since-audit` 뒤에 설정 경로, 정수 회차, 가격 파일 순으로 넣습니다. 예를 들어 위 명령에서 `range-audit`를 `since-audit`로 바꾸고 설정 경로 다음에 `1`을 넣습니다. `since-export-approved`는 해당 회차용, 공통 인하, 현재가 전체 중 더 작은 본문 하나만 출력합니다. 기기가 같은 회차를 비교할 수 있을 때만 전용 파일을 쓰세요.

### 기기의 요청과 응답 처리

`sinceApproved`는 확인 이력별 파일 선택을 따로 허용할 때만 켭니다. 어떤 부분을 요청했는지 매장에 보일 수 있습니다. 승인하지 않으면 항상 공통 방식으로 처리합니다. 로컬 예제의 파일 정보와 응답은 같은 코드에서 만듭니다. 실제로는 신뢰할 수 있는 경로에서 매장, 시장, 버전, 유효한 최신 회차와 파일 지문을 독립적으로 확인하세요. 해시만으로 발행자를 알 수 없습니다.

```js
const a = require("./tools/pricewindow_agent.cjs");
const market = {store:"demo",country:"KR",currency:"KRW",edition:"one"};
const profile = "examples/twin/pricewindow.json";
const files = ["first","second","third"].map(k=>"examples/twin/pricewindow-"+k+".csv");
const {manifest} = JSON.parse(a.command(["range-audit",profile,...files]));
const body = a.command(["range-export-approved",profile,...files]);
const cfg = {scope:market,item:"LAMP",registeredStep:0,registeredAt:0,price:"110000",
  ceiling:"100000",until:600,reserve:10,maxAge:100,localId:"desk",
  priceOnly:true,approved:true,sinceApproved:true};
const watch = a.watch(cfg);
const ask = a.request(manifest,[watch],215);
if (ask.partial) throw Error("어제 확인하지 못했으므로 전체 묶음이 필요합니다.");
const response = {status:200,body,headers:{"content-length":String(body.length)}};
const current = a.receive(manifest,response,ask.partial);
const result = watch.observe(current,220);
if (result.task?.price !== "98000") throw Error("장바구니를 확인할 후보가 없습니다.");
```

1. 실사용 시 기기는 같은 매장·범위에서 아직 승인된 감시만 모아 `request`에 넣습니다. `ask.headers`로 한 번 조회합니다. 그중 하나라도 어제 확인을 끝내지 못했다면 묶음 전체를 요청합니다. 미승인·철회·종료 요청은 먼저 제외하세요.
2. 바이트 그대로인 응답과 소문자 키의 헤더를 넘깁니다. 206이면 정확한 앞부분과 `content-range`가 일치해야 합니다. 200이면 묶음 전체를 대조합니다. 시간·지문·범위가 틀리거나 파일이 잘렸을 때는 기준을 바꾸지 말고 신뢰할 수 있는 최신 파일을 다시 받으세요.
3. `quiet`이면 그날은 공개 가격만으로 대상에서 제외할 수 있어 다음 기준을 옮깁니다. `check`이면 아래 개인 예제처럼 실제 최신 장바구니로 확인하세요. 비싸거나 응답이 없으면 이전 기준을 유지합니다. 완전한 가격표나 일치하는 공통 목록이 필요한 경우 `full-required`가 나옵니다. 등록일이 자료보다 오래됐으면 현재가 전체를 쓰세요.
4. 기기의 `checkpoint()`를 최신 상태로 안전하게 보관하고 같은 설정으로 복원하세요. 진행 중이던 장바구니 작업은 복원하지 않습니다. 이전 확인 시각에 대한 별도 동의를 철회하면 감시를 중지하고 사용자가 승인한 범위에서만 새로 시작하세요.

## 하루를 놓친 기기에서 남은 인하 찾기

[다시 확인하는 날을 골라 보세요](../docs/twin.ko.html#pricewindow). 11만원에 관심을 등록한 스탠드가 어제도 오늘도 98,000원입니다. 오늘 처음 돌아온 에이전트가 전날보다 내린 상품만 받으면 이 스탠드를 놓칩니다. 등록일 가격도 비교 대상에 들어가면 오늘 다시 확인할 수 있습니다. 4일째 원래 가격으로 돌아간 뒤에는 알리지 않습니다.

### 매장에서 3일치로 확인하기

1. 실습 화면에서 [그제](../examples/twin/pricewindow-first.csv), [어제](../examples/twin/pricewindow-second.csv), [오늘](../examples/twin/pricewindow-third.csv) 순으로 가상 CSV를 고르고 통화 KRW와 조건을 확인하세요. 열 가지 중 두 가지가 더 싸고 한 가지는 전날 비교로 놓칩니다. 이 숫자는 확인할 옵션 수입니다. 실제 가입이나 수신은 집계하지 않습니다.
2. 실제 비교에는 한 매장, 기본 시장, 재고 위치 한 곳에서 하루 간격으로 내보낸 상품 파일만 쓰세요. 파일은 각각 16 MiB 이하, 모두 합쳐 64 MiB 이하입니다. 공개 가능하고 같은 옵션임을 확인한 SKU만 준비합니다. 공개가 불가능한 원가, 고객·주문 정보, 비밀 코드는 제외하세요. 화면에는 건수만 남습니다. 세 파일 지우기로 초기화합니다.
3. Node.js 20 이상에서는 `node tools/pricewindow_agent.cjs demo`로 압축 크기를 확인하세요. 아래 명령은 [공개 승인한 가상 설정](../examples/twin/pricewindow.json)을 씁니다. 실제로는 매장, 국가, 통화와 SKU 버전을 고정하고, 시각을 하나의 단위로 맞춰 연속된 2~32개 회차를 넣으세요. 예제의 0~300은 가상 시각입니다. 상품 코드를 재사용하거나 시장 조건을 바꾸면 새 버전과 새 등록이 필요합니다.

```sh
node tools/pricewindow_agent.cjs audit examples/twin/pricewindow.json examples/twin/pricewindow-first.csv examples/twin/pricewindow-second.csv examples/twin/pricewindow-third.csv
```

`audit`은 건수, 크기, 선택한 파일의 지문만 출력합니다. `export-approved`로 바꾸면 가격표 본문이 표준 출력으로 나옵니다. 공개를 승인한 상품만 담고 있는지 먼저 확인하세요. 현재 판매 가능한 전체 가격표와 최근 최고가 미만 목록 중 설정한 전송 방식에서 더 작은 것을 고릅니다. 동점이면 전체를 씁니다. 자동으로 게시하거나 전송하지 않습니다.

### 우리 매장에서 접속 공백의 영향 비교하기

```sh
node tools/pricewindow_agent.cjs stress examples/twin/pricewindow.json examples/twin/pricewindow-first.csv examples/twin/pricewindow-second.csv examples/twin/pricewindow-third.csv
```

첫 파일의 판매 가능한 옵션마다 등록 당시보다 처음 저렴해진 회차부터 1·2·3회를 연속으로 놓친다고 가정합니다. 옵션마다 가상의 유실 시작일이 다릅니다. 실제 접속 빈도나 배송비를 추정하지 않습니다.

- 예시에서 등록 옵션 10개 중 기간 내 한 번이라도 저렴해진 옵션은 3개입니다. 한 번을 놓친 뒤 다시 확인할 기회가 남은 것은 스탠드 1개입니다. 두 번 이상 놓치면 표본 기간 안에 후속 기회가 없습니다.
- `firstAfterGap`의 세 숫자는 각 공백 뒤 처음 다시 볼 수 있는 저가를 해당 방식으로도 그때 확인한 옵션 수입니다. `full`은 전체, `last`는 직전 유효가, `lastTwo`는 직전 두 유효가 중 높은 가격, `window`는 첫 파일부터 직전 회차까지 최고가를 기준으로 합니다. 현재 가격이 더 낮아야 합니다. 실측이 비면 과거 가격을 오늘 값으로 내보내지 않습니다.
- `rows`와 `bytes`는 등록 이후 매번 보낸 가격 행과 그 배열 본문 합계입니다. 시각과 매장 정보가 있는 `audit`의 마지막 한 파일과 범위가 다릅니다. `lastTwo`는 비용 비교용입니다. 며칠간 확인이 없거나 추가 비용이 달라지면 더 긴 기간이나 원본이 필요합니다.

### 개인 에이전트에서 한 번만 확인하기

아래 예제는 등록일 0회차의 검증된 가격이 11만원이고, 추가 할인 없이 필수 비용까지 10만원 이하이면 한 번 알리기로 한 경우입니다. 최근 최고가를 계산한 기간 안에 등록가가 들어 있어야 합니다. 예제용 지문은 같은 파일에서 가져옵니다. 실제 연동에서는 신뢰할 수 있는 별도 경로에서 최신 회차, 매장과 지문을 확인하세요. 지문만으로 발행자를 증명할 수 없습니다.

```js
const a = require("./tools/pricewindow_agent.cjs");
const scope = {store:"demo",country:"KR",currency:"KRW",edition:"one"};
const pin = JSON.parse(a.command(["demo"])).pin;
const files = ["first","second","third"].map(k => "examples/twin/pricewindow-"+k+".csv");
const text = a.command(["export-approved","examples/twin/pricewindow.json",...files]);
const table = a.read(text,{scope,pin,step:2});
const config = {scope,item:"LAMP",registeredStep:0,registeredAt:0,price:"110000",
  ceiling:"100000",until:600,reserve:10,maxAge:100,localId:"local",priceOnly:true,approved:true};
const w = a.watch(config);
const {task} = w.observe(table,220);
const receipt = {...scope,forTask:task,step:2,item:"LAMP",quantity:1,available:true,
  price:"98000",extra:"2000",total:"100000",observedAt:221};
if (!task || !w.accepts(task,receipt,221)) throw Error("금액과 시간을 확인하세요.");
const restored = a.watch(config,w.checkpoint());
if (restored.observe(table,222).state !== "closed") throw Error("중복 확인");
```

- 실사용자는 기기에서 등록과 알림을 직접 승인합니다. 판매자는 예산과 관심 목록을 받을 필요가 없습니다. 장바구니를 조회하면 해당 상품에 대한 관심이 매장에 드러날 수 있습니다.
- `full-required`이면 같은 회차와 관측·종료 시각을 가진 검증된 전체 가격표를 다시 넣습니다. 이것이 없으면 보류합니다. 쿠폰·묶음 할인·음수 비용은 이 비교에서 제외하고 별도로 확인하세요.
- `check`가 나오면 실제 주문 없이 해당 요청과 연결한 최신 장바구니에서 정확히 한 단위의 가격·재고·필수 비용을 확인합니다. 예제 영수증은 가상입니다. 호스트가 허용 여부와 철회, 표시 만료를 관리해야 합니다. `accepts` 성공은 확인 통과를 뜻합니다. 별도로 실제 화면 수신을 검사하세요.
- 회차별 파일을 고정하고 최신 `checkpoint()`를 기기에 안전하게 보관하세요. 복구할 때 진행 중인 장바구니 확인은 폐기됩니다. 알림 권한을 거두면 `stop()`을 호출하고 기존 표시도 지우세요. 이 예제는 장애 복구 중 실제 메시지의 단 한 번 전송까지 보장하지 않습니다.

## 원본이 늦으면 첫 확인을 미뤄야 할까

[에이전트가 깨어난 시각을 바꿔 보세요](../docs/twin.ko.html#clearwin). A와 B를 둘 다 못 쓰는 별도 60초 행사입니다. 에이전트가 52초에 깨어나고 원본이 60초에 도착합니다. 확인 여유가 5초라서 54초까지 시작해야 합니다.

1. 배송비 12,000원에서 유료 그룹 2위 B는 105,000원입니다. 그 뒤에 숨은 쿠폰이 무료배송 D 100,000원을 이길 수 없습니다. D를 바로 확인할 수 있습니다.
2. 배송비를 3,000원으로 바꿔 보세요. B가 96,000원이라 더 싼 후보가 숨었을 수 있습니다. 원본 도착을 53초로 앞당기면 C 97,000원을 확인합니다.
3. 다시 깨어나는 시각을 55초로 바꿔 보세요. 두 방식 모두 확인을 시작하지 않습니다.

### 매장의 기존 파일로 원본과 요약의 크기 비교하기

먼저 Node.js 20 이상에서 `node tools/clearwin_agent.cjs demo`를 실행하세요. 네 장짜리 예시에서는 원본을 권합니다. 아래 명령으로 [설정 파일](../examples/twin/clearwin.json)과 [상품별 쿠폰 TSV](../examples/twin/relaytime.tsv)를 직접 읽습니다. 파일을 전송하거나 변경하지 않습니다.

```sh
node tools/clearwin_agent.cjs audit examples/twin/clearwin.json < examples/twin/relaytime.tsv
```

매장용 복사본에는 공개를 승인한 별칭과 유효 기간만 사용합니다. 사용 코드, 주소, 자격, 개인 예산을 넣지 마세요. 설정의 상품·통화가 TSV와 일치해야 합니다. 가격과 배송료, 할인 전후 무료 기준, 확인 여유를 맞추세요. 예시의 `observedAt`은 1970년 기준 절대 초이고 `revision`은 양의 정수입니다.

- `identity`와 `gzip`에서 실제 쓰는 전송 방식을 고릅니다. `fullBytes`는 원본, `reducedBytes`는 요약의 본문 크기입니다.
- `extraPer10000`에는 요약 1만 회당 전체 원본을 다시 읽는 횟수를 0~10000 정수로 넣습니다. 매번 원본도 정기적으로 받으면 10000입니다. 같은 기간 한 번만 추가로 읽는 가정입니다. 모르면 `null`을 유지하고 원본부터 시험하세요.
- `maxExtraPer10000`은 요약의 총량이 더 작은 최대 추가 횟수입니다. `null`이면 요약만으로도 더 작지 않습니다. `full`은 원본, `bands`는 배송별 요약을 권합니다. 결과는 크기만 비교하므로 원본 지연에 따른 알림 누락 위험은 별도로 대조하세요.

### 중단 후 같은 요청 이어가기

아래 코드의 0은 가상 시각입니다. 64장 일정에서 공개된 네 장을 받은 뒤 중단하고 52초에 저장 상태로 돌아옵니다. `plan`은 확인할 후보와 시각을 구하고, `issue`는 현재 가능한 확인 작업 하나를 만듭니다. 둘 다 알림 전송 권한을 주지 않습니다.

```js
const store = require("./tools/splitfare_agent.cjs");
const scope = { store:"demo", product:"LAMP", country:"KR", currency:"KRW", reserve:5 };
const info = { ...scope, revision:1, observedAt:0, price:"110000", fee:"6000",
  threshold:"100000", basis:"after" };
const offers = Array.from({length:64}, (_,i) => ({
  id:"ABCDEF"[i] ?? "X"+i, start:0, end:60,
  amount:String([18000,17000,16000,10000,9000,8000][i] ?? 1000+i)
}));
const file = store.build(info, offers, true);
const q = { scope, approved:true, fixedTerms:true, localId:"lamp", pin:file.pin,
  revision:1, ready:0, until:60, maxAge:60, ceiling:"101000", fee:"12000",
  threshold:"100000", basis:"after", exclude:["A","B"], allowFull:true };
const saved = store.follow(file.text,q,0).checkpoint();
const device = store.follow(file.text,q,52,{saved});
if (device.plan(52)?.id!=="D") throw Error("52초에 D를 확인해야 합니다");
device.stop();
const other = store.follow(file.text,{...q,localId:"desk",fee:"3000"},52);
if (other.inspect(52)?.state!=="unknown") throw Error("원본이 필요합니다");
other.arrive(file.full,53);
if (other.issue(53)?.id!=="C") throw Error("53초에 C를 확인해야 합니다");
other.stop();
```

`inspect` 값이 `unknown`이면 원본을 기다리고 `none`이면 해당 구간의 적격 후보가 없습니다. `ready`에서만 장바구니를 확인합니다. 종료되거나 범위 밖이면 `null`입니다. 사용자가 이미 허용한 원본이 별도로 도착했을 때만 `arrive`를 호출합니다. 이 코드는 네트워크를 열지 않습니다. 원본까지 사용한 감시를 복원할 때는 네 번째 인자에 `{ saved, full }`을 넘깁니다. 확인 응답이 해당 구간의 끝에 닿아도 무효입니다. 최신 `checkpoint()`만 개인 저장소에 보관하고 중단되기 전의 미완료 카트 응답은 다시 쓰지 않습니다. 철회하면 `stop()` 직후 닫힘 상태를 저장하세요. 아래 장바구니 확인과 신뢰 조건도 적용합니다.

## 배송비가 지역마다 다른 경우

[배송비별 쿠폰 비교](../docs/twin.ko.html#splitfare)를 열어 보세요. 11만 원 상품에 쿠폰 한 장만 적용하며 할인 후 10만 원 이상이면 배송비가 없습니다.

1. 기본 배송비 6,000원을 누르면 A로 98,000원입니다. 내 배송비를 12,000원으로 바꾸면 A는 104,000원이고 무료배송 D가 100,000원으로 가장 저렴합니다.
2. D를 제외하면 E가 101,000원입니다. E도 제외하면 네 장만으로는 확정할 수 없습니다. 원본 확인을 눌러도 기본 상한에서는 살 수 없습니다. 상한을 102,000원으로 바꾸고 다시 확인하면 F를 찾습니다. 여섯 장 모두 가상의 예시이며 이 실습은 네트워크를 쓰지 않습니다.
3. 판매자는 배송비가 붙는 경우와 무료인 경우로 나눠 매 시점에 한 번이라도 각 그룹 상위 두 장에 드는 행을 공개합니다. 노출을 허용한 식별자만 사용하세요. 사용 코드, 주소, 자격, 예산은 보내지 않습니다. 여섯 장처럼 원본이 더 작은 경우에는 처음부터 원본을 씁니다.

### 지역 조건을 적용하는 에이전트 예제

Node.js 20 이상에서 `node tools/splitfare_agent.cjs demo`를 실행합니다. 256장 일정에서 네 장을 남깁니다. 아래 예제는 두 장을 모두 쓸 수 없는 기기에서 사전에 허용된 로컬 원본으로만 복구합니다.

```js
const agent = require("./tools/splitfare_agent.cjs");
const scope = { store: "demo", product: "LAMP", country: "KR", currency: "KRW", reserve: 2 };
const info = { ...scope, revision: 1, observedAt: 0, price: "110000", threshold: "100000",
  fee: "6000", basis: "after" };
const offers = Array.from({length: 256}, (_, i) => ({
  id: "ABCDEF"[i] ?? "X"+i, start: 0, end: 90,
  amount: String([18000,17000,16000,10000,9000,8000][i] ?? 1000+i)
}));
const pack = agent.build(info, offers, true, "gzip");
const q = { scope, revision: 1, pin: pack.pin, localId: "lamp1", approved: true,
  fixedTerms: true, ready: 0, until: 90, maxAge: 60, ceiling: "102000",
  fee: "12000", threshold: "100000", basis: "after", exclude: ["D","E"] };
const first = agent.open(pack.text, q, 0);
if (!first.needFull || first.watch) throw Error("원본을 기다려야 합니다");
const second = agent.open(pack.text, { ...q, allowFull: true }, 0, { full: pack.full });
const pick = second.watch.plan(0);
if (pick.id !== "F" || pick.total !== "102000") throw Error("총액을 확인하세요");
second.watch.stop();
```

- 예제의 0은 가상 시각입니다. 실제 연결 대상에서는 절대 초를 쓰며, 새 버전·철회·조건 변경 시 이전 감시를 즉시 `stop()`하고 예약 화면도 취소하세요. 중단 기록을 포함한 `checkpoint()`는 최신 상태로 개인 저장소에 보관합니다. 같은 버전과 조건으로 복원할 때 네 번째 인자에 `{ saved, full }`을 넘깁니다.
- `pin`과 버전은 신뢰하는 경로로 확인하세요. 파일과 함께 받은 해시만으로 발신자와 원본의 완전성을 확인할 수 없습니다. `fixedTerms`는 수량 한 개, 정액 배송, 하나의 무료 기준, 별도 세금·할증·쿠폰별 면제 없음과 자격 확인을 뜻합니다. 조건을 모르면 감시를 열지 마세요. 기준액이 다르면 할인 후 계산에 원본이 필요할 수 있습니다.
- `needFull`은 추가 정보가 필요하다는 뜻입니다. 원본을 요청하면 관심이나 자격을 노출할 수 있습니다. 자동으로 요청하지 않습니다. `plan()`은 후보일 뿐입니다. 아래 시각표 예제처럼 같은 기기의 최신 무쿠폰·적용 카트를 `issue()`와 `accepts()`로 대조하고 화면 표시 전 재고와 만료를 다시 확인하세요.
- 같은 매장·국가·통화·확인 여유의 공개 상품을 함께 읽을 때만 `agent.bundle([pack, other], true)`로 최대 32개, 본문 8 MiB까지 묶습니다. 상점이 미리 고정한 묶음에서 `agent.extract(batch.text, batch.pin, scope, 1)`로 해당 상품의 본문과 해시를 꺼냅니다. 개인 관심 목록으로 묶음을 만들지 않습니다.

## 같은 상품의 정액 쿠폰이 여러 장일 때

[90초 시간표](../docs/twin.ko.html#relaytime)를 여세요. 판매자 일정은 같아도 각 기기가 확인할 시각은 다릅니다. **이미 사용한 쿠폰 번호, 예산, 확인 허용 시각은 공개 파일에 넣지 마세요.**

1. 정상가 101,000원, 배송비 3,000원, 할인 후 100,000원 이상 무료입니다. 25초에 상한 100,000원이라면 B를 바로 확인합니다. A의 할인액은 더 크지만 배송비를 더하면 102,000원입니다.
2. 상한을 99000으로 바꾸면 35초부터 C를 확인할 수 있습니다. 60초로 옮기면 65초 만료까지 5초만 남아 확인을 시작하지 않습니다. 여유가 5초이면 5초보다 더 남아야 합니다.
3. 쿠폰 C를 철회하고 다시 25초로 옮기세요. 99,000원 이하의 기회가 사라집니다. 무료배송 기준을 할인 전으로 바꿔 A가 다시 선택되는지 확인하세요. 계산만 하며 매장 변경이나 알림 전송은 없습니다.

### 매장과 에이전트가 파일 한 장을 주고받는 예제

Node.js 20 이상에서 `node tools/relaytime_agent.cjs demo`를 실행합니다. 첫 기기는 재시작해 25초에 B, 두 번째는 35초에 C를 확인합니다. 세 번째는 35초에 C 한 장을 개인적으로 제외하고 B를 확인합니다. 예시에서 확인 성공은 한 번만 처리하고 최신 철회 뒤 예전 파일이 와도 후보를 다시 만들지 않습니다.

[가상 행사 TSV](../examples/twin/relaytime.tsv)는 **한 상품에 대해 판매자가 공유를 승인한 열만** 모은 로컬 형식입니다. `promotion_id`는 공개용 별칭입니다. 실제 쿠폰 번호·개인 코드·고객 정보는 지원하지 않습니다. 전체 Google 등록 파일을 그대로 넣을 수 없습니다. 적용 기간과 공개 기간에 시간대가 있는 시각을 사용하세요. 두 기간이 겹칠 때만 후보가 됩니다. 공개 기간이 비어 있으면 적용 기간을 따릅니다. 일정 자체를 미리 알려도 되는 경우에만 이 파일을 쓰세요.

```js
const { promotions, pack, receive } = require("./tools/relaytime_agent.cjs");
const { watch } = require("./tools/relaytime.js");
const file = require("node:fs").readFileSync("examples/twin/relaytime.tsv", "utf8");
const origin = Date.parse("2026-12-27T10:00:00+09:00") / 1000;
const scope = { store: "demo", country: "KR", product: "LAMP", currency: "KRW", reserve: 5 };
const info = { ...scope, observedAt: origin, revision: 1, price: "101000",
  fee: "3000", threshold: "100000", basis: "after" };
const publicRows = promotions(file, info, true);
const payload = pack(info, publicRows, true);
const shared = receive(payload.text, scope);
const config = { scope, approved: true, ready: origin + 35, until: origin + 90,
  maxAge: 90, ceiling: "100000", exclude: "C", localId: "my-watch-1" };
const agent = watch(config);
agent.load(shared, origin);
const saved = JSON.parse(JSON.stringify(agent.checkpoint()));
agent.stop();
const nextAgent = watch(config, saved, shared);
console.log(nextAgent.plan(origin).id); // B
const task = nextAgent.issue(origin + 35);
const pair = { ...scope, forTask: task, id: "B", revision: 1, observedAt: origin + 36,
  available: true, quantity: 1, applied: true, discount: "1000", price: "101000",
  plainExtra: "0", plainTotal: "101000", extra: "0", total: "100000" };
console.log(nextAgent.accepts(task, pair, origin + 36)); // true
console.log(nextAgent.accepts(task, pair, origin + 36)); // false
```

- **발행**　같은 단품·국가·통화·가격·배송비·판정 시점·확인 여유에만 공유하세요. 세금·회원가·묶음·최소 구매액·추가 배송료 예외가 없어야 합니다. 정액 쿠폰 중 하나만 선택합니다. 상한과 기기 사정은 발행자가 받을 필요가 없습니다. 전체 목록과 1·2위 시간표 중 본문이 작은 쪽을 고릅니다. `pack`의 네 번째 인자로 `"gzip"`을 주면 압축 크기로 비교하며 반환하는 text는 평문입니다.
- **수신**　`receive`가 반환한 일정만 같은 조건에서 공유합니다. 한 장을 제외할 때만 2위로 보완할 수 있습니다. 여러 장을 사용할 수 없거나 배송 조건이 다르면 이 경로를 중단하고 전체 원본을 받아 개인 조건으로 다시 계산하세요. `exclude`와 상한은 기기에서만 씁니다. 쿠폰을 하나도 제외하지 않으면 해당 필드를 생략하세요.
- **재시작**　한 요청에 하나의 고유한 로컬 ID를 씁니다. 호스트가 개인 설정과 최신 체크포인트를 다른 기기에서 덮어쓰지 않게 보관하세요. 원래의 공개 표를 따로 보관해야 재시작할 수 있습니다. 체크포인트에는 개인 총액이나 쿠폰 사용 기록 원문을 넣지 않습니다. 식별용 해시는 인증 수단이 아니며 오래된 체크포인트로 되돌리는 동작을 막지 못합니다. 이 예시가 디스크에 자동 저장하지 않습니다.
- **철회·마감**　갱신은 더 큰 revision과 현재 시각을 사용합니다. 철회할 때는 빈 목록을 다시 발행합니다. 같은 번호에 다른 내용이 오면 보류합니다. 만료·취소된 등록은 `stop()`으로 닫고 저장하세요. `maxAge`를 넘기는 미래 시각을 기다려야 한다면 신선한 자료를 다시 받아야 합니다. `null`은 현재 자료로 확인할 작업이 없다는 뜻입니다.
- **개인 확인**　실제 연동에서는 신뢰하는 호스트가 발행처, 최신 수정 번호, 원래 옵션과 배송지, 재고, 승인 범위, 두 장바구니를 직접 확인합니다. 같은 작업 객체를 `forTask`에 연결해야 합니다. `accepts`가 성공하면 해당 요청이 닫힙니다. 이는 금액 검사의 완료입니다. 실제 화면 수신은 별도로 검증해야 합니다. 결과 저장과 표시 사이의 장애 복구·동시 실행·실제 푸시는 실습 범위 밖입니다.

## 쿠폰을 공개하기 전에

[무료배송과 쿠폰 실습](../docs/twin.ko.html#voucher)을 열고 **작은 쿠폰이 유리한 예시**를 누르세요. 상품가 101,000원, 무료 기준 100,000원, 기본 배송비 3,000원, 목표 100,000원입니다. 할인 후 배송비를 계산하면 2,000원 쿠폰을 썼을 때 102,000원입니다. 1,000원 쿠폰과 4,000원 쿠폰은 각각 100,000원입니다. 그 사이의 모든 정수 할인액은 목표를 넘습니다. 할인 전 금액으로 무료배송을 판단하면 기존 2,000원 쿠폰으로 99,000원이 됩니다.

1. 같은 국가와 배송 조건을 쓰는 실물 한 개, 공개 정액 쿠폰 한 장으로 시작하세요. 무료 기준에 도달한 순간부터 면제입니다. 목표는 예시 상한 이내이고 무쿠폰 총액보다 싸야 합니다. 고객의 실제 희망가는 필요 없습니다.
2. 모든 옵션에 같은 조건이 적용되면 [현재 상품 예시](../examples/twin/after.csv) 또는 매장의 상품 CSV를 고르고 확인 후 **옵션별 결제액 점검**을 누르세요. 단품의 정상가 칸은 일괄 계산에 쓰지 않습니다. 배송비 파일과 공유하는 것은 파일 선택뿐입니다. 판매 옵션의 현재가가 정상가인지, 배송 필요 열이 없는 경우 전부 실물인지, 판매 지역과 재고가 맞는지 먼저 확인하세요.
3. 쿠폰액만큼 기준을 낮췄을 때 새로 손해가 생기는 옵션 수를 확인하세요. 손해가 없는 가장 높은 양의 무료 기준은 **이번에 읽은 옵션에만** 적용됩니다. 새로 무료가 되는 수는 쿠폰 적용 후 기준입니다. 한도를 충족하는지, 배송비를 부담할 수 있는지 별도로 확인하고 가격·재고·정책 변경 뒤 다시 계산하세요. 제외된 옵션까지 적용되는 매장 설정을 이 수치만 보고 바꾸지 마세요.
4. 쿠폰 코드나 개인정보는 입력하지 않습니다. 익명 건수 복사는 선택 사항입니다. 코드는 세금·지역 추가 요금·일부 옵션 전용·최소 결제액·회원 제한·정률 할인·다른 할인과의 중복을 판정할 수 없습니다. 반드시 매장 테스트 장바구니에서 사용 전후를 대조하세요.

### 반복 점검을 줄이는 판매자 예시

할인 **후** 금액으로 무료 배송을 판단하는 경우입니다. 한 점포·국가·통화·옵션과 동일한 쿠폰 조건에 한해 직전 판정을 기기에 둡니다. 아래는 현재가가 일정 금액대에 처음 들어왔을 때 매장 테스트 후보만 고릅니다. 누락 뒤 복귀는 새로 봅니다. 위험 구간에서 총액 자체가 달라져도 새 구간으로 세지 않습니다. 과금이나 카트 호출은 없습니다.

```js
const { risk } = require("./tools/voucher.js");
const terms = { currency: "KRW", threshold: "100000", amount: "2000", fee: "3000" };
let previous = false;
const checks = [];
for (const [i, price] of ["99000", "100000", "101000", null, "101000", "102000"].entries()) {
  const current = price !== null && risk({ ...terms, price }) === true;
  if (current && !previous) checks.push(i + 1);
  previous = current;
}
console.log(checks); // [2, 5]
```

`risk`는 상품가보다 쿠폰이 크면 null을 돌려줍니다. 그 경우는 별도 검토하세요. 규칙 또는 대상이 바뀌면 영향받는 행 전체를 현재 조건으로 다시 확인합니다. 경계 밖의 상품도 표본을 뽑아 배송료 오류나 예외를 점검하세요.

### 개인 에이전트가 쿠폰만 기다릴 때

`node tools/twin_agent.cjs voucher`를 실행하세요. 가격이 같은 상태에서 2,000원 쿠폰은 후보 0건입니다. 저장한 요청을 복원해 1,000원 쿠폰이 온 뒤에는 100,000원으로 확인하고, 철회하면 이전 견적도 거절합니다. 아래는 같은 과정을 보여 주는 최소 예시입니다.

```js
const { start } = require("./tools/twin_agent.cjs");
const csv = require("node:fs").readFileSync("examples/twin/before.csv", "utf8").replace("119000","101000");
const scope = { store: "sample", currency: "KRW", country: "KR" };
const options = { ...scope, baseline: csv, approved: [1], registeredAt: 0,
  expiresAt: 100, maxAge: 10, coupon: true, budget: { ceiling: "100000" } };
const first = start(options);
const event = (t, amount) => ({ ...scope, observedAt: t, now: t, current: csv, limit: 1,
  voucher: amount ? { ...scope, observedAt: t, confirmed: true, start: 2, end: 30,
    threshold: "100000", fee: "3000", basis: "after", amount } : undefined });
console.log(first.plan(event(2, "2000")).length); // 0
const watcher = start(options, first.checkpoint());
const [task] = watcher.plan(event(4, "1000"));
const pair = { ...scope, before: 1, observedAt: 5, available: true, quantity: 1,
  applied: true, price: "101000", discount: "1000", plainExtra: "0", plainTotal: "101000",
  extra: "0", total: "100000" };
console.log(watcher.accepts(task, pair, 5)); // true
watcher.plan(event(6));
console.log(watcher.accepts(task, pair, 6)); // false
watcher.stop();
```

쿠폰 전용 요청은 등록 때와 같은 정상가의 승인 옵션만 봅니다. 다른 가격 감시와 분리하세요. `basis`는 무료배송 판단 시점이며 `before`는 할인 전, `after`는 할인 후입니다. 시작 초는 포함하고 종료 초는 제외합니다. 기한·국가·통화·현재가·적용 범위는 신뢰하는 호스트가 확인해야 합니다. 쿠폰 내용은 매 관측에 새로 주고 철회 시에는 생략합니다. 같은 초의 두 번째 관측이나 더 새로운 잘못된 조건이 오면 이전 견적은 무효입니다. 일정·배송 표·고정 최소비용·guarded 방식은 이 요청에 함께 쓰지 않습니다.

호스트가 동일한 상품·배송지·시각에 대한 두 견적과 실제 적용 성공을 확인한 경우에만 `accepts`로 검토합니다. 예시의 두 견적은 합성입니다. true는 금액 검사를 통과했다는 뜻입니다. 실제 표시에는 별도 동의와 최신 취소 확인이 필요합니다. 표시 완료 또는 철회한 요청은 `remove`하고 최신 상태만 저장하세요. 이 도구가 직접 카트나 기기에 접근하지 않습니다.

## 배송비 열이 없는 매장에서 시작하기

[판매자용 배송비 파일 만들기](../docs/twin.ko.html#seller)에서 **가상 매장으로 계산해 보기**를 누르세요. 상품 9개 중 재고가 없는 한 개를 제외하고 8개가 남습니다. 99,500원부터 무료이므로 이 중 2개에 무료 배송이 적용됩니다. 상품 수를 확인한 후 **가상 매장 예시 TSV 저장**을 누릅니다. 내 파일에서는 **내 상품 SKU·가격 포함 TSV 저장**으로 표시됩니다.

1. 실제로 시험할 때는 판매자가 공개를 허용한 실물 상품만 현재 시점의 Shopify CSV 한 장으로 준비합니다. 고객이나 주문 파일을 사용하지 마세요. 개인이 관심을 보인 상품이나 희망 금액을 입력할 필요가 없습니다.
2. 배송 국가, 판매 통화, 전국 공통 정액 한 개와 무료배송 기준을 넣습니다. 무료배송 기준이 없으면 비웁니다. 기준 금액과 같을 때 무료여야 합니다. 특정 지역 추가금, 묶음, 등급별 가격, 쿠폰과 별도 면제가 있으면 이 변환을 사용하지 마세요.
3. 공개 가능 여부를 확인하고 개수를 검토하세요. SKU는 영문 또는 숫자로 시작하고 영문·숫자·점·붙임표·밑줄로 최대 50자입니다. 활성·공개, 옵션 일치, Shopify의 재고 추적과 양수 수량이 필요합니다. 배송 필요 열이 있으면 참인 행만 남깁니다. 누락·중복 및 잘못된 값은 상품별로 처음 걸린 사유에 한 번 셉니다. 대상이 2,000행을 넘으면 범위를 나누세요. 한도 때문에 일부만 조용히 저장하는 동작은 없습니다.
4. 이 TSV는 선택된 CSV 안에서 적격인 **모든** 옵션의 SKU와 판매가, 재고 상태, 배송 조건을 담습니다. 익명 통계가 아닙니다. 저장 파일을 공유하기 전 공개 범위를 다시 확인하세요. 자동 게시, Google 등록, 매장 수정 기능은 없습니다. 저장한 파일은 초기화해도 남습니다.

## 판매자라면

1. **가상 매장 예시 보기**를 누르세요. 9행 중 1행의 올리브 이불과 3행의 책상 등만 가격이 내렸습니다. 2행의 모래색 이불은 109,000원 그대로입니다. 비교가만 생겼습니다.
2. 직접 시험하려면 [이전 예시](../examples/twin/before.csv)와 [현재 예시](../examples/twin/after.csv)를 쓰거나, 한 매장에서 두 시점에 내보낸 상품 CSV를 고르세요. 같은 기본 시장과 통화, 재고 위치 한 곳에서 같은 범위를 내보냅니다. 두 시각은 따로 기록합니다. 고객·주문 파일이나 비밀 키는 필요 없습니다.
3. 원본 UTF-8 파일을 시간순으로 선택하고 통화와 범위를 확인하세요. 스프레드시트가 SKU 맨 앞의 0을 지우거나 행을 재정렬하면 대조가 깨질 수 있습니다. 이 도구는 두 파일의 매장, 위치, 시각, 시장별 가격을 직접 검증할 수 없습니다.
4. 결과의 행 번호는 머리글 다음 첫 레코드부터 셉니다. 이미지 행도 번호에 포함합니다. 셀 안의 여러 줄은 한 레코드입니다. 가격 하락 후보부터 해당 옵션을 매장에서 직접 확인하세요. 화면의 **익명 집계 JSON**은 통화와 건수만 담습니다. 별도 공유는 사용자가 결정합니다.
5. 두 파일을 지우려면 초기화하세요. 브라우저 밖에 저장한 예시와 집계는 남습니다. 다음 행사에서 다시 쓰기까지 걸린 시간과 필요한 도움을 기록하세요.

## 원하는 총액으로 줄여 보기

[내가 요청한 옵션만 다시 확인](../docs/twin.ko.html#personal)을 열고 **예시 3건 바로 계산**을 누르세요. 1·2·3행을 각각 한 개씩 독립적으로 감시합니다. 목표는 배송비 포함 각 101,500원 이하이고 이 예시에서만 배송비 2,500원이 확정입니다.

|이전 행|상품|판정|
|---|---|---|
|1|올리브 이불|99,500원에 2,500원을 더하면 상한을 500원 초과합니다.|
|2|모래색 이불|판매가가 같아 보류합니다.|
|3|책상 등|99,000원에 2,500원을 더하면 상한과 같습니다. 이 상품만 카트를 다시 확인합니다.|

이제 상한을 101499로 바꾸고 다시 계산하세요. 3행까지 제외됩니다. 배송비를 면제받을 가능성이 있다면 최소 비용은 0입니다. 이때는 두 상품 모두 확인 대상입니다. 금액에 쉼표를 쓰지 마세요.

내 파일에서는 이전 파일의 행 번호를 쉼표로 구분해 최대 20개 입력합니다. 재고와 공개 정보가 확인된 행만 선택하세요. 요청 취소는 이 실습의 입력과 판정을 지웁니다. 전체 초기화는 파일 선택도 지웁니다. 개인 조건과 판정은 익명 집계에 포함되지 않습니다. 기존 외부 알림을 바꾸거나 매장으로 개인 조건을 보내는 기능은 없습니다.

## 개인 에이전트가 판매자 배송비를 받았을 때

[개인 요청 실습](../docs/twin.ko.html#personal)에서 **배송 조건 예시 바로 계산**을 누르세요. 정액 3,000원과 99,500원 이상 무료가 적용됩니다. 1행 올리브 이불은 99,500원, 3행 책상 등은 102,000원이므로 이번에는 **1행**만 재확인합니다.

직접 비교할 때는 위쪽에 이전·현재 CSV를 선택한 뒤 배송 조건 적용을 켜고 국가를 지정합니다. 판매자가 만든 표 또는 [배송 열이 있는 예시 TSV](../examples/twin/postage.tsv)와 같은 자료를 선택합니다. 가격과 재고, 시장과 작성 시각이 맞는지 확인하세요. 마감 실습과 배송 조건 실습의 파일 선택은 독립적입니다. 가상 예시는 고정 시각에만 적용됩니다.

- UTF-8 TSV 또는 CSV 한 장을 사용합니다. 4 MiB, 2,000행, 256열까지입니다. `id`는 같은 옵션의 SKU와 완전히 일치해야 합니다. `availability`는 `in_stock` 또는 `in stock`입니다.
- `price`만 있다면 현재 상품가입니다. `sale_price`와 `sale_price_effective_date`가 함께 있으면 `price`가 등록 당시 상품가이고 할인가가 현재 가격이어야 합니다. 이 경우 검사 시각이 행사 기간 안에 있어야 합니다.
- `shipping`은 `KR:::3000 KRW`, 선택 열 `free_shipping_threshold`는 `KR:99500 KRW`처럼 씁니다. 배송지 한 국가와 단일 서비스만 지원합니다. 기준과 같은 금액부터 무료가 되는 매장만 사용하세요. `shipping_label`만으로 금액을 계산하지 않습니다. 알 수 없는 행은 비용 하한을 0으로 두고 다시 확인합니다. 무료라고 확정하지 않습니다.
- 변경 시에는 상품가가 같아도 새 관측값을 넣습니다. 화면은 한 번 입력한 자료에만 적용됩니다. 현재 파일에 적힌 내용이 실제 결제와 맞는지 확인하고, 조건이 바뀌면 다시 계산하세요.

### 에이전트 재시작과 한 번의 확인

`node tools/twin_agent.cjs postage`는 가격은 그대로 두고 무료 배송 기준을 120,000원에서 99,500원으로 낮춥니다. 재시작 전에는 카트 후보가 0개이고 이후 1행이 선택됩니다. 가상 카트는 허용되며 완료 후 같은 응답을 다시 넣으면 거절됩니다.

```js
const fs = require("node:fs");
const { start } = require("./tools/twin_agent.cjs");
const read = file => fs.readFileSync("examples/twin/" + file, "utf8");
const scope = { store: "demo", country: "KR", currency: "KRW" };
const at = 1798329600;
const watch = start({ ...scope, baseline: read("before.csv"),
  approved: [1, 2, 3], registeredAt: at - 3600, expiresAt: at + 7200,
  maxAge: 30, priority: "unseen", budget: { ceiling: "101500" } });
const [task] = watch.plan({ ...scope, current: read("after.csv"),
  observedAt: at, now: at, limit: 1,
  postage: { ...scope, confirmed: true, observedAt: at,
    kind: "tsv", text: read("postage.tsv") } });
console.log(task.before); // 1
watch.stop();
```

`country`를 등록했다면 카트 응답도 같은 국가여야 합니다. `postage`를 쓰는 관측에서는 별도 `fees`나 `schedule`을 섞지 마세요. 원본 시각을 알 수 없거나 새 파일을 받지 못했다면 해당 입력을 생략하고 상품가 조건만 확인합니다. 이전 파일에 새 시각을 붙이지 마세요. 호스트가 파일의 출처와 실제 적용 범위를 확인해야 합니다.

## 어떤 행이 보류되나요?

- 한 파일은 최대 16 MiB, 50,000개 데이터 레코드, 512열까지 읽습니다. 원·엔은 소수 부분이 0이어야 합니다. 달러·유로·링깃은 소수 두 자리까지 받습니다. 판매가는 양수여야 합니다. 숫자 구분 기호와 통화 기호는 넣지 않습니다.
- 상품 핸들, SKU, 온라인 공개, 첫 옵션명과 값, 판매가, 비교가 열이 필요합니다. 비교가의 값은 비워도 됩니다. 상태·재고 추적·수량이 없으면 구매 가능 판정을 보류합니다. 현재와 이전 모두 활성·공개, Shopify 재고 추적과 양수 수량이 필요합니다. 품절 후 주문 허용도 보류합니다.
- 같은 SKU가 한 번씩 나오고 상품 핸들과 옵션 이름·값·순서·연결이 같아야 합니다. 바코드와 중량·단위 가격 관련 열도 값이 다르면 보류합니다. 같은 상품에서 옵션마다 다른 이름을 쓰거나 중간에 다른 상품이 끼어도 주의하세요. 빈 SKU와 중복 SKU는 양쪽 행을 각각 세므로 진단 합계가 현재 행 수보다 많을 수 있습니다.
- 같은 상품의 첫 행에서 공개, 상태와 옵션 이름·연결만 이어받습니다. 가격, 재고, SKU, 옵션값을 이어받지 않습니다. 브랜드나 설명에만 적힌 용량 변경은 놓칠 수 있습니다. 표시가 생겼다는 결과는 현재 비교가가 판매가보다 커졌다는 뜻입니다. 테마가 실제로 보여 주는 문구는 확인하지 않습니다.

## Google 상품 파일에 할인 종료 시각이 있다면

[먼저 끝나는 할인 찾기](../docs/twin.ko.html#deadlines)를 여세요. 예시를 사용하면 [판매자 예시 파일](../examples/twin/merchant.csv)까지 대조합니다. 2026년 12월 27일 00시 UTC에 3행은 10분, 1행은 두 시간이 남았습니다. 예시는 고정된 시각이며 내 파일은 검사한 시점이 기준입니다. 시간이 흘러도 결과가 자동 갱신되지 않습니다.

1. 판매자가 동일 매장·시장·통화의 자료이고 Google의 `id`가 각 옵션의 SKU와 정확히 같다는 사실을 확인합니다. ID가 상품 번호이거나 별도 접두어가 있다면 이 연동을 사용하지 마세요. 제목이나 비슷한 문자열로 대신 연결하지 않습니다.
2. UTF-8 CSV나 TSV 한 장에 `id`, `price`, `sale_price`, `sale_price_effective_date`, `availability`를 준비합니다. 가격은 `99000 KRW`처럼 쓰며, 등록할 때의 가격과 현재 판매가가 둘 다 일치해야 합니다. 재고는 `in_stock` 또는 `in stock`이 필요합니다. 한 줄 머리글, 최대 4 MiB, 2,000개 데이터 행입니다.
3. 기간은 시간대까지 명시합니다. 예를 들어 `2026-12-27T08:55+0900/2026-12-27T09:10+0900`입니다. 시작을 포함하고 종료는 제외합니다. 중복 ID, 공개 유예, 재고나 가격이 맞지 않는 행은 마감 순서에 넣지 않습니다. 별도 파일을 연결하지 않아도 기존 가격 비교는 가능합니다.
4. 같은 SKU를 두 상품에 재사용하거나 서로 다른 시장 파일을 섞지 마세요. 일정의 작성자·정확도와 카트의 결제 가능성은 이 파일만으로 증명할 수 없습니다. 원자료는 로컬에서만 처리하세요.

## 결제 조건을 개인 에이전트에서 확인하기

압축을 풀고 Node.js 20 이상에서 `node tools/twin_agent.cjs personal`을 실행하세요. 3행의 모의 카트가 상한과 같으면 `atLimit`은 참입니다. 배송비가 1원 오르면 `oneMore`는 거짓입니다.

```js
const fs = require("node:fs");
const { start } = require("./tools/twin_agent.cjs");
const sample = key => fs.readFileSync("examples/twin/" + key + ".csv", "utf8");
const scope = { store: "demo", currency: "KRW" };
const config = { ...scope, baseline: sample("before"), registeredAt: 0,
  expiresAt: 300, maxAge: 30, approved: [1, 2, 3], priority: "unseen",
  budget: { ceiling: "101500" } };
const session = start(config);
const fees = { ...scope, observedAt: 60, confirmed: true, rows: [
  { before: 1, price: "99500", minFee: "2500" },
  { before: 3, price: "99000", minFee: "2500" }
] };
const [task] = session.plan({ ...scope, current: sample("after"),
  observedAt: 60, now: 61, fees, limit: 1 });
const receipt = { ...scope, before: 3, observedAt: 62, quantity: 1,
  price: "99000", extra: "2500", total: "101500", available: true };
console.log(task.before, session.accepts(task, receipt, 63)); // 3 true
session.stop();
```

- 행마다 상한이 다르면 `budget`에 `{before, ceiling, minFee}` 객체를 배열로 넣습니다. 승인된 행을 한 번씩 포함하세요. 상한과 비용은 통화 단위의 숫자 문자열이며 최소 비용은 생략하면 0입니다. 등록 기간 내내 확실한 금액만 여기에 둡니다. 새 상한으로 바꾸면 다시 등록합니다.
- 한 번의 관측에서만 아는 비용은 `fees`로 줍니다. 호스트가 같은 매장·시장·배송지·시각과 옵션을 먼저 대조하고 이전 파일의 행 번호를 붙입니다. 판매자에게 승인 목록을 보낼 필요가 없습니다. `price`는 현재 판매가와 정확히 같은 표기여야 합니다. 달러·유로·링깃은 소수점 두 자리, 원·엔은 정수입니다. 가격 불일치나 행 누락 시 등록 조건만 남습니다. 두 최소 비용 중 큰 쪽을 씁니다. 한 번의 관측값은 다음 관측에 자동 적용되지 않습니다.
- `accepts`에는 그 세션이 바로 발급한 작업 객체와 해당 옵션의 실제 응답을 연결하세요. 호스트가 응답의 출처, 선택된 배송 방법, 지불할 모든 비용과 현재 권한을 검증합니다. `extra`는 상품가 외 실제 지불액입니다. 한 개 구매만 지원하고 쿠폰·묶음 등 추가 할인은 제외합니다. 새 관측, 세션 재시작, 철회, 만료 뒤에는 이전 작업을 사용할 수 없습니다.
- 실제 마감을 아는 `guarded` 세션은 `accepts` 전에 `observeEnd`를 호출하세요. 마감이 다르면 해당 작업의 판정을 막습니다. 실제 종료가 더 이르면 여유 시간도 적용합니다. 호스트가 표시 직전에 철회·만료와 중복을 다시 확인하고 표시 완료나 철회 후 `remove`를 호출합니다. 판정만으로 요청이 끝나지 않습니다. 상태 지문은 상한을 추측하는 데 쓰일 수 있어 외부에 공유하지 않습니다.

## 개인 에이전트를 개발한다면

Node.js 20 이상에서 압축을 푼 프로젝트의 최상위 폴더를 기준으로 실행합니다. 예시는 로컬에서만 돌며 파일을 바꾸지 않습니다.

```sh
node tools/twin_agent.cjs demo
node tools/twin_agent.cjs deadlines
node tools/twin_agent.cjs summary KRW examples/twin/before.csv examples/twin/after.csv
```

첫 명령은 사용자가 1·2·3행만 승인하고 한 번에 한 행만 다시 확인하는 예입니다. 첫 결과는 1행입니다. 같은 관측을 반복한 결과는 비어 있습니다. 1행을 끝낸 뒤 더 새로운 관측에서는 3행을 고릅니다. 두 번째 명령은 마감을 확인할 때 3행이 먼저 선택되는 과정과 종료 시각 불일치가 재시작 뒤에도 보존되는 예시입니다. 세 번째 명령은 매장 전체의 집계만 출력합니다.

아래 예시는 신뢰하는 로컬 호스트 한 곳에서 재시작을 모의합니다. 이전 스냅샷은 승인할 때의 파일로 고정합니다. 등록일과 현재 사이에 가격이 오르내려도 기준은 같습니다.

```js
const fs = require("node:fs");
const { start } = require("./tools/twin_agent.cjs");
const read = (key) => fs.readFileSync("examples/twin/" + key + ".csv", "utf8");
const scope = { store: "demo", currency: "KRW" };
const config = { ...scope, baseline: read("before"), registeredAt: 0,
  expiresAt: 300, maxAge: 30, approved: [1, 2, 3], priority: "fresh" };
const session = start(config);
const input = { ...scope, current: read("after"), observedAt: 60, now: 61, limit: 1 };
const tasks = session.plan(input);
session.remove(1);
const saved = JSON.parse(JSON.stringify(session.checkpoint()));
const resumed = start(config, saved);
console.log(tasks, resumed.plan(input));
console.log(resumed.plan({ ...input, observedAt: 120, now: 122 }));
resumed.stop();
```

- 초 단위 정수 시각을 씁니다. 같은 관측 시각이나 이전 관측은 다시 처리하지 않습니다. 확인 시각까지의 나이가 한도를 넘으면 쓰지 않습니다. 만료 시각과 결과의 `checkBefore`에 도달하면 해당 작업을 쓰지 않습니다.
- 기본값 `rotation`은 등록가 미만인 승인 항목 중 덜 최근에 고른 행을 우선합니다. `fresh`는 지난 관측에서 후보가 아니었던 항목에 우선권을 줍니다. 앞서 관측이 비어도 새 후보가 될 수 있습니다. 여러 파일에 걸친 일일 총한도는 호스트가 관리합니다.
- 완료·철회 시 `remove(등록행)`를 호출하고 모든 요청을 중지하려면 `stop()`을 호출합니다. 호출 직후 최신 상태를 호스트에 보관하세요. 세션은 자동 저장하지 않습니다. 같은 승인 원본과 최신 신뢰 상태로만 복구합니다. 상태에 행 번호와 시각이 있으므로 외부에 전달하지 마세요. 지문은 설정 혼용을 막는 용도입니다. 과거 값으로 되돌리거나 임의로 바꾸는 상황, 여러 프로세스의 동시 실행은 막지 못합니다.
- 모든 결과는 **재확인할 행**입니다. 들어온 CSV가 매장 자료라는 사실, 승인과 철회의 진위는 호스트가 확인해야 합니다. 승인 옵션·배송지·회원 조건·재고·배송비 포함 결제액·행사 종료·승인 기한을 최신 카트로 확인하고 중복 방지 기록을 대조하세요. 검증되지 않은 후보로 구매나 알림을 실행하지 않습니다. 실제 고객에게 보내는 기능은 포함하지 않았습니다.

### 처음 본 하락과 마감 우선권

- 가격 목록만 있다면 설정의 `priority`를 `"unseen"`으로 바꿔 보세요. 에이전트가 등록가 미만인 가격을 본 적이 없는 옵션부터 확인합니다. 한도 때문에 아직 카트를 확인하지 못한 옵션도 할인 가격을 관측했다면 기억합니다. 목록에 잠시 빠졌다가 다시 나와도 첫 하락으로 취급하지 않습니다. 대기 중인 요청을 완전히 버리지 않도록 호스트에서 재시도 여유도 확인하세요.
- `"deadline"`은 다음 조회까지 남은 시간 `nextIn`과 작업 여유 `margin`을 초 단위로 받습니다. 마감까지 여유가 부족한 후보는 제외하고 다음 기회까지 기다리면 늦는 행을 먼저 고릅니다. 다른 후보는 순환합니다. 종료가 확인되지 않은 후보도 가격이 내렸으면 재확인 대상입니다. 화면의 전체 마감 정렬과 달리 에이전트는 승인과 조회 한도까지 적용합니다.
- `"guarded"`는 같은 마감 규칙으로 시작합니다. 호스트가 **해당 옵션의 현재 카트에서 독립적으로 확인한 종료 시각**을 가진 경우에만 `session.observeEnd(task, 실제종료초)`를 호출합니다. 같은 세션에서 받은 작업 객체를 그대로 넘기며, 완료 처리와 상태 저장 전에 호출합니다. 시각이 다르면 반환값이 `true`가 되고 해당 세션은 이후 마감 우선을 끕니다. 이 상태도 저장됩니다. 다른 행의 정확한 시각도 무시하게 되므로 기본 설정은 그대로 두었습니다.

아래는 예시 파일로 마감을 대조하는 독립 실행 코드입니다. 실제 카트 없이도 순서를 검사합니다. `confirmed`는 호스트가 세 파일의 매장, 옵션 ID, 시장과 기준 시점을 확인했다는 선언입니다.

```js
const fs = require("node:fs");
const { start } = require("./tools/twin_agent.cjs");
const sample = key => fs.readFileSync("examples/twin/" + key + ".csv", "utf8");
const scope = { store: "demo", currency: "KRW" };
const now = 1798329600;
const session = start({
  ...scope, baseline: sample("before"), registeredAt: now - 7200,
  expiresAt: now + 10800, maxAge: 1200, approved: [1, 2, 3],
  priority: "guarded", nextIn: 900, margin: 30
});
const [task] = session.plan({
  ...scope, observedAt: now, now, current: sample("after"), limit: 1,
  schedule: { ...scope, observedAt: now, kind: "csv", text: sample("merchant"), confirmed: true }
});
console.log(task);
session.stop();
```
