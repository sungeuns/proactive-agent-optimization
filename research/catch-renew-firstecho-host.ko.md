# 구독한 가격을 개인 비서의 표시 확인까지 연결하기

2026년 12월 31일 UTC · [Node 호스트](../tools/offerwatch_renew_firstecho_host.cjs) · [MCP 구독기](catch-renew-firstecho-mcp.ko.md) · [Python 워치](../tools/offerwatch_renew_firstecho.py) · [통합 시험](../tests/renew-firstecho-host.cjs)

공개 가격 신호는 MCP 표준 입출력으로 받는다. 개인 한도·카트·표시 확인은 별도의 로컬 Python 프로세스와 주고받는다. 신뢰하는 호스트가 해당 매장과 사용자를 인증하고 견적을 가져오며, 카드 표시와 영수증 저장을 담당한다. 카드에는 개인 정보를 보내지 않아도 되도록 상품·순번·금액·표시 가능 시각과 워치별 표식만 넘긴다.

## 시험 결과

실제 Node SDK 2.6.0, 로컬 MCP 서버, Python 프로세스와 SQLite를 사용했다. 카트 응답과 카드 표시는 시험용 콜백이다. 비서가 사람에게 발송한 적은 없다.

- 배송 포함 10만 원에 등록했다. 100,001원을 거쳐 10만 원으로 돌아온 마지막 알림 한 건을 SDK 수신 지점에서 누락시켰다. 500ms 주기 확인으로 다시 판을 읽었다. 첫 카트 조회가 예외로 끝나자 다음 주기에 같은 판을 읽어 카트를 확인했다. 공개 읽기 세 번, 개인 카트 조회 두 번, 모의 표시 한 번이었다. 마지막 로컬 응답은 304였다.
- 모의 화면이 영수증을 저장한 직후 Python이 답을 받기 전에 연결을 닫았다. 공개 파일도 치우고 호스트를 다시 시작했을 때 원래 표식으로 영수증 한 건을 찾아 워치를 종료했다. 추가 카트 조회와 모의 표시는 없었다.
- 카트를 여는 중 철회하면 취소 신호가 전달되고 표시는 없었다. 표시 결과가 null이고 영수증도 없을 때 성공을 기록하지 않았다. 다시 시도할 때는 같은 표식을 재사용해 기존 영수증부터 조회했다.
- 별도 시험에서 주기 확인을 끄고 일시 실패일 때만 40ms 뒤 한 번 더 시도했다. 첫 카트가 null이고 다음이 정상일 때 공개 읽기 한 번, 개인 카트 두 번으로 모의 표시 한 번에 성공했다. 두 번 모두 null이면 더 시도하지 않았다. 즉시 재시도를 끈 경우, 예외, 틀린 합계, 이전 판, 마감 임박, 파일 교체, 대기 중 철회는 카트를 한 번만 열었다.
- 시험용 매장 이름과 한도·카트·표시 표식 등 지정한 개인 필드가 SDK의 발신 메시지에 나타난 횟수는 0이었다. 호스트의 다른 경로를 전부 검사하거나 네트워크상 익명성을 검증한 것은 아니다.

## 호스트에서 사용하기

신뢰하는 `OfferWatch-FirstEcho.zip`과 그 안의 `tools/offerwatch_renew_firstecho_host.cjs`, `tools/offerwatch_renew_firstecho_mcp.cjs`를 준비한다. ZIP도 원래 이름으로 보관한다. 로컬 POSIX 환경, Python 3, Node.js 및 `@modelcontextprotocol/client` 2.6.0이 필요하다. 구독기와 같은 모듈 검색 경로에 설치하거나 `OW_MCP_DIR`에 SDK가 있는 `node_modules` 부모 디렉터리의 절대 경로를 지정한다.

다음은 호스트를 연결하는 함수다. 실제 서비스가 제공하는 `readCart`, `displayOnce`, `findReceipt`를 인수로 넘긴다. 가입과 재연결을 구분해 기존 워치 위에 다시 등록하지 않는다.

```js
const host = require("./tools/offerwatch_renew_firstecho_host.cjs");

async function attach({
  kit, db, file, registration, readCart, displayOnce, findReceipt
}) {
  if (registration) {
    await host.register({
      kit, db, watch: registration.watch, cart: registration.cart
    });
  }
  return host.subscribe({
    kit, db, file, periodMs: 60000, retryMs: 0,
    cart: ({ headers }, { signal }) => readCart({ headers, signal }),
    show: (card, { signal }) => displayOnce(card, signal),
    lookup: ({ ticket }, { signal }) => findReceipt(ticket, signal)
  });
}
```

1. `kit`, `db`, `file`은 절대 경로다. 소스 트리에서는 `kit`을 생략할 수 있다. 판매자가 원자적으로 교체하는 `file`은 한 매장과 배송 조건의 단일 공개 JSON이다. 개인별 `db`는 별도 비공개 디렉터리에 둔다. 새 데이터베이스는 0600 권한으로 만든다. 워치마다 단일 호스트가 처리한다.
2. 사용자 동의 후 등록하는 `watch`는 shop, sku, enabled, limit, until을 가진다. 단품 `INBOX-0`, 원화 정수, 마감은 유닉스 초다. `registration.cart`와 `readCart`의 반환값은 같은 매장의 인증된 장바구니 응답에서 축약한 견적이다. 키트의 `extract` 명령 출력에서 cart 값만 꺼낸다. 전체 응답과 토큰을 공개 파일에 넣지 않는다.
3. `readCart`가 명시적인 일시 실패를 뜻하는 null을 반환할 때만 `retryMs`를 설정하면 한 번 더 열 수 있다. 기본 0이며 1~5,000ms를 지정할 수 있다. 공개 파일의 세대와 마감 여유를 확인하고 비서가 워치를 다시 연다. 오류나 값 불일치는 빠른 재시도 대상에서 제외한다. 정기 확인에 따른 다음 판독은 별개다.
4. `displayOnce`는 같은 ticket으로 카드를 중복 표시하지 않아야 한다. 실제로 표시한 뒤 `{ticket, seq, total, shown_ms}`를 로컬 저장하고 반환한다. 표시를 확인할 수 없으면 null을 반환한다. `shown_ms`는 유닉스 밀리초로 카드의 start 이상, before_ms 미만이어야 한다. `findReceipt`는 해당 표식의 기존 영수증이나 확인된 부재를 나타내는 null을 반환한다. 조회 자체에 실패하면 예외로 보류한다. 표시와 영수증 저장 사이에 종료될 위험은 호스트가 별도로 처리해야 한다.
5. 반환된 구독의 `done`은 완료 또는 종료 결과를 담은 Promise다. `done` 동작을 받은 워치는 지워진다. `await sub.stop()`은 워치를 보존한 채 연결만 중단한다. 재개하려면 등록 없이 같은 데이터베이스로 연결한다. 철회하려면 `await sub.cancel()` 또는 `await host.cancel({kit, db})`로 지우고 결과를 확인한다. 외부 호출은 AbortSignal과 마감 시각을 준수해야 한다. 이미 완료한 외부 발송은 되돌릴 수 없다.
6. `await sub.check()`로 수동 확인하고 `sub.stats()`로 집계를 받는다. 공개 알림이 사라지면 기본 60초마다 다시 읽는다. 주기보다 짧은 할인을 놓칠 수 있다. 한 명령에 주어진 시간은 10초다. 별도 프로세스가 같은 워치를 동시에 운영하거나 응답하지 않는 호스트 콜백까지 강제 종료하는 경우는 지원하지 않는다.

저장소에서는 아래 시험을 실행한다. ZIP 인수를 주면 두 JS 모듈이 소스와 같은지 대조하고 ZIP에 들어간 모듈과 Python 진입점을 사용한다.

```sh
node tests/renew-firstecho-host.cjs
node tests/renew-firstecho-host.cjs /absolute/OfferWatch-FirstEcho.zip
```
