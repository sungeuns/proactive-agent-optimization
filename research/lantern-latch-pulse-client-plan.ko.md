# 실제 MCP 클라이언트가 배포 ZIP의 가격 알림 도구를 발견할 수 있는가

실행 전에 정한 호환성 시험이다. 설치된 `@modelcontextprotocol/client` 2.6.0의 `Client`와 `StdioClientTransport`를 그대로 쓴다. 서버 코드를 가져오거나 요청을 재작성하지 않는다. 임시 폴더에 복사한 `artifacts/OfferWatch-Assistant.zip`을 `python3 -I -B`로 실행한다. 실제 계정, 기존 에이전트 설정, 외부 서비스, 모델은 사용하지 않는다.

## 통과 조건

1. 한국어·영어·일본어 각각에 기본 설정, 자동 협상, 2026-07-28 지정 연결을 교차해서 아홉 세션을 연다. 기본 설정에서는 2025-11-25, 나머지는 2026-07-28로 연결돼야 한다. [이전 초기화 규격](https://modelcontextprotocol.io/specification/2025-11-25/basic/lifecycle)과 [새 탐색 규격](https://modelcontextprotocol.io/specification/2026-07-28/server/discover)을 구분한다. 새 규격에서 SDK가 별도 프로세스를 탐색하고 새 연결에서 곧바로 목록을 요청해도 성공해야 한다.
2. 각 세션에서 SDK가 조회한 목록에 인수가 없는 읽기 전용 도구 `check_saved_price_alerts` 한 개만 있어야 한다. 목록에서 얻은 이름으로 인수 생략과 빈 객체를 각각 호출한다. 두 번 모두 구조화 응답과 텍스트 JSON이 정확히 일치하고, `status`는 `needs_verification`, `may_display`는 거짓, `sample`은 참이어야 한다.
3. 두 성공 호출 사이에 없는 도구, `null` 인수, 허용되지 않은 추가 인수를 각각 보낸다. 앞의 둘은 JSON-RPC 오류 `-32602`, 마지막은 도구 결과 `isError: true`여야 한다. [도구 오류 규격](https://modelcontextprotocol.io/specification/2026-07-28/server/tools)을 따른다. 시험 입력의 표식이나 임시 경로가 응답에 노출되거나 진단 출력이 생기면 실패로 처리한다.
4. 배포본과 임시 디렉터리의 파일 변화를 확인한다. 별도 합성 DB 시험에서는 한국어 자동 협상 세션을 유지한 채 등록 직후, 배송비 포함 한도에 도달했으나 기기에서 읽기 전, 기기에서 후보로 보존한 뒤, 철회 뒤에 각각 조회한다. 순서대로 `no_match`, `needs_verification`, `needs_verification`, `unavailable`이어야 한다. 네 번 모두 `sample`과 `may_display`가 거짓이고 조회 전후 두 DB의 바이트가 같아야 한다.

## 후속 검증

도구만 제공하는 첫 빌드의 시험을 마친 뒤 사용자 선택 프롬프트가 추가되었다. 새 빌드에는 다음 조건을 추가해 다시 시험한다. 열 세션 각각에서 `prompts/list`가 인수 없는 `review_saved_alerts` 한 개를 반환하고, `prompts/get`의 사용자 메시지는 도구 이름을 명시해야 한다. 프롬프트 조회 전후 DB가 같아야 한다. 목록 조회와 프롬프트 요청은 도구 호출 수에서 제외한다.

집계에는 SDK 버전, 성공한 세션의 언어·협상 방식·규격, 호출 건수, ZIP의 SHA-256만 사용하고 원문 요청과 응답은 저장하지 않는다. 도구 선택은 시험 코드가 명시적으로 수행하므로 모델의 자발적 선택률, 실제 고객의 알림 수신율, 외부 전송 성공률을 추정할 수 없다.

저장소 루트에서 `python3 -B -m optional.lantern_latch_pulse_assistant_kit --build`로 ZIP을 만들고 `artifacts/mcp`에 SDK 2.6.0이 설치된 환경에서 `node optional/lantern_latch_pulse_assistant_client.cjs`를 실행하면 집계 JSON만 출력한다. 회귀 시험은 `node --test --test-isolation=none tests/lantern-latch-pulse-assistant-client.test.cjs`로 실행한다.

오프라인 배포 폴더에서는 `artifacts`에 ZIP이 없으면 루트의 같은 이름을 사용한다. SDK가 없는 경우 회귀 시험은 건너뛴 것으로 표시한다. SDK가 있는 환경에서는 `node optional/lantern_latch_pulse_assistant_client.cjs | cmp - results/measured/lantern-latch-pulse-assistant-client.json`으로 [저장한 집계](../results/measured/lantern-latch-pulse-assistant-client.json)와 비교한다. ZIP 안의 설명서만 바뀌어도 SHA-256은 달라진다.

## 메뉴 문장 변경 후 세 번째 빌드

두 번째 빌드(83d126c4)에서 [긴 문장과 짧은 문장의 함수 선택](../results/measured/lantern-latch-pulse-assistant.json)을 비교했다. 이제 세 번째 빌드(7e3629fe)에서 도구명 명시 조건을 각 언어의 짧은 대조 문장과 완전히 일치하는지 확인하는 조건으로 바꾼다. 실행 승인 단계는 클라이언트에 둔다. 나머지 검증은 동일하게 유지한다.

최종 ZIP(e957f525)은 입력을 읽을 때 처리할 예외만 명시했다. 같은 검사를 다시 실행한다.
