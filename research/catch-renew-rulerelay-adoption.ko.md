# 구독을 갱신해도 누락된 철회가 돌아오지는 않는다

**판매자는 승인한 상품·수량의 전체 시간표 한 개를 유지하고, 비서는 변경 소식을 받으면 그 원본을 다시 읽는 방식부터 시험한다.** 기존 피드나 자동화 도구는 변경을 빨리 알아채는 데 쓸 수 있다. 철회와 재등록을 판정하려면 어떤 범위의 자료를 언제까지 확인했는지도 알아야 한다.

## 공개 규격에서 확인한 차이

- [Atom 전체 피드 규격](https://www.rfc-editor.org/rfc/rfc5005.html#section-2)은 `fh:complete`로 전체 목록을 표시한다. 한편 [WebSub 배포 규칙](https://www.w3.org/TR/websub/#content-distribution)은 허브가 이미 전달한 Atom 항목을 생략할 수 있도록 한다. 따라서 **콜백 본문에 전체 표시가 남아 있어도** 원본과 같은 항목이 모두 들어 있다고 가정하면 위험하다. [Atom 삭제 표식](https://www.rfc-editor.org/rfc/rfc6721.html#section-3) 역시 수신기가 무시할 수 있다.
- [WebSub 5.1절·5.3절](https://www.w3.org/TR/2026/REC-websub-20260602/)에 따르면 갱신은 검증을 마쳐야 반영된다. 임대 기간은 허브가 확인 요청을 보낸 때부터 계산한다. 개별 배포 재시도가 끝나도 구독은 계속될 수 있다. 구독 만료일만 보면 이런 누락은 드러나지 않는다.

## 로컬 호환성 확인

[격리된 매장의 관리자 CSV 두 개](../results/measured/catch-renew-rulefeed-exports.json)를 [RuleFeed](../tools/offerwatch_renew_rulefeed.js)로 읽었다. 상품 10번, 2개, 서울 고정 시차로 판정한 후보는 7건에서 4건으로 바뀌었다. 유지·할인율 변경·시간 이동·신규가 각각 1건이고 4건이 대상에서 빠졌다. 제외에는 수량·상품 변경도 포함한다. 아래는 이 결과를 **합성 Atom 문서 8개**로 만들어 WordPress 7.2에 포함된 SimplePie 1.9.0의 캐시와 URL 읽기를 끄고 파싱한 결과다. 실제 WebSub 허브 동작은 시험하지 않았다.

| 두 번째 판을 반영한 방법 | 맞은 현재 일정 / 4 | 제외됐는데 남은 일정 |
|---|---:|---:|
| 이전 판 유지, 수정 소식 유실 | 1 | 4 |
| 유지 1건을 생략한 본문으로 교체 | 3 | 0 |
| 같은 본문을 이전 판에 합침 | 4 | 4 |
| 합치면서 별도 삭제 표식 4개 반영 | 4 | 0 |
| 판매자 원본 전체로 교체 | 4 | 0 |

행사별 문서 4개는 이전판, 최신판, 최신판에서 유지 항목만 뺀 판, 여기에 삭제 표식을 추가한 판이다. 모두 `fh:complete`를 유지했다. 같은 비교 안에서만 유효한 별칭을 [Atom 항목 ID](https://www.rfc-editor.org/rfc/rfc4287.html#section-4.2.6)의 끝에 붙이고 본문에 변경 순번과 UTC 시작·종료를 넣었다. 세 값이 전부 같아야 일치로 셌다. 할인율만 바뀌어도 순번이 달라진다. 표식 4개는 일반 항목 목록 밖에 있어 [get_feed_tags](https://simplepie.org/wiki/reference/simplepie/get_feed_tags)로 직접 읽었다. 표의 교체와 병합은 실험 코드가 수행했다.

나머지 4개는 한 항목에 판번호와 시간 쌍의 목록을 넣은 이전판·최신판·명시적 빈 목록, 그리고 항목 자체가 없는 문서다. 앞의 세 문서에서 각각 7개·4개·0개의 시간 쌍을 읽었다. 마지막 문서에는 판번호조차 없었다. **0건을 확인한 판과 새 소식을 못 받은 상태**를 구별할 수 있다. 이 형식은 별도 약속이며 자동 구독, 카트 가격이나 사용자 화면까지 검증한 결과는 아니다.

## 판매자와 비서가 함께 시험할 순서

1. **한 범위만 승인한다.** 매장·상품·수량·공개 구매 조건을 고정하고, 판번호·확인 시각·확인 기한·시간 쌍을 전달한다. 조건만 바뀌어도 새 판을 낸다. [관리자 CSV](catch-renew-rulefeed-adoption.ko.md)와 내부 규칙 ID는 판매자 기기에, 예산과 수신 동의는 구매자 기기에 둔다. 기존 파일별 별칭을 여러 세션에 걸친 영구 ID로 쓰지 않는다.
2. **실행 환경에 맞게 다시 연결한다.** WebSub를 쓰면 임대 만료 전에 재신청하고 확인 실패 시 원본 조회를 유지한다. [MCP 2026-07-28 자원 구독](https://modelcontextprotocol.io/specification/2026-07-28/server/resources#subscriptions)을 지원하면 시간표 URI를 `subscriptions/listen`으로 요청한다. [첫 승인 응답](https://modelcontextprotocol.io/specification/2026-07-28/basic/patterns/subscriptions)에 그 URI가 있는지 확인하고, 표준 입출력 연결을 다시 열면 재신청한다. 두 경로 모두 최초 연결·재연결 직후 전체판을 읽고, 읽는 도중 변경 소식이 왔다면 한 번 더 대조한다.
3. **알림 전에 별도로 검산한다.** 이전 판은 무시하고, 같은 판의 내용이 다르거나 범위가 바뀌면 보류한다. [MCP 캐시 기한](https://modelcontextprotocol.io/specification/2026-07-28/server/utilities/caching)은 응답 재사용을 위한 힌트다. 낡은 사본을 다시 받아도 판매자 확인 기한을 늘리지 않는다. 기한이 지나면 허용된 조회량 안에서 원본을 다시 읽고, 최신 카트와 동의가 확인된 현재 기회만 표시한다. 철회 시 기존 예약을 거두고 이미 종료된 기회는 소급하지 않는다.
4. **며칠간 발송을 끈 채 비교한다.** 같은 조회 한도의 정기 확인과 함께 구독 갱신 실패, 마지막 철회 누락, 중복·역순 도착, 비서 재시작을 넣는다. 철회 후 남은 예약 수, 잘못 거둔 일정 수, 복구 시간, 판매자 조회량, 마감 전 검산 수를 나눠 센다. 최신판이 돌아와도 공백 중 끝난 기회는 복구되지 않는다.

[OpenClaw의 스트림 자동화](https://docs.openclaw.ai/automation/cron-jobs/schedules#stream-sources)는 직전 실행 신호 이후 30초 안에 들어온 줄을 합칠 수 있고 실패한 작업을 재시도하지 않는다. 이 경로에는 확인할 일이 있다는 신호만 보내고, 짧은 행사의 시각 검사는 기기에서 독립적으로 처리하도록 제안한다. [RuleRelay의 5초 조회·6초 확인 기한](catch-renew-rulerelay-plan.ko.md)은 장애를 압축해 시험하는 설정이다. 긴 행사를 저비용으로 정기 확인할 수 있는 매장은 먼저 추가 구독의 이득이 있는지 확인한다.

## 같은 8개 문서로 검산하기

[재생 코드](../optional/catch_renew_rulerelay_atom.py)는 고정한 두 CSV에서 위 사례만 다시 구성한다. 첫 실험에서 RuleFeed 출력으로 만든 XML 8개와 바이트가 일치하는지 SHA-256으로 확인하고 [SimplePie 관측 기록](../results/measured/catch-renew-rulerelay-atom.json)과 대조한다. `grouped`의 세 번째 값 `null`은 항목 누락, 네 번째 값 `0`은 빈 목록 확인이다. [회귀 검사](../tests/test_catch_renew_rulerelay_atom.py)는 철회 표식 누락, 판번호 변경, 두 상태의 혼동도 검출한다.

~~~sh
python3 -B -S -m optional.catch_renew_rulerelay_atom
python3 -B -S -m unittest tests.test_catch_renew_rulerelay_atom
~~~

기본 실행은 Python 표준 라이브러리만 쓴다. 같은 로컬 PHP 8.5.4와 WordPress 7.2 배포본을 갖춘 실험 환경에서만 첫 명령에 `--live`를 붙여 [PHP 판독기](../optional/catch_renew_rulerelay_atom.php)를 다시 실행할 수 있다. 파일을 새로 받거나 WordPress를 기동하지 않으며 기록을 덮어쓰지 않는다.
