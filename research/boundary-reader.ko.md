# 상품 페이지의 다음 확인 시각을 개인 에이전트가 읽을 수 있을까

**가격 옆에 UTC 시각을 적으면 OpenClaw가 그 시각을 읽을 수 있었다. 하지만 기본 설정에서는 그때 같은 주소를 다시 열어도 새 가격을 받지 못했다.** 3초 할인 중에 처음 등록한 경우에는 행사가 끝난 뒤에도 할인가가 남았다.

[사전 계획](boundary-reader-plan.ko.md) · [판매자와 OpenClaw 실험](../optional/boundary_reader.cjs) · [시각 복원 및 검산](../optional/boundary_reader.py) · [원본 관찰 기록](../results/boundary-reader.json) · [테스트](../tests/test_boundary_reader.py)

## 비교 방법

배송비 포함 15만 원인 가상 상품 하나에 두 시나리오를 썼다. 한쪽은 3초 동안 10만 원으로 내렸다가 복원하고 다른 쪽은 같은 시간 내내 15만 원을 유지했다. 할인 전 등록과 할인 중 등록에 서로 다른 주소를 할당했다. 각 등록 후에는 주소를 고정했다.

모든 응답에 `Cache-Control: public, max-age=…, must-revalidate`를 붙였다. 처음 두 구간은 각각 공개 가능한 다음 점검 시각에 만료되게 했다. 시작 전 응답에는 2초 경과한 사본을 모사한 `Age: 2`와 이에 맞는 `Date`를 넣었다. 마지막 구간의 캐시 유효 기간은 30초다. 실제 CDN은 사용하지 않았다. 한 조건에만 아래와 같이 현재 가격 옆에 점검 시각을 추가했다. 두 조건 모두 미래 가격과 할인 여부는 기재하지 않았다.

> SKU Q · Delivered price 150000 KRW · In stock · Next check 2026-12-25T23:59:16Z

총 48건을 등록하고 할인 시작과 종료 직후 모두 합쳐 72회 다시 읽었다. 한 번의 실험에서 만든 120개 관찰이다. 각 행의 등록 4건은 가격 변동 여부 두 가지와 등록 시점 두 가지의 조합이다. 시작 전 등록은 두 번, 행사 중 등록은 한 번씩 재조회해 행마다 6건을 얻었다. 시간을 모르는 조건에도 같은 재조회 기회를 강제로 줬다.

| 판독 경로 | 다음 시각 복원, 헤더만 | 다음 시각 복원, 본문 추가 | 원본 재조회, 각 조건 | 잘못된 가격, 각 조건 |
|---|---:|---:|---:|---:|
| Node 직접 HTTP | 4/4 | 4/4 | 6/6 | 0/6 |
| OpenClaw 기본 | 0/4 | 4/4 | 0/6 | 2/6 |
| OpenClaw 캐시 해제 | 0/4 | 4/4 | 6/6 | 0/6 |
| OpenClaw 캐시 0.6초 | 0/4 | 4/4 | 6/6 | 0/6 |
| 기본 등록 후 해제한 도구로 전환 | 0/4 | 4/4 | 6/6 | 0/6 |
| 기본 등록 후 0.6초 도구로 전환 | 0/4 | 4/4 | 6/6 | 0/6 |

시각은 최초 응답에서만 복원했다. 복원 함수는 공개 본문, 호출·수신 시각, 직접 HTTP의 경우에만 노출된 헤더를 받는다. 원본 요청 기록과 할인 일정은 검산에만 썼다. 모든 재조회는 실험기가 예약했다. 실제 모델의 자발적 예약, 장바구니 적격성, 알림 발송·수신은 측정하지 않았다. 캐시 시간을 바꾼 경로는 같은 프로세스 안에 설정별 도구를 따로 만들어 호출했다. 일반 사용자가 매번 도구 인자로 캐시 설정을 바꿀 수 있다는 뜻은 아니다.

### 기본 캐시의 오류 두 가지

* `/item-14`는 할인 시작 311ms 뒤에도 정상가 15만 원과 이미 지난 점검 시각을 반환했다. 원본에 도달한 요청은 없었다.
* `/item-15`는 할인 중 등록했다. 종료 286ms 뒤에도 10만 원이 남아 있었다. 이 경우도 원본 재조회가 없었다.
* 가격을 유지한 대조군의 기본 설정 재조회는 조건마다 3회 모두 캐시에서 왔다. 가격이 맞는지만 확인하면 이 문제를 놓친다.

## 도구별 적용 범위

**OpenClaw** 2026.12.12에서 `web_fetch`의 `extractMode=text`와 Readability를 사용했다. 모델용 `content`와 호스트용 `details` 모두에 `cached` 필드는 관찰됐고 `fetchedAt`은 후자에만 있었다. 둘 다 판매자의 `Cache-Control`, `Age`, `Date`를 전달하지 않았다. [OpenClaw 공식 문서](https://docs.openclaw.ai/tools/web-fetch)는 기본 15분 결과 캐시와 `tools.web.fetch.cacheTtlMinutes`를 0으로 설정하는 방법, 공급자별 별도 캐시를 설명한다. 이 실험은 외부 공급자와 게이트웨이를 사용하지 않았다.

**Hermes**에서는 [공식 브라우저 도구](https://hermes-agent.nousresearch.com/docs/user-guide/features/browser)의 `browser_exec`로 [기존 격리 실행기](../optional/hermes_times.py)를 통해 동일 HTML 12개를 Chromium에 주입했다. 시각을 포함한 4개 모두에서 `document.body.innerText`에 해당 문구가 남았다. 나머지 8개에는 없었다. 이 경로에서는 네트워크 요청과 캐시를 시험하지 않았다.

**MCP Fetch 참조 서버**의 [설명서](https://github.com/modelcontextprotocol/servers/blob/main/src/fetch/README.md)와 [반환 구현](https://github.com/modelcontextprotocol/servers/blob/main/src/fetch/src/mcp_server_fetch/server.py)을 확인했다. `raw`는 HTML 단순화를 생략하고 응답 본문을 돌려준다. 현재 참조 구현의 도구 반환값에는 일반적인 HTTP 신선도 헤더 묶음이 없다. 이 서버는 로컬에 설치돼 있지 않아 문서와 코드 검토까지만 했다. 다른 MCP 서버는 별도 확인이 필요하다.

## 적용할 때

1. 판매자는 공개가 승인된 변경 경계까지 캐시 수명을 제한하고, 공개해도 되는 경우에만 같은 시각을 보이는 가격 옆에 UTC로 적는다. 잦은 갱신은 판매자 부하로 돌아온다. 시각을 공개하면 향후 변동 가능성도 드러난다.
2. HTTP를 직접 읽는 호스트는 [RFC 9111 §4.2.3](https://www.rfc-editor.org/rfc/rfc9111.html#section-4.2.3)에 따라 경과 시간과 전송 지연을 반영한다. 예컨대 위 상품의 최초 응답은 `Date`가 23시 59분 09초이고 `max-age`는 7초였다. 수신 시각에 무조건 7초를 더하면 재확인이 약 2초 늦어진다.
3. 본문만 받는 호스트는 시각을 재확인 후보로만 다룬다. 지난 시각은 즉시 반복 예약하지 않는다. [기존 예약 모듈](../pao/schedule.py)의 개별 동의, SKU, 시장, 버전, 시작·종료 조건을 시각 하나로 채울 수 없다. 본문만으로 예약을 만들지 않는다.
4. 승인된 시점에 실제로 최신 가격을 받는 경로를 검증한다. 이 실험의 0.6초 TTL은 측정 간격보다 짧았다. 더 짧은 간격에서도 작동한다는 보장은 없다. 기본 경로로 복귀할 때의 위험과 조건부 GET의 비용은 [별도 버전 실험](revision-fetch.ko.md)을 참조한다. 할인 판단은 최신 가격과 실제 결제 조건을 확인한 뒤에 한다.

## 재현

기록 검산과 테스트는 Python 표준 라이브러리만 사용한다.

```sh
python3 optional/boundary_reader.py
python3 -m unittest discover -s tests -p test_boundary_reader.py
```

실측은 Linux의 bubblewrap, 설치된 Node 및 위 버전 OpenClaw, 저장된 Hermes 커밋과 브라우저 실행기가 필요하다. `python3 optional/boundary_reader.py --measure`는 별도 네트워크 네임스페이스에서 재측정하고 저장된 지표와 비교한다. `--write`는 검산을 통과한 새 관찰로 기록 파일을 교체한다. 재실행마다 실제 UTC와 밀리초 값은 달라진다. 별도 재실행에서 같은 집계를 확인했다.
