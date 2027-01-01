# Proactive Agent Optimization 실행 전략

[English](README.md) · [3초 알림 재생](docs/index.html) · [전체 연구 목록](RESEARCH.ko.md)

**OfferWatch**는 관심을 등록한 사용자의 비서가 할인을 제때 알리도록 매장이 어떤 정보를 제공할 수 있는지 연구합니다. 기기 안에서 배송비·재고·예산과 철회를 확인합니다. 격리한 WooCommerce에서 3초 행사 12건을 재생했습니다. 같은 요청 수로 정기 조회는 HTML 2건, JSON 3건을 표시했고, 매장 변경 신호 후 다시 확인한 두 방식은 각각 12건을 표시했습니다. 실제 사용자의 열람률은 아직 측정하지 않았습니다.

**다른 상품이 먼저 할인되면 어떻게 될까요?** 두 상품 실험에서 매장 전체 신호에 곧바로 반응하면 12건 중 3건을 제때 알렸습니다. 비서가 상품과 배송 포함 금액을 함께 대조하면 HTML 표에서 11건, JSON에서 12건을 알렸습니다. 한 건은 가격 재확인 응답이 늦었습니다. [직접 조건 바꾸기](docs/renew-sift.ko.html) · [실측 결과](research/catch-renew-sift.ko.md) · [비서 개발 예제](pilot/renew-sift.ko.md)

[오프라인 재생 키트](docs/downloads/OfferWatch-Sift.zip?raw=1)를 받아 Python 3.12 이상에서 `python3 -I -B -S OfferWatch-Sift.zip demo both`를 실행해 보세요. 설치나 로그인 없이 공개 신호, 할인 재확인, 실제 화면에 나타난 시각을 JSON으로 비교할 수 있습니다.

[OpenClaw 스킬과 격리 실습](pilot/renew-sift-skill.ko.md) · [비서가 다시 켜지면 알림이 올까요?](research/catch-renew-rejoin.ko.md)

**할인이 끝나기 350ms 전에 신호를 읽었다면?** 같은 가격에 다시 할인하는 상황을 12건 중 10건 넣었습니다. 첫 신호에 바로 반응하면 HTML 표와 JSON이 각각 2건, 마감까지 550ms 넘게 남은 신호를 고르면 각각 12건을 제때 표시했습니다. [실제 유통사 공지 102판](research/catch-renew-margin-data.ko.md)을 한 판 늦게 읽는 모형에서는 적중 수가 같았고 조회를 734회 아꼈습니다. [처리 지연 바꾸기](docs/renew-margin.ko.html) · [내 상품 페이지 검사](pilot/renew-margin.ko.md) · [실험 조건과 한계](research/catch-renew-margin.ko.md)

## 할인 알림을 직접 시험해 보세요

**매장에 언제 다시 물어봐야 할까요?** 매장 확인이 늦어질 때만 다시 조회하자 주기 조회와 같이 정상 알림 8건을 모두 유지하고 추가 GET은 198회에서 37회로 줄었습니다. 가격 인상 뒤 가장 늦은 철회는 173ms에서 249ms로 늘었습니다. [화면 재생과 재조회 비교표](docs/renew-fold.ko.html#proof) · [검증 도구](pilot/renew-proof.ko.md) · [매장 실험](research/catch-renew-proof-probe.ko.md)

**연결이 끊긴 사이 취소된 할인이 돌아왔다면?** 재접속 뒤 현재 조건만 확인하는 기준에서는 최신판이 12건 모두 맞았습니다. 기존 알림이 중간에도 유효했어야 한다면 최신판은 4건, 정정을 합친 방식과 전체 이력 재생은 각각 12건을 맞혔습니다. [49가지 변경 조합 실험](docs/renew-fold.ko.html) · [오프라인 도구](pilot/renew-fold.ko.md) · [두 상점의 화면 실험과 한계](research/catch-renew-fold.ko.md)

**알림이 뜬 뒤 가격이 1원 오른다면?** 가격 인상·취소·품절 여섯 건에서 정정 발표 후 첫 빈 화면까지 중앙값은 2,161.5ms에서 16.5ms로 줄었습니다. 판매자 명령 시작부터는 2,786ms에서 638ms로 줄었습니다. [화면 6개 비교](docs/renew-correct.ko.html) · [판매자·비서용 판정 도구](pilot/renew-clear.ko.md) · [실험과 유실 대조](research/catch-renew-correct.ko.md)

- **판매자**는 [예시나 매장 CSV에서 재할인을 찾아보세요](docs/renew-roundtrip.ko.html#shop). 비서의 기록을 더하면 마감 전에 알림이 떴는지 확인할 수 있습니다.
- **비서 개발자**는 [알림을 재생하고 실습 ZIP을 받으세요](docs/renew-roundtrip.ko.html). [로컬 실행 안내](pilot/renew-roundtrip.ko.md)를 따라 결과를 확인하세요.

<details><summary>판매자 · 다른 상품 파일로 실습하기</summary>

[오프라인 실습](docs/lantern-latch.ko.html)을 브라우저에서 열고 **재진입 뒤 인상 예시**를 누르세요. 매장 계정은 필요 없습니다. 비서가 연결을 잃은 사이 합계가 99,000원 → 100,001원 → 98,000원 → 100,000원으로 바뀌었습니다. 예산이 10만 원이라면 마지막 두 가격만 봐서는 새 할인을 놓칩니다. 중간에 예산을 넘긴 기록이 있으면 98,000원부터 할인이 다시 시작됐음을 알 수 있습니다.

| 보유한 자료 | 바로 해 볼 일 |
| --- | --- |
| 원화 Google 상품 파일 여러 장 | [배송비를 더해 비교](docs/lantern-latch-feed.ko.html) · [방법과 한계](research/lantern-latch-feed.ko.md) |
| 예정된 할인과 기획 이력 | [행사 기간 확인](docs/launch.ko.html) · [가격표를 내 비서에 연결](docs/renew-connect.ko.html) · [로컬 MCP 실행](pilot/renew-connect.ko.md) · [할인 시간과 알림률 비교](research/catch-renew-connect.ko.md) · [내 매장에 행사 번호가 필요할까?](docs/catch-ledger.ko.html) · [여러 상품을 두 번만 확인한다면](docs/catch-window.ko.html) · [매장·비서 연결](pilot/catch-window.ko.md) · [예고가 빠진 상품까지 비교](docs/catch-window.ko.html#partial) |
| 네이버 상품 목록 JSON 또는 Shopify 상품 CSV | [지난 가격과 비교해 재할인 찾기](docs/catch-proof.ko.html) |
| 여러 관심 상품을 감시하는 비서 | [재할인을 언제 검산할까요?](docs/renew-bank.ko.html) · [로컬 비서와 매장 실습](pilot/renew-bank.ko.md)<br>[탭을 닫고도 기한 안에 보일까?](docs/renew-doorbell.ko.html) · [로컬 확장 실습](pilot/renew-doorbell.ko.md)<br>[이미 본 할인을 다시 알릴 때](docs/renew-encore.ko.html) · [매장 설정과 표시 기록 재사용](pilot/renew-encore.ko.md)<br>[알림 가격 그대로 담기](docs/renew-honour.ko.html) · [내 쿠폰과 카트 점검](pilot/renew-honour.ko.md)<br>[할인 알림과 매장 검산 비용 비교](docs/renew-crossing.ko.html) · [가격표 두 장으로 실습](pilot/renew-crossing.ko.md)<br>[마감 직전 장바구니 검산과 화면 표시](docs/renew-finishline.ko.html) · [실습 안내](pilot/renew-finishline.ko.md)<br>[얼마나 자주 깨울까요?](docs/renew-roster.ko.html) · [MCP와 실습 ZIP 사용법](pilot/renew-roster.ko.md) · [OpenClaw 실험](research/catch-renew-roster-wake.ko.md) · [WooCommerce 6곳의 가상 화면](research/catch-renew-reopen-retry.ko.md) |
| 상품 가격·수량 이력과 장바구니 | [3초 할인 실험과 반례](research/catch-renew-flash.ko.md) · [상품 한 개로 연결하기](pilot/renew-launch.ko.md)<br>[예고 없이 열린 할인과 재입고](docs/renew-switchboard.ko.html) · [WooCommerce와 비서 연결](pilot/renew-switchboard.ko.md) · [신호 누락과 복구 시험](research/catch-renew-switchboard.ko.md)<br>[다음 시각만 알리는 매장](docs/renew-bulletin.ko.html) · [로컬 비서와 MCP](pilot/renew-bulletin.ko.md) · [HTML과 할인 목록 비교](research/catch-renew-bulletin.ko.md)<br>[카트 없이 새 할인 알림 받기](docs/renew-watchlist.ko.html) · [비서와 매장 설정](pilot/renew-watchlist.ko.md) · [예고와 표시 시각 비교](research/catch-renew-watchlist.ko.md)<br>[실제 장바구니 알림 실험](docs/renew-cartlink.ko.html) · [확장과 WooCommerce 연결](pilot/renew-cartlink.ko.md) · [할인 시각 변경과 화면 표시](research/catch-renew-cartlink.ko.md)<br>[매장 알림 정정 재생](docs/renew-firstrecall.ko.html) · [비서가 회수 소식 받기](pilot/renew-firstrecall.ko.md) · [알림 정정과 장애 실험](research/catch-renew-firstrecall.ko.md)<br>[동시에 들어온 혜택 신청 비교](docs/renew-firstgrant.ko.html) · [행사 한도 시험하기](pilot/renew-firstgrant.ko.md) · [한정 예산과 재고 실험](research/catch-renew-firstgrant.ko.md)<br>[무료배송이 끝난 뒤의 지원액 계산](docs/renew-firstcover.ko.html) · [매장 견적 연결하기](pilot/renew-firstcover.ko.md) · [알림 이후 실제 카트 비교](research/catch-renew-firstcover.ko.md)<br>[장바구니 전체 예산으로 확인하기](docs/renew-firstbasket.ko.html) · [내 장바구니로 시작하기](pilot/renew-firstbasket.ko.md) · [배송비와 최종 확인 실험](research/catch-renew-firstbasket.ko.md)<br>[비서가 꺼진 사이 놓친 할인 찾기](docs/renew-firstrelay.ko.html) · [공개 변경 기록 연결하기](pilot/renew-firstrelay.ko.md) · [신상품 발견과 기한 내 표시](research/catch-renew-firstrelay.ko.md)<br>[WooCommerce 상품으로 알림 확인하기](docs/renew-firstdesk.ko.html) · [플러그인 없이 시작하기](pilot/renew-firstdesk.ko.md) · [기본 매장과 비서 재시작 검증](research/catch-renew-firstdesk.ko.md)<br>[재입고와 재할인 구분하기](docs/renew-firststock.ko.html) · [판매자 상태표와 MCP 연결](pilot/renew-firststock.ko.md) · [품절과 알림 사유 검증](research/catch-renew-firststock.ko.md)<br>[여러 상품 함께 확인하기](docs/renew-firstfleet.ko.html) · [내 가격표로 시작](pilot/renew-firstfleet.ko.md) · [145일 변경분과 카트 실험](research/catch-renew-firstfleet.ko.md)<br>[알림 누락과 복구 실습](docs/renew-firstecho.ko.html) · [가격표와 비서 연결](pilot/renew-firstecho.ko.md) · [마감 전 첫 할인 찾기](research/catch-renew-firstecho.ko.md)<br>[오래 비운 사이 놓친 할인](docs/renew-firstwindow.ko.html) · [내 가격표 실험과 MCP 연결](pilot/renew-firstwindow.ko.md) · [언제 비서를 깨울까](research/catch-renew-firstwindow.ko.md)<br>[쿠폰과 무료배송 일정 만들기](docs/renew-firstplan.ko.html) · [비서의 확인 순서](pilot/renew-firstplan.ko.md) · [실제 마감과 공지 비교](research/catch-renew-firstplan.ko.md)<br>[내 매장 신호의 효과 계산](docs/renew-firstlook.ko.html) · [시간 세 개로 비교하고 복구 시각 예약하기](pilot/renew-firstlook.ko.md)<br>[전체 가격표·카트 실습](RESEARCH.ko.md#cart-exercises) |
| 알림 실험 CSV | [기기에서 실측 24쌍 확인하기](docs/renew-audit.ko.html) · [내 실험 결과 비교](pilot/renew-audit.ko.md)<br>[탭 종료 뒤 알림 비교](docs/renew-notice.ko.html) · [비서의 조회 시점과 이력의 효과](docs/renew-factor.ko.html) |
| 시각별 가격 변경 이력 | [할인 신호와 정기 조회 비교](docs/renew-prompt.ko.html)에서 지연을 바꾸고 [통신량 계산기](docs/renew-cost.ko.html)에서 관심 상품 4개와 16개를 비교하세요. [비서가 다시 켜진 뒤 화면에 나타날 때까지](docs/renew-alarm.ko.html) · [도입 기록표](pilot/renew-alarm.ko.md)<br>[가격표 오류 복구 실습](docs/renew-repair.ko.html)에서 10시 보관본을 적용해 컵의 재할인을 찾아보세요. [실행 도구 안내](pilot/renew-repair.ko.md)<br>[현재가와 3시간 최고가로 재인하 판정](docs/catch-cross.ko.html) · [내 CSV 실습](pilot/catch-cross.ko.md)<br>[다음 할인을 언제 확인할까요?](docs/renew-calendar.ko.html) 두 번만 조회할 때 어느 상품을 놓치는지 비교하세요. 매장 가격표를 불러오면 할인 상품의 **마지막 정상가와 확인 시각**을 담은 JSON을 내려받을 수 있습니다. [비서에서 읽기](pilot/renew-calendar.ko.md) · [30개 기간 검증](research/catch-renew-calendar.ko.md) · [소매 공시 대조](research/catch-renew-serbia-packet.ko.md)<br>[상품별 알림 결과](docs/renew-display.ko.html) · [비서 재시작 실습](pilot/renew-delivery.ko.md)<br>[과거 16행으로 같은 네 상품을 고를 수 있을까요?](docs/renew-lookup.ko.html) · [비서와 매장 연결](pilot/renew-lookup.ko.md)<br>[재접속 때 바뀐 가격표 찾아내기](docs/renew-reconnect.ko.html) · [설치 없는 재연결 실습](pilot/renew-reconnect.ko.md) · [새 가격표 한 장씩 갱신하기](research/catch-renew-step.ko.md)<br>[상품 페이지 예시](examples/renew-relay/shop.ko.html) · [내 가격표로 만들기](pilot/renew-page.ko.md) |
| WooCommerce 상품 CSV 또는 저장한 상품 페이지 | [마감 비교와 도구 ZIP](docs/renew-clock.ko.html) · [저장한 페이지 일괄 검사](pilot/renew-clock.ko.md)<br>[가격 알림 조건 비교와 실습 ZIP](docs/renew-choice.ko.html) · [판매자 변환 도구](pilot/renew-choice-woo.ko.md) · [비서 구독과 장바구니](pilot/renew-choice.ko.md)<br>[상품 한 장으로 실험 목록 만들기 · 세 장으로 장바구니 검산](docs/renew-shelfstart.ko.html) · [실습 안내](pilot/renew-shelfstart.ko.md)<br>[배송 조건을 입력해 가격표 만들기](docs/lead.ko.html#source)<br>[알림 직전에 마감이 바뀌면?](docs/catch-window.ko.html#closing) 장바구니를 확인한 뒤 판매자가 할인을 취소하거나 가격과 마감을 바꿨습니다. 화면에서 **가격 HTML**과 **상품 JSON-LD**를 번갈아 선택해 보세요. 같은 실습에서 판매자용 마감 검사기를 받을 수 있습니다. [저장한 상품 페이지로 점검하기](pilot/catch-batch.ko.md) · [실측과 한계](research/catch-batch.ko.md)<br>[상품 1~100개의 마감 조회 비용 비교](docs/catch-window.ko.html#notice) · [매장 연동](pilot/catch-notice.ko.md)<br>[무료배송 기준이 바뀔 때의 합계](docs/catch-window.ko.html#fare) · [배송비 검사기](pilot/catch-fare.ko.md)<br>[저장한 뒤 시작한 할인 찾기](docs/catch-window.ko.html#echo) · [원본 확인과 연동](pilot/catch-echo.ko.md)<br>[검산 10회로 놓친 알림 찾기](docs/catch-window.ko.html#seen) · [기기 내 표시 이력과 등록 시점](pilot/catch-seen.ko.md)<br>[내 가격표로 재할인 검산](docs/catch-window.ko.html#renew) · [정상가 관측 연동](pilot/catch-renew.ko.md) |
| 결제 가격보다 늦게 바뀌는 가격표 | [최신판 확인 실습](docs/catch-beacon.ko.html) · [매장과 비서 연동](pilot/catch-beacon.ko.md) |

[상품 파일 비교 실습](docs/catch-proof.ko.html)에서 예시의 한도를 10만 원에서 10만 8천 원으로 바꿔 보세요. 예산을 수집하지 않고도 재할인을 놓치는 금액대를 확인할 수 있습니다. [같은 조회 횟수에서 16가지 조건 비교](docs/catch-proof.ko.html#history)도 가능합니다. 실제 발송과 주문은 없습니다.

</details>
<details><summary>비서 개발자 · 연동 예제와 오프라인 실습</summary>

- [신호가 늦을 때 예약 조정하기](docs/renew-fallback.ko.html) · [공개 가격표를 함께 읽는 비용](docs/renew-cohort.ko.html) · [판매자와 개인 비서 연동](pilot/renew-relay.ko.md) · [늦은 예약 복구](research/catch-renew-overdue.ko.md) · [판매자 저장 도구](pilot/renew-atomic.ko.md) · [OpenClaw 연결 결과](research/catch-renew-openclaw.ko.md) · [비서 1~100개의 공동 조회 비교](docs/catch-window.ko.html#pool) · [호스트 연동](pilot/catch-pool.ko.md) · [놓친 할인 복구 실습](docs/catch-delta.ko.html) · [비서 재접속 예제](pilot/catch-delta.ko.md) · [기획표 점검](docs/catch-origin.ko.html) · [개인 비서에 MCP로 연결](pilot/catch-origin.ko.md) · [행사 번호와 알림 성공률 비교](docs/catch-field.ko.html)
- [같은 가격인데 다시 알릴까요?](docs/catch-bridge.ko.html) [ZIP 한 개로 시험하기](pilot/catch-bridge.ko.md) · [카페24 응답 변환](pilot/catch-bridge-cafe.ko.md) · [우커머스 실측](research/catch-bridge-woo.ko.md) · [기한 내 표시 결과](research/catch-bridge.ko.md)
- [오늘 한 건만 확인한다면?](docs/catch-clock.ko.html) 매장 CSV를 넣고 가격 인하와 같은 금액의 새 행사 중 무엇을 먼저 볼지 정해 보세요. [실행 방법](pilot/catch-clock.ko.md) · [공지 102판 비교](research/catch-clock.ko.md) · [표시 직전 검산](research/catch-clock-screen.ko.md)
- [한 시간 뒤에도 같은 가격이라면 다시 알려야 할까요?](docs/catch-share.ko.html) [오프라인 예제](pilot/catch-share.ko.md)로 한도와 검토 이력을 기기에 두고 새 인하를 구별해 보세요. [반복 확인 결과](research/catch-share-repeat.ko.md) · [HTTPS 전송량과 CPU](research/catch-share.ko.md)
- [내 한도를 기기에서만 적용하는 예제](docs/catch-cross.ko.html#packet)에서 같은 상품의 HTML과 JSON, JavaScript 판독기를 받을 수 있습니다. [호주 가격 검증](research/catch-cross.ko.md) · [조회 횟수 비교](research/catch-cross-poll.ko.md) · [미래 가격이 확정된 경우의 예약](research/catch-cross-tariff.ko.md)
- [두 비서의 알림 화면 비교](docs/catch-span.ko.html)에서 **한도 안에서 여러 번 바뀐 가격**을 선택하고, 99,000원과 100,000원을 번갈아 눌러 보세요. 화면 아래에서 기기 판독기와 사례 파일을 받을 수 있습니다. [Python 연동 예제](pilot/catch-span.ko.md) · [동일 가격의 HTML과 JSON 비교 결과](research/catch-span.ko.md)
- [가격 적용 시각 실험](docs/catch-proof.ko.html#clock)에서 세 가지 사례를 바꿔 보세요. 직전 가격까지 알아도 오래된 인하를 새 할인으로 판단하는 경우를 볼 수 있습니다. [기기에 한도를 남기는 Node.js 예제](research/catch-proof.ko.md) · [판매자와 비서 연동](pilot/catch-signal-start.ko.md)

[상품 파일 비교 화면](docs/lantern-latch-feed.ko.html)에서 `OfferWatch-Latch.zip`을 받으세요. 데모를 실행하려면 Linux와 Python 3.11 이상이 필요합니다. 다운로드 폴더나 전체 배포본을 푼 폴더에서 아래 명령으로 ZIP을 직접 실행합니다. 별도 패키지나 API 키는 필요 없습니다.
```sh
python3 -I -B OfferWatch-Latch.zip demo
```
소스 코드를 받은 경우 저장소 최상위 폴더에서 같은 키트를 만들어 실행합니다.
```sh
python3 -B -m optional.lantern_latch_kit --write
python3 -I -B artifacts/OfferWatch-Latch.zip demo
```
[판매자와 기기 실습 안내](pilot/lantern-latch.ko.md) · [Offer Watch 동작 규약](PROFILE.md) · [로컬 연동 검사](CONTRIBUTING.md)

**재시작 뒤에도 같은 상품을 지켜보려면** 비교 화면에서 상품을 선택하고 ‘재시작해도 이 상품 계속 확인하기’를 여세요. ZIP의 `follow` 명령으로 등록한 예산과 미처리 후보를 내 기기에 보관합니다. 판매자는 이전 마지막 상품 파일 한 장과 새 파일로 이력을 이을 수 있습니다. [재시작 실험과 사용법](research/lantern-latch-return.ko.md)

</details>
<details><summary>실험에서 내린 결정</summary>

- [여러 상품의 조회 일정](research/catch-window.ko.md)을 정하기 전에 사전 공지가 있는지 확인하세요. [10월 4일의 실제 공지](research/catch-window-history.ko.md)에서 이후 일주일 동안 관측한 신규 조합 531건 중 114건만 시작일과 단가를 미리 알 수 있었습니다. [같은 52회 조회](research/catch-gap.ko.md)에서 공백을 이틀로 제한하자 첫 관측일 발견은 161건에서 339건으로 늘고 기간 중 발견은 524건에서 503건으로 줄었습니다. [설정 방법](pilot/catch-gap.ko.md)<br>[WooCommerce 장바구니 실측 30판을 재생](research/catch-beacon.ko.md)했습니다. 한 판 늦은 가격표로 제때 찾은 새 행사는 68건 중 8건, 추가 인하는 74건 중 8건이었습니다. 후보를 고르기 전에 최신판 번호를 확인하면 매번 원본을 읽을 때처럼 각각 68건과 74건을 모두 찾았습니다. 번호도 늦으면 각각 8건에 그쳤습니다. 실제 고객 효과와 10배 개선은 입증하지 못했습니다.
- [같은 시각에 같은 횟수로 확인한 비교](research/catch-proof-clock.ko.md)에서는 판매자가 현재가 적용 시각을 주면 진입 시각 오류가 줄었습니다. 관측 사이의 가격 인상은 여전히 놓칠 수 있었습니다. [최근 3시간 판정](research/catch-proof-age.ko.md) · [저장한 파일만으로 가능한 판정](research/catch-proof-retail.ko.md)
- [정상가 근거를 더한 시험](research/catch-renew-relay.ko.md)에서 재할인 12건 중 정확한 표시가 6건에서 11건으로 늘었습니다. [호주 유통사 2곳](research/catch-renew-external.ko.md)에서는 신호가 늦으면 정기 조회가 유리해졌습니다.<br>[격리된 WooCommerce 매장](research/catch-detour.ko.md)에서 가격 피드가 끊긴 동안 보조 경로로 현재가만 받으면 28건 중 14건, 직전 가격도 받으면 24건이 기한 안에 표시됐습니다. 실제 사용자 대상 결과는 아직 없습니다.
- [마감 시각 실험](docs/renew-dispatch.ko.html)에서 세 상품이 한꺼번에 할인되면 매장이 종료 순서를 알려줄 때 제때 표시한 건수가 12/18에서 18/18로 늘었습니다. [내 상품 JSON-LD 점검](docs/renew-dispatch.ko.html#shop) · [로컬 실습](pilot/renew-dispatch.ko.md) · [마감 정보와 첫 조회 시각 비교](docs/renew-phase.ko.html) · [비서 2,000개의 조회와 배송료 비교](docs/renew-floor.ko.html) · [두 매장을 비교해 한 번만 알리기](docs/renew-rival.ko.html) · [한 매장만 확인할 때 배송비 점검](docs/renew-outbid.ko.html) · [할인으로 무료배송이 끝날 때](docs/renew-twins.ko.html) · [공개 견적을 함께 확인할 때](docs/renew-relaycart.ko.html)
</details>

기존 항목과 제목은 [전체 연구 목록](RESEARCH.ko.md)에 보존했습니다. 예전 북마크는 주소의 `README.ko.md`를 `RESEARCH.ko.md`로 바꾸고 `#` 뒤의 항목을 그대로 두면 됩니다.

공개 연구용 미리보기입니다. 프로젝트 전체에 대한 재사용 라이선스는 아직 부여되지 않았습니다. 외부 자료에는 원출처의 이용 조건이 적용됩니다.
