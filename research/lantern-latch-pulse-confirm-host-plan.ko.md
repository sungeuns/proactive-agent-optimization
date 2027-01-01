# Codex에서 매번 동의한 경우에만 가격 알림 확인 결과를 받을 수 있는가

배포 ZIP에 대한 실행 전 계획이다. 앞선 임시 합성 서버 시험에서 Codex CLI 0.159.0은 빈 확인 폼의 `accept` 응답에 `content`가 없거나 `null`이어도 서버에 빈 객체를 보냈다. 이 차이를 놓치지 않도록 필수 불리언 하나가 있는 폼을 시험한다. [Codex 앱 서버의 사용자 확인 요청](https://developers.openai.com/codex/app-server/)과 [MCP의 폼 응답 규격](https://modelcontextprotocol.io/specification/2025-11-25/client/elicitation)을 따른다.

## 환경

Linux에서 네트워크와 PID, IPC를 분리한 bwrap 안에 빈 홈과 임시 설정을 만든다. 사용자 디렉터리에서 제공하는 파일은 설치된 Codex 실행 파일과 복사한 ZIP 두 개뿐이다. 읽기 전용 작업 폴더에서 `OfferWatch-Assistant.zip serve --sample --lang ko`를 등록한다. 실제 프로필, 설정, 데이터, 계정, 모델 턴은 사용하지 않는다. 격리와 버전 확인이 실패하면 실험을 중단한다.

앱 서버를 초기화하고 `mcpServerStatus/list`에서 인수 없는 읽기 전용 도구 `check_saved_price_alerts`를 확인한다. `thread/start`로 만든 임시 스레드 하나에서 `mcpServer/tool/call`을 순서대로 아홉 번 호출한다. 각 요청에는 고유한 `mcpServer/elicitation/request`와 이에 대응하는 `serverRequest/resolved`가 한 건씩 있어야 한다. 사용자 입력은 시험 코드가 대신한다.

## 사전 조건과 기대 결과

폼의 필수 항목은 `review` 하나이며 형식이 불리언이어야 한다. 참을 기본값으로 두지 않는다.

| 순서 | 앱에 보낸 응답 | 기대 결과 |
| --- | --- | --- |
| 1–2 | `decline`, `cancel` | 모두 보류 |
| 3–5 | `accept`이지만 `content` 생략, `null`, 빈 객체 | 모두 보류 |
| 6 | `accept`와 `review: false` | 보류 |
| 7 | `accept`와 `review: true`를 같은 요청 ID에 두 번 전송 | 한 건만 반환 |
| 8 | 새 요청 ID에 `accept`와 `review: true` | 한 건 반환 |
| 9 | `cancel` | 이전 승인과 관계없이 보류 |

보류된 일곱 건은 `isError: true`와 짧은 오류 문구만 허용한다. 구조화 결과, 표본 상품명, 가격, 경로는 없어야 한다. 성공한 두 건에서는 구조화 응답과 텍스트 JSON이 같고 `status`는 `needs_verification`, `sample`은 참, `may_display`는 거짓이어야 한다. 중복 응답은 새 호출로 세지 않는다.

별도 합성 기기 시험은 위의 아홉 건과 구분한다. 임시 저장소에서 배송비 포함 총액이 한도에 도달한 상품을 만든다. 첫 승인으로 후보가 실제로 존재하는지 확인하고, 다음 승인 폼을 받은 시점에 기기에서 관심을 철회한 뒤 참으로 응답한다. 두 번째 호출은 동일한 보류 문구를 내야 한다. 기기의 철회는 시험 코드만 수행한다. 각 조회 전후에는 철회 자체를 제외한 DB 내용 변경이 없어야 한다.

저장소에서 `python3 -I -B optional/lantern_latch_pulse_confirm_host.py`로 실행한다. 표준 출력에는 ZIP 해시와 집계만 남긴다. [저장한 값](../results/measured/lantern-latch-pulse-confirm-host.json)과 비교할 때 ZIP 해시도 확인한다. 이 실험은 앱 서버의 요청 전달과 도구 응답을 검증한다. 실제 사람의 의사, 화면 표시 여부, 모델의 도구 선택, 알림 수신율 및 다른 호스트의 동작을 추정할 수 없다.
