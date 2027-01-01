# 에이전트 복귀 시 최신 할인을 확인하는 비용

2026년 12월 28일 · 로컬 NGINX 1.28.3 (Ubuntu)와 Python HTTP 클라이언트

**공개 최신판 주소는 첫 배포부터 매번 재검증하고, 프록시가 원본까지 조건을 전달하는지 시험하자.** 이 설정에서 복귀 직후 A와 0.3초 행사 B를 모두 관측했다. 직접 매번 내려받을 때와 원본 조회는 9회로 같았고, 원본 본문은 196바이트에서 121바이트로 줄었다. 30초 저장 경로는 원본 조회 1회로 끝났지만 두 행사를 모두 놓쳤다. 이미 저장한 첫 판이 살아 있으면 매장이 뒤늦게 응답 정책을 바꿔도 새 헤더 자체가 안 보였다.

## 측정 방법

[첫 계획](lantern-catchup-cache-plan.ko.md)의 9경로와 그 결과를 본 뒤 정한 [후속 계획](lantern-catchup-cache-follow-plan.ko.md)의 5경로를 각각 9시점에 순차 조회하고 역순으로 반복했다. 합계 252건이다. 두 반복의 경로별 집계가 일치해 아래는 **한 반복**의 수치다. 경로마다 독립된 URL을 썼다. 클라이언트는 조건부 경로에서 직전 성공 응답의 ETag를 보내고 일치하는 304에만 보관한 본문을 썼다. 503이면 보류했다.

|시각(초)|0|2.4|2.8|4.8|7.2|7.6|7.9|10.5|10.9|
|---|---|---|---|---|---|---|---|---|---|
|기준 판|1|4|4|4|5|5|6|7|7|
|상황|초기|복귀 A|재시도 A|유지 A|철회·원본 503|복구|B 시작|종료|유지|

0.25초에 열린 X는 0.5초에 끝났다. 0.75초에 A가 열렸고 B는 8.2초에 끝났다. 자리를 비운 동안 조회만 생략했다. 모든 경로가 X를 놓쳤다. 아래 일치는 최초 조회를 포함해 당시 원본과 같은 판을 읽은 횟수다. 보류(–)는 일치에서 제외했다. 304와 본문 바이트는 각각 원본 / 클라이언트 순이다.

|경로|읽은 판|일치 / 9|원본 요청|304|본문 바이트|
|---|---|---:|---:|---:|---:|
|직접 매번 조회 full|1 4 4 4 – 5 6 7 7|8|9|0 / 0|196 / 196|
|직접 조건부 etag|1 4 4 4 – 5 6 7 7|8|9|3 / 3|121 / 121|
|30초 long|1 1 1 1 1 1 1 1 1|1|1|0 / 8|23 / 23|
|30초 + 요청 no-cache request|1 1 1 1 1 1 1 1 1|1|1|0 / 8|23 / 23|
|명시적 캐시 우회와 조건 전달 bypass|1 4 4 4 – 5 6 7 7|8|9|3 / 3|121 / 121|
|1초 무조건 조회 short|1 4 4 4 – 5 5 7 7|7|6|0 / 0|121 / 193|
|1초 만료 후 재검증 strict|1 4 4 4 – 5 5 7 7|7|6|1 / 4|95 / 95|
|1초 + 503에 이전 판 stale|1 4 4 4 4 5 5 7 7|7|6|1 / 5|95 / 95|
|1초 + 백그라운드 갱신 background|1 1 4 4 4 4 5 5 7|4|6|1 / 5|95 / 95|

후속 시험에서 30초 대조군과 첫 판만 30초 저장한 `switch`는 모두 `long`과 같았다. 처음부터 응답에 `public, no-cache`를 준 `reply`와 `public, max-age=0, must-revalidate`를 준 `zero`는 모두 `full`과 같았다. 프록시가 매번 원본을 읽었지만 조건은 전달하지 않았다. `reply`에 `proxy_set_header If-None-Match $http_if_none_match`를 추가한 `forward`가 `etag`와 같았다. 이 설정은 공유 캐시에 본문을 저장하지 않는 이 실험 경로에 한정해 평가했다.

## 판매자와 에이전트의 도입 판단

1. **첫 배포와 이전 경로 전환을 나눠 점검한다.** [요청 no-cache](https://www.rfc-editor.org/rfc/rfc9111.html#section-5.2.1.4)는 재검증 선호를 표시한다. [응답 no-cache](https://www.rfc-editor.org/rfc/rfc9111.html#section-5.2.2.4)는 재사용 전 검증을 요구하며, [must-revalidate](https://www.rfc-editor.org/rfc/rfc9111.html#section-5.2.2.2)는 만료 후 적용된다. 기존 30초 경로를 먼저 채우고, 새 판을 발행한 뒤 같은 주소에서 확인한다. 실패하면 캐시 무효화나 새 주소 전환 후 재시험한다. 1초 이내에 철회·재개될 수 있으면 1초도 길다.
2. **두 구간을 따로 기록한다.** [If-None-Match](https://www.rfc-editor.org/rfc/rfc9110.html#section-13.1.2)와 [304 처리](https://www.rfc-editor.org/rfc/rfc9111.html#section-4.3.4)는 선택한 표현의 재사용을 다룬다. 여기서는 클라이언트 304가 8회여도 원본 304는 0회였다. [NGINX의 조건 헤더 처리](https://nginx.org/en/docs/http/ngx_http_proxy_module.html#proxy_set_header)와 [만료 시 재검증](https://nginx.org/en/docs/http/ngx_http_proxy_module.html#proxy_cache_revalidate)을 확인한다. 변경된 판, 변경 없는 판, 철회 중 503 세 경우에 원본 로그와 실제 수신 판을 대조한다.
3. **장애 때 가격 알림은 보류한다.** [갱신 중 이전 응답 사용](https://www.rfc-editor.org/rfc/rfc5861.html#section-3)과 [오류 시 이전 응답 사용](https://www.rfc-editor.org/rfc/rfc5861.html#section-4)은 철회 전 가격을 남길 수 있다. 이번 503 시험에는 [NGINX의 proxy_cache_use_stale](https://nginx.org/en/docs/http/ngx_http_proxy_module.html#proxy_cache_use_stale)을 썼다. 원본 503이 클라이언트 304로 바뀌어 A가 남았다. 판매자는 알림용 주소에서 이를 끄고 에이전트는 유효 기한·동의·대상 조건을 별도로 확인한다.
4. **중간 변경이 필요하면 변경 이력과 최신판을 함께 제공한다.** [Microsoft Graph](https://learn.microsoft.com/en-us/graph/delta-query-overview)의 불투명한 nextLink를 따라 마지막 deltaLink까지 읽거나 [Google Calendar](https://developers.google.com/workspace/calendar/api/guides/sync)처럼 기존 syncToken을 유지해 마지막 페이지에서 새 토큰을 받는 방식을 참고한다. 모든 페이지 반영 후에만 체크포인트를 갱신하고 410으로 토큰이 만료되면 동기화 사본을 다시 만든다. 동의와 이미 발송한 기록은 별도 보존한다. X 같은 종료 건은 누락 분석에만 쓴다. 이 실험은 두 플랫폼의 구현을 측정하지 않았다.

## 재검산과 한계

[익명 기록](../results/lantern-catchup-cache.json)과 [측정 코드](../optional/lantern_catchup_cache.py), [검증 테스트](../tests/test_lantern_catchup_cache.py)를 함께 제공한다. 기본 명령은 소켓과 NGINX 없이 동작한다.

기록의 첫 항목은 최초 시험, 둘째 항목은 후속 시험이다. 각 반복의 `steps`는 시작 밀리초와 응답 목록의 쌍이다. 응답 한 줄은 경로, 요청 조건, 캐시 상태, 응답 코드, 사용한 판, 본문 바이트, 완료 밀리초 순이다. `origin`의 각 행은 0부터 센 단계 번호, 경로, 원본에 도달한 조건, 응답 코드, 본문 바이트 순이다. 예를 들어 첫 시험 7번 단계의 `stale`에서 원본 503과 앞단 304를 대조할 수 있다.

```sh
python3 -B -m optional.lantern_catchup_cache
python3 -B -m unittest tests.test_lantern_catchup_cache
```

NGINX가 설치되어 있고 루프백을 허용한 환경에서만 다음 명령으로 다시 측정할 수 있다.

```sh
out="$(mktemp -d)"
python3 -B -m optional.lantern_catchup_cache --nginx "$(command -v nginx)" --save "$out/initial.json"
python3 -B -m optional.lantern_catchup_cache --follow --nginx "$(command -v nginx)" --save "$out/follow.json"
```

고정 일정에 작은 공개 합성 JSON을 사용했다. 개인별 가격과 동의 정보는 공개 공유 캐시 범위에서 제외한다. 프록시 버전, 시간 경계와 갱신 지연에 따라 결과가 달라질 수 있다. 본문 크기에서 헤더와 연결 비용은 빠졌다. 실제 소비자 알림 성공률, 채택률, 전송 비용이나 10배 개선을 추정할 근거는 없다.
