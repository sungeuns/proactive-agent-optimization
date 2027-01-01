# 탭을 닫은 뒤 재할인을 제때 보여 주고 지울 수 있을까

2026년 12월 30일 UTC · [화면에서 비교하기](../docs/renew-doorbell.ko.html) · [로컬 확장 실습](../pilot/renew-doorbell.ko.md) · [첫 계획](catch-renew-doorbell-plan.ko.md) · [교정 후 정한 비교 조건](catch-renew-doorbell-matrix-plan.ko.md)

**같은 내용을 전하면 HTML 표와 JSON의 성공 건수는 같았다.** 차이를 만든 것은 매장이 가격 변동을 어디까지 알려 주는지, 기기가 다시 읽는지, 운영체제가 얼마 동안 가격을 표시하는지였다. 특히 이미 본 할인이 끝났다가 다시 시작된 경우에 유용했다. 브라우저가 받아들인 알림도 화면에 늦게 뜨거나 행사 뒤까지 남을 수 있었다.

[Adobe의 발표](https://news.adobe.com/news/2026/12/adobe-unveils-new-tools)와 [AEM 릴리스 노트](https://experienceleague.adobe.com/en/docs/experience-manager-sites-optimizer/content/documentation/release-notes)는 개인 에이전트의 방문, 작업과 사이트 개선 기회를 다룬다. 여기서는 고객이 미리 동의한 상품에 대해 **방문이 끝난 뒤 다시 살 수 있게 된 순간부터 잘못된 가격이 사라질 때까지**를 측정 대상으로 정했다. 경쟁사 제품과 직접 비교하지 않았다.

## 이미 10만 원에 본 상품을 다시 알려도 되는가

기기에는 배송비 포함 10만 원에 이미 확인한 Mug 한 개와 같은 금액의 개인 한도가 있다. 99,000원이 된 때는 같은 할인 중이다. 이후 기기가 102,000원으로 오른 순간을 놓쳤다. 100,000원으로 돌아온 순간부터 1,800ms를 줬다. 한 구간의 새 장바구니 검산 기회는 한 번이다. 시간은 장애를 재현하기 위해 압축했다. 1초는 비교를 위해 정한 표시 기준이고 실제 사람이 읽기에 충분한지는 확인하지 않았다.

1. 격리한 Chrome for Testing 153.0.8010.12의 임시 프로필에서 관심을 등록하고 탭을 닫았다. 서비스 워커를 중단한 뒤 개발 도구로 푸시 이벤트를 넣었다. 99,000원 수신 뒤에도 워커를 다시 멈췄다. 브라우저 프로세스는 계속 실행했다.
2. 기기는 [가격표 판독기](../tools/offerwatch_renew_encore.js)와 [검산 규칙](../tools/offerwatch_renew_doorbell.js)으로 최근 표시 이후 예산을 초과한 근거가 있는지 확인했다. 충분한 시간이 남은 경우에만 검산 기회를 먼저 소진하고 합성 카트의 매장·구역·상품·판·수량·원화 합계·재고·기한을 확인했다. 검산 전후에 1,120ms 이하가 남으면 표시를 보류했다.
3. 별도 가상 화면의 Dunst 알림 영역 620×170 픽셀을 외부 프로세스가 약 20ms마다 읽었다. 직접 만든 D-Bus 알림은 Chrome이 넣은 출처 표시와 달라 교정에 쓸 수 없었다. 같은 브라우저에서 100,000원, 100,001원, 100,000원을 차례로 표시해 일치를 검증했다. 웹 경로에서 1원 차이가 176픽셀을 바꿨다.
4. 마감 **전** 정확한 화면 표본이 100ms 이내 간격으로 이어진 구간의 양 끝 시각 차이가 1,000ms 이상이면 제때 표시한 것으로 셌다. 마감 시각부터 금액이 한 번이라도 남으면 별도 실패로 잡았다. 교정 화면 원본과 각 표본의 시각·판독 결과를 보존했다. 모든 표본의 원본 영상이나 표본 사이의 상태는 없다.

### 동일한 정보와 동일한 검산 기회

아래는 각 형식에서 시간 조건 3개를 한 번씩 시험한 결과다. 늦은 도착은 첫 신호를 놓친 뒤 다음 신호가 시작으로부터 940ms 뒤에 온 경우다. 다음 판에는 이미 직전 금액도 10만 원이다.

| 판매자가 보낸 정보 | HTML 성공 | JSON 성공 | 제때 도착 시 연속 표시, HTML / JSON | 첫 신호 누락 후 380ms에 수신 | 940ms에 수신 |
|---|---:|---:|---:|---:|---:|
| 현재가 | 0/3 | 0/3 | 0 / 0ms | 0 / 0ms | 0 / 0ms |
| 직전 한 판 포함 | 1/3 | 1/3 | 1,560 / 1,560ms | 0 / 0ms | 0 / 0ms |
| 초과한 이력까지 담은 구간 요약 | 2/3 | 2/3 | 1,520 / 1,581ms | 1,179 / 1,180ms | 0 / 0ms |

현재가만으로 동일한 할인 중인지 결정할 수 없을 때는 중복을 피하려고 보류했다. 이 규칙에서 관찰한 0건을 일반 웹사이트의 성공률로 사용할 수 없다. 두 형식 모두 고정된 표 구조와 전용 판독기를 사용했다. 임의의 쇼핑 페이지를 해석하는 능력은 평가하지 않았다. 계속 예산 안인 경우, 동의 없음, 카트에서 품절인 경우에 **18건 모두 표시하지 않았다.**

### 등록되고도 짧게 보이거나 너무 오래 남는 경우

구간 요약으로 6건을 더 시험했다. [웹 42건의 기록](../results/measured/catch-renew-doorbell.json)에서 4,536개 표본을 판독했다. 신호 본문 총량은 HTML 12,675바이트, JSON 6,593바이트였다. 연결과 헤더는 제외했다. 두 형식 모두 검산 8회, 표시 요청 6회, 마감 전 1초 표시 5회였다. 이 5회에는 아래의 마감 후 잔존도 들어간다.

- 같은 판이 다시 도착하면 검산을 반복하지 않았다. 연속 표시는 HTML 1,541ms, JSON 1,560ms였다.
- 알림 데몬을 800ms 대기시키자 브라우저에 등록돼도 화면에는 873ms와 848ms만 보여 둘 다 기준에 못 미쳤다.
- 표시 도중 워커를 강제로 중단하자 형식별로 마감 후 18개 표본에 금액이 남았다. 관측을 끝낸 마감 후 340ms와 341ms에도 보였다. 실제 제거 시점은 모른다.

[Push API](https://w3c.github.io/push-api/)의 외부 전송 구간은 이번 장치로 검증할 수 없다. [개발 도구의 이벤트 주입](https://chromedevtools.github.io/devtools-protocol/tot/ServiceWorker/#method-deliverPushMessage)을 사용했다. Chrome과 Edge에는 구독 시 [사용자에게 보이는 효과에 대한 조건](https://developer.mozilla.org/en-US/docs/Web/API/PushManager/subscribe)이 있다. 비대상 18건의 화면이 비었다고 해서 모든 매장 변경을 웹 푸시로 조용히 전달할 수 있다는 뜻은 아니다.

## 알림을 닫던 워커가 사라지면

[후속 계획](catch-renew-doorbell-close-plan.ko.md) · [확장 실험 17건, 1,921개 표본](../results/measured/catch-renew-doorbell-close.json)

웹사이트와 분리해 압축 해제 상태의 Manifest V3 확장을 실행했다. 확장 안에서 동일한 알림을 만들고, 마감 120ms 전 워커 타이머로 닫는 조건과 시작 전부터 브라우저에도 종료 알람을 등록하는 조건을 비교했다. 두 조건에 같은 HTML과 JSON을 넣었다.

| 상황 | 타이머 단독 | 타이머와 브라우저 알람 병행 |
|---|---|---|
| 정상 실행 | 2건 모두 제때 표시하고 제거 | 2건 모두 제때 표시하고 제거 |
| 표시 시작 구간에서 워커 중단 | 2건 모두 마감 후까지 표시 | 2건 모두 제때 표시하고 제거 |
| 알림 대기 중 워커 중단 후 마감 뒤에 대기 해제 | 2건 모두 마감 뒤에 처음 표시 | 2건 모두 표시되지 않음 |

워커가 중단된 네 조건에서 타이머만 쓰면 마지막 표본인 마감 후 440~441ms에도 금액이 보였다. 알람이 있으면 새 워커가 마감 52~92ms 전에 닫기 처리를 마쳤다. 대기 중 취소한 두 건은 늦은 가격을 막았지만 전달도 실패했다.

실제 팝업으로 실행한 네 조건 중 첫 신호 누락 뒤 재확인은 1,240ms 동안 보였다. 계속 예산 안, 취소, 품절은 모두 조용히 끝났다. 별도 한 건은 32.5초를 기다렸는데도 Playwright 환경에서 같은 워커가 실행했고 1,600ms 표시됐다. [워커 수명 주기](https://developer.chrome.com/docs/extensions/develop/concepts/service-workers/lifecycle)에 따른 자연 종료 후 복구는 확인하지 못했다. [브라우저 알람](https://developer.chrome.com/docs/extensions/reference/api/alarms)은 지연될 수 있다. [알림 제거 API](https://developer.chrome.com/docs/extensions/reference/api/notifications) 결과와 운영체제에서 사라지는 시각도 구분했다.

## 워커가 살아 있어도 바쁘면

[지연 비교 계획](catch-renew-doorbell-delay-plan.ko.md) · [작업 분할 후속 계획](catch-renew-doorbell-slice-plan.ko.md)

시작 즉시와 380ms 뒤에 수신하는 조건, HTML과 JSON, 작업이 없거나 1,480ms 또는 1,280ms부터 2,000ms까지 워커가 바쁜 세 조건을 교차했다. 각 행은 12건, 1,356개 화면 표본이다. 모의 연산은 실험용 사본에만 넣었다.

| 종료 시도 시점과 연산 방법 | 마감 전 1초 표시 | 마감 뒤 금액 잔존 | 표시와 제거 모두 통과 |
|---|---:|---:|---:|
| [120ms 전, 연속 연산](../results/measured/catch-renew-doorbell-delay-120.json) | 12 | 8 | 4 |
| [420ms 전, 연속 연산](../results/measured/catch-renew-doorbell-delay-420.json) | 8 | 4 | 4 |
| [120ms 전, 16ms씩 나눠 실행](../results/measured/catch-renew-doorbell-delay-slice.json) | 12 | 0 | 12 |

종료를 앞당기면 첫 신호를 놓친 경우의 표시 시간이 줄었다. 같은 워커에서 종료 이벤트가 처리될 수 있게 520ms와 720ms의 모의 연산을 최대 16ms씩 실행하고 그 사이에 다음 작업에 차례를 넘겼다. 표시 시간은 1,220~1,620ms였다. 연산 완료는 시작 후 2,111~2,164ms로 늦어졌다. 자발적으로 나눌 수 있는 작업에 한정한 후속이다. 절전, 프로세스 정지, 운영체제 과부하에 대한 보장은 없다.

## 도입 전에 따로 확인한 세 지점

다음 실험은 각 단계가 실패하는 원인을 찾기 위한 것이다. 같은 주문을 끝까지 추적한 기록이 없어 각 성공률을 곱하거나 합산하지 않는다.

| 담당자 | 독립적으로 관찰한 결과 | 적용할 때의 선택 |
|---|---|---|
| [WooCommerce 매장](catch-renew-doorbell-source.ko.md) | 격리한 6개 매장에서 새 카트 684개를 확인했다. 첫 4곳의 첫 유효 시점 48개 중 개별 상품·배송 후크는 34개, 일괄 반영 뒤 예약과 재고 확보까지 확인하면 48개를 찾았다. 전체 재조회도 48개였다. | 일괄 반영이 끝난 시점과 배송 구역을 기록한다. 후속 두 곳에서는 매장당 상품 35회를 읽어 전수 56회와 같은 가격표를 얻었다. |
| [OpenClaw 호스트](catch-renew-doorbell-host.ko.md) | 격리한 내부 MCP 연결에서 최초 한 번만 읽은 세션은 변경 24건 뒤 재조회 0건이었다. 직접 변경 처리기를 붙이면 HTML·JSON 각각 24건 모두 재조회했다. | 변경 신호 수신과 재조회를 명시적으로 연결한다. 연결이 끊긴 동안의 변경은 재접속할 때 다시 읽는다. |
| [가격 신호 설계](catch-renew-doorbell-price.ko.md) | [PriceCatcher](https://data.gov.my/data-catalogue/pricecatcher) 2024년 2·3분기 14,668,076행을 재생했다. 3분기 재진입 49,223회 중 주 1회 정기 확인은 28,882회, 같은 검산 횟수로 인하 전후 금액을 당일 받으면 45,375회였다. 하루 늦으면 36,129회로 줄었다. | 공개 인하 전후 금액과 기기의 비공개 한도를 대조한다. 당일에는 전체 변동 전송과 같은 적중 수에 본문 바이트는 44% 적었다. 단절 뒤 재전송할 때는 지금도 유효한 한도 구간을 확인한다. |

다음 현장 비교에서는 한 매장의 같은 상품·구역·시각에 일반 페이지, 동일 정보의 정형 오퍼, 초과 이력이 추가된 오퍼를 배정한다. 검산 횟수와 허용 시간을 맞추고 연결 복구 시 다시 읽는 기준도 고정한다. 동의한 기기에서 독립 확인한 첫 구매 가능 시점, 표시, 제거를 같은 사건으로 묶는다. 실제 사용자의 확인은 별도 선택 지표로 둔다. 동의 철회·계속 예산 안·품절인 대조군에 잘못 뜬 횟수, 놓친 유효 건수, 만료 후 가격 잔존, 전송량과 카트 검산 비용을 각각 공개한다. 이번 결과로 실제 수신률 10배나 100배를 주장할 수 없다.

## 검증과 재현

저장한 95회, 화면 판독 10,525개를 [웹 검산기](../optional/catch_renew_doorbell.py)와 [확장 검산기](../optional/catch_renew_doorbell_close.py)로 확인한다. 오프라인 실습에는 웹 42건과 확장 종료 방식의 직접 비교 12건을 넣었다. 나머지는 위 원본에서 확인할 수 있다.

```sh
python3 -B -S -m optional.catch_renew_doorbell
python3 -B -S -m optional.catch_renew_doorbell_close
python3 -B -S -m optional.catch_renew_doorbell_kit
python3 -B -S -m unittest discover -s tests -p 'test_catch_renew_doorbell*.py'
node tests/renew-doorbell-agent.cjs
node tests/renew-doorbell-browser.cjs --data-only
```

직접 계측할 때는 Linux의 Bubblewrap과 사용자 네임스페이스, D-Bus와 시스템 Python의 dbus 모듈, xauth, Node.js, 실험용 Dunst와 Xvfb를 준비한다. [실행 스크립트](../optional/catch_renew_doorbell_run.sh)는 로컬의 `artifacts/native-tools/tool/usr/bin` 아래 실행 파일과 라이브러리를 사용한다. `NODE_PATH`는 playwright-core가 들어 있는 디렉터리, `CHROME_DIR`는 전체 브라우저 실행 파일이 있는 디렉터리다. 기본 경로는 `~/.cache/ms-playwright/chromium-1243/chrome-linux64`다. 아래 명령은 임시 환경에서 새로 계측하고 표준 출력으로 JSON을 보낸다. 환경에 따라 시각과 픽셀은 달라질 수 있다.

```sh
sh optional/catch_renew_doorbell_run.sh --measure
sh optional/catch_renew_doorbell_run.sh --extension --measure
sh optional/catch_renew_doorbell_run.sh --extension --lead120
sh optional/catch_renew_doorbell_run.sh --extension --lead420
sh optional/catch_renew_doorbell_run.sh --extension --leadslice
```
