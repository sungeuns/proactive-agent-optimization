# 비서가 다시 켜졌을 때 매장 가격표를 확인하는 방법

판매자는 마지막 정상가와 관측 시각을 포함한 공개 가격표 하나를 유지한다. 비서는 관심 목록과 직전 표시 시각을 기기에 두고 **연결할 때마다 최신 본문을 읽는다.** 구독 가능한 경우 구독이 승인된 뒤에 한 번은 꼭 읽는다. 사용자가 비서를 꺼 둔 사이 같은 가격으로 되돌아온 상품도 중간 정상가 기록으로 구별할 수 있다. 관측 사이에 시작하고 끝나 기록이 없는 행사는 복원할 수 없다.

## 확인한 범위

[기존 SDK 시험](catch-renew-lookup.ko.md)은 로컬 클라이언트 2.6.0에서 재연결 6회와 구독 중 갱신 6회를 확인했다. [시험 코드](../tests/renew-lookup-mcp.cjs)는 첫 연결을 구독 없이 닫고, 다시 연결해 가격표를 읽은 뒤 구독한다. 실제 비서가 스스로 다시 켜지거나 중단 전 구독을 복구하는지, 사용자가 알림을 봤는지는 이 수치로 알 수 없다.

추가로 [기존 서버](../tools/offerwatch_renew_lookup_mcp.py)와 [SQLite 장부를 쓰는 서버](../tools/offerwatch_renew_checkpoint.py)에 두 규격의 요청을 직접 넣어 구독 직전과 직후를 비교했다. 전용 임시 폴더에 [shift.csv](../examples/renew-calendar/shift.csv)의 헤더 포함 17행을 두고 전체 33행 파일로 원자적으로 교체했다. `Session.handle`과 `updates()`를 정해진 순서로 호출해 시계와 네트워크의 영향을 배제했다. 아래는 **서버 한 종류당** 결과다.

| 순서 | 2025-11-25 통지 | 2026-07-28 통지 | 두 번째 읽기 |
| --- | ---: | ---: | --- |
| 읽기 → 교체 → 구독 → 읽기 | 0 | 0 | 둘 다 최신 |
| 읽기 → 구독 → 교체 → 읽기 | 1 | 1 | 둘 다 최신 |

두 상품 BAG과 BOX의 현재가는 처음과 끝 모두 95000이다. 첫 판에는 재할인 후보가 없지만 두 번째 판을 읽으면 둘 다 후보가 된다. [서버가 구독 시점의 판을 기준으로 저장](../tools/offerwatch_catch_origin_mcp.py)하므로 구독 전에 생긴 변경은 통지를 기다려도 놓친다. 첫 읽기가 이미 끝났다면 구독 승인 직후 재조회한다. 읽는 중 다시 통지가 오면 한 번 더 읽고 동일한 판은 중복 처리하지 않는다.

세 번째 순서에서는 구독한 세션을 버리고 중간 25행까지 공개한 뒤 새 세션에서 다시 구독했다. 과거 변경 통지는 0건이었고 직접 읽으면 BAG을 찾았다. 이어 33행을 공개하자 통지 1건이 왔고 다시 읽으면 BAG과 BOX를 모두 찾았다. 세 순서 모두 같은 판에서 두 번째로 통지를 확인했을 때 중복은 없었다. 이는 세션 객체 교체 실험이며 실제 프로세스 종료나 소비자 화면 표시는 측정하지 않았다.

[재현 시험](../tests/test_catch_renew_subscribe_window.py)은 3가지 순서 × 서버 2종 × 규격 2종의 12가지 조합을 검사한다. 같은 예시를 이용한 기능 검사이므로 독립적인 매장 12곳의 성과로 집계하지 않는다.

```sh
python3 -B -S -m unittest -v tests.test_catch_renew_subscribe_window
```

## 공식 규격에서 보장하는 범위

- [2025-11-25 리소스](https://modelcontextprotocol.io/specification/2025-11-25/server/resources)에서 `resources/list`는 목록, `resources/read`는 본문을 반환한다. `list_changed`는 목록 변경에 쓰인다. 특정 URI의 내용 변경은 서버가 지원할 때 `resources/subscribe`로 신청하며 `notifications/resources/updated`를 받으면 해당 URI를 읽는다.
- [2026-07-28 리소스](https://modelcontextprotocol.io/specification/2026-07-28/server/resources)에서는 `subscriptions/listen`의 `notifications.resourceSubscriptions`에 URI를 넣는다. [구독 규격](https://modelcontextprotocol.io/specification/2026-07-28/basic/patterns/subscriptions)에 따라 승인된 필터와 구독 ID를 확인한다. stdio 재연결 시 클라이언트가 다시 신청해야 한다. 변경 통지만으로 중단 기간의 모든 가격을 재생할 수 없다.
- [사용자 동의 원칙](https://modelcontextprotocol.io/specification/2026-07-28)에 따라 로컬 파일 접근과 리소스의 외부 모델 전송 범위를 구분한다. 판매자 파일에는 고객 식별자·예산·관심 목록을 넣지 않는다. 알림 직전에는 동의 철회, 중복, 재고, 배송비를 포함한 가격, 마감을 [표시 시험](catch-renew-delivery.ko.md)처럼 다시 확인한다.

## 실제 비서 도입 후보와 다음 시험

[Claude Code 공식 문서](https://code.claude.com/docs/en/mcp)에는 로컬 stdio 실행과 대화형 `@서버명:URI` 첨부가 명시돼 있다. `claude -p`에서는 같은 표기가 일반 텍스트로 남는다. 별도 MCP 이벤트 구독은 베타 기능이며 세션 종료 시 중단된다. [Gemini CLI 공식 문서](https://geminicli.com/docs/tools/mcp-server/)도 stdio, `/mcp`의 리소스 목록과 메시지 제출 시 본문 조회를 설명한다. 이번 조사에서는 두 제품의 문서만 확인했다. 실제 OfferWatch 연결과 자동 구독 여부는 아직 모른다.

첫 외부 시험은 **Claude Code 대화형 세션에서 동일 URI를 재시작 전후에 직접 첨부**하는 것으로 정한다. 기존 SDK에 없던 실제 호스트의 리소스 노출, 캐시 처리와 대화 첨부를 검증한다. 공개 예시만 사용하며 실제 모델에 보낼 수 있는 환경에서만 진행한다.

1. 검토한 [Lookup 실행 파일](../pilot/renew-lookup.ko.md)과 예시 첫 17행을 전용 폴더에 둔다. 로컬 범위에 서버 이름 `ow`와 실행 명령 `python3 -I -B -S /data/OfferWatch-Lookup.zip mcp /data/OfferWatch-history.csv`를 등록한다. 경로는 실제 절대 경로로 바꾼다.
2. `@ow:offerwatch://local/regular-prices`를 첨부하고 공개 본문 두 번째 값이 `1767657600100`인지 확인한다. 세션과 제공 프로세스를 종료한다. 같은 위치에 예시 전체를 원자적으로 교체하고 새 세션에서 같은 URI를 첨부한다.
3. 새 본문의 두 번째 값은 `1768089600100`이어야 한다. BAG과 BOX의 현재가는 모두 95000으로 유지되며 마지막 정상가 관측이 두 상품에 새로 생겨야 한다. 파일을 그대로 두고 다시 읽으면 동일한 본문이어야 한다. 이 기준값은 로컬 `calendar.pack`으로 확인했다.
4. 호스트 버전, 협상한 규격, 목록 노출, 본문 조회와 실제 첨부를 분리해 기록한다. 관찰할 수 없는 단계는 미확인으로 남긴다. 모델의 답변만으로 원본 일치를 판정하지 않는다. 수동 첨부 성공은 선제 알림 실적에서 제외한다.

이 시험은 신뢰하는 공개 예시의 호환성 확인용이다. 기존 Lookup 프로세스를 닫으면 이전 판과의 대조 상태도 사라진다. 이미 받은 이력을 바꿔치기한 경우는 [별도 재연결 시험](catch-renew-reconnect-plan.ko.md)에서 다룬다.
