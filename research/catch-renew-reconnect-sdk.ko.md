# MCP 재연결 예제와 구독 전후의 가격 변경

**구독 승인을 확인한 직후 최신 가격표를 읽는다.** 비서가 구독을 신청하기 직전이나 꺼져 있던 동안 가격이 바뀌면, 변경 통지만 기다리는 비서는 지난번의 빈 후보 목록을 계속 볼 수 있다. [실행 예제](../tests/renew-reconnect-mcp.cjs)에서 두 경우 모두 같은 자료를 다시 읽자 재할인 상품 BAG을 찾았다.

## 실행

Linux에서 Node.js 24.19.0, `@modelcontextprotocol/client` 2.6.0, Python 3.14.6으로 확인했다. [재연결 ZIP](../pilot/renew-reconnect.ko.md)은 직접 실행하는 코드이므로 검토한 파일을 사용한다. 기본 SDK 위치는 `artifacts/mcp/node_modules/@modelcontextprotocol/client`다. 저장소 루트에서 아래와 같이 실행한다. 첫 명령은 ZIP을 생성할 때만 필요하다.

```sh
python3 -B -m optional.catch_renew_reconnect_kit --write
node tests/renew-reconnect-mcp.cjs artifacts/OfferWatch-Reconnect.zip
```

저장소 밖에서 실행하려면 CJS 파일과 ZIP만 같은 폴더에 복사한 뒤 그 폴더에서 실행한다. `OW_MCP_DIR`에 지정할 경로는 설치된 SDK의 `node_modules`를 담고 있는 폴더다. 별도 Python 실행 파일은 `RENEW_PYTHON`으로 지정할 수 있다.

```sh
OW_MCP_DIR=/abs/artifacts/mcp node renew-reconnect-mcp.cjs OfferWatch-Reconnect.zip
```

실행 중에는 인터넷 연결, 모델, 계정이나 실제 고객 정보가 필요 없다. 각 조건마다 임시 폴더에서 새 판매자 CSV와 전용 SQLite 장부를 만들고 종료 시 정리한다. 검증에 실패하면 종료 코드가 0이 아니다.

## 관찰 결과

세 조건에 같은 [예시](../examples/renew-calendar/shift.csv)를 사용했다. 머리글을 포함한 첫 17행에서는 관심 상품 BAG과 BOX 모두 재할인 기록이 없다. 25행까지 공개하면 중간에 BAG만 정상가로 돌아온 적이 있다. 현재 가격은 전후 모두 95000이다. 판매자에게는 고정 URI `offerwatch://local/regular-prices`를 요청하며, 관심 상품과 기준 시각은 비서가 ZIP의 `from_packet`으로 대조한다.

| 17행에서 25행으로 교체한 시점                    | 변경 통지 수 2025-11-25 | 변경 통지 수 2026-07-28 | 승인 후 조회한 후보 |
| ------------------------------------------------ | ----------------------: | ----------------------: | ------------------- |
| `before` 첫 조회와 구독 신청 사이                |                       0 |                       0 | BAG                 |
| `after` 구독 승인 직후, 본문을 읽기 전           |                       1 |                       1 | BAG                 |
| `offline` 구독 중인 연결 종료 후 새 서버 시작 전 |                       0 |                       0 | BAG                 |

`before`와 `offline`에서 관측한 기존 값은 `cached: []`이다. 재조회 결과는 `fresh: ["BAG"]`이고, 재조회가 끝난 뒤 300ms 더 기다릴 때까지 통지가 없었다. 같은 실행의 두 읽기를 비교했으며 별도 대조군의 실사용 알림 효과를 측정하지 않았다. `after`는 통지에 따라 다시 읽어도 동일한 판과 후보를 확인했다.

`offline`에서는 새 프로세스의 구독이 작동하는지 확인하기 위해 이어서 33행까지 공개했다. 규격별로 추가 통지 1건이 왔고 `next`는 BAG과 BOX였다. 등록 시각을 고정해 BAG이 다시 포함되므로 이전에 전달한 상품은 비서가 표시 이력으로 걸러야 한다.

검사 한 번에 규격 2개 × 조건 3개, 서버 연결 8회, 이 중 재연결 2회, 본문 조회와 로컬 후보 대조 14회다. 서로 다른 임시 폴더 두 곳에서 예제와 ZIP을 동시에 실행해 같은 JSON 결과와 임시 파일 정리를 확인했다. 이 수치는 같은 예시의 재현성 검사이며 실제 비서 제품이나 알림 도달률의 관측치는 아니다.

## 실제 비서에 적용할 때

1. 통지 처리기를 먼저 등록한다. [2025-11-25](https://modelcontextprotocol.io/specification/2025-11-25/server/resources)는 `subscribeResource` 완료를 기다린다. [2026-07-28](https://modelcontextprotocol.io/specification/2026-07-28/basic/patterns/subscriptions)은 `listen` 완료 후 `honoredFilter`에서 요청한 URI를 확인한다. stdio를 다시 연결할 때마다 이 절차를 반복한다.
2. 승인 직후와 이후 통지 수신 시에 `readResource`로 본문을 확인한다. 구독을 지원하지 않는 비서는 재연결 때 직접 조회한다. 예제의 300ms는 통지 부재를 관찰하는 시간이며 운영 중 조회 주기로 정한 값이 아니다.
3. 읽기나 이력 검증에 실패하면 해당 가격으로 행동하지 않는다. 자동 표시 전에는 사용자 동의와 직전 표시 이력, 재고, 배송비, 행사 종료 시각을 별도로 확인한다. [세션 단위 검사와 실제 비서 도입 시험](catch-renew-reconnect-adoption.ko.md)에 후속 검증 범위를 정리했다.
