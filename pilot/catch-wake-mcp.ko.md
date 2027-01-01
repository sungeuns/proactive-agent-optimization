# 가격표가 바뀔 때 비서 깨우기

판매자는 공개 가격 기록 한 개만 발행합니다. 비서는 같은 사용자가 한 매장에 등록한 여러 관심 상품과 한도를 기기 안에서 대조합니다. **변경 신호는 원문을 다시 읽으라는 뜻입니다.** 이 신호에 할인 여부, 사용자 정보, 화면 표시 권한은 담기지 않습니다.

## 1분 안에 확인하기

Linux와 Python 3.11 이상에서 `OfferWatch-Wake.pyz`를 둔 폴더로 이동하세요. 아래 예제는 임시 폴더에 가상의 매장을 만들고 120,000원에서 98,000원으로 바뀔 때 구독한 주소를 출력합니다. 계정이나 서버 설정을 변경하지 않습니다.

```sh
python3 -I -B -S - <<'PY'
import json, pathlib, select, subprocess, sys, tempfile, time
app = pathlib.Path("OfferWatch-Wake.pyz").resolve(strict=True)
cmd = [sys.executable, "-I", "-B", "-S", str(app)]
uri = "offerwatch://local/latest"
with tempfile.TemporaryDirectory() as folder:
    def publish(price):
        raw = json.dumps({"BOOK": price}, separators=(",", ":")).encode()
        subprocess.run(cmd + ["post", "Store", "public.jsonl"], cwd=folder,
                       input=raw, check=True, stdout=subprocess.DEVNULL)
    publish(120000)
    with subprocess.Popen(cmd + ["mcp", "Store", "public.jsonl"], cwd=folder,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0) as p:
        def receive():
            if not select.select([p.stdout], [], [], 3)[0]:
                raise TimeoutError("MCP")
            return json.loads(p.stdout.readline())
        try:
            params = {"notifications": {"resourceSubscriptions": [uri]}, "_meta": {
                "io.modelcontextprotocol/protocolVersion": "2026-07-28",
                "io.modelcontextprotocol/clientCapabilities": {}}}
            req = {"jsonrpc": "2.0", "id": 1, "method": "subscriptions/listen", "params": params}
            p.stdin.write(json.dumps(req).encode() + b"\n")
            ack = receive()
            assert ack["method"] == "notifications/subscriptions/acknowledged"
            assert ack["params"]["notifications"] == params["notifications"]
            time.sleep(1.1)
            publish(98000)
            event = receive()
            assert event["method"] == "notifications/resources/updated"
            for msg in [ack, event]:
                assert msg["params"]["_meta"]["io.modelcontextprotocol/subscriptionId"] == 1
            assert event["params"]["uri"] == uri
            print(event["params"]["uri"])
        finally:
            p.stdin.close()
PY
```

기대 출력은 `offerwatch://local/latest` 한 줄입니다. 이 예제는 수신 확인 후 연결을 닫습니다. 실제 비서는 아래 절차로 가격과 유효성을 별도로 확인합니다.

## 판매자가 발행할 때

`post Store public.jsonl`에는 해당 시점에 판매 중인 **모든 상품**의 배송비 포함 총액을 JSON 객체로 전달하세요. 빠진 항목은 판매가 끝난 것으로 처리됩니다. 같은 통화와 배송 조건을 유지하고 초당 한 번까지만 발행합니다. 과거 행을 바꾸지 말고 판매자가 관리하는 일반 파일에 기록하세요. 심볼릭 링크, 개인 파일, 주문 기록은 사용하지 않습니다. 한 파일은 최대 168행, 32 MiB입니다. 한도에 도달하면 새 기준으로 구독과 관심 조건을 다시 확인합니다.

## 에이전트 개발자가 연결할 때

두 규격 모두 `python3 -I -B -S OfferWatch-Wake.pyz mcp Store public.jsonl`을 표준 입출력으로 실행합니다. 호스트 설정에는 실행 파일과 공개 파일의 절대 경로를 권합니다. 요청은 한 줄에 JSON-RPC 메시지 하나씩 LF를 포함해 최대 65,536바이트입니다. 도구 호출만 제공하는 프로그램에서는 구독을 사용할 수 없습니다.

| 규격 | 구독 | 해제 |
| --- | --- | --- |
| [2025-11-25](https://modelcontextprotocol.io/specification/2025-11-25/server/resources) | `initialize`로 버전과 `resources.subscribe`를 확인하고 `notifications/initialized`를 보냅니다. `resources/subscribe`에 `{"uri":"offerwatch://local/latest"}`를 전달합니다. | 같은 주소로 `resources/unsubscribe`를 요청합니다. |
| [2026-07-28](https://modelcontextprotocol.io/specification/2026-07-28/basic/patterns/subscriptions) | 위 예시처럼 요청마다 버전과 클라이언트 기능을 넣습니다. `subscriptions/listen` 한 건에 주소 하나 또는 둘을 등록할 수 있습니다. 승인된 필터와 구독 ID를 확인합니다. | `notifications/cancelled`에 `{"requestId":1}`처럼 원래 구독 요청 ID를 전달합니다. |

공식 TypeScript SDK 2.6.0으로 두 방식 모두 확인했습니다. `versionNegotiation.mode`는 각각 `"legacy"`와 `{pin:"2026-07-28"}`로 지정했습니다. 새 방식은 한 프로세스에 서로 다른 구독 요청 ID를 최대 16개까지 유지합니다. `server/discover`로 지원 기능을 확인할 수 있습니다.

1. **먼저 구독하세요.** 보통 최신 정보 주소 하나면 충분합니다. 구독 자체는 최초 가격을 보내지 않습니다. 구독 승인 직후와 이후 `notifications/resources/updated`를 받을 때마다 원문을 확인하세요.
2. `resources/read`로 `offerwatch://local/latest`의 안내 JSON, `offerwatch://local/journal`의 전체 Pages-1 원문, 최신 안내를 차례로 읽습니다. 처음과 끝의 안내가 같고, 매장 `series`, 관측 마지막 초 `end`, 행 수 `lines`, 마지막 LF를 포함한 `bytes`와 `sha256`이 원문과 일치해야 합니다. 2026년 규격에서는 각 읽기가 독립적입니다.
3. 과거 기록이 바뀌거나 원문이 불완전하면 새 신호가 나오지 않습니다. 읽기 오류(`-32001` 또는 `-32603`)나 안내 불일치가 생기면 해당 후보를 보류하고 기한 안에서 횟수를 제한해 다시 읽습니다. 잘못된 첫 파일은 `hold`와 종료 코드 2로 거절됩니다.
4. 구독 중에는 약 75ms마다 파일 상태를 확인합니다. 연속 교체는 한 신호에 모일 수 있고 원문이 그대로면 신호가 없습니다. 알림 개수를 변동 횟수로 세지 마세요. 비서는 마지막 검증 기록을 보관하고 주기적으로 최신 상태를 대조합니다. 재시작하면 다시 구독하고 저장한 앞부분부터 이어지는지 확인합니다.
5. 가격 기록이 일치해도 발행처와 최신성은 별도로 확인해야 합니다. 실제 표시 직전에 동의, 기한, 재고, 수량, 최종 결제 총액을 다시 확인하세요. 이 서버는 모델 호출, 외부 전송, 화면 표시를 수행하지 않습니다.
