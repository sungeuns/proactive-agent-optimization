# 예고 없이 시작한 수량 할인은 기존 구독 도구로 발견할 수 있을까

**판매자는 할인이 적용된 뒤 새 글 한 건을 내고, 비서는 그 글을 계기로 관심 수량의 카트를 확인한다.** 이 실습에서 가장 쉽게 놓친 경우는 감시를 뒤늦게 시작하거나 한 번에 너무 많은 글이 도착하는 경우였다. 새 글이 발행된 시각, 감시기가 출력한 시각, 기한 안에 정확한 금액을 표시한 시각을 따로 기록해야 한다.

## 매장에 새 플러그인을 설치하지 않고 시작하기

1. WordPress는 [분류별 Atom 피드](https://developer.wordpress.org/reference/functions/get_category_feed_link/)를 제공한다. 행사 전용 글 분류를 하나 만든다. Shopify에서는 [블로그 주소 끝에 `.atom`을 붙인 피드](https://help.shopify.com/en/manual/online-store/blogs/publishing-blogs)를 이용할 수 있다. 두 안내가 보장하는 것은 게시글의 배포다. [기존 WooCommerce 시험](native-feed.ko.md)에서도 할인 조건의 모든 변화가 피드에 나타나지는 않았다.
2. 판매자는 비회원으로 실제 수량 할인이 적용되는지 확인한 뒤 행사마다 별도 공지 글을 올린다. 제목과 요약에 상품·개수·적용 조건·확인 시각·마감과 시간대를 표시한다. 새 공지는 **새 글 ID와 고유한 글 주소**를 모두 갖게 한다. [Atom의 ID 규칙](https://www.rfc-editor.org/rfc/rfc4287.html#section-4.2.6)에 맞춰 같은 글을 편집할 때 ID는 유지한다. 중대한 정정·철회는 원래 행사를 지목하는 별도 공지로도 남긴다.
3. 비서는 승인한 피드 주소를 지정하고 첫 조회 때 기존 글과 실제 카트를 등록 기준으로 기록한다. 이후 새 글에 포함된 문장은 자료로만 처리한다. 허용한 매장 상품과 수량을 대조하고, 동의·예산·실제 주문 가능 총액·마감까지 확인한 뒤 한 행사에 한 번만 표시한다. 관심 정보는 기기에 남긴다.

## 도구마다 새 글의 기준이 다르다

- **OpenClaw** 로컬 2026.12.12의 [Blogwatcher 스킬](https://raw.githubusercontent.com/openclaw/openclaw/main/skills/blogwatcher/SKILL.md)은 별도 실행 파일을 요구한다. 이미 갖춘 경우 [전용 피드 지정](https://github.com/Hyaxia/blogwatcher)의 `--feed-url`로 구독하고 `scan`과 `articles`로 살핀다. [0.0.4 스캐너](https://raw.githubusercontent.com/Hyaxia/blogwatcher/v0.0.4/internal/scanner/scanner.go)는 글 주소로 중복을 거른다. 같은 상품 주소만 반복하면 [이전 판독 실험](updates.ko.md)처럼 새 소식을 놓칠 수 있다. 검토 대기 목록에 안전하게 기록한 뒤 해당 글만 `read` 처리하고, 기한 내 노출 기록은 따로 둔다.
- **Hermes** 선택 도구 [RSS Feeds](https://hermes-agent.nousresearch.com/docs/user-guide/skills/optional/research/research-rss-feeds)의 `feed.py read … --json`은 표준 라이브러리로 한 번에 자료를 읽는다. [Watchers](https://hermes-agent.nousresearch.com/docs/user-guide/skills/optional/devops/devops-watchers)의 `watch_rss.py`는 감시 이름별로 ID를 최대 500개 기억하고 첫 조회에서는 출력하지 않는다. [구현의 확인 이력](https://raw.githubusercontent.com/NousResearch/hermes-agent/main/optional-skills/devops/watchers/scripts/_watermark.py)은 읽음이나 사용자 노출의 증거로 쓸 수 없다.
- **간격의 한계** [Home Assistant Feedreader](https://www.home-assistant.io/integrations/feedreader/)는 시간당 한 번 조회하고, Hermes 안내의 15분은 예약 예시다. 매 15분 조회 직후 행사가 열려 10분 만에 끝나면 한 번도 관측하지 못한다. 발표 지연·캐시·카트 확인 시간도 더해진다. 짧은 행사에는 허용된 범위의 빠른 신호와 원본 재확인이 필요하다. 기존 도구만으로 수량별 구매 조건을 자동 검산하거나 즉시 표시한다는 근거는 확인하지 못했다.

## Hermes 원본 판독기로 확인한 결과

[합성 Atom 문서 4개를 만드는 코드](../optional/catch_renew_nowfeed_host.py)와 [고정 관측값](../results/measured/catch-renew-nowfeed-host.json)을 사용했다. 로컬 Hermes 소스 `3158e0779add50282a6fa69e16e4eb2a26a9a623`의 스크립트 세 파일을 전용 임시 폴더로 복사했다. 문서마다 프로세스를 다시 열고 같은 실험 안에서는 감시 이름과 이력을 유지했다. 표의 숫자는 왼쪽부터 읽은 항목 수와 감시기가 출력한 제목 수다.

| 조회 순서 | 한 번 읽기 | 감시 기본 설정 | 처음부터 출력 제한 해제·요약 포함 |
|---|---:|---:|---:|
| 기존 글 한 건으로 등록 | 1 | 0 | 0 |
| 같은 ID와 상품 주소에 수량 할인 반영 | 1 | 0 | 0 |
| 동일 할인과 상품 주소를 새 ID로 게시 | 1 | 1 | 1 |
| 다른 소식 10건 뒤에 새 할인 한 건 | 11 | 10 | 11 |
| 직전 문서 그대로 재조회 | 미실행 | 0 | 0 |

한 번 읽기 도구는 고유 문서 네 개만 한 번씩 읽었다. 감시기는 위 두 경로 외에도 행사 글에서 처음 등록한 경우와 출력 제한을 나중에 해제한 경우를 더해 총 15회 실행했다.

**출력에서 빠진 글도 이미 본 글이 된다.** [감시기 소스](https://raw.githubusercontent.com/NousResearch/hermes-agent/main/optional-skills/devops/watchers/scripts/watch_rss.py)는 모든 ID를 저장한 뒤 기본 10건으로 출력을 자른다. 11번째 할인은 다음 조회에서 `--max 0`으로 풀어도 출력되지 않았다. 이 버전에서는 처음부터 `--max 0 --with-summary`로 실행하면 11번째까지 나왔다. 신뢰하는 작은 피드에서만 시험하고, 읽을 양을 제한해야 한다면 처리하지 못한 글을 별도로 보관한다. 첫 조회가 이미 할인 글인 경우에도 같은 문서를 두 번 읽어 출력은 0건이었다.

**어느 링크를 읽는지도 다르다.** 마지막 할인 글에 상품 링크 다음으로 관련 도움말 링크를 넣었다. 한 번 읽기는 상품 주소를 골랐지만 감시기는 도움말 주소를 출력했다. 전자는 JSON 항목에 Atom ID가 없고 후자는 출력 제목·주소만으로 내부 ID를 복구할 수 없다. 실제 연결 전 제목과 주소, 원문 ID를 대조한다. [Hermes 예약 작업](https://hermes-agent.nousresearch.com/docs/user-guide/features/cron)의 에이전트 없는 실행은 표준 출력을 그대로 전달할 수 있으므로 첫 실험은 발송을 끄고 검토 결과만 비교한다.

## 재현

~~~sh
python3 -B -S -m optional.catch_renew_nowfeed_host
python3 -B -S -m unittest tests.test_catch_renew_nowfeed_host
~~~

기본 명령과 [회귀 검사](../tests/test_catch_renew_nowfeed_host.py)는 설치본 없이 저장된 결과를 검산한다. 같은 경로에 동일한 스크립트가 이미 있을 때만 첫 명령에 `--live`를 추가한다. 파일 해시를 확인한 후 Python 표준 라이브러리로 합성 로컬 파일만 읽는다. 실제 구독·게이트웨이·알림·상점·사용자 데이터와 연결하지 않았고 네트워크 지연이나 구매 효과는 측정하지 않았다.
