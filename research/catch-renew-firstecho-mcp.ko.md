# 가격 갱신 통지가 사라지면 공개판을 다시 읽는다

2026년 12월 31일 UTC · [사전 계획](catch-renew-firstecho-mcp-plan.ko.md) · [실측 원본](../results/measured/catch-renew-firstecho-mcp.json) · [요약](../results/catch-renew-firstecho-mcp.json) · [검산](../optional/catch_renew_firstecho_mcp.py)

기존 [구독 시험](catch-renew-firstwindow-mcp.ko.md)에서는 재연결 직후 최신 가격을 읽었다. 이번에는 연결을 유지한 동안 마지막 알림까지 사라졌다. 추가 변경이 없으면 구독만으로는 새 값을 모른다. **700ms에 한 번 공개판을 확인한 비서는 마지막 판을 두 프로토콜 모두에서 회수했다.** 이 간격은 실험을 짧게 진행하기 위해 정했다.

## 어떤 비용이 들었나

로컬 MCP 서버에 처음 10만 원을 공개하고 같은 초에 100,001원, 100,002원, 10만 원을 차례로 확정했다. Node SDK 2.6.0이 세 차례 갱신을 실제로 받았다. 시험 코드에서 첫 번째와 세 번째 알림을 구독기에 넘기지 않았다. 마지막 게시 후 두 주기 이상 기다렸다. 아래 시간은 마지막 게시부터 로컬 호스트 콜백에 진입할 때까지다.

| 프로토콜 | 확인 방법 | 호스트에 전달한 순번 | 공개 읽기 | 읽은 본문 | 마지막 판까지 |
|---|---|---|---:|---:|---:|
| 2025-11-25 | 구독 직후 및 통지 | 1, 3 | 2 | 218 B | 놓침 |
| 2025-11-25 | 위와 같고 700ms 주기 추가 | 1, 3, 4 | 4 | 458 B | 497ms |
| 2026-07-28 | 구독 직후 및 통지 | 1, 3 | 2 | 218 B | 놓침 |
| 2026-07-28 | 위와 같고 700ms 주기 추가 | 1, 3, 4 | 4 | 458 B | 493ms |

두 번째 판은 두 방식 모두 호스트에 전달하지 못했다. 주기 확인으로 네 번째 판을 다시 읽어도 호스트가 이미 수락했으므로 두 번째 콜백은 없었다. 읽기 수는 실제 표준 입출력의 `resources/read` 요청 수, 바이트 수는 JSON 공개 데이터의 UTF-8 길이 합이다. 구독 메시지와 프로토콜의 바깥 필드는 빠졌다. 짧은 합성 사례이므로 원격 비용이나 모바일 수신율로 해석할 수 없다.

- 첫 전달에서 재시도를 요청하고 다음 전달에서 오류를 던졌다. 같은 판을 세 차례 호출했고 세 번째에 수락했다. 호스트가 받은 로컬 응답은 200, 304, 304였다. 304에서도 이전 확인이 끝나지 않았으면 다시 시도할 수 있다.
- 서버를 두 번 닫고 다시 구독했다. 순번 역행, 같은 순번의 내용 변경, 불필요한 개인 필드, 만료판을 거부했다. 9판 후에 11판만 새로 넘겼다.
- 느린 호스트 콜백 중 수동 점검 32회와 주기·갱신이 겹쳤을 때 동시 콜백은 최대 한 개였다. 끝나기 전 철회하면 콜백에 취소 신호가 갔고 추가 판은 넘기지 않았다. 진행 중인 외부 처리를 실제로 멈추려면 호스트가 신호를 확인해야 한다.

## 실행하기

[구독기](../tools/offerwatch_renew_firstecho_mcp.cjs)는 로컬 POSIX 환경, Python 3, Node.js, `@modelcontextprotocol/client` 2.6.0을 사용한다. 이 모듈의 상위 디렉터리에서 패키지를 찾거나 `OW_MCP_DIR`에 SDK가 설치된 `node_modules`의 부모 디렉터리 절대 경로를 지정한다. 저장소에서는 `artifacts/mcp`가 그 위치다. 외부 서비스나 토큰은 사용하지 않는다.

신뢰하는 키트를 직접 실행할 수 있는 환경에서만 사용한다. `kit`은 `OfferWatch-FirstEcho.zip` 또는 `OfferWatch-FirstWindow.zip`의 절대 경로다. 소스 트리에서만 생략할 수 있다. ZIP을 별도로 보관하고 `tools/offerwatch_renew_firstecho_mcp.cjs`를 풀어 놓는다. `file`은 같은 매장·상품·배송 조건에서 원자적으로 교체하는 단일 공개 파일의 절대 경로다. 링크를 허용하지 않는다. 예시에는 발행 시각이 이미 지났고 마감이 남은 합성 데이터만 쓴다. 이전 예시 파일의 고정 미래 시각은 현재 공개판으로 전달되지 않는다.

```js
const { monitor } = require("./tools/offerwatch_renew_firstecho_mcp.cjs");
async function start(kit, file) {
  const sub = await monitor({
    kit, file, periodMs: 60000,
    async onHint(hint, { signal, reason }) {
      if (signal.aborted) return "retry";
      console.log(reason, hint.now[0]);
      return "accepted";
    },
  });
  return sub;
}
```

이 예시는 판 번호를 출력하고 그 출력만 수락한다. `onHint`에서 새 판의 처리를 실제로 맡은 뒤에만 `accepted`를 반환한다. 오류 또는 다른 반환값은 다음 읽기에서 재시도를 허용한다. 새 판이 왔다면 새 판이 우선한다. `publicResponse(hint, match)`는 호스트의 JSON 조회가 요구하는 ETag와 200 또는 304를 만든다. 이는 이미 받은 공개 레코드의 로컬 변환이다. 실제 MCP 읽기는 매번 본문 전체를 가져온다.

기본 프로토콜은 `2026-07-28`이며 `version: "2025-11-25"`로 바꿀 수 있다. 주기 기본값은 60,000ms다. 100ms 이상을 지정하거나 0으로 끈다. `await sub.check()`는 수동 점검, `sub.stats()`는 누적 집계, `await sub.stop()`은 구독 종료다. 프로세스가 다시 열리면 호스트가 별도로 저장한 워치와 표시 확인이 필요하다. 이미 끝난 할인과 최종판 이전의 모든 변경을 복원하지는 못한다.

```sh
python3 -B -S -m optional.catch_renew_firstecho_mcp
python3 -B -S -m unittest tests.test_catch_renew_firstecho_mcp
node tests/renew-firstecho-mcp.cjs
node tests/renew-firstecho-mcp.cjs /absolute/OfferWatch-FirstEcho.zip
```

[실시간 시험](../tests/renew-firstecho-mcp.cjs)은 소스와 키트 중 지정된 쪽을 실행한다. [단위 시험](../tests/test_catch_renew_firstecho_mcp.py)에서는 파이썬과 자바스크립트가 같은 공개판·ETag를 처리하는지도 검산한다. 이 구독기 시험은 카트를 열거나 화면을 표시하지 않았다. [별도 호스트 연동](catch-renew-firstecho-host.ko.md)은 비공개 워치와 모의 카트·표시 결과를 연결한다.
