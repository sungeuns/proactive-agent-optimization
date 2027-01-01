# Proactive Agent Optimization 실행 전략

## 첫 실험과 도입 안내

- [한 사람의 수신이 늦어지면 나머지 23명은 어떻게 될까](research/markup-receipt.ko.md) · [발송과 표시를 순번별로 보기](docs/markup-flight.ko.html#queue-receipt) · [다음 장바구니 확인을 시작할 시점](research/markup-queue.ko.md) · [처리 시간 비교](docs/markup-flight.ko.html#flight-queue)

- [먼저 읽은 가격을 나중에 온 비서가 써도 될까](research/markup-flight.ko.md) · [24개 동시 감시 재생](docs/markup-flight.ko.html) · [우리 매장의 조회 횟수 계산](docs/markup-flight.ko.html#flight-arrivals) · [전원이 대상일 때 알림 시점 비교](docs/markup-flight.ko.html#flight-rush)

- [같은 가격표인데 원본을 읽으면 어떤 할인을 되찾을까](research/markup-origin.ko.md) · [사본 오류와 중간 서버 지연 재생](docs/markup-origin.ko.html) · [HTTP/1.1과 HTTP/2 요청 비용](docs/markup-origin.ko.html#origin-budget) · [매장 두 곳의 실험 기록 집계](results/markup-origin.json)

- [상품 페이지에서 안내를 찾은 뒤 25번 확인한 비용](research/markup-wire.ko.md) · [응답 기록과 할인 누락](docs/markup-shape.ko.html#wire) · [우리 매장 응답량 계산](docs/markup-shape.ko.html#wire-model) · [누적 결과](results/markup-wire.json)

- [네 가지 WooCommerce 테마에서 상품가와 배송료 인하 비교](research/markup-theme.ko.md) · [OpenClaw와 Hermes 실행 과정](docs/markup-shape.ko.html#themes) · [같은 조건끼리 대조한 수치](results/markup-theme.json)

- [화면은 그대로 두고 상품 설명 경계만 바꾼 실험](research/markup-shape.ko.md) · [표현 여섯 가지와 반례](docs/markup-shape.ko.html) · [내 상품의 추출문·장바구니 확인](docs/markup-channel.ko.html#check)

- [같은 배송료 문장과 네 판독 경로](research/markup-channel.ko.md) · [OpenClaw와 HTML 재생](docs/markup-channel.ko.html) · [설명 길이 열 가지 비교](docs/markup-channel.ko.html#depth) · [매장용 배송료 예제 만들기](docs/markup-channel.ko.html#seller)

- [매장 비용과 브라우저 재시작](research/markup-live.ko.md) · [포장비 공개 전후 화면](docs/markup.ko.html#liveLab) · [장바구니 확인 기회를 같게 맞춘 비교](results/markup-live-budget.json) · [실험 설계](docs/designs/markup-live.md)

- [배송료 변경 표시의 효과와 지연](research/markup-versions.ko.md) · [등록 비용을 포함하면 어떻게 달라질까](docs/markup.ko.html#revisionStudy) · [내 기기에서 14개 규칙 비교](docs/markup.ko.html#rateLab) · [아마존 가격 이력](research/markup-market.ko.md) · [브라질 결제 대조 주문](research/markup-paid.ko.md)

- [단가는 그대로이고 배송비만 내렸을 때](research/markup-shipping.ko.md) · [WooCommerce 실험 화면](docs/markup.ko.html#shipping) · [오프라인 가격 이력 도구](docs/downloads/offerwatch_rate.py?raw=1)

- [JSON-LD만 추가한 3초 할인 실험](research/markup-trial.ko.md) · [모의 수신함 비교](docs/markup.ko.html) · [만료 알림과 시계 오차](research/markup-delivery.ko.md) · [매장·비서의 CSV 채점 가이드](pilot/markup.ko.md)

- [오래된 응답을 중계할 때](research/catch-renew-proof.ko.md) · [화면 재생](docs/renew-fold.ko.html#proof) · [원본 조회 모의실험](research/catch-renew-proof-fallback.ko.md) · [WooCommerce 재조회 실측](research/catch-renew-proof-probe.ko.md) · [도구 실행](pilot/renew-proof.ko.md)
- [Steam 가격표 206판의 수집 시각](research/catch-renew-proof-delay.ko.md) · [더블린 대여소 수량과 갱신 시각](research/catch-renew-proof-data.ko.md)

- [끊긴 동안 바뀐 할인 복구](research/catch-renew-fold.ko.md) · [재접속 실험실](docs/renew-fold.ko.html) · [102판의 중간 변경](research/catch-renew-fold-data.ko.md) · [압축 후 크기](research/catch-renew-fold-scale.ko.md) · [판매자와 비서용 ZIP](pilot/renew-fold.ko.md)

- [이미 표시한 금액을 정정하는 실험](research/catch-renew-correct.ko.md) · [화면별 시각 재생](docs/renew-correct.ko.html) · [같은 가격에 앞당겨진 종료일](research/catch-renew-correct-data.ko.md) · [기존 알림과 새 매장 목록 비교](pilot/renew-clear.ko.md)

- [마감 직전의 가격 확인](research/catch-renew-margin.ko.md) · [공개 판촉 자료 102판 재생](research/catch-renew-margin-data.ko.md) · [대기 시간 바꾸기](docs/renew-margin.ko.html) · [WooCommerce 페이지 검사](pilot/renew-margin.ko.md)

- [재시작 후 만료 확인](research/catch-renew-rejoin.ko.md) · [복귀 시점 1,920개](research/catch-renew-rejoin-timing.ko.md) · [오프라인 스킬](pilot/renew-sift-skill.ko.md)

- [겹친 할인 비교](docs/renew-sift.ko.html) · [상품 두 개와 관심 기록 100개](research/catch-renew-sift.ko.md) · [가격 이력 88개](research/catch-renew-sift-data.ko.md) · [로컬 실습](pilot/renew-sift.ko.md)

- [결과를 재생하는 홈페이지](docs/index.html#demo) · [기존 실험실](docs/lab.html) · [상품 한 개로 연결하기](pilot/renew-launch.ko.md)
- [예고 없는 3초 행사](research/catch-renew-flash.ko.md) · [판정 집계](results/catch-renew-flash.json) · [설치와 예약 시각](research/catch-renew-launch.ko.md) · [관측 지문](results/catch-renew-launch.json)
- [판매자 설정 검증](research/catch-renew-launch-setup.ko.md) · [OpenClaw 연동](research/catch-renew-launch-host.ko.md) · [상품 선정](research/catch-renew-launch-history.ko.md) · [예고 시점 모형](research/catch-renew-launch-timing.ko.md)
- [배포 준비](pilot/publish-pages.ko.md) · [로컬 원자료 보관](pilot/local-archive.ko.md)

## 판매 파일과 비서 연동 예제

<details><summary>판매자 · 다른 상품 파일로 실습하기</summary>

| 보유한 자료 | 바로 해 볼 일 |
| --- | --- |
| 여러 관심 상품을 감시하는 비서 | [재할인을 언제 검산할까요?](docs/renew-bank.ko.html) · [로컬 비서와 매장 실습](pilot/renew-bank.ko.md)<br>[탭을 닫고도 기한 안에 보일까?](docs/renew-doorbell.ko.html) · [로컬 확장 실습](pilot/renew-doorbell.ko.md)<br>[이미 본 할인을 다시 알릴 때](docs/renew-encore.ko.html) · [매장 설정과 표시 기록 재사용](pilot/renew-encore.ko.md)<br>[알림 가격 그대로 담기](docs/renew-honour.ko.html) · [내 쿠폰과 카트 점검](pilot/renew-honour.ko.md)<br>[할인 알림과 매장 검산 비용 비교](docs/renew-crossing.ko.html) · [가격표 두 장으로 실습](pilot/renew-crossing.ko.md)<br>[마감 직전 장바구니 검산과 화면 표시](docs/renew-finishline.ko.html) · [실습 안내](pilot/renew-finishline.ko.md)<br>[얼마나 자주 깨울까요?](docs/renew-roster.ko.html) · [MCP와 실습 ZIP 사용법](pilot/renew-roster.ko.md) · [OpenClaw 실험](research/catch-renew-roster-wake.ko.md) · [WooCommerce 6곳의 가상 화면](research/catch-renew-reopen-retry.ko.md) |
| 상품 가격·수량 이력과 장바구니 | [3초 할인 실험과 반례](research/catch-renew-flash.ko.md) · [상품 한 개로 연결하기](pilot/renew-launch.ko.md)<br>[예고 없이 열린 할인과 재입고](docs/renew-switchboard.ko.html) · [WooCommerce와 비서 연결](pilot/renew-switchboard.ko.md) · [신호 누락과 복구 시험](research/catch-renew-switchboard.ko.md)<br>[다음 시각만 알리는 매장](docs/renew-bulletin.ko.html) · [로컬 비서와 MCP](pilot/renew-bulletin.ko.md) · [HTML과 할인 목록 비교](research/catch-renew-bulletin.ko.md)<br>[카트 없이 새 할인 알림 받기](docs/renew-watchlist.ko.html) · [비서와 매장 설정](pilot/renew-watchlist.ko.md) · [예고와 표시 시각 비교](research/catch-renew-watchlist.ko.md)<br>[실제 장바구니 알림 실험](docs/renew-cartlink.ko.html) · [확장과 WooCommerce 연결](pilot/renew-cartlink.ko.md) · [할인 시각 변경과 화면 표시](research/catch-renew-cartlink.ko.md)<br>[매장 알림 정정 재생](docs/renew-firstrecall.ko.html) · [비서가 회수 소식 받기](pilot/renew-firstrecall.ko.md) · [알림 정정과 장애 실험](research/catch-renew-firstrecall.ko.md)<br>[동시에 들어온 혜택 신청 비교](docs/renew-firstgrant.ko.html) · [행사 한도 시험하기](pilot/renew-firstgrant.ko.md) · [한정 예산과 재고 실험](research/catch-renew-firstgrant.ko.md)<br>[무료배송이 끝난 뒤의 지원액 계산](docs/renew-firstcover.ko.html) · [매장 견적 연결하기](pilot/renew-firstcover.ko.md) · [알림 이후 실제 카트 비교](research/catch-renew-firstcover.ko.md)<br>[장바구니 전체 예산으로 확인하기](docs/renew-firstbasket.ko.html) · [내 장바구니로 시작하기](pilot/renew-firstbasket.ko.md) · [배송비와 최종 확인 실험](research/catch-renew-firstbasket.ko.md)<br>[비서가 꺼진 사이 놓친 할인 찾기](docs/renew-firstrelay.ko.html) · [공개 변경 기록 연결하기](pilot/renew-firstrelay.ko.md) · [신상품 발견과 기한 내 표시](research/catch-renew-firstrelay.ko.md)<br>[WooCommerce 상품으로 알림 확인하기](docs/renew-firstdesk.ko.html) · [플러그인 없이 시작하기](pilot/renew-firstdesk.ko.md) · [기본 매장과 비서 재시작 검증](research/catch-renew-firstdesk.ko.md)<br>[재입고와 재할인 구분하기](docs/renew-firststock.ko.html) · [판매자 상태표와 MCP 연결](pilot/renew-firststock.ko.md) · [품절과 알림 사유 검증](research/catch-renew-firststock.ko.md)<br>[여러 상품 함께 확인하기](docs/renew-firstfleet.ko.html) · [내 가격표로 시작](pilot/renew-firstfleet.ko.md) · [145일 변경분과 카트 실험](research/catch-renew-firstfleet.ko.md)<br>[알림 누락과 복구 실습](docs/renew-firstecho.ko.html) · [가격표와 비서 연결](pilot/renew-firstecho.ko.md) · [마감 전 첫 할인 찾기](research/catch-renew-firstecho.ko.md)<br>[오래 비운 사이 놓친 할인](docs/renew-firstwindow.ko.html) · [내 가격표 실험과 MCP 연결](pilot/renew-firstwindow.ko.md) · [언제 비서를 깨울까](research/catch-renew-firstwindow.ko.md)<br>[쿠폰과 무료배송 일정 만들기](docs/renew-firstplan.ko.html) · [비서의 확인 순서](pilot/renew-firstplan.ko.md) · [실제 마감과 공지 비교](research/catch-renew-firstplan.ko.md)<br>[내 매장 신호의 효과 계산](docs/renew-firstlook.ko.html) · [시간 세 개로 비교하고 복구 시각 예약하기](pilot/renew-firstlook.ko.md)<br>[전체 가격표·카트 실습](#가격표와-카트-실습) |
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

</details>
<details><summary>실험에서 내린 결정</summary>

**할인이 끝나기 350ms 전에 신호를 읽었다면?** 같은 가격에 다시 할인하는 상황을 12건 중 10건 넣었습니다. 첫 신호에 바로 반응하면 HTML 표와 JSON이 각각 2건, 마감까지 550ms 넘게 남은 신호를 고르면 각각 12건을 제때 표시했습니다. [실제 유통사 공지 102판](research/catch-renew-margin-data.ko.md)을 한 판 늦게 읽는 모형에서는 적중 수가 같았고 조회를 734회 아꼈습니다. [처리 지연 바꾸기](docs/renew-margin.ko.html) · [내 상품 페이지 검사](pilot/renew-margin.ko.md) · [실험 조건과 한계](research/catch-renew-margin.ko.md)

**매장에 언제 다시 물어봐야 할까요?** 매장 확인이 늦어질 때만 다시 조회하자 주기 조회와 같이 정상 알림 8건을 모두 유지하고 추가 GET은 198회에서 37회로 줄었습니다. 가격 인상 뒤 가장 늦은 철회는 173ms에서 249ms로 늘었습니다. [화면 재생과 재조회 비교표](docs/renew-fold.ko.html#proof) · [검증 도구](pilot/renew-proof.ko.md) · [매장 실험](research/catch-renew-proof-probe.ko.md)

**연결이 끊긴 사이 취소된 할인이 돌아왔다면?** 재접속 뒤 현재 조건만 확인하는 기준에서는 최신판이 12건 모두 맞았습니다. 기존 알림이 중간에도 유효했어야 한다면 최신판은 4건, 정정을 합친 방식과 전체 이력 재생은 각각 12건을 맞혔습니다. [49가지 변경 조합 실험](docs/renew-fold.ko.html) · [오프라인 도구](pilot/renew-fold.ko.md) · [두 상점의 화면 실험과 한계](research/catch-renew-fold.ko.md)

**알림이 뜬 뒤 가격이 1원 오른다면?** 가격 인상·취소·품절 여섯 건에서 정정 발표 후 첫 빈 화면까지 중앙값은 2,161.5ms에서 16.5ms로 줄었습니다. 판매자 명령 시작부터는 2,786ms에서 638ms로 줄었습니다. [화면 6개 비교](docs/renew-correct.ko.html) · [판매자·비서용 판정 도구](pilot/renew-clear.ko.md) · [실험과 유실 대조](research/catch-renew-correct.ko.md)

- [여러 상품의 조회 일정](research/catch-window.ko.md)을 정하기 전에 사전 공지가 있는지 확인하세요. [10월 4일의 실제 공지](research/catch-window-history.ko.md)에서 이후 일주일 동안 관측한 신규 조합 531건 중 114건만 시작일과 단가를 미리 알 수 있었습니다. [같은 52회 조회](research/catch-gap.ko.md)에서 공백을 이틀로 제한하자 첫 관측일 발견은 161건에서 339건으로 늘고 기간 중 발견은 524건에서 503건으로 줄었습니다. [설정 방법](pilot/catch-gap.ko.md)<br>[WooCommerce 장바구니 실측 30판을 재생](research/catch-beacon.ko.md)했습니다. 한 판 늦은 가격표로 제때 찾은 새 행사는 68건 중 8건, 추가 인하는 74건 중 8건이었습니다. 후보를 고르기 전에 최신판 번호를 확인하면 매번 원본을 읽을 때처럼 각각 68건과 74건을 모두 찾았습니다. 번호도 늦으면 각각 8건에 그쳤습니다. 실제 고객 효과와 10배 개선은 입증하지 못했습니다.
- [같은 시각에 같은 횟수로 확인한 비교](research/catch-proof-clock.ko.md)에서는 판매자가 현재가 적용 시각을 주면 진입 시각 오류가 줄었습니다. 관측 사이의 가격 인상은 여전히 놓칠 수 있었습니다. [최근 3시간 판정](research/catch-proof-age.ko.md) · [저장한 파일만으로 가능한 판정](research/catch-proof-retail.ko.md)
- [정상가 근거를 더한 시험](research/catch-renew-relay.ko.md)에서 재할인 12건 중 정확한 표시가 6건에서 11건으로 늘었습니다. [호주 유통사 2곳](research/catch-renew-external.ko.md)에서는 신호가 늦으면 정기 조회가 유리해졌습니다.<br>[격리된 WooCommerce 매장](research/catch-detour.ko.md)에서 가격 피드가 끊긴 동안 보조 경로로 현재가만 받으면 28건 중 14건, 직전 가격도 받으면 24건이 기한 안에 표시됐습니다. 실제 사용자 대상 결과는 아직 없습니다.
- [마감 시각 실험](docs/renew-dispatch.ko.html)에서 세 상품이 한꺼번에 할인되면 매장이 종료 순서를 알려줄 때 제때 표시한 건수가 12/18에서 18/18로 늘었습니다. [내 상품 JSON-LD 점검](docs/renew-dispatch.ko.html#shop) · [로컬 실습](pilot/renew-dispatch.ko.md) · [마감 정보와 첫 조회 시각 비교](docs/renew-phase.ko.html) · [비서 2,000개의 조회와 배송료 비교](docs/renew-floor.ko.html) · [두 매장을 비교해 한 번만 알리기](docs/renew-rival.ko.html) · [한 매장만 확인할 때 배송비 점검](docs/renew-outbid.ko.html) · [할인으로 무료배송이 끝날 때](docs/renew-twins.ko.html) · [공개 견적을 함께 확인할 때](docs/renew-relaycart.ko.html)
</details>

<a id="cart-exercises"></a>
## 가격표와 카트 실습

- [할인 전송량과 화면 비교](docs/renew-compact.ko.html) · [비서 연결 및 매장 기록 분석](pilot/renew-compact.ko.md) · [누락 복구와 압축 비교](research/catch-renew-compact.ko.md)
- [예고 없이 열린 할인과 재입고](docs/renew-switchboard.ko.html) · [WooCommerce와 비서 연결](pilot/renew-switchboard.ko.md) · [신호 누락과 복구 시험](research/catch-renew-switchboard.ko.md)
- [다음 시각만 알리는 매장](docs/renew-bulletin.ko.html) · [로컬 비서와 MCP](pilot/renew-bulletin.ko.md) · [HTML과 할인 목록 비교](research/catch-renew-bulletin.ko.md)
- [카트 없이 새 할인 알림 받기](docs/renew-watchlist.ko.html) · [비서와 매장 설정](pilot/renew-watchlist.ko.md) · [예고와 표시 시각 비교](research/catch-renew-watchlist.ko.md)
- [실제 장바구니 알림 실험](docs/renew-cartlink.ko.html) · [확장과 WooCommerce 연결](pilot/renew-cartlink.ko.md) · [할인 시각 변경과 화면 표시](research/catch-renew-cartlink.ko.md)
- [가격표를 내 비서에 연결](docs/renew-connect.ko.html) · [로컬 MCP 실행](pilot/renew-connect.ko.md) · [할인 시간과 알림률 비교](research/catch-renew-connect.ko.md)
- [매장 알림 정정 재생](docs/renew-firstrecall.ko.html) · [비서가 회수 소식 받기](pilot/renew-firstrecall.ko.md) · [알림 정정과 장애 실험](research/catch-renew-firstrecall.ko.md)
- [동시에 들어온 혜택 신청 비교](docs/renew-firstgrant.ko.html) · [행사 한도 시험하기](pilot/renew-firstgrant.ko.md) · [한정 예산과 재고 실험](research/catch-renew-firstgrant.ko.md)
- [무료배송이 끝난 뒤의 지원액 계산](docs/renew-firstcover.ko.html) · [매장 견적 연결하기](pilot/renew-firstcover.ko.md) · [알림 이후 실제 카트 비교](research/catch-renew-firstcover.ko.md)
- [장바구니 전체 예산으로 확인하기](docs/renew-firstbasket.ko.html) · [내 장바구니로 시작하기](pilot/renew-firstbasket.ko.md) · [배송비와 최종 확인 실험](research/catch-renew-firstbasket.ko.md)
- [비서가 꺼진 사이 놓친 할인 찾기](docs/renew-firstrelay.ko.html) · [공개 변경 기록 연결하기](pilot/renew-firstrelay.ko.md) · [신상품 발견과 기한 내 표시](research/catch-renew-firstrelay.ko.md)
- [WooCommerce 상품으로 알림 확인하기](docs/renew-firstdesk.ko.html) · [플러그인 없이 시작하기](pilot/renew-firstdesk.ko.md) · [기본 매장과 비서 재시작 검증](research/catch-renew-firstdesk.ko.md)
- [재입고와 재할인 구분하기](docs/renew-firststock.ko.html) · [판매자 상태표와 MCP 연결](pilot/renew-firststock.ko.md) · [품절과 알림 사유 검증](research/catch-renew-firststock.ko.md)
- [여러 상품 함께 확인하기](docs/renew-firstfleet.ko.html) · [내 가격표로 시작](pilot/renew-firstfleet.ko.md) · [145일 변경분과 카트 실험](research/catch-renew-firstfleet.ko.md)
- [알림 누락과 복구 실습](docs/renew-firstecho.ko.html) · [가격표와 비서 연결](pilot/renew-firstecho.ko.md) · [마감 전 첫 할인 찾기](research/catch-renew-firstecho.ko.md)
- [오래 비운 사이 놓친 할인](docs/renew-firstwindow.ko.html) · [내 가격표 실험과 MCP 연결](pilot/renew-firstwindow.ko.md) · [언제 비서를 깨울까](research/catch-renew-firstwindow.ko.md)
- [같은 10만 원, 또 알릴까요?](docs/renew-firstagain.ko.html) · [WooCommerce와 비서 연결](pilot/renew-firstagain.ko.md) · [한 번의 카트 조회로 재할인 찾기](research/catch-renew-firstagain.ko.md)
- [8초 뒤 내 장바구니 확인하기](docs/renew-firstwake.ko.html) · [비서의 예약과 취소](pilot/renew-firstwake.ko.md) · [일정과 변경 신호 실험](research/catch-renew-firstwake.ko.md)
- [쿠폰과 무료배송 일정 만들기](docs/renew-firstplan.ko.html) · [비서의 확인 순서](pilot/renew-firstplan.ko.md) · [실제 마감과 공지 비교](research/catch-renew-firstplan.ko.md)
- [내 할인 수신함 열기](docs/renew-firstinbox.ko.html) · [판매자와 비서 연결 안내](pilot/renew-firstinbox.ko.md) · [중단과 복구 실험](research/catch-renew-firstinbox.ko.md)
- [같은 조회 예산으로 할인 찾기](docs/renew-firstgrid.ko.html) · [내 상품으로 목록 만들기](docs/renew-firstgrid-publish.ko.html) · [비서 연결 실습](pilot/renew-firstgrid.ko.md)
- [바뀐 상품만 다시 확인하기](docs/renew-firstlist.ko.html) · [매장과 비서 연결 실습](pilot/renew-firstlist.ko.md)
- [짧은 할인 알림 실험](docs/renew-firstknock.ko.html) · [매장 변경 신호 연결하기](pilot/renew-firstknock.ko.md)
- [상품에 가격 이력 넣기](docs/renew-firstbadge.ko.html) · [매장과 비서 연결 실습](pilot/renew-firstbadge.ko.md)
- [복귀 후 재할인 찾기](docs/renew-firstreturn.ko.html) · [한 상품으로 비서 연동](pilot/renew-firstreturn.ko.md)
- [101번째 할인 알림 실험](docs/renew-firstpage.ko.html) · [매장 변경 기록 진단](pilot/renew-firstpage.ko.md)
- [통신량과 처리 비용 비교](docs/renew-firstwire.ko.html) · [가격 변경 기록으로 비서 복구하기](pilot/renew-firstwire.ko.md)
- [내 매장 신호의 효과 계산](docs/renew-firstlook.ko.html) · [시간 세 개로 비교하고 복구 시각 예약하기](pilot/renew-firstlook.ko.md)
- [첫 알림과 잘못된 예고 비교](docs/renew-dropstart.ko.html) · [예약 알림 실행 및 오류 비용 계산](pilot/renew-dropstart.ko.md)
- [연결이 끊긴 뒤의 할인](docs/renew-droplease.ko.html) · [비서와 판매자 실습](pilot/renew-droplease.ko.md)
- [할인 변경 후 화면 비교](docs/renew-dropgate.ko.html) · [재확인 실습](pilot/renew-dropgate.ko.md)
- [비서 100개와 카트 비용](docs/renew-dropwave.ko.html) · [내 매장 비용 추정](pilot/renew-dropwave-cost.ko.md) · [비서 실행](pilot/renew-dropwave.ko.md)

## 실험 보고서

[Python과 Node.js 수신](research/catch-renew-compact-node.ko.md) · [압축 소켓 비교](research/catch-renew-compact-scale.ko.md) · [공개 이력 재생](research/catch-renew-compact-history.ko.md)

[매장 변경 감지](research/catch-renew-switchboard-seller.ko.md) · [128개 연결 실측](research/catch-renew-switchboard-scale.ko.md) · [도입 비용 추정](research/catch-renew-switchboard-history.ko.md)

[행사 전 노출 범위](research/catch-renew-bulletin-seller.ko.md) · [기본 할인 API 비교](research/catch-renew-bulletin-native.ko.md) · [예고 시점과 접속 분산](research/catch-renew-bulletin-history.ko.md)

[매장 공개 범위와 배송비](research/catch-renew-watchlist-seller.ko.md) · [매장 비용과 카트 보존](research/catch-renew-watchlist-native.ko.md) · [어떤 상품을 공개할까](research/catch-renew-watchlist-history.ko.md)

[매장의 일정 공개](research/catch-renew-cartlink-seller.ko.md) · [카트 조회 영향](research/catch-renew-cartlink-native.ko.md) · [다품목 관심 범위](research/catch-renew-cartlink-history.ko.md)

[기본 매장 파일 검산](research/catch-renew-connect-native.ko.md) · [과거 게시 시각과 조회 비용](research/catch-renew-connect-history.ko.md) · [OpenClaw 예약과 재시작](research/catch-renew-connect-field.ko.md)

[주문 재고와 표시 금액](research/catch-renew-firstrecall-native.ko.md) · [과거 가격과 재확인](research/catch-renew-firstrecall-history.ko.md) · [멈춘 워커와 정정](research/catch-renew-firstrecall-notify.ko.md)

[두 행사의 재고 경합](research/catch-renew-firstgrant-native.ko.md) · [한도와 기한](research/catch-renew-firstgrant-history.ko.md) · [동시 배정 실습](research/catch-renew-firstgrant-ux.ko.md)

[배송비 지원 만료](research/catch-renew-firstcover-native.ko.md) · [배송비 지원액 상한](research/catch-renew-firstcover-history.ko.md) · [매장 지원 실습](research/catch-renew-firstcover-ux.ko.md)

[장바구니 결제 조건](research/catch-renew-firstbasket-native.ko.md) · [묶음 예산의 이력](research/catch-renew-firstbasket-history.ko.md) · [장바구니 알림 실습](research/catch-renew-firstbasket-ux.ko.md)

[매장 신호 누락](research/catch-renew-firstrelay-native.ko.md) · [공통 신호의 비용](research/catch-renew-firstrelay-history.ko.md) · [관심 조건 실습](research/catch-renew-firstrelay-ux.ko.md)

[상품 목록의 한계](research/catch-renew-firstdesk-seller.ko.md) · [누락 보정과 조회 비용](research/catch-renew-firstdesk-history.ko.md) · [기본 매장 파일 실습](research/catch-renew-firstdesk-ux.ko.md)

[품절 상품이 있는 매장](research/catch-renew-firststock-seller.ko.md) · [유통사별 판매 재개 기록](research/catch-renew-firststock-history.ko.md) · [재입고 알림 실습](research/catch-renew-firststock-ux.ko.md)

[상품별 공개 이력](research/catch-renew-firstfleet-seller.ko.md) · [관심 분포와 변경 비용](research/catch-renew-firstfleet-history.ko.md) · [묶음 크기 비교](research/catch-renew-firstfleet-ux.ko.md)

[신호 유실 실험](research/catch-renew-firstecho.ko.md) · [MCP 비서 연동](research/catch-renew-firstecho-host.ko.md) · [과거 자료 재생](research/catch-renew-firstecho-history.ko.md) · [공개판 재확인](research/catch-renew-firstecho-history-http.ko.md)

[긴 단절 실험](research/catch-renew-firstwindow.ko.md) · [구독 연동](research/catch-renew-firstwindow-mcp.ko.md) · [WooCommerce 실측](research/catch-renew-firstwindow-seller.ko.md) · [가격 이력](research/catch-renew-firstwindow-history.ko.md) · [하락 신호와 조회 비용](research/catch-renew-firstwindow-history-wake.ko.md)

[비서 재접속](docs/renew-firstagain.ko.html) · [배송비와 상품가 이력](research/catch-renew-firstagain.ko.md) · [판 보존 방식](research/catch-renew-firstagain-peaks.ko.md) · [WooCommerce 확장](research/catch-renew-firstagain-seller.ko.md) · [과거 가격표 2억 행](research/catch-renew-firstagain-history.ko.md)

[확인 예약 실습](docs/renew-firstwake.ko.html) · [행사 시각을 모르는 비서](research/catch-renew-firstwake.ko.md) · [같은 상품의 HTML과 JSON-LD](research/catch-renew-firstwake-price.ko.md) · [OpenClaw의 동시 예약](research/catch-renew-firstwake-field.ko.md) · [206판과 147건의 상품 예고](research/catch-renew-firstwake-history.ko.md)

[배송비 일정 편집기](docs/renew-firstplan.ko.html) · [마감 전 실제 화면](research/catch-renew-firstplan.ko.md) · [연속 장바구니](research/catch-renew-firstplan-store.ko.md) · [OpenClaw와 저장된 공지](research/catch-renew-firstplan-field.ko.md) · [상품별 배송료](research/catch-renew-firstplan-history.ko.md)

[내 할인 수신함](docs/renew-firstinbox.ko.html) · [표시 전후 강제 종료](research/catch-renew-firstinbox.ko.md) · [쿠폰과 무료배송](research/catch-renew-firstinbox-store.ko.md) · [Hermes에서 복구](research/catch-renew-firstinbox-field.ko.md) · [브라우저 검증](research/catch-renew-firstinbox-ux.ko.md)

[조회 예산 실습](docs/renew-firstgrid.ko.html) · [일반 HTML과 JSON-LD](research/catch-renew-firstgrid.ko.md) · [OpenClaw와 Hermes](research/catch-renew-firstgrid-extract.ko.md) · [145일 재생](research/catch-renew-firstgrid-budget.ko.md) · [판매자와 비서](pilot/renew-firstgrid.ko.md)

[관심 상품 재확인](docs/renew-firstlist.ko.html) · [실시간 마감](research/catch-renew-firstlist.ko.md) · [기본 상품 API](research/catch-renew-firstlist-native.ko.md) · [145일 비용](research/catch-renew-firstlist-cost.ko.md) · [누락 대조](research/catch-renew-firstlist-audit.ko.md) · [로컬 실습](pilot/renew-firstlist.ko.md)

[할인 마감 실험실](docs/renew-firstknock.ko.html) · [실시간 가격 확인](research/catch-renew-firstknock.ko.md) · [캐시 누락](research/catch-renew-firstknock-cache.ko.md) · [145일 조회비용](research/catch-renew-firstknock-scale.ko.md) · [신호 합치기](research/catch-renew-firstknock-merge.ko.md) · [로컬 매장 실습](pilot/renew-firstknock.ko.md)

[매장 실습](pilot/renew-firstbadge.ko.md) · [한 줄 가격 이력](docs/renew-firstbadge.ko.html) · [마감 전 첫 표시](research/catch-renew-firstbadge.ko.md) · [비서의 본문 읽기](research/catch-renew-firstbadge-extract.ko.md) · [목록 한 번으로 확인](research/catch-renew-firstbadge-batch.ko.md) · [가격 몇 개를 보관할까](research/catch-renew-firstbadge-keep.ko.md)

[재할인 찾기](docs/renew-firstreturn.ko.html) · [비서 재시작과 화면 복구](research/catch-renew-firstreturn.ko.md) · [가격 이력 비용](research/catch-renew-firstreturn-size.ko.md) · [NGINX 전송](research/catch-renew-firstreturn-proxy.ko.md) · [145일 복귀](research/catch-renew-firstreturn-tail.ko.md) · [OpenClaw 실습](pilot/renew-firstreturn.ko.md)

[101번째 할인](docs/renew-firstpage.ko.html) · [첫 화면과 저장 시점](research/catch-renew-firstpage.ko.md) · [WooCommerce 기본 조회](research/catch-renew-firstpage-native.ko.md) · [145일 적체 복구](research/catch-renew-firstpage-burst.ko.md) · [내 매장 실습](pilot/renew-firstpage.ko.md)

[알림 비용 계산기](docs/renew-firstwire.ko.html) · [여섯 방식의 실제 통신](research/catch-renew-firstwire.ko.md) · [시간표 검증](research/catch-renew-firstwire-trace.ko.md) · [신호 손실과 복구](research/catch-renew-firstwire-loss.ko.md) · [무관한 인하와 150초 조회](research/catch-renew-firstwire-extra.ko.md) · [비서 실습](pilot/renew-firstwire.ko.md)

[매장 신호 계산기](docs/renew-firstlook.ko.html) · [도입 판단](research/catch-renew-firstlook.ko.md) · [장바구니 이후 가격](research/catch-renew-firstlook-demand.ko.md) · [공동 조회와 작업량](research/catch-renew-firstlook-cache.ko.md) · [무료 행사 일정](research/catch-renew-firstlook-supply.ko.md) · [예약 복구](research/catch-renew-firstlook-chain.ko.md) · [식단용 행사표](research/catch-renew-firstlook-grocery.ko.md)

[첫 알림 재생](docs/renew-dropstart.ko.html) · [할인 예고 60건](research/catch-renew-dropstart.ko.md) · [공개 판촉 이력](research/catch-renew-dropstart-prior.ko.md) · [시간 경계](research/catch-renew-dropstart-woo.ko.md) · [기기 시계와 재시작](research/catch-renew-dropstart-screen.ko.md) · [약속 표시의 오류 비용](research/catch-renew-dropstart-risk.ko.md)

[연결 중단 재생](docs/renew-droplease.ko.html) · [유지 약속과 단절](research/catch-renew-droplease.ko.md) · [시계와 재시작](research/catch-renew-droplease-screen.ko.md) · [공개 가격의 지속성](research/catch-renew-droplease-prior.ko.md) · [우회 변경](research/catch-renew-droplease-woo.ko.md) · [저장 시점과 지연](research/catch-renew-droplease-fence.ko.md)

[할인 변경 재생](docs/renew-dropgate.ko.html) · [정확한 금액이 보인 시간](research/catch-renew-dropgate.ko.md) · [신호 누락과 복구](research/catch-renew-dropgate-rescue.ko.md) · [판매자 재전송](research/catch-renew-dropgate-repeat.ko.md) · [가격표와 수수료](research/catch-renew-dropgate-woo.ko.md) · [표시 지연](research/catch-renew-dropgate-margin.ko.md) · [두 상품의 판매 가능 여부](research/catch-renew-dropgate-prior.ko.md)

[비서 100개](docs/renew-dropwave.ko.html) · [검산 비용과 유효 수신](research/catch-renew-dropwave.ko.md) · [재접속 52회](research/catch-renew-dropwave-reconnect.ko.md) · [표현별 통신량](research/catch-renew-dropwave-wire.ko.md) · [실제 쇼핑 기록과 모의 구독](research/catch-renew-dropwave-demand.ko.md) · [전체 전송의 손익](research/catch-renew-dropwave-reach.ko.md)

<details>
<summary>상품 가격과 장바구니 실습 모음</summary>

- [제때 보인 할인 비교](docs/renew-dropline.ko.html) · [매장과 비서 연결 실습](pilot/renew-dropline.ko.md)
- [내 가격표로 인하 목록 만들기](docs/renew-dropboard.ko.html) · [사흘간 놓친 할인 재생하기](pilot/renew-dropboard.ko.md)
- [수신함 종료 시험 30건](docs/renew-watchtray-results.ko.html) · [할인 카드 실습](docs/renew-watchtray.ko.html) · [기기에서 실행하기](pilot/renew-watchtray.ko.md)
- [비서가 꺼진 동안의 할인 복구](docs/renew-feedresume.ko.html) · [비서 재시작 실습](pilot/renew-feedresume.ko.md)
- [예고 없는 할인 21건 보기](docs/renew-nowfeed.ko.html) · [가격 이력으로 공지 만들기](pilot/renew-nowfeed.ko.md)
- [조회 30번, 언제 아껴야 할까요?](docs/renew-rulerelay.ko.html) · [비서의 재조회와 복구 실습](pilot/renew-rulerelay.ko.md)
- [Flycart CSV로 수량 할인 일정 만들기](docs/renew-rulefeed.ko.html) · [판매자와 비서 실습](pilot/renew-rulefeed.ko.md)
- [행사 13건의 조회 시점 비교](docs/renew-feedbridge.ko.html) · [내 행사 피드로 재생](pilot/renew-feedbridge.ko.md)
- [장바구니 중복과 계산 비용](docs/renew-warmquote.ko.html) · [예약 할인과 만료 재생](pilot/renew-warmquote.ko.md)
- [수량 할인 알림 비교](docs/renew-quotepulse.ko.html) · [비공개 예산으로 견적 확인](pilot/renew-quotepulse.ko.md)
- [할인 문구 대조](docs/renew-offercheck.ko.html) · [승인한 견적을 비서로 전달](pilot/renew-offercheck.ko.md)
- [단가와 두 개 할인 비교](docs/renew-dailywatch.ko.html) · [실제 가격 파일로 시작](pilot/renew-dailywatch.ko.md)
- [확인 시각과 주문 이력](docs/renew-lotwake.ko.html) · [알림 없이 내 기록으로 비교](pilot/renew-lotwake.ko.md)
- [재시작과 주문 가능 기록](docs/renew-lotkeep.ko.html) · [로컬 알림함 실습](pilot/renew-lotkeep.ko.md)

</details>

[제때 보인 할인](docs/renew-dropline.ko.html) · [여섯 가지 전달 방식](research/catch-renew-dropline.ko.md) · [카트 준비 비용](research/catch-renew-dropline-reuse.ko.md) · [조회 시각에 따른 차이](research/catch-renew-dropline-phase.ko.md) · [공개 가격 140일](research/catch-renew-dropline-prior.ko.md)

[인하 목록 만들기](docs/renew-dropboard.ko.html) · [HTML과 JSON 비교](research/catch-renew-dropboard.ko.md) · [매장 저장과 카트 240개](research/catch-renew-dropboard-woo.ko.md) · [100개 비서의 검산 공유](research/catch-renew-dropboard-share.ko.md) · [통신량을 제한한 가격 조사](research/catch-renew-dropboard-budget.ko.md)

[할인 카드와 배너 30회 실측](docs/renew-watchtray-results.ko.html) · [저장 전후의 차이와 실행 도구](research/catch-renew-watchtray.ko.md) · [장기 자료의 10배 가설 검증](research/catch-renew-watchtray-long.ko.md) · [응답 크기 비교](research/catch-renew-watchtray-cost.ko.md) · [판매자 인하 목록](research/catch-renew-watchtray-wake.ko.md)

[비서 재시작 실습](docs/renew-feedresume.ko.html) · [강제 종료 30회와 화면 재시작](research/catch-renew-feedresume.ko.md) · [구독기별 복구](research/catch-renew-feedresume-host.ko.md) · [호주 소매·연료 자료](research/catch-renew-feedresume-prior.ko.md) · [가격 이력 요약](research/catch-renew-feedresume-compact.ko.md)

[예고 없는 할인 실습](docs/renew-nowfeed.ko.html) · [두 매장과 재연결 결과](research/catch-renew-nowfeed.ko.md) · [누락과 정기 조회](research/catch-renew-nowfeed-loss.ko.md) · [구독기 선택](research/catch-renew-nowfeed-adoption.ko.md) · [유통사 69개 공개판](research/catch-renew-nowfeed-prior.ko.md)

[재조회 한도 실습](docs/renew-rulerelay.ko.html) · [일정 파일로 복구](research/catch-renew-rulerelay.ko.md) · [저장 신호의 누락](research/catch-renew-rulerelay-hooks.ko.md) · [구독과 철회](research/catch-renew-rulerelay-adoption.ko.md) · [유통사 4곳의 공개 자료](research/catch-renew-rulerelay-prior.ko.md)

[매장 CSV 실습](docs/renew-rulefeed.ko.html) · [종료 전 표시와 조회 비용](research/catch-renew-rulefeed.ko.md) · [무료판 내보내기](research/catch-renew-rulefeed-exports.ko.md) · [마지막 1초와 시차](research/catch-renew-rulefeed-clock.ko.md)

[행사 13건과 비서의 조회](docs/renew-feedbridge.ko.html) · [시간표와 저장 신호](research/catch-renew-feedbridge.ko.md) · [실제 상품 피드의 빈칸](research/catch-renew-feedbridge-mapping.ko.md) · [적용 범위와 반례](research/catch-renew-feedbridge-limits.ko.md)

[장바구니 중복과 계산 비용](docs/renew-warmquote.ko.html) · [예약 할인 10건과 실행 중인 서버](research/catch-renew-warmquote.ko.md) · [영국 주문 8,250건](research/catch-renew-warmquote-demand.ko.md) · [행사 만료 직후의 카트](research/catch-renew-warmquote-schedule.ko.md)

[수량 할인 알림](docs/renew-quotepulse.ko.html) · [실제 할인 확장에서 화면까지](research/catch-renew-quotepulse.ko.md) · [공개 표만으로 충분한 조건](research/catch-renew-quotepulse-table.ko.md) · [같은 견적을 공유할 때의 비용](research/catch-renew-quotepulse-load.ko.md)

[다국어 할인 검토](docs/renew-offercheck.ko.html) · [세 언어와 여섯 가지 화면 비교](research/catch-renew-offercheck.ko.md) · [문구 변화](research/catch-renew-offercheck-queue.ko.md) · [실제 카트의 반올림](research/catch-renew-offercheck-woo.ko.md)

**수량 규칙과 비서 연동 예제**

- [놓친 변경 복구 실습](docs/renew-lotsync.ko.html) · [판매자 표를 MCP로 구독하기](pilot/renew-lotsync.ko.md)
- [묶음 수량 실습](docs/renew-lotbell.ko.html) · [WooCommerce 파일로 주문 조건 확인](pilot/renew-lotbell.ko.md)
- [주문 한도 실습](docs/renew-rulebell.ko.html) · [카트로 조합표 검증하기](pilot/renew-rulebell.ko.md)
- [두 옵션 함께 담기](docs/renew-twinbell.ko.html) · [허용 수량 조합만 제공하기](pilot/renew-twinbell.ko.md)
- [WooCommerce 옵션 선점 확인](docs/renew-shelfbell.ko.html) · [매장과 비서 연결](pilot/renew-shelfbell.ko.md)
- [주문 수량별 알림 비교](docs/renew-unitbell.ko.html) · [재고표와 비서 연결](pilot/renew-unitbell.ko.md)
- [재고 복귀 알림 비교](docs/renew-stockbell.ko.html) · [매장 피드 두 판으로 확인](pilot/renew-stockbell.ko.md)
- [할인 종료와 화면 잔류 비교](docs/renew-cartbell.ko.html) · [내 기록으로 재현](pilot/renew-cartbell.ko.md)
- [비서를 언제 깨울까요?](docs/renew-quietbell.ko.html) · [공개 신호와 개인 허가](pilot/renew-quietbell.ko.md)
- [확인 사이에 돌아온 할인](docs/renew-livecross.ko.html) · [장바구니와 비서 연결](pilot/renew-livecross.ko.md)

[일별 가격 실습](docs/renew-dailywatch.ko.html) · [홍콩 묶음 할인과 비서 처리 비용](research/catch-renew-dailywatch.ko.md) · [말레이시아 점포](research/catch-renew-dailywatch-malaysia.ko.md) · [세르비아 6개 체인](research/catch-renew-dailywatch-serbia.ko.md)

[확인 시각과 주문 이력](docs/renew-lotwake.ko.html) · [네 화면 비교](research/catch-renew-lotwake.ko.md) · [주문 순서 검산](research/catch-renew-lotwake-woo.ko.md) · [실행 지연과 유실](research/catch-renew-lotwake-timing.ko.md) · [도입 기준](research/catch-renew-lotwake-adoption.ko.md)

[비서 재시작 실습](docs/renew-lotkeep.ko.html) · [시간 내 복구와 누락](research/catch-renew-lotkeep.ko.md) · [판매자 적용 제안](research/catch-renew-lotkeep-adoption.ko.md) · [저장과 동시 처리](research/catch-renew-lotkeep-crash.ko.md)

[놓친 주문 기회 다시 찾기](docs/renew-lotsync.ko.html) · [연결 복구 시점과 알림 성과](research/catch-renew-lotsync.ko.md) · [판매자 설정 변경 감지](research/catch-renew-lotsync-hook.ko.md) · [공개표 하나로 여러 구독 처리하기](pilot/renew-lotsync.ko.md)

[묶음 수량 실습](docs/renew-lotbell.ko.html) · [두 번 담기에 성공해도 왜 주문이 거절될까](research/catch-renew-lotbell.ko.md) · [상품 자료 읽기](research/catch-renew-lotbell-import.ko.md) · [주문 조합 확인하기](pilot/renew-lotbell.ko.md)

[주문 한도 실습](docs/renew-rulebell.ko.html) · [할인 중 한도가 풀리면 언제 알릴까](research/catch-renew-rulebell.ko.md) · [주문 규칙과 조합표 연동](research/catch-renew-rulebell-woo.ko.md) · [검산 실습](pilot/renew-rulebell.ko.md)

[두 옵션 함께 담기](docs/renew-twinbell.ko.html) · [따로 담을 수 있어도 함께 담지 못하는 이유](research/catch-renew-twinbell.ko.md) · [재고 공유 여부 추출](research/catch-renew-twinbell-woo.ko.md) · [허용 수량만 제공하기](pilot/renew-twinbell.ko.md)

[옵션 선점과 장바구니](docs/renew-shelfbell.ko.html) · [공개 자료가 같은데 담기 결과가 달라진 이유](research/catch-renew-shelfbell.ko.md) · [판매자 추출기](research/catch-renew-shelfbell-woo.ko.md) · [비서와 연결](pilot/renew-shelfbell.ko.md)

[한 개와 두 개 주문 비교](docs/renew-unitbell.ko.html) · [수량별 알림과 중단 신호](research/catch-renew-unitbell.ko.md) · [공공자전거와 소매 주문 상한](research/catch-renew-unitbell-data.ko.md) · [매장 재고표로 확인](pilot/renew-unitbell.ko.md)

[재고 복귀와 알림 간격](docs/renew-stockbell.ko.html) · [판매 상태와 선점 해제 실험](research/catch-renew-stockbell.ko.md) · [가격만으로 놓치는 재판매](research/catch-renew-stockbell-data.ko.md) · [매장 자료로 후보 찾기](pilot/renew-stockbell.ko.md)

[만료된 가격이 화면에 남는 시간](docs/renew-cartbell.ko.html) · [WooCommerce에서 개인 비서 화면까지](research/catch-renew-cartbell.ko.md) · [미리 거둘 가치가 있는 시장](research/catch-renew-cartbell-data.ko.md) · [매장 실습 안내](pilot/renew-cartbell.ko.md)

[WooCommerce 재확인](pilot/renew-rechecktime-woo.ko.md) · [여러 기기의 가격 확인](pilot/renew-freshgroup-agent.ko.md) · [연결 유지와 주기 확인](pilot/renew-pricecast-agent.ko.md)

[비서 기상 간격 실습](docs/renew-quietbell.ko.html) · [가격 검토와 실제 화면](research/catch-renew-quietbell.ko.md) · [WooCommerce 게시 자동화](research/catch-renew-quietbell-store.ko.md) · [검토 요청 비용 비교](research/catch-renew-quietbell-data.ko.md) · [실습 안내](pilot/renew-quietbell.ko.md)

[놓친 할인 찾기](docs/renew-livecross.ko.html) · [여러 판을 받은 OpenClaw](research/catch-renew-livecross.ko.md) · [배송지별 장바구니 대조](research/catch-renew-livecross-store.ko.md) · [소매·연료·컴퓨팅 가격 이력](research/catch-renew-livecross-data.ko.md) · [실습 안내](pilot/renew-livecross.ko.md)

[표시 기한 비교](docs/renew-readycast.ko.html) · [OpenClaw에서 화면까지](research/catch-renew-readycast.ko.md) · [다른 알림이 먼저 뜬 경우](research/catch-renew-readycast-screen.ko.md) · [가격 지속 시간과 통신 지연](research/catch-renew-readycast-data.ko.md) · [실습 안내](pilot/renew-readycast.ko.md)

[가격 전송 방식 실습](docs/renew-pricecast.ko.html) · [동시 조회와 연결 복구](research/catch-renew-pricecast.ko.md) · [실제 가격 이력 100개](research/catch-renew-pricecast-data.ko.md) · [OpenClaw](research/catch-renew-pricecast-host.ko.md) · [매장 CSV 비교](pilot/renew-pricecast.ko.md)

[공동 가격 조회 실습](docs/renew-freshgroup.ko.html) · [동시 복귀와 기한 내 표시](research/catch-renew-freshgroup.ko.md) · [지역과 시각이 다를 때의 비용](research/catch-renew-freshgroup-data.ko.md) · [OpenClaw](research/catch-renew-freshgroup-host.ko.md) · [도구 사용법](pilot/renew-freshgroup.ko.md)

[바뀐 조건 찾기](docs/renew-changepass.ko.html) · [장바구니와 실제 표시](research/catch-renew-changepass.ko.md) · [공개 가격 88판 분석](research/catch-renew-changepass-data.ko.md) · [OpenClaw](research/catch-renew-changepass-host.ko.md) · [도구 사용법](pilot/renew-changepass.ko.md)

[비서 중단 후 실습](docs/renew-queueonce.ko.html) · [승인과 실제 표시](research/catch-renew-queueonce.ko.md) · [재검산을 생략해도 될까](research/catch-renew-queueonce-data.ko.md) · [OpenClaw](research/catch-renew-queueonce-host.ko.md) · [도구 사용법](pilot/renew-queueonce.ko.md)

[한 회차 한 번 검산하기](docs/renew-onecheck.ko.html) · [12개 프로세스와 매장 2곳](research/catch-renew-onecheck.ko.md) · [번호 재사용과 추가 인하](research/catch-renew-onecheck-data.ko.md) · [OpenClaw](research/catch-renew-onecheck-host.ko.md) · [중단 후 복구](research/catch-renew-onecheck-resume.ko.md) · [내 기록으로 비교](pilot/renew-onecheck.ko.md)

[자동 기상 실습](docs/renew-duewatch.ko.html) · [독립 조회와 화면 검증](research/catch-renew-duewatch.ko.md) · [표시 중단 실험](research/catch-renew-duewatch.ko.md#표시-중에-선점이-바뀌면) · [예약을 합칠 때의 한계](research/catch-renew-duewatch-data.ko.md) · [OpenClaw](research/catch-renew-duewatch-host.ko.md) · [도구 사용법](pilot/renew-duewatch.ko.md)

[선점 해제와 재확인 실습](docs/renew-rechecktime.ko.html) · [7가지 확인 방식의 알림 성과](research/catch-renew-rechecktime.ko.md) · [수량별 장바구니 검산](research/catch-renew-rechecktime-woo.ko.md) · [구매·담기 시각 모의실험](research/catch-renew-rechecktime-data.ko.md) · [OpenClaw](research/catch-renew-rechecktime-host.ko.md) · [도구 사용법](pilot/renew-rechecktime.ko.md)

[보조 장부 실습](docs/renew-keepsake.ko.html) · [매장 복구와 마감 전 표시](research/catch-renew-keepsake.ko.md) · [강제 종료와 복구](research/catch-renew-keepsake-crash.ko.md) · [저장 비용 및 한도 변경](research/catch-renew-keepsake-data.ko.md) · [OpenClaw](research/catch-renew-keepsake-host.ko.md) · [도구 사용법](pilot/renew-keepsake.ko.md)

[가격과 재고 복구 실습](docs/renew-tracegap.ko.html) · [기한 내 표시](research/catch-renew-tracegap.ko.md) · [공시 가격 실험](research/catch-renew-tracegap-data.ko.md) · [변경 감지와 자동 만료](research/catch-renew-tracegap-woo.ko.md) · [OpenClaw](research/catch-renew-tracegap-host.ko.md) · [사용법](pilot/renew-tracegap.ko.md) · [매장 연결](pilot/renew-tracegap-woo.ko.md) · [보조 기록](research/catch-renew-tracegap-backup.ko.md) · [질문 순서](research/catch-renew-tracegap-order.ko.md) · [14일 도입 시험안](pilot/renew-tracegap-adoption.ko.md)

[품절 전 인상을 셀까요?](docs/renew-resume.ko.html) · [비서 재시작 실험](research/catch-renew-resume.ko.md) · [식료품과 경유 공시](research/catch-renew-resume-data.ko.md) · [가격표 추출 시험](research/catch-renew-resume-woo.ko.md) · [실습](pilot/renew-resume.ko.md) · [매장 연결](pilot/renew-resume-woo.ko.md) · [비서 연결](pilot/renew-resume-mcp.ko.md)

[얼마나 기다릴까요?](docs/renew-gather.ko.html) · [두 매장의 변경 통지](research/catch-renew-gather.ko.md) · [통지 지연](research/catch-renew-gather-delay.ko.md) · [실제 장바구니 간격](research/catch-renew-gather-data.ko.md) · [동시 변경](research/catch-renew-gather-race.ko.md) · [변경분 적용 실습](pilot/renew-gather.ko.md) · [14일 관측안](pilot/renew-gather-adoption.ko.md)

[공개 가격표와 장바구니 검사](docs/renew-wave.ko.html) · [64개 동시 확인](research/catch-renew-wave.ko.md) · [실제 주문이 겹친 횟수](research/catch-renew-wave-data.ko.md) · [세션 분리](research/catch-renew-wave-fork.ko.md) · [실행 방법](pilot/renew-wave.ko.md) · [WooCommerce](pilot/renew-wave-woo.ko.md)

[포장료 비교와 실습 ZIP](docs/renew-charge.ko.html) · [최종 금액과 알림 표시](research/catch-renew-charge.ko.md) · [과거 주문의 배송비](research/catch-renew-charge-data.ko.md) · [개인 비서](pilot/renew-charge.ko.md) · [판매자용 CSV](pilot/renew-charge-tool.ko.md)

[할인 마감 비교와 실습 ZIP](docs/renew-clock.ko.html) · [매장과 비서 화면 실험](research/catch-renew-clock.ko.md) · [4개 유통사 판촉 공시](research/catch-renew-clock-data.ko.md) · [일괄 검사](pilot/renew-clock.ko.md) · [단일 상품](pilot/renew-clock-page.ko.md)

[내 알림 조건과 실습 ZIP](docs/renew-choice.ko.html) · [매장과 OpenClaw 검증](research/catch-renew-choice.ko.md) · [8년치 공시와 첫 절감 기회](research/catch-renew-choice-data.ko.md) · [구독](pilot/renew-choice.ko.md) · [판매자 CSV](pilot/renew-choice-woo.ko.md)

[변경 이력과 화면 표시](docs/renew-mirror.ko.html) · [실험 결과](research/catch-renew-mirror.ko.md) · [8년 공시](research/catch-renew-mirror-data.ko.md) · [실습](pilot/renew-mirror.ko.md) · [판매자 도구](pilot/renew-mirror-publisher.ko.md) · [7일 뒤 자발적 재사용](pilot/renew-revisit.ko.md)

[관심 1,200개와 매장 요청](docs/renew-pool.ko.html) · [로컬 재생](pilot/renew-pool.ko.md) · [공개 가격표와 짧은 할인](research/catch-renew-pool.ko.md) · [지역별 8년 공시](research/catch-renew-pool-data.ko.md)

[직전 가격과 조회 간격 비교](docs/renew-bridge.ko.html) · [오프라인 실습](pilot/renew-bridge.ko.md) · [웹훅 장애와 실제 화면](research/catch-renew-bridge.ko.md) · [판매자 공지](research/catch-renew-bridge-origin.ko.md) · [매장 데이터 측정법](research/catch-renew-bridge-adoption.ko.md) · [8년 공시 비교](research/catch-renew-bridge-data.ko.md)

[보조 발송 예산 계산기](docs/renew-handoff.ko.html) · [복구 실습](pilot/renew-handoff.ko.md) · [저장 후 유실과 실제 표시](research/catch-renew-handoff.ko.md) · [매장 CSV 측정법](research/catch-renew-handoff-adoption.ko.md) · [SQLite 실습](research/catch-renew-handoff-relay.ko.md) · [조회 빈도와 짧은 가격 인하 8년치](research/catch-renew-handoff-data.ko.md)

[보조 전송 실험](docs/renew-backstop.ko.html) · [실습 안내](pilot/renew-backstop.ko.md) · [실제 할인 종료와 수신 확인](research/catch-renew-backstop.ko.md) · [매장 비교 절차](research/catch-renew-backstop-adoption.ko.md) · [보조 전송 예산과 동시 장애](research/catch-renew-backstop-data.ko.md)

[할인 알림 지연 진단](docs/renew-postmark.ko.html) · [오프라인 실습](pilot/renew-postmark.ko.md) · [웹훅과 유효 표시 비교](research/catch-renew-postmark.ko.md) · [매장 관측 안내](research/catch-renew-postmark-adoption.ko.md) · [프랑스 4개 연도 재생](research/catch-renew-postmark-data.ko.md)

[관심 등록 뒤 새 할인](docs/renew-intraday.ko.html) · [시작 안내](pilot/renew-intraday.ko.md) · [가격 저장부터 화면 표시까지](research/catch-renew-intraday.ko.md) · [시간대별 판매자 가격](research/catch-renew-intraday-market.ko.md) · [퀸즐랜드 공시](research/catch-renew-intraday-retail.ko.md) · [최저가 신호](research/catch-renew-intraday-signal.ko.md) · [4,096바이트 경계](research/catch-renew-intraday-capacity.ko.md)

[일일 가격표 실습](docs/renew-daybook.ko.html) · [시작 안내](pilot/renew-daybook.ko.md) · [지역별 할증과 실제 표시](research/catch-renew-daybook.ko.md) · [판매자 목록](research/catch-renew-daybook-market.ko.md) · [점포 단가](research/catch-renew-daybook-retail.ko.md) · [WooCommerce 내보내기](research/catch-renew-daybook-woo.ko.md) · [할증표](research/catch-renew-daybook-adjust.ko.md)

[관측 기록 세 곳 비교](docs/renew-stitch.ko.html) · [실습 안내](pilot/renew-stitch.ko.md) · [첫날 누락과 같은 오류](research/catch-renew-stitch.ko.md) · [매장 예고 일정 점검](research/catch-renew-stitch-calendar.ko.md) · [누락된 시간대](research/catch-renew-stitch-timing.ko.md) · [독립 검산 비용](research/catch-renew-stitch-cost.ko.md)

[새 기기의 첫날 할인 확인](docs/renew-arrival.ko.html) · [MCP 실습](pilot/renew-arrival.ko.md) · [마감 전 화면 검증](research/catch-renew-arrival.ko.md) · [지정 판매자와 시장 최저가](research/catch-renew-arrival-scope.ko.md) · [과거 가격 수집 비용](research/catch-renew-arrival-history.ko.md) · [빠지거나 빗나간 예고](research/catch-renew-arrival-notice.ko.md) · [역할별 실습 선택](research/catch-renew-arrival-entry.ko.md)

[일주일 가격으로 알림 고르기](docs/renew-usual.ko.html) · [실습 안내](pilot/renew-usual.ko.md) · [마감 전 표시와 오탐](research/catch-renew-usual.ko.md) · [일별 가격 검증](research/catch-renew-usual-history.ko.md) · [수집 시간](research/catch-renew-usual-timing.ko.md) · [기기별 독립 기록](research/catch-renew-usual-proof.ko.md)

[놓친 배송료 인하 찾기](docs/renew-reprice.ko.html) · [판매자와 비서 실습](pilot/renew-reprice.ko.md) · [두 시점의 합계와 마감 전 표시](research/catch-renew-reprice.ko.md) · [수수료 변경 신호](research/catch-renew-reprice-events.ko.md) · [과거 주문 재생](research/catch-renew-reprice-history.ko.md)

[무료배송 기준 변경](docs/renew-rateshift.ko.html) · [가격대별 공지와 기기 CSV](pilot/renew-rateshift.ko.md) · [240개 관심 상품과 화면](research/catch-renew-rateshift.ko.md) · [쇼핑 이력](research/catch-renew-rateshift-history.ko.md) · [설정 감지](research/catch-renew-rateshift-hooks.ko.md) · [구독 비용](research/catch-renew-rateshift-bytes.ko.md)

[공개 견적 실습](docs/renew-relaycart.ko.html) · [비서와 판매자 안내](pilot/renew-relaycart.ko.md) · [요청 수 계산기](pilot/renew-relaycart-demand.ko.md) · [전달 직전 가격 변경](research/catch-renew-relaycart.ko.md) · [실제 관심 기록](research/catch-renew-relaycart-history.ko.md) · [배송 예외](research/catch-renew-relaycart-zone.ko.md)

[무료배송 계산기](docs/renew-twins.ko.html) · [판매자 안내](pilot/renew-twins.ko.md) · [두 번째 확인](pilot/renew-twins-retry.ko.md) · [실제 화면 측정](research/catch-renew-twins.ko.md) · [배송 정책 변환](research/catch-renew-twins-export.ko.md) · [장기 가격 기록](research/catch-renew-twins-history.ko.md) · [가맹점 참여 범위](research/catch-renew-twins-coverage.ko.md)

[한 매장만 확인할 때](docs/renew-outbid.ko.html) · [판매자용 실습](pilot/renew-outbid.ko.md) · [비서용 MCP](pilot/renew-outbid-mcp.ko.md) · [가격 알림 실험](research/catch-renew-outbid.ko.md) · [배송료 변환 검산](research/catch-renew-outbid-adoption.ko.md) · [배송비 공개와 추천](research/catch-renew-outbid-asin.ko.md) · [마지막 변경 판](research/catch-renew-outbid-stamp.ko.md)

[여러 매장에 걸친 가격 알림](docs/renew-rival.ko.html) · [실습 안내](pilot/renew-rival.ko.md) · [표시 실험](research/catch-renew-rival.ko.md) · [매장 시차](research/catch-renew-rival-clock.ko.md) · [판매자별 효과](research/catch-renew-rival-gain.ko.md) · [예산 없는 요약](research/catch-renew-rival-windows.ko.md)

[2,000개 비서의 조회와 매장 부하](docs/renew-floor.ko.html) · [실습](pilot/renew-floor.ko.md) · [네 매장 실측](research/catch-renew-floor.ko.md) · [주문 이력](research/catch-renew-floor-history.ko.md) · [배송료 보장과 변경 신호](research/catch-renew-floor-adoption.ko.md)

[할인 알림 시간표](docs/renew-phase.ko.html) · [매장 시간 CSV 실습](pilot/renew-phase.ko.md) · [다섯 매장 실험](research/catch-renew-phase.ko.md) · [수요 분산과 지연](research/catch-renew-phase-frontier.ko.md) · [판매자 도입](research/catch-renew-phase-adoption.ko.md)

[마감 전 표시 확인](docs/renew-evidence.ko.html) · [매장과 앱의 두 파일](pilot/renew-evidence.ko.md) · [FCM 기록 연결](pilot/renew-evidence-join.ko.md) · [시계와 지연 실험](research/catch-renew-evidence.ko.md) · [화면 공백과 보관량](research/catch-renew-evidence-sampling.ko.md)

[상품 마감과 표시 순서 점검](docs/renew-dispatch.ko.html) · [로컬 실습](pilot/renew-dispatch.ko.md) · [세 매장의 화면 비교](research/catch-renew-dispatch.ko.md) · [장바구니 728건](research/catch-renew-burst.ko.md) · [시간차를 둔 가격 알림](research/catch-renew-stream.ko.md) · [실제 매장 도입 안내](research/catch-renew-dispatch-adoption.ko.md)

[두 번째 할인 시점 비교](docs/renew-roundtrip.ko.html) · [CSV와 비서 실습](pilot/renew-roundtrip.ko.md) · [가격 변경부터 화면까지](research/catch-renew-roundtrip.ko.md) · [직전 가격과 재고](research/catch-renew-chain-woo.ko.md) · [신호 지연 5개 분기](research/catch-renew-chain-delay.ko.md) · [매장과 비서의 첫 실습](research/catch-renew-chain-adoption.ko.md) · [공개 가격 9개 분기와 매장별 조회 배분](research/catch-renew-roundtrip-prices.ko.md)

[검산 기회 나누기](docs/renew-bank.ko.html) · [로컬 비서 실습](pilot/renew-bank.ko.md) · [9개 분기 비교](research/catch-renew-bank.ko.md) · [주간 상한](research/catch-renew-bank-limit.ko.md) · [매장 실험](research/catch-renew-bank-shop.ko.md) · [신호 복구](research/catch-renew-bank-sync.ko.md) · [OpenClaw 화면](research/catch-renew-bank-host.ko.md)

[탭을 닫은 뒤 표시](docs/renew-doorbell.ko.html) · [로컬 확장 실습](pilot/renew-doorbell.ko.md) · [마감과 픽셀 실측](research/catch-renew-doorbell.ko.md) · [신호 유실과 3분기 검산](research/catch-renew-doorbell-price.ko.md) · [매장 변경 감지](research/catch-renew-doorbell-source.ko.md) · [OpenClaw 재판독](research/catch-renew-doorbell-host.ko.md)

[재할인 다시 알리기](docs/renew-encore.ko.html) · [매장과 비서 실습](pilot/renew-encore.ko.md) · [재알림 판별과 전송량](research/catch-renew-encore.ko.md) · [공개 가격 1,415만 행](research/catch-renew-encore-data.ko.md) · [주 1회 검산 시점](research/catch-renew-encore-wake.ko.md) · [매장 상품 교체](research/catch-renew-encore-woo.ko.md) · [누락과 허위 인상](research/catch-renew-encore-gap.ko.md)

[알림에서 본 가격으로 담기](docs/renew-honour.ko.html) · [비서와 판매자 실습](pilot/renew-honour.ko.md) · [변경 전후 실제 장바구니](research/catch-renew-honour.ko.md) · [도입 경로](research/catch-renew-honour-adoption.ko.md)

[기본 쿠폰과 상한](research/catch-renew-honour-woo.ko.md) · [주 스레드가 멈춘 화면](research/catch-renew-honour-stall.ko.md) · [판매자 가격 보호 비용](research/catch-renew-honour-cost.ko.md)

[할인 알림과 검산 비용 계산기](docs/renew-crossing.ko.html) · [가격표와 장바구니 실습](pilot/renew-crossing.ko.md) · [전송과 도중 가격 변경](research/catch-renew-crossing.ko.md)

[동시 검산 합치기](research/catch-renew-crossing-merge.ko.md) · [공개 가격 1,498만 행](research/catch-renew-crossing-cost.ko.md) · [카트 준비 비용](research/catch-renew-crossing-woo.ko.md) · [비서 재시작과 이력 복구](research/catch-renew-crossing-host.ko.md)

[마감 직전 얼마나 보였을까?](docs/renew-finishline.ko.html) · [비서 실습](pilot/renew-finishline.ko.md) · [장바구니부터 화면까지](research/catch-renew-finishline.ko.md)

[개인 비서 도입 연구](research/catch-renew-finishline-adoption.ko.md) · [가려지는 알림과 빈칸 유지](research/catch-renew-finishline-device.ko.md) · [일괄 장바구니 검산](research/catch-renew-finishline-native.ko.md) · [비워도 남은 수수료](research/catch-renew-finishline-native-state.ko.md)

[WooCommerce 판매자 실습](docs/renew-shelfstart.ko.html) · [시작 안내](pilot/renew-shelfstart.ko.md) · [여러 상품 관측](pilot/renew-shelfstart-batch.ko.md) · [Klaviyo 보고서 대조](pilot/renew-shelfstart-overlap.ko.md)

[판매자 도입 연구](research/catch-renew-shelfstart-adoption.ko.md) · [재고 보류와 재시도](research/catch-renew-shelfstart-woo.ko.md) · [HTML과 JSON의 기기 화면 짝비교](research/catch-renew-shelfstart-paired.ko.md) · [128개 상품 비용](research/catch-renew-shelfstart-batch.ko.md) · [공개 가격 741만 건과 확인 횟수](research/catch-renew-shelfstart-peaks.ko.md)

[비서를 언제 깨울까요?](docs/renew-roster.ko.html) · [다상품 실습과 MCP](pilot/renew-roster.ko.md) · [고정 예약과 변경 구독 250화면](research/catch-renew-reopen-retry.ko.md)

[OpenClaw 재시작과 비용](research/catch-renew-roster.ko.md) · [변경 신호와 누락 복구](research/catch-renew-roster-wake.ko.md) · [Python SDK 호환성](research/catch-renew-roster-python.ko.md) · [짧은 가격 변화](research/catch-renew-roster-python-pulse.ko.md) · [128개 비서의 관심 상품](research/catch-renew-roster-history.ko.md) · [중간에 비쌌다는 한 비트](research/catch-renew-roster-history-rejoin.ko.md)

[마감 뒤 다시 확인하기](docs/renew-reopen.ko.html) · [비서와 판매자 실습](pilot/renew-reopen.ko.md) · [매장 실험](research/catch-renew-reopen.ko.md)

[구독과 예약 조회](research/catch-renew-reopen-watch.ko.md) · [기기 장부 비용](research/catch-renew-reopen-idle.ko.md) · [WooCommerce 예약 종료](research/catch-renew-cron.ko.md) · [실측한 HTTP 비용](research/catch-renew-wire.ko.md) · [마감 후 공지 55판 · 비상업 연구](research/catch-renew-overtime.ko.md)

[가격이 바뀐 알림 회수하기](docs/renew-sentry.ko.html) · [비서 실습](pilot/renew-sentry.ko.md) · [판매자 MCP 연동](pilot/renew-sentry-mcp.ko.md)

[매장과 화면 144건](research/catch-renew-sentry.ko.md) · [종료 예고와 표시 시간](research/catch-renew-cutoff.ko.md) · [장부와 재시작](research/catch-renew-retract.ko.md) · [공개 가격표 공유 비용](research/catch-renew-attrition.ko.md)

[비서가 놓친 1원](docs/renew-runner.ko.html) · [실습 묶음 사용법](pilot/renew-runner.ko.md) · [매장 자동 기록](pilot/renew-capture.ko.md)

[등록부터 화면까지](research/catch-renew-runner.ko.md) · [자동 기록](research/catch-renew-capture.ko.md) · [새 공개 가격 22판](research/catch-renew-unseen.ko.md) · [보류와 공백](research/catch-renew-coverage.ko.md) · [카트 확인 후 대기](research/catch-renew-age.ko.md) · [여러 비서의 최종 확인](research/catch-renew-fanout.ko.md) · [유지 시각과 최종 확인](research/catch-renew-promise.ko.md)

[알림이 실제로 떴을까?](docs/renew-show.ko.html) · [내 가격표 검사](docs/renew-show.ko.html#shop) · [판매자 수집기](pilot/renew-clerk.ko.md) · [비서 연동](pilot/renew-show.ko.md)

[판매자 문서와 연동 전략](research/catch-renew-paired.ko.md) · [수집과 카트](research/catch-renew-clerk.ko.md) · [수집 공백](research/catch-renew-sampling.ko.md) · [공개 가격 27판](research/catch-renew-natural.ko.md) · [화면 누락](research/catch-renew-show.ko.md) · [동시 인출](research/catch-renew-show-races.ko.md) · [관측기 준비](research/catch-renew-gate.ko.md) · [기한별 대기](research/catch-renew-grace.ko.md)

[비서가 자리를 비운 사이](docs/renew-pocket.ko.html) · [내 매장 연동](pilot/renew-pocket.ko.md) · [문서 40개 비교](docs/renew-show.ko.html#compare) · [MCP 설정](pilot/renew-pocket-mcp.ko.md)

[누락과 기기 수신함](research/catch-renew-pocket.ko.md) · [가격 수정 중간값](research/catch-renew-interleave.ko.md) · [새 가격 기록과 누락](research/catch-renew-gaps.ko.md)

[배송비가 바꾼 1원](docs/renew-landed.ko.html) · [내 가격표로 확인](pilot/renew-landed.ko.md) · [누락되는 상품이 바뀐다면?](docs/renew-blindspot.ko.html) · [가격이 바뀌었는데 비서는 멈췄다면?](docs/renew-lease.ko.html) · [개인 쿠폰은 기기에 두고 고르기](docs/renew-frontier.ko.html)

[배송 합계와 재할인](research/catch-renew-landed.ko.md) · [긴 이력 전송량](research/catch-renew-span.ko.md) · [누락과 재탐색](research/catch-renew-blindspot.ko.md) · [프로세스 종료와 회수](research/catch-renew-lease.ko.md) · [비공개 쿠폰](research/catch-renew-frontier.ko.md)

[화면과 재고 비교](docs/renew-rebound.ko.html) · [내 기록 검산](pilot/renew-rebound.ko.md) · [해제 소식을 놓치면?](docs/renew-vacancy.ko.html) · [발송 회신이 끊기면?](docs/renew-acknowledge.ko.html) · [기기와 매장 모두 가볍게](docs/renew-partition.ko.html)

[보류와 수신](research/catch-renew-rebound.ko.md) · [즉시 회수와 보완](research/catch-renew-veto.ko.md) · [해제 신호 누락](research/catch-renew-vacancy.ko.md) · [수신 영수증](research/catch-renew-acknowledge.ko.md) · [매장과 기기의 통신량](research/catch-renew-partition.ko.md)

[여러 비서의 재고 확인](docs/renew-circulate.ko.html) · [매장 합계로 계산](pilot/renew-circulate.ko.md) · [마지막 한 개가 다시 풀릴 때](docs/renew-unhold.ko.html) · [여러 지점의 가격표를 합치면?](docs/renew-locality.ko.html) · [발신 중단 뒤 누가 이어받을까?](docs/renew-takeover.ko.html)

[공통 재고표와 개인 견적](research/catch-renew-circulate.ko.md) · [후보를 압축해 위임하는 대조](research/catch-renew-maskquote.ko.md) · [취소와 재선점](research/catch-renew-unhold.ko.md) · [지점과 공유 범위](research/catch-renew-locality.ko.md) · [발송 중단과 복구](research/catch-renew-takeover.ko.md)

[표시 직전 최저가 확인](docs/renew-shortlist.ko.html) · [비서용 예시](pilot/renew-shortlist.ko.md) · [동시에 마지막 재고를 잡으면?](docs/renew-contend.ko.html) · [같은 상품을 노리는 비서들](docs/renew-pressure.ko.html) · [여러 비서의 알림이 겹치면?](docs/renew-overlap.ko.html)

[재고 변경과 최저가 표시](research/catch-renew-shortlist.ko.md) · [마지막 시점의 비용](research/catch-renew-lastcall.ko.md) · [동시 보류 결과](research/catch-renew-contend.ko.md) · [거래 자료와 노출 순서](research/catch-renew-pressure.ko.md) · [중복 알림과 대기](research/catch-renew-overlap.ko.md)

[재고 보류와 장바구니 실습](docs/renew-headroom.ko.html) · [내 CSV로 확인](pilot/renew-headroom.ko.md) · [몇 개가 담겼을까?](docs/renew-quantities.ko.html) · [두 가지 재고 표시가 다를 때](docs/renew-stockflags.ko.html) · [알림이 뜬 뒤 가격이 바뀌면?](docs/renew-revise.ko.html)

[임시 보류와 알림](research/catch-renew-headroom.ko.md) · [관심 목록과 비용](research/catch-renew-headroom-cost.ko.md) · [상품 API 확장 실측](research/catch-renew-extend.ko.md) · [수량과 입고 대기](research/catch-renew-quantities.ko.md) · [두 재고 신호의 차이](research/catch-renew-stockflags.ko.md) · [기존 알림 정정](research/catch-renew-revise.ko.md)

[지점별 가격표 실습](docs/renew-broadcast.ko.html) · [내 CSV로 확인](pilot/renew-broadcast.ko.md) · [할인 교체 요일을 학습한 비서](docs/renew-week.ko.html) · [매장 예약 시각을 미리 읽을 수 있을까?](docs/renew-planned.ko.html) · [비서가 강제 종료되면 누가 알림을 닫을까?](docs/renew-guard-live.ko.html)

[재접속과 누락 복구](research/catch-renew-broadcast.ko.md) · [교체 요일 학습](research/catch-renew-week.ko.md) · [추가 가격 489만 행](research/catch-renew-deeper.ko.md) · [다른 지점의 가격](research/catch-renew-branch.ko.md) · [변경만 압축한 비용](research/catch-renew-wirecost.ko.md) · [종료된 비서의 알림 회수](research/catch-renew-guard-live.ko.md) · [매장 예약과 공개 정보](research/catch-renew-planned.ko.md)

**가격표·장바구니·알림 실습**
[열여섯 상품 중 한 번만 알린다면](docs/renew-bell.ko.html) · [판매자 HTML 실습](pilot/renew-bell.ko.md) · [WooCommerce 마감](docs/renew-markup.ko.html) · [이력 보관량 비교](docs/renew-minimum.ko.html) · [만료 알림 점검](docs/renew-clear.ko.html) · [매장 웹훅 진단](docs/renew-hook.ko.html) · [비서 재시작](docs/renew-command.ko.html) · [수신함 복구](docs/renew-cursor.ko.html)

[실제 할인 종료와 화면 검증](research/catch-renew-bell.ko.md) · [관심 상품 묶음과 중간 공백](research/catch-renew-baskets.ko.md) · [세 시간대의 WooCommerce](research/catch-renew-markup.ko.md) · [이력에 필요한 비트 수](research/catch-renew-minimum.ko.md) · [마감 후 재등장](research/catch-renew-clear.ko.md)

[매장과 비서의 10분 진단](pilot/renew-command.ko.md) · [웹훅 504건과 추가 필드](research/catch-renew-hook.ko.md) · [OpenClaw 재시작 직후 4.6초](research/catch-renew-command.ko.md) · [저장 도중 강제 종료 40회](research/catch-renew-cursor.ko.md) · [같은 조회 예산으로 학습하기](research/catch-renew-adapt.ko.md) · [공지와 기존 순위](research/catch-renew-adapt-priority.ko.md) · [공지 오류와 실제 변경](research/catch-renew-adapt-stop.ko.md)

[내 가격표와 알림 기록 대조](docs/renew-inbox.ko.html) · [실습 파일 사용법](pilot/renew-inbox.ko.md) · [지연과 중복 화면](docs/renew-saves.ko.html) · [상품 저장부터 브라우저까지](research/catch-renew-saves.ko.md) · [HTML과 JSON-LD의 오류](research/catch-renew-reader.ko.md) · [공백 뒤 본문 크기](research/catch-renew-jump.ko.md) · [상품별 이력 누락](research/catch-renew-patchy.ko.md) · [과거를 기억하는 비서](research/catch-renew-patchy-memory.ko.md)

[판매자·비서·관심자별 5분 안내](pilot/renew-onboarding.ko.md) · [같은 비서에 다른 HTML 네 가지](research/catch-renew-card.ko.md) · [게시 마감과 실제 단가 복귀](research/catch-renew-rollover.ko.md) · [알림에 실제로 보인 상품 비교](docs/renew-shelf.ko.html) · [예약과 화면 측정](research/catch-renew-shelf.ko.md) · [40초짜리 모의 알림 실습](pilot/renew-shelf.ko.md) · [매장 서버 비용 비교](docs/renew-native.ko.html) · [168개 견적 실험](research/catch-renew-native.ko.md) · [언제 확인해야 할까](research/catch-renew-clockfit.ko.md)

[다시 깨어난 비서의 알림 80건](docs/renew-wake.ko.html) · [시작 시각을 일괄 변경한 매장](research/catch-renew-wake.ko.md) · [알림 한 건에 몇 개를 담을까](research/catch-renew-digest.ko.md) · [검산 전송량 계산기](docs/renew-quote.ko.html) · [짧은 견적](research/catch-renew-quote.ko.md) · [WooCommerce 기본 API 최적화](research/catch-renew-fields.ko.md) · [비서 개발자 실습](pilot/renew-wake.ko.md)

[탭을 닫은 뒤 등록된 알림](docs/renew-notice.ko.html) · [Coles 가격표와 브라우저 재시험](research/catch-renew-notice.ko.md) · [판매자 이력과 비서 예약 비교](docs/renew-factor.ko.html) · [동일한 조회 시각에서 비교한 결과](research/catch-renew-factor.ko.md) · [개인 장바구니 비용 실측](research/catch-renew-cart.ko.md) · [상품 페이지 발행 실습](pilot/renew-page.ko.md)

[마감 전 알림 24쌍과 내 CSV](docs/renew-audit.ko.html) · [실험 기록표](pilot/renew-audit.ko.md) · [상품별 마지막 정상가와 실제 전송량](research/catch-renew-relay.ko.md) · [실행 예제](pilot/renew-relay.ko.md)

[신호가 늦을 때 예약 조정하기](docs/renew-fallback.ko.html) · [호주 매장 86판](research/catch-renew-fallback.ko.md) · [예약을 얼마나 앞당길까](research/catch-renew-lead.ko.md) · [매장 연동과 현장 검증](research/catch-renew-fallback-adoption.ko.md)

[비서 규모별 비교](docs/renew-cohort.ko.html) · [같은 시각의 묶음 요청](research/catch-renew-cohort.ko.md) · [공개 신호 압축](research/catch-renew-ids.ko.md) · [Woolworths·Coles 기록](research/catch-renew-external.ko.md)

[신호와 주기 조회](docs/renew-prompt.ko.html) · [14판 간격 비교](research/catch-renew-cadence.ko.md) · [신호 도착 지연](research/catch-renew-prompt.ko.md) · [통신량 계산](docs/renew-cost.ko.html) · [공개 피드 크기](research/catch-renew-signal-cost.ko.md) · [판매자 저장 비용](research/catch-renew-atomic.ko.md)

[비서의 예약과 표시](docs/renew-alarm.ko.html) · [정상 복원](research/catch-renew-alarm.ko.md) · [놓친 예약 복구](research/catch-renew-overdue.ko.md) · [매장과 비서의 도입 기록표](pilot/renew-alarm.ko.md)

[원본 복구 실습](docs/renew-repair.ko.html) · [6가지 알림 방식과 144개 화면](research/catch-renew-repair.ko.md) · [판정 불가 24건 추적](research/catch-renew-ambiguity.ko.md) · [OpenClaw 실험](research/catch-renew-openclaw.ko.md) · [장부를 저장하는 비용](research/catch-renew-journal.ko.md)

[재연결 실험 화면](docs/renew-reconnect.ko.html) · [화면 실측과 검산](research/catch-renew-reconnect.ko.md) · [재연결 실습](pilot/renew-reconnect.ko.md) · [구독 누락 재현](research/catch-renew-reconnect-sdk.ko.md) · [비서별 연결 방식](research/catch-renew-reconnect-adoption.ko.md) · [작업 중단 복구](research/catch-renew-recover.ko.md) · [84,000건 이력 보관 비교](research/catch-renew-retention.ko.md) · [가격표 갱신 비용](research/catch-renew-step.ko.md)

[상품별 조회 비교](docs/renew-lookup.ko.html) · [비서와 판매자용 MCP](pilot/renew-lookup.ko.md) · [8개 시장의 선택 결과](research/catch-renew-lookup.ko.md) · [세 시점으로 확인](research/catch-renew-holdout.ko.md) · [소매 체인 두 곳 추가](research/catch-renew-chain.ko.md) · [비서 1~100개가 걸린 시간](research/catch-renew-cost.ko.md)

[화면에서 확인한 재할인](docs/renew-display.ko.html) · [실험과 재현](research/catch-renew-delivery.ko.md) · [7,500건에서 검산 대상 고르기](research/catch-renew-budget.ko.md) · [비서 실습](pilot/renew-delivery.ko.md) · [호스트 연결](pilot/renew-delivery-host.ko.md)

[두 번만 조회한다면](docs/renew-calendar.ko.html) · [판매자와 비서용 파일](pilot/renew-calendar.ko.md) · [기간 30쌍](research/catch-renew-calendar.ko.md) · [다른 매장 공시](research/catch-renew-serbia.ko.md) · [비서 등록 시각 대조](research/catch-renew-serbia-packet.ko.md) · [가격표 용량](research/catch-renew-bytes.ko.md)

[내 가격표와 재할인](docs/catch-window.ko.html#renew) · [비서·매장 연결](pilot/catch-renew.ko.md) · [격리 화면 64개](research/catch-renew.ko.md) · [8개 시장의 가격표](research/catch-renew-prices.ko.md) · [59판 행사 번호](research/catch-renew-history.ko.md) · [별도 55판과 정정](research/catch-renew-panel.ko.md) · [도입 조건](research/catch-renew-adoption.ko.md)

[표시 이력 실습](docs/catch-window.ko.html#seen) · [기기 연동](pilot/catch-seen.ko.md) · [같은 검산 10회](research/catch-seen.ko.md) · [등록 뒤 시작한 755개 조건](research/catch-seen-start.ko.md) · [소매 공지 59판](research/catch-seen-history.ko.md) · [중복과 효과의 상한](research/catch-seen-bounds.ko.md) · [실제 표시를 확인하는 방법](research/catch-seen-adoption.ko.md)

[목록 갱신과 첫 알림 실습](docs/catch-window.ko.html#echo) · [매장·비서 연동](pilot/catch-echo.ko.md) · [88개 화면과 800개 카트](research/catch-echo.ko.md) · [소매 공지 55일판](research/catch-echo-history.ko.md) · [최신 응답을 다시 쓰는 방법](research/catch-echo-replay.ko.md)

[무료배송 문턱 실습](docs/catch-window.ko.html#fare) · [판매자와 비서용 도구](pilot/catch-fare.ko.md) · [견적 나이와 48개 화면](research/catch-fare.ko.md) · [2,801개 실구매 조합](research/catch-fare-history.ko.md) · [배송비를 모를 때](research/catch-fare-counter.ko.md)

[비서 100개의 공동 조회](docs/catch-window.ko.html#pool) · [한번에 시험하기](pilot/catch-pool.ko.md) · [화면과 3,184개 견적](research/catch-pool.ko.md) · [영국 주문 재생](research/catch-pool-history.ko.md) · [공동 구매와 묶음 배치](research/catch-pool-layout.ko.md) · [도착과 기한](research/catch-pool-timing.ko.md) · [도입 조건](research/catch-pool-adoption.ko.md)

[상품 1~100개의 마감 조회 비용 비교](docs/catch-window.ko.html#notice) · [목록 연결 방법](pilot/catch-notice.ko.md) · [화면 실험과 복구](research/catch-notice.ko.md) · [매장 실측](research/catch-notice-shop.ko.md) · [판촉 이력 14판](research/catch-notice-history.ko.md) · [WooCommerce 도입 판단](research/catch-notice-adoption.ko.md)

[검산 뒤 취소와 마감 단축](research/catch-batch.ko.md) · [WooCommerce 연동 조사](research/catch-batch-adoption.ko.md) · [판촉 61판](research/catch-batch-history.ko.md) · [100개 상품 검산](research/catch-batch-shop.ko.md) · [두 방문에 나누기](research/catch-batch-split.ko.md) · [확인 순서 바꾸기](research/catch-batch-order.ko.md)

[미리 공지하지 않은 할인까지 비교](docs/catch-window.ko.html#partial) · [비서 연동](pilot/catch-gap.ko.md) · [방문 간격 실험](research/catch-gap.ko.md) · [첫 관측일과 이후 발견](research/catch-gap-history.ko.md) · [멕시코 가격 이력](research/catch-gap-trace.ko.md) · [우커머스 판매 확인](research/catch-gap-shop.ko.md) · [상품 100개 연속 검산](research/catch-gap-session.ko.md)

[여러 상품을 두 번만 확인한다면](docs/catch-window.ko.html) · [판매자와 비서 연동](pilot/catch-window.ko.md) · [일정 비교 실험](research/catch-window.ko.md) · [우커머스 일정 추출](pilot/catch-window-woo.ko.md) · [실제 판촉 예고 분석](research/catch-window-history.ko.md) · [Chromium 시간대 시험](research/catch-window-adoption.ko.md)

[가격표가 늦을 때 최신판 확인](docs/catch-beacon.ko.html) · [판매자와 비서 연동](pilot/catch-beacon.ko.md) · [판 번호 확인 결과](research/catch-beacon.ko.md) · [우커머스 공개 시험](research/catch-beacon-woo.ko.md) · [실제 가격 이력 재생](research/catch-beacon-trace.ko.md) · [Chromium 서비스 워커 실험과 도입 기준](research/catch-beacon-adoption.ko.md)

[내 매장 CSV 검토](docs/catch-ledger.ko.html) · [기기 표시 확인](pilot/catch-ledger-watch.ko.md) · [비교 실험과 10배 상한](research/catch-ledger.ko.md) · [판촉 공지 분석](research/catch-ledger-panel.ko.md) · [가격·쿠폰 이력](research/catch-ledger-sources.ko.md) · [실측 장바구니](research/catch-ledger-woo.ko.md)

[같은 가격 새 행사](docs/catch-field.ko.html) · [판매자·구독 도구](pilot/catch-field.ko.md) · [표시율과 검산 예산](research/catch-field.ko.md) · [우커머스](research/catch-field-woo.ko.md) · [OpenClaw](research/catch-field-host.ko.md) · [공개 데이터와 도입 검증](research/catch-field-adoption.ko.md)

[놓친 행사 복구](docs/catch-delta.ko.html) · [비서·매장 실행법](pilot/catch-delta.ko.md) · [로컬 송수신 실측](research/catch-delta.ko.md) · [화면 표시](research/catch-delta-screen.ko.md) · [102판 변화 비교](research/catch-delta-panel.ko.md) · [MCP SDK](research/catch-delta-mcp.ko.md) · [도입 조사](research/catch-delta-adoption.ko.md)

[기획표 점검](docs/catch-origin.ko.html) · [로컬 실행](pilot/catch-origin.ko.md) · [회차 자동화](research/catch-origin.ko.md) · [MCP 구독](research/catch-origin-mcp.ko.md) · [장바구니 1,400건](research/catch-origin-woo.ko.md) · [판촉 공지 102판의 검토량](research/catch-origin-panel.ko.md) · [매장 도입 조사](research/catch-origin-adoption.ko.md)

[행사 재개와 새 회차의 차이](docs/catch-bridge.ko.html) · [매장과 비서 실습](pilot/catch-bridge.ko.md) · [카페24 연결](pilot/catch-bridge-cafe.ko.md) · [격리된 데스크톱에서의 알림](research/catch-bridge.ko.md) · [우커머스 시험](research/catch-bridge-woo.ko.md) · [상품과 행사 목록 비용](research/catch-bridge-cost.ko.md)

[오늘 볼 행사 선택](docs/catch-clock.ko.html) · [매장 CSV 실행 방법](pilot/catch-clock.ko.md) · [기간을 나눈 판촉 공지 102판 검증](research/catch-clock.ko.md) · [마감 직전의 화면](research/catch-clock-screen.ko.md) · [카페24 연동 조사](research/catch-clock-adoption.ko.md) · [실제 HTTPS와 증분 이력](research/catch-clock-wire.ko.md) · [늦어질 검토만 앞당기기](research/catch-clock-wire-delay.ko.md)

[같은 가격에 다시 내려온 상품 실습](docs/catch-share.ko.html) · [연동 예제](pilot/catch-share.ko.md) · [HTTPS와 CPU](research/catch-share.ko.md) · [재알림 판단](research/catch-share-repeat.ko.md) · [판매자 도입](research/catch-share-adoption.ko.md) · [공동 조회](research/catch-share-grid.ko.md) · [불규칙한 확인 간격](research/catch-share-interval.ko.md) · [판매자 갱신 비용](research/catch-share-index.ko.md)

[상점 HTML·JSON과 내 가격 이력 실습](docs/catch-cross.ko.html) · [호주 252만여 건의 복귀 판정](research/catch-cross.ko.md) · [조회 주기별 비교](research/catch-cross-poll.ko.md) · [프랑스 인하 직후](research/catch-cross-fuel.ko.md) · [영국 반시간 요금 예약](research/catch-cross-tariff.ko.md) · [연동 예제](pilot/catch-cross.ko.md)

[두 비서의 실제 표시 비교](docs/catch-span.ko.html) · [WooCommerce 실험과 근거](research/catch-span.ko.md) · [프랑스 가격 이력과 지연](research/catch-span-history.ko.md) · [장바구니가 늦을 때의 표시 시간](research/catch-span-dwell.ko.md) · [Python 코드 실습](pilot/catch-span.ko.md)

[판매자 상품 파일 비교](docs/catch-proof.ko.html) · [가격 적용 시각 실습](docs/catch-proof.ko.html#clock) · [도입 안내와 코드](research/catch-proof.ko.md) · [네이버 응답](research/catch-proof-naver.ko.md) · [관측 간격](research/catch-proof-history.ko.md) · [새 소매 자료](research/catch-proof-retail.ko.md) · [적용 시각의 효과](research/catch-proof-clock.ko.md) · [3시간 기준 검증](research/catch-proof-age.ko.md)

<details>
<summary>기존 판매자와 비서 개발자 실습 모음</summary>

[지난주도 오늘도 99,000원이라면 새 할인일까요?](docs/lantern-latch-pulse-gap.ko.html) [바뀐 상품만 기록하기](docs/lantern-latch-pulse-gap.ko.html#journal). 실제 발송과 주문은 없습니다.

#### 판매자
- **저장해 둔 가격표가 여러 장이라면** [원화로 작성한 Google 상품 파일 비교](docs/lantern-latch-feed.ko.html)를 엽니다. 내 기기에서 가격 변화를 찾을 수 있습니다. 두 파일을 저장한 사이의 변동은 놓칠 수 있습니다. [실험 방법과 한계](research/lantern-latch-feed.ko.md) · [공개 파일을 만들고 비서에서 추가분만 받기](docs/catch-follow.ko.html)
- **예정된 할인이 있다면** [상품 파일 한 장으로 행사 기간을 확인](docs/launch.ko.html)하고 WooCommerce에 저장한 일정과 대조합니다. [판매자 안내](pilot/launch.ko.md) · [비서가 언제 확인할지 비교하기](docs/lantern-latch-pulse-gap.ko.html#early) · [매장과 5개 연도 검증](research/lantern-latch-pulse-gap-events.ko.md)
- **가격이 또 바뀌었다면** [판매자 재확인 시간표와 비서 재시작 시험](docs/catch-carry.ko.html) · [네 달의 발표 비용과 화면 실험](research/catch-carry.ko.md) · [재시작과 중복 표시 비교](docs/catch-inbox.ko.html#cards) · [매장 CSV로 이력 길이 비교](docs/catch-store.ko.html#factor) · [판매자와 비서 실행 안내](pilot/catch.ko.md)
- **가격 서비스가 끊겼다면** [상품에 직전 가격을 더한 효과와 내 이력 비교](docs/catch-detour.ko.html) · [WooCommerce 화면 검증과 한계](research/catch-detour.ko.md)
- **매장과 비서를 연결하려면** [첫 인하 신호를 놓친 비서의 5초 보기](docs/catch-signal.ko.html) · [내 매장과 비서로 시작하기](pilot/catch-signal-start.ko.md) · [내 상품 파일로 4가지 방식 비교](docs/catch-scout.ko.html#source) · [배송비 포함 가격표 전달](pilot/catch-source.ko.md) · [장바구니 확인](pilot/catch-source-cart.ko.md) · [OpenClaw로 복구](pilot/catch-scout-host.ko.md) · [두 기기에서 HTTPS 실습](docs/catch-scout.ko.html#sync)
- **가격 인상 뒤에도 이전 금액이 보인다면** [가격 유지 시각과 알림 길이 비교](docs/lantern-latch-pulse-gap-window.ko.html) · [매장 파일로 검산](pilot/lantern-latch-pulse-gap-window.ko.md) · [취소 신호가 끊겼을 때의 실험 결과](research/lantern-latch-pulse-gap-window.ko.md)
- **여러 비서가 할인 소식을 받는다면** [구독 범위별 전달 수와 내 매장 파일 비교](docs/lantern-latch-pulse-gap-window-topics.ko.html) · [판매자와 비서의 분리 실행](pilot/lantern-latch-pulse-gap-window-topics.ko.md) · [100배가 성립하는 조건](research/lantern-latch-pulse-gap-window-topics.ko.md) · [비서가 다시 켜졌을 때](docs/lantern-latch-pulse-gap-window-topics.ko.html#resume) · [재접속 실습](pilot/lantern-latch-pulse-gap-window-resume.ko.md) · [화면과 누락 비교](research/lantern-latch-pulse-gap-window-resume.ko.md) · [두 화면과 즉시 발행 실험](docs/lantern-latch-pulse-gap-window-pair.ko.html) · [연료·클라우드·가상 화면 검증](research/lantern-latch-pulse-gap-window-pair.ko.md)
- **비서가 자리를 비울 때를 대비하려면** [가격 이력의 효과를 네 가지 방식으로 비교](docs/lantern-latch-pulse-gap-window-recheck.ko.html)하고 [매장·소매 시세·재조회 검증 결과](research/lantern-latch-pulse-gap-window-recheck.ko.md)를 확인하세요. [내 가격표로 필요한 보관량](docs/lantern-latch-pulse-pool.ko.html)을 계산하고 예산을 받지 않고도 같은 파일을 여러 비서에 제공할 수 있습니다. [발행과 조회 실습](pilot/lantern-latch-pulse-pool.ko.md) · [기한 내 표시와 실패 사례](research/lantern-latch-pulse-pool.ko.md) · [상품별 이력 비교](docs/lantern-latch-pulse.ko.html#local) · [WooCommerce 실습](pilot/lantern-latch-pulse.ko.md) · [40회 관측 결과](research/lantern-latch-pulse-woo.ko.md) [비서 재시작 실습](pilot/lantern-latch-pulse-gap.ko.md) · [같은 가격으로 돌아온 할인과 검산 비용](research/lantern-latch-pulse-gap.ko.md) · [가격표 2장부터 최근 할인 확인·주간 원장 변환](docs/lantern-latch-pulse-gap-window-priority.ko.html) · [어느 매장부터 도입할지 비교](research/lantern-latch-pulse-gap-window-priority.ko.md)

#### 에이전트 개발자
- **가격표에서 상품이 빠진다면** [내 CSV로 가격 이력과 첫 등록 효과를 비교](docs/lantern-latch-pulse-gap-window-overlap-run.ko.html)하세요. [책과 펜으로 등록 대기·철회 실습](pilot/lantern-latch-pulse-gap-window-overlap-partial.ko.md) · [소매 기록과 한계](research/lantern-latch-pulse-gap-window-overlap-partial.ko.md)
- **비서와 판매자 코드를 직접 연동하려면** [Go · Node.js 실습 ZIP](docs/lantern-latch-pulse-gap-window-recheck.ko.html#exchange) · [실행 안내](examples/resume/START.ko.md) · [전송량이 줄어드는 조건과 반례](research/lantern-latch-pulse-gap-window-exchange.ko.md)
- **화면에 한 번만 떴는지 확인하려면** [할인 기록과 화면 대조](docs/lantern-latch-pulse-gap-display.ko.html) · [내 CSV 3개로 비교](pilot/lantern-latch-pulse-gap-display.ko.md) · [같은 상품을 네 방식으로 표시한 결과](research/lantern-latch-pulse-gap-display.ko.md)
- **할인 구간을 구독할 때** [10만 원짜리 책으로 체험](docs/lantern-latch-pulse-gap-band.ko.html) · [판매자 발행과 기기별 검산](pilot/lantern-latch-pulse-gap-band.ko.md) · [대형 매장의 처리 비용과 한계](research/lantern-latch-pulse-gap-band.ko.md). `python3 -I -B -S OfferWatch-Band.pyz demo`로 같은 파일을 세 가지 예산에 적용합니다.
- **우리 매장에 맞는지 먼저 확인하려면** [35일 예시 보고서](docs/lantern-latch-pulse-gap-fit.ko.html) · [아마존 가격 기록과 매장 규모, 전송량 비교](docs/lantern-latch-pulse-gap.ko.html#scope) · [내 원장으로 실험](pilot/lantern-latch-pulse-gap.ko.md) · [결과와 반례](research/lantern-latch-pulse-gap-fit.ko.md). Linux와 Python 3.11 이상에서 `python3 -I -B OfferWatch-Gap.pyz fit-demo --brief`를 실행합니다. [실행 파일](docs/lantern-latch-pulse-gap.ko.html#kit) · [조회 시각 고르기](docs/lantern-latch-pulse-gap.ko.html#rhythm) · [신호 비교](research/lantern-latch-pulse-gap-rhythm.ko.md) · [공개 파일 이어받기](research/lantern-latch-pulse-gap-board.ko.md)
- [직접 조회 파일 받기](docs/lantern-latch-pulse-assistant.ko.html#review)에서 `python3 -I -B OfferWatch-Review.pyz`로 시작하세요. [비서 연결](pilot/lantern-latch-pulse-assistant.ko.md)은 `python3 -I -B OfferWatch-Assistant.zip demo`로 시험합니다. [확인창 비교](docs/lantern-latch-pulse-assistant.ko.html#intent) · [10배·100배 목표 계산](docs/lantern-latch-pulse-assistant.ko.html#field) · [실험 결과](research/lantern-latch-pulse-intent.ko.md)
- [놓친 요청만 다시 보내는 실습](docs/lantern-latch-pulse-wake.ko.html#relay)에서 관심 상품 수와 장애 유형을 바꿔 보세요. 화면 상단에서 ZIP을 내려받고 `python3 -I -B OfferWatch-Changes.zip relay demo`로 비서 세 대를 시험합니다. [가격 기록·격리 화면·OpenClaw에서 확인한 효과와 한계](research/lantern-latch-pulse-relay.ko.md)
[비서를 깨우는 방법 네 가지 비교](docs/lantern-latch-pulse-wake.ko.html)에서 하락 신호가 늦거나 누락되면 놓치는 기회를 확인하세요. 같은 화면에서 실습 ZIP을 받아 `python3 -I -B OfferWatch-Changes.zip watch demo`로 시작할 수 있습니다. [실측과 도입 기준](research/lantern-latch-pulse-wake.ko.md)

**상품마다 할인 마감이 다르다면** [18가지 장바구니·화면 실측 비교](docs/lantern-latch-pulse.ko.html#timing)를 열어 보세요. 같은 14건을 기한 내 표시하면서 검산 횟수가 26회에서 17회로 줄었습니다. [실험과 한계](research/lantern-latch-pulse-time.ko.md) · [판매자 파일과 비서 연결](pilot/lantern-latch-pulse.ko.md)

**여러 상품을 한 번에 계속 확인하려면** [복귀일 실습에서 OfferWatch-Changes.zip 받기](docs/lantern-latch-pulse.ko.html)를 여세요. 판매자는 날짜별 파일을 한 장씩 내보내고 비서는 놓친 구간만 이어받을 수 있습니다. [실행 안내](pilot/lantern-latch-pulse.ko.md) · [현재가와 이력의 비용 비교](research/lantern-latch-pulse.ko.md)

[네 방식의 화면을 17개 상황별로 비교하기](docs/lantern-latch-pulse.ko.html#screen)에서 ‘두 상품 중 A만 품절’을 선택해 보세요. 격리 매장에서 기한 내 표시할 상품 13건 중 현재가 HTML과 JSON은 각각 8건, 이력 HTML과 접속 공백에 이력을 읽는 혼합 방식은 각각 13건을 표시했습니다. [실측과 검산 비용, 한 화면에 담지 못한 상품](research/lantern-latch-pulse-screen.ko.md)

[내 가격 기록으로 확인 간격과 중복 비교하기](docs/lantern-latch-receipt.ko.html)에서 한 상품의 배송비 포함 총액을 하루 한 줄씩 입력하세요. 신호가 일주일 끊기는 조건도 시험할 수 있습니다. [기기 종료 실험과 판매자 신호 분석](research/lantern-latch-receipt.ko.md)

[WooCommerce 재접속 실험](research/lantern-latch-recovery.ko.md)에서는 알림을 보내야 할 6건 중 접속 전후 가격만으로 2건, 최근 두 가격까지 확인하면 4건을 제때 표시했습니다. 과거 고점을 함께 제공하면 HTML과 JSON에서 똑같이 6건을 표시했습니다. 알림을 보내지 않아야 할 4건은 모든 방식에서 조용했습니다. 의도적으로 만든 사례를 가상 화면에서 확인한 결과입니다. 실제 고객의 수신과 반복 사용, 매출 효과는 아직 검증하지 않았습니다. [실매장 시험 계획](pilot/plan.md) · [로드맵](ROADMAP.md)

</details>

[같은 99,000원, 새 할인일까?](docs/catch-detour.ko.html) · [매장과 비서 실습](pilot/catch-detour.ko.md) · [두 줄의 효과와 WooCommerce 검산](research/catch-detour.ko.md) · [공개 가격과 가상 단절](research/catch-detour-history.ko.md) · [예산을 보내지 않고 재진입 시각 찾기](research/catch-detour-steps.ko.md)

[첫 신호가 빠졌을 때의 기한 내 표시와 통신량](research/catch-signal.ko.md) · [가상 화면과 실습 ZIP](docs/catch-signal.ko.html) · [구독 규모와 100배 조건](research/catch-signal-history.ko.md) · [동시 접속](research/catch-signal-load.ko.md) · [오래된 이력 복구](research/catch-signal-return.ko.md) · [매장 파일 일괄 처리](research/catch-signal-batch.ko.md) · [첫 실행 점검](research/catch-signal-start.ko.md) · [도입 연구](research/catch-signal-adoption.ko.md)

[한 매장을 여러 비서에서 확인하기](research/catch-sync.ko.md) · [오프라인 HTTPS 실습](pilot/catch-sync.ko.md) · [전송 비용](research/catch-sync-transfer.ko.md) · [긴 기록의 재검증](research/catch-sync-repeat.ko.md) · [저장부터 화면까지](research/catch-sync-screen.ko.md) · [도입 계획](research/catch-sync-adoption.ko.md)

[상품 원본에서 장바구니까지](research/catch-source.ko.md) · [내 가격표로 비교](docs/catch-scout.ko.html#source) · [공개 가격 70만 건의 관측 시각 검증](research/catch-source-history.ko.md) · [매장과 비서 연결](pilot/catch-source.ko.md)

[할인 신호 유실과 기기 복구](research/catch-scout.ko.md) · [매장 16가지 조건과 조회 한도 비교](docs/catch-scout.ko.html) · [과거 가격으로 확인 시점 고르기](research/catch-scout-history.ko.md) · [OpenClaw 연동](pilot/catch-scout-host.ko.md)

[가격 이력과 조회 시점이 주는 차이](research/catch-wake.ko.md) · [21가지 상황과 전송 비용 비교](docs/catch-wake.ko.html) · [한 연결로 여러 관심 상품 확인](pilot/catch-wake.ko.md)

[가격표에서 장바구니까지 걸리는 시간](research/catch-finish.ko.md) · [5초 실험과 실행 파일](docs/catch-finish.ko.html) · [비서와 매장 도입 계획](research/catch-finish-adoption.ko.md)

[한 번의 조회로 짧은 할인을 놓치지 않으려면](research/catch-ring.ko.md) · [매장 CSV로 조회 시점 비교](docs/catch-ring.ko.html) · [기기에서 신호를 거르고 조회 도구 연결하기](pilot/catch-ring.ko.md)

[WooCommerce에서 여섯 가지 방식으로 가격 하락 확인하기](research/catch-follow.ko.md) · [공개 파일로 두 비서 연결하기](docs/catch-follow.ko.html) · [추가분 수신과 명령줄 실습](pilot/catch-follow.ko.md)

[가격표 두 장을 놓친 뒤의 실제 화면과 HTTP 전송량](research/catch-pages.ko.md) · [매장 CSV로 압축 크기 비교](docs/catch-pages.ko.html#ledger) · [시간별 발행과 수신함 실습](pilot/catch-pages.ko.md)

[대기 중인 검토를 잃지 않는 조건과 발표량을 줄이는 시간표](research/catch-carry.ko.md) · [판매자 재확인 시각 계산](docs/catch-carry.ko.html#spacing) · [기기 수신함과 판매자 명령](pilot/catch-carry.ko.md)

[가격표 하나를 세 비서가 판독한 결과와 첫 가격이 없을 때의 대기 실험](research/catch-wire.ko.md) · [두 가지 예산으로 시험하기](docs/catch-wire.ko.html) · [개발자 연동 검사](pilot/catch-wire.ko.md)

[화면 카드와 처리 기록을 함께 교체한 결과](research/catch-card.ko.md) · [중단과 재시도 직접 시험하기](docs/catch-card.ko.html) · [세 실행의 관측 결과](docs/catch-inbox.ko.html#cards)

[가격 검토 도중 비서가 꺼졌을 때](research/catch-preview.ko.md) · [조회 횟수가 10배 줄어드는 조건](research/catch-cart.ko.md) · [여덟 화면과 검산 시점 비교](docs/catch-inbox.ko.html#review)

[저장 직후 비서가 꺼졌을 때](research/catch-handoff.ko.md) · [가격 이력이 짧으면 오히려 더 놓친 이유](research/catch-factor.ko.md) · [가상 화면 8개와 설치 키트](docs/catch-inbox.ko.html) · [내 매장의 세 시점과 네 시점 비교](docs/catch-store.ko.html#factor)

[단절 때 같은 비서로 한 번 더 보낼까](research/catch-paths.ko.md) · [실측 회신 시간](research/catch-network.ko.md) · [앞선 달에 고른 경로의 다음 달 비용과 누락](research/catch-budget.ko.md) · [내 매장으로 비교](docs/catch-store.ko.html)

[할인 소식을 몇 번 더 전할까](research/catch.ko.md) · [연결이 끊기는 시각 직접 바꾸기](docs/catch.ko.html) · [판매자와 비서를 따로 실행하기](pilot/catch.ko.md)

- **매장 공지를 놓친다면** [내 가격표로 수신 누락을 재생](docs/lantern-latch-pulse-tail.ko.html)하세요. [판매자와 비서가 따로 실행하기](pilot/lantern-latch-pulse-tail.ko.md) · [기한 내 표시와 복귀 비용](research/lantern-latch-pulse-tail.ko.md) · [보조 경로로 더 찾는 할인 계산](docs/lantern-latch-pulse-spare.ko.html) · [HTML과 구조화 가격의 화면 비교](research/lantern-latch-pulse-spare.ko.md)

[가격 이력과 대기 등록 중 무엇이 효과가 있나](research/lantern-latch-pulse-gap-window-overlap-run.ko.md) · [내 CSV로 여섯 방식 비교](docs/lantern-latch-pulse-gap-window-overlap-run.ko.html) · [실습 안내](pilot/lantern-latch-pulse-gap-window-overlap-run.ko.md)

[다른 상품이 사라져도 할인 감시를 이어가는 법](research/lantern-latch-pulse-gap-window-overlap-partial.ko.md) · [누락 영향 비교](docs/lantern-latch-pulse-gap-window-priority.ko.html#partial) · [책과 펜 실습](pilot/lantern-latch-pulse-gap-window-overlap-partial.ko.md)

[관심 상품 100개를 한꺼번에 확인하면](research/lantern-latch-pulse-gap-window-overlap-batch.ko.md) · [감시 수와 순서별 실측](docs/lantern-latch-pulse-gap-window-priority.ko.html#batch) · [기기에서 여러 감시 실습](pilot/lantern-latch-pulse-gap-window-overlap-batch.ko.md)

[같은 가격의 재할인, 다시 알릴 때와 멈출 때](research/lantern-latch-pulse-gap-window-overlap-shop.ko.md) · [가상 화면 5개 비교](docs/lantern-latch-pulse-gap-window-priority.ko.html#checkout) · [내 비서 검증 24문항](pilot/lantern-latch-pulse-gap-window-overlap-shop.ko.md)

[같은 가격표로 중복 검토 줄이기](research/lantern-latch-pulse-gap-window-overlap.ko.md) · [비서별 확인 시점 비교](docs/lantern-latch-pulse-gap-window-priority.ko.html#trail)

[첫 관측과 실제 진입을 구분하기](research/lantern-latch-pulse-gap-window-witness.ko.md) · [가격표 두 장부터 비교](docs/lantern-latch-pulse-gap-window-priority.ko.html#snapshots)

[어느 매장부터 도입할까](research/lantern-latch-pulse-gap-window-priority.ko.md) · [내 장부로 한도별 기회 확인](docs/lantern-latch-pulse-gap-window-priority.ko.html)

**[처음이라면 여기서 시작하세요](docs/launch.ko.html)**　판매자는 Google 상품 파일 한 장으로 할인 일정을 검사합니다. WooCommerce 저장 기록과 대조하고 공개를 허용한 일정만 내보낼 수 있습니다. 에이전트 개발자와 개인 사용자는 매장 계정 없이 같은 예제로 실습합니다. [시작 안내](pilot/launch.ko.md) · [실험과 한계](research/launch.ko.md)

**[연결이 끊긴 동안 놓친 할인, 다시 찾을 수 있을까요?](docs/lantern-latch.ko.html)**　[우리 매장 기록 점검과 기기 실습](pilot/lantern-latch.ko.md) · [재접속과 기한 내 알림](research/lantern-latch-recovery.ko.md) · [묶음 공지](research/lantern-latch-batch.ko.md) · [연속 무응답](research/lantern-latch-link.ko.md) · [표시 전 검증과 표시 중 회수](research/lantern-latch.ko.md) · [HTML·JSON 비교](research/lantern-latch-replay.ko.md) · [공개 가격 약 2억 행 재생](research/lantern-latch-panel.ko.md)

**[한 번만 담고 여러 배송지의 총액을 확인할 수 있을까요?](docs/lantern-sprint.ko.html)**　[우리 매장 기록으로 계산](pilot/lantern-sprint.ko.md) · [1초 안에 뜬 알림과 12개 배송 구역 검산](research/lantern-sprint.ko.md) · [가격 하락 90,185건으로 살펴본 일괄 변경](research/lantern-sprint-panel.ko.md)

**[공지 하나를 놓쳐도 다음 할인은 찾을까?](docs/lantern-flash.ko.html)**　[파이썬 두 명령으로 실습](pilot/lantern-flash.ko.md) · [OpenClaw 실행과 재전달](research/lantern-flash.ko.md) · [공개 가격 373만 행 재생](research/lantern-flash-panel.ko.md)

**[상품가는 그대로인데 내 배송지만 할인된다면?](docs/lantern-route.ko.html)**　[판매자·에이전트 실습](pilot/lantern-route.ko.md) · [배송 구역이 바뀐 매장 실험](research/lantern-route.ko.md) · [HTML과 JSON의 기한 내 표시율 비교](research/lantern-route-feed.ko.md) · [주문 86,835건의 배송비 분석](research/lantern-route-panel.ko.md)

**[같은 할인을 기다리는 100건을 어떻게 확인할까요?](docs/lantern-guest.ko.html)**　[판매자와 에이전트의 자동 연동 실습](pilot/lantern-guest.ko.md) · [5초 안의 판정과 100건 완주 비용](research/lantern-guest.ko.md) · [과거 가격 10,319건의 수요 모형](research/lantern-guest-panel.ko.md)

**[매장 변경이 개인 비서에 도착하기까지](docs/lantern-tap.ko.html)**　[Tag 0.4.0 설치와 실습](pilot/lantern-tap.ko.md) · [자동 변경 감지와 화면 대조](research/lantern-tap.ko.md) · [매장 전체 공지 비용](research/lantern-tap-panel.ko.md) · [지연과 복구](research/lantern-tap-delay.ko.md) · [5% 전용 발행 조건](research/lantern-tap-filter.ko.md)

**[기기가 꺼진 사이에 예산을 1원 넘겼다면?](docs/lantern-peak.ko.html)**　[WooCommerce용 Tag 0.3.1과 개인 에이전트 실습](pilot/lantern-peak.ko.md) · [알림 5가지 대조](research/lantern-peak.ko.md) · [판매자·상품 10,319쌍 재생](research/lantern-peak-panel.ko.md) · [저장할 가격 고르기](research/lantern-peak-limits.ko.md) · [발행이 빠지는 경우](research/lantern-peak-hooks.ko.md) · [하락 때만 확인](research/lantern-peak-drop.ko.md) · [신호 유실과 처리 비용](research/lantern-peak-wake.ko.md)

**[같은 할인이 돌아오면 다시 알려줄까요?](docs/lantern-bell.ko.html)**　두 상점에서 19개의 기회와 카트 비용을 확인하세요. [판독기와 WooCommerce 실습](pilot/lantern-bell.ko.md) · [기본 API와 비교](research/lantern-bell.ko.md) · [10배가 가능한 상품 수](research/lantern-bell-panel.ko.md) · [기기가 꺼진 동안 바뀐 값](research/lantern-bell-witness.ko.md)

**[상품가는 그대로, 배송비만 무료라면?](docs/lantern-tag.ko.html)**　[WooCommerce 설치와 판독 실습](pilot/lantern-tag.ko.md) · [알림과 조회 비용](research/lantern-tag.ko.md) · [운임을 재사용할 때의 누락](research/lantern-tag-panel.ko.md) · [이전 가격이 돌아오는 이유](research/lantern-tag-cache.ko.md) · [구독기 실험](research/lantern-tag-reader.ko.md)

**[무료배송이 10만 원으로 읽힌 이유](docs/lantern-terms.ko.html)**　같은 문구에서 요금 표시 범위만 바꿔 알림을 비교하고 PriceBuddy 설정을 만드세요. [매장 점검](pilot/lantern-terms.ko.md) · [화면과 비용](research/lantern-terms.ko.md) · [1,044건의 재분석과 종료일 단축](research/lantern-terms-panel.ko.md) · [상품별 예외](research/lantern-terms-groups.ko.md) · [배송지별 금액](research/lantern-terms-adoption.ko.md)

**[에이전트가 꺼진 사이에 할인이 시작됐다면?](docs/lantern-catchup.ko.html)**　복귀 후 빠진 상품과 저장 중 종료를 두 차례의 실험에서 비교하세요. [판매자와 기기 실습](pilot/lantern-catchup.ko.md) · [마감 전 가상 화면](research/lantern-catchup.ko.md) · [최근 몇 판을 받을까](research/lantern-catchup-history.ko.md) · [같은 가격의 조건 변경](research/lantern-catchup-panel.ko.md) · [캐시 실험](research/lantern-catchup-cache.ko.md)

**[101번째 할인은 어디로 갔을까요?](docs/lantern-folio.ko.html)**　목록을 읽는 동안 할인 상품이 바뀌면 어떤 알림이 빠지는지 확인해 보세요. [두 쪽을 같은 판으로 만들기](pilot/lantern-folio.ko.md) · [실제 화면과 비용](research/lantern-folio.ko.md) · [판본 교체와 누락](research/lantern-folio-history.ko.md) · [신규 두 체인 64만 행](research/lantern-folio-scale.ko.md) · [매장별 적용 조건](research/lantern-folio-adoption.ko.md)

**[어느 지점을 지금 확인할까요?](docs/lantern-rollcall.ko.html)**　기존 WooCommerce 할인 목록과 판매자 지점 목록을 비교하고, 지점 CSV에서 공개 가능한 자료만 골라냅니다. [첫 실습](pilot/lantern-rollcall.ko.md) · [312개 감시와 화면 기록](research/lantern-rollcall.ko.md) · [공개 자료 보강](research/lantern-rollcall-panel.ko.md) · [목록 비용](research/lantern-rollcall-history.ko.md) · [10배 조건](research/lantern-rollcall-sweep.ko.md)

**[바뀐 할인 시각을 에이전트에 전달하기](docs/lantern-chime.ko.html)**　한 행사 CSV에서 최신 승인판을 만들고 같은 일정을 여러 번 수정했을 때 놓친 할인을 비교합니다. [첫 실습](pilot/lantern-chime.ko.md) · [가격과 화면 기록 162개](research/lantern-chime.ko.md) · [실제 판촉 공지 17개 판본](research/lantern-chime-history.ko.md) · [달력 리더 비교](research/lantern-chime-reader.ko.md) · [구독 지연과 비용](research/lantern-chime-adoption.ko.md)

**[할인이 앞당겨져도 알 수 있을까요?](docs/lantern-knock.ko.html)**　가격을 두 번만 다시 볼 수 있을 때, 판매자가 일정을 바꾸는 순간과 실제 개시 때를 나눠 비교합니다. [판매자와 에이전트 실습](pilot/lantern-knock.ko.md) · [28개 화면 실험](research/lantern-knock.ko.md) · [실제 공지 이력](research/lantern-knock-history.ko.md) · [동시 할인 병목](research/lantern-knock-scale.ko.md) · [도입 경로](research/lantern-knock-adoption.ko.md)

**[내일의 할인가를 오늘 알리지 않으려면?](docs/lantern-forecast.ko.html)**　WooCommerce와 PriceBuddy에서 실제로 놓친 할인과 잘못 일찍 알린 사례를 비교하고, 현재 가격을 유지하며 확인 시각을 예고할 수 있습니다. [판매자와 개인 에이전트 실습](pilot/lantern-forecast.ko.md) · [마감 전 표시](research/lantern-forecast.ko.md) · [조기 알림 검증](research/lantern-forecast-alarm.ko.md) · [판매자별 적용 방법](research/lantern-forecast-adoption.ko.md)

**[같은 할인이 다시 열리면 알 수 있을까요?](docs/lantern-bridge.ko.html)**　PriceBuddy의 가격 확인부터 내부 알림과 가상 화면까지 비교합니다. [판매자 CSV](pilot/lantern-bridge-seller.ko.md) · [저장된 가격 검사](pilot/lantern-bridge-import.ko.md) · [에이전트 실습](pilot/lantern-bridge.ko.md) · [12개 행사 결과](research/lantern-bridge.ko.md) · [상품 옵션 실험](research/lantern-bridge-variant.ko.md)

**[할인이 생기면 누구를 깨울까요?](docs/lantern-circle.ko.html)**　한 번뿐인 개인 확인을 아끼고, 기존에 알림을 받던 사람이 빠졌는지 비교합니다. [에이전트 실습](pilot/lantern-circle.ko.md) · [현장 CSV 작성](pilot/lantern-circle-audit.ko.md) · [매장 화면 실험](research/lantern-circle.ko.md) · [가격 이력과 처리 한도](research/lantern-circle-history.ko.md) · [10만 건 검색](research/lantern-circle-scale.ko.md)

**[매장과 에이전트 중 누가 얼마나 절약할까요?](docs/lantern-sparse.ko.html)**　변경 목록 8가지 방식을 비교하고 두 CSV로 누락을 확인하세요. [매장과 에이전트 실습](pilot/lantern-sparse.ko.md) · [WooCommerce 화면 표시](research/lantern-sparse.ko.md) · [HTTP 두 구간 실측](research/lantern-sparse-wire.ko.md) · [가격 이력 재생](research/lantern-sparse-history.ko.md)

**[에이전트가 꺼지면 보낸 할인은 어디서 사라질까요?](docs/lantern-persist.ko.html)**　실험한 12가지 상황에서 놓친 기회와 추가 요청을 비교하세요. [수신기와 매장 재시작 실습](pilot/lantern-persist.ko.md) · [WooCommerce 화면 결과](research/lantern-persist.ko.md) · [같은 상품의 통신량 비교](research/lantern-persist-burst.ko.md) · [재연결과 가격 인하](research/lantern-persist-history.ko.md)

**[우리 매장에 할인 예고가 필요할까요?](docs/lantern-rescue.ko.html)**　이전 행사로 확인 시간을 정하고 다음 행사에서 얻고 잃은 기회를 비교하세요. 브라우저에서 쿠폰 변경 예약과 공개 승인도 대조합니다. [판매자 안내](pilot/lantern-rescue-merchant.ko.md) · [에이전트 실습](pilot/lantern-rescue.ko.md) · [마감 전 표시 실험](research/lantern-rescue.ko.md) · [재전송 비용](research/lantern-rescue-ack.ko.md)

**[5초만 예산에 들어오는 할인을 잡을 수 있을까요?](docs/lantern-flare.ko.html)**　[재확인 실습](pilot/lantern-flare.ko.md) · [매장 웹훅과 마감 전 표시](research/lantern-flare.ko.md) · [쇼핑 기록 2,157만 행 재생](research/lantern-flare-history.ko.md) · [일괄 조회와 10배 조건](research/lantern-flare-scale.ko.md) · [판매자 도입](research/lantern-flare-adoption.ko.md)

**[다른 브라우저에서 열어도 같은 할인일까요?](docs/lantern-porch.ko.html)**　[에이전트 실습](pilot/lantern-porch.ko.md) · [결제 블록 실측과 재생](research/lantern-porch.ko.md) · [10배 절감 경계](research/lantern-porch-cost.ko.md) · [구매 전 가격 변화](research/lantern-porch-history.ko.md) · [매장 도입 조사](research/lantern-porch-adoption.ko.md)

**[결제 전에 같은 금액으로 세 개 모두 살 수 있을까요?](docs/lantern-desk.ko.html)**　[비회원 카트 실습](pilot/lantern-desk.ko.md) · [결제 조회와 재계산 비교](research/lantern-desk.ko.md) · [한 세트와 카트 100개](research/lantern-desk-crowd.ko.md) · [관심이 겹친 시점](research/lantern-desk-history.ko.md) · [매장 도입 조건](research/lantern-desk-adoption.ko.md) · [10배 절감 조건](research/lantern-desk-scale.ko.md)

**[알림을 여는 순간에도 할인될까요?](docs/lantern-pledge.ko.html)**　[카트별 할인 유지 실습](pilot/lantern-pledge.ko.md) · [HTML과 JSON 비교](research/lantern-pledge.ko.md) · [인하 뒤 재방문 기록](research/lantern-pledge-history.ko.md) · [판매자 예산](research/lantern-pledge-budget.ko.md) · [도입 조사](research/lantern-pledge-adoption.ko.md)

**[여러 에이전트가 같은 쿠폰을 확인한다면?](docs/lantern-wave.ko.html)**　[오프라인 실습](pilot/lantern-wave.ko.md) · [위임 100건과 1초 이내의 조건 변경](research/lantern-wave.ko.md) · [발송 전 취소 실험](research/lantern-wave-slot.ko.md) · [마감에 맞춘 대기](research/lantern-wave-wait.ko.md) · [매장 시범 도입](research/lantern-wave-adoption.ko.md)

**[저장한 쿠폰 안내가 매장 설정과 맞나요?](docs/lantern-limit.ko.html)**　[판매자와 에이전트 실습](pilot/lantern-limit.ko.md) · [문구 32개와 마감 전 표시 실험](research/lantern-limit.ko.md) · [문구 순서에 따른 차이](research/lantern-limit-pairs.ko.md) · [판매자 도입 조사](research/lantern-limit-adoption.ko.md)

**[같은 금액으로 더 좋아하는 두 맛을 살 수 있다면?](docs/lantern-blend.ko.html)**　[선호 순서 정하기와 재생](pilot/lantern-blend.ko.md) · [마감 전 표시 실험](research/lantern-blend.ko.md) · [매장 요청 수](research/lantern-blend-scale.ko.md) · [조합 탐색 비용](research/lantern-blend-search.ko.md) · [과거 행사 분석](research/lantern-blend-history.ko.md) · [판매자 도입 조사](research/lantern-blend-adoption.ko.md)

**[쿠폰은 그대로인데 예산에 들어온다면?](docs/lantern-turn.ko.html)**　[첫 기회와 선호 순위 실습](pilot/lantern-turn.ko.md) · [마감 전 표시 실험](research/lantern-turn.ko.md) · [조건 변경 이력](research/lantern-turn-history.ko.md) · [카트 절감 범위](research/lantern-turn-scale.ko.md) · [변경 신호와 누락](research/lantern-turn-signal.ko.md) · [판매자 도입 조사](research/lantern-turn-adoption.ko.md)

**[두 종류를 섞어도 할인될까요?](docs/lantern-duet.ko.html)**　[묶음 구매 실습](pilot/lantern-duet.ko.md) · [마감 전 표시와 확인 횟수](research/lantern-duet.ko.md) · [두 상품의 행사 이력](research/lantern-duet-history.ko.md) · [대상 변경 진단](research/lantern-duet-shift.ko.md) · [판매자 도입 조사](research/lantern-duet-adoption.ko.md)

**[쿠폰을 썼는데 왜 5천 원을 더 낼까요?](docs/lantern-tide.ko.html)**　[총액 비교 실습](pilot/lantern-tide.ko.md) · [무료배송과 알림 실측](research/lantern-tide.ko.md) · [581건의 최소 수량과 조건 변경](research/lantern-tide-history.ko.md) · [판매자 도입 조사](research/lantern-tide-adoption.ko.md)

**[한 번만 확인해도 원하는 할인을 찾을까요?](docs/lantern-flock.ko.html)**　[우선순위와 허용 횟수 설정](pilot/lantern-flock.ko.md) · [100개 실측과 1원 차이](research/lantern-flock.ko.md) · [여러 상품의 동시 할인 빈도](research/lantern-flock-history.ko.md) · [매장 도입 조건](research/lantern-flock-adoption.ko.md)

**[쿠폰 하나에 문제가 생겨도 내 할인을 찾을까요?](docs/lantern-islands.ko.html)**　[관심 상품 100개를 한 번에 확인하기](pilot/lantern-islands.ko.md) · [마감 전 표시와 조회 시간](research/lantern-islands.ko.md) · [두 유통사의 판촉 이력](research/lantern-islands-history.ko.md) · [도입 조건](research/lantern-islands-adoption.ko.md)

**[며칠 뒤에 돌아와도 할인을 찾을까요?](docs/lantern-return.ko.html)**　[한 매장의 관심 상품 20개를 함께 확인하기](pilot/lantern-return.ko.md) · [판매자 수정부터 비회원 검증까지](research/lantern-return.ko.md) · [7일 복귀](research/lantern-return-history.ko.md) · [변경분 전송](research/lantern-return-wire.ko.md) · [도입 계획](research/lantern-return-adoption.ko.md)

**[같은 쿠폰에 내 상품이 추가됐다면?](docs/lantern-board-digest.ko.html)**　[상품표로 쿠폰 공지 만들기](docs/lantern-board.ko.html) · [재시작 가능한 예제](pilot/lantern-board.ko.md) · [실제 판촉 이력](research/lantern-board-history.ko.md) · [마감 전 표시 결과](research/lantern-board.ko.md)

**[한꺼번에 바뀐 상품 442개에서 쿠폰 찾기](docs/lantern-window.ko.html)**　[매장과 에이전트 실습](pilot/lantern-window.ko.md) · [실제 판촉 이력](research/lantern-window-history.ko.md) · [대형 묶음 변경 전달](research/lantern-window-edges.ko.md) · [관심 상품 노출과 마감 전 표시](research/lantern-window.ko.md)

**[쿠폰 공지를 올렸는데 왜 못 찾았을까요?](docs/coupon.ko.html#channel)**　상품 저장 시각과 조회 범위를 바꿔 보세요. [매장 저장부터 알림 화면까지](research/lantern-channel.ko.md) · [재시작이 가능한 개인 에이전트 예제](pilot/lantern-channel.ko.md) · [매장 적용 조사](research/lantern-channel-adoption.ko.md)

**[새 쿠폰을 알아볼 수 있게 표시해 보세요](docs/coupon.ko.html)**　같은 한국어 공지의 일반 HTML, 속성 한 개, JSON을 비교합니다. [판매자와 개인 에이전트 실습](pilot/lantern-bulletin.ko.md) · [마감 전 실제 화면과 WooCommerce 저장 결과](research/lantern-bulletin.ko.md) · [도입 경로 조사](research/lantern-bulletin-adoption.ko.md)

**[장바구니에 뜬 94,200원, 그대로 알려도 될까요?](docs/cart.ko.html)**　배송지를 바꿔 무료·유료 배송을 대조합니다. [매장에 별도 플러그인 없이 시작하는 방법](pilot/lantern-cart.ko.md) · [실험 결과](research/lantern-cart.ko.md) · [측정 자료와 재현 방법](research/lantern-cart-data.ko.md) · [UCP 도입 조사](research/lantern-cart-adoption.ko.md)

**[쿠폰 변경 신호가 없으면 그대로 알려도 될까요?](docs/refresh.ko.html#check)**　두 임시 매장에서 같은 쿠폰을 다시 읽는 여섯 방식을 비교합니다. [다른 상품만 가격이 바뀐 경우](docs/refresh.ko.html#focus)도 확인하세요. [실행 예제](pilot/lantern-check.ko.md) · [실험 결과와 시간 제한](research/lantern-check.ko.md) · [판매자 연동 조사](research/lantern-check-adoption.ko.md)

**[가격이 맞아도 너무 일찍 알릴 수 있습니다](docs/refresh.ko.html)**　일반 한국어 공지와 JSON을 비교하고 카트를 확인하는 사이에 쿠폰 한도를 바꿔 보세요. [로컬 실습](pilot/lantern-refresh.ko.md) · [가상 알림 화면 52개 상황](research/lantern-refresh.ko.md) · [매장과 모바일 도입 방안](research/lantern-refresh-adoption.ko.md)

**[“쿠폰이 한 번 남으면 알려 줘”를 어떻게 해석할까요?](docs/lantern.ko.html#scope)**　[도구 설명 비교](docs/lantern.ko.html#discovery) · [사용자가 허락한 감시만 재개하기](pilot/lantern-discovery.ko.md) · [같은 매장 공개 조회를 100회에서 1회로 줄인 조건](research/lantern-discovery.ko.md) · [도입 전략](research/lantern-discovery-adoption.ko.md)

**[지금 알려 드릴까요, 기다릴까요?](docs/lantern.ko.html)**　매장 상황 16개에서 확인 시점을 바꿔 보세요. [0.2.0 설치](pilot/lantern-timing.ko.md) · [MCP 연동과 Adobe 관련 규격](research/lantern-mcp.ko.md) · [에이전트 재시작](pilot/lantern-clock.ko.md) · [화면 실험](research/lantern-timing.ko.md) · [실제 가격 이력](research/lantern-wait.ko.md)

**[카트에 할인이 보여도 이 고객이 쓸 수 있을까요?](docs/roster.ko.html#lantern)**　매장 상황 23건과 후속 비교 8건을 바꿔 보세요. [10배·100배 절감 조건 계산](docs/roster.ko.html#lantern-cost) · [시험용 플러그인 설치](pilot/lantern.ko.md) · [기회 4건을 되찾은 조건과 놓친 알림](research/lantern.ko.md)

**[쿠폰 대상 명단 하나가 어떤 차이를 만들까요?](docs/roster.ko.html)**　같은 행사 12개를 HTML과 JSON으로 비교하고 카트 한도를 바꿔 보세요. [Node·Python 실습](pilot/roster.ko.md) · [실험 결과](research/roster.ko.md) · [기존 변환기의 누락](research/roster-native.ko.md) · [실제 판촉 이력](research/roster-history.ko.md)

**[처음 고른 상품이 여전히 가장 쌀까요?](docs/bookmark.ko.html#recheck)**　배송비와 쿠폰 적용 대상이 바뀐 뒤의 결과를 6가지 방식으로 비교하세요. [화면 실측](research/recheck-rank.ko.md) · [100개 상품 실험](research/recheck-hundred.ko.md) · [8개월 가격 이력](research/recheck-history.ko.md) · [판매자와 에이전트 실습](pilot/bookmark-start.ko.md)

**[쿠폰을 쓸 때 카트 한 번으로 최저가 찾기](docs/bookmark.ko.html#allowance)**　무료 배송 기준을 바꾸고 단품 12개의 실제 총액을 대조하세요. [실험 결과](research/allowance.ko.md) · [411개 카트 경계 검사](research/allowance-edge.ko.md) · [가격 이력 76,103건 재생](research/allowance-history.ko.md) · [시험 키트 안내](pilot/bookmark-start.ko.md)

**[방문한 상품을 저장하고 다시 확인하기](docs/bookmark.ko.html)**　현재 탭에서 관심 상품을 저장하고 개인 에이전트의 확인 절차를 시험하세요. [확장·에이전트 실습](pilot/bookmark-start.ko.md) · [브라우저 종료 후 표시](research/bookmark-follow.ko.md) · [실험과 한계](research/bookmark.ko.md) · [공개 상품 분석](research/bookmark-history.ko.md)

**[페이지를 닫은 뒤 어떤 할인이 제때 표시됐나요?](docs/doorway.ko.html)**　같은 상품에서 일반 HTML, JSON-LD, 판매자 안내와 기존 Store API를 비교합니다. 상품 순서와 카트 한도를 바꿔 보세요. [실습 키트 안내](pilot/doorway-start.ko.md) · [화면 실측](research/doorway.ko.md) · [도입 전략](research/doorway-adoption.ko.md)

**[어느 페이지에 언제부터 할인 감시를 안내할까요?](docs/signpost.ko.html)**　안내 시점과 범위에 따른 차이를 확인하고 품절·가격 변경·공개 종료를 직접 시험하세요. [실습 안내](pilot/signpost-start.ko.md) · [기본 상품 페이지와 비교](research/signpost.ko.md) · [도입 전략](research/signpost-adoption.ko.md)

**[할인 행사 때도 요청을 10분의 1로 줄일 수 있을까요?](docs/booth.ko.html)**　다섯 기간의 등록·견적·전송 비용을 계산하고 내 매장의 배송 포함 금액을 대조하세요. [실습 안내](pilot/booth-start.ko.md) · [매장과 에이전트 실험](research/booth.ko.md) · [연결이 끊긴 경우](research/booth-timeout.ko.md)

**[할인 공지를 지키려면 카트가 몇 번 필요할까요?](docs/sieve.ko.html)**　두 시험 매장의 가격 이력을 재생하고, 배송비만 바뀐 시점과 요금 버전 오류를 확인하세요. [3분 실습](pilot/sieve-start.ko.md) · [카트와 화면 결과](research/sieve.ko.md) · [요금 변경을 놓친 경우](research/sieve-fault.ko.md)

**[상품은 따로 사도 요청은 묶을 수 있을까요?](docs/stow.ko.html)**　내 매장의 계산 비용이 얼마나 들면 10배 절감이 가능한지 확인하고, 선택한 상품만 묶어 저장하세요. [3분 실습](pilot/stow-start.ko.md) · [UCP 조회 예제](pilot/stow-lookup.ko.md) · [카트와 화면 실험](research/stow.ko.md)

**[기기가 꺼진 사이 할인이 끝났다면?](docs/rebound.ko.html)**　내 매장의 배송 포함 가격을 넣고, 예산을 공개하지 않고도 다음 기회를 남기는 공지 순번을 저장하세요. [3분 실습](pilot/rebound-start.ko.md) · [중단 실험과 비용](research/rebound.ko.md) · [가격 이력 수집 비용 계산하기](docs/rebound.ko.html#cost)

**[유효 알림 한 건에 몇 번 확인해야 할까요?](docs/gauge.ko.html#basis)**　판매자와 개인의 카트 수를 합쳐 비교하세요. [공지 유실률 바꾸기](docs/gauge.ko.html#delivery) · [상품별 예외 찾기](pilot/basis-audit.ko.md) · [측정 결과와 한계](research/basis.ko.md)

**[배송비만 내려간 할인도 알릴 수 있을까요?](docs/gauge.ko.html)**　예산을 1원씩 바꾸거나 내 매장의 CSV를 열어 놓친 할인을 찾으세요. [시작 안내](pilot/gauge-start.ko.md) · [알림 실험과 매장 비용](research/gauge.ko.md)

**[기기가 다시 켜졌을 때 어떤 할인을 보여 줄까요?](docs/still.ko.html)**　예산과 보관 시간을 바꾸며 배송비가 1원 달라진 상품과 품절 뒤 돌아온 상품을 비교하세요. [시작 안내](pilot/still-start.ko.md) · [168회 화면 실험](research/still.ko.md) · [개인 에이전트의 일괄 검사](research/still-scale.ko.md)

**[가격 변경부터 마감 전 화면까지](docs/standby.ko.html)**　판매자 정보, 카트 처리 위치와 전달 지연을 바꿔 116회 비교 결과를 확인하세요. [매장용 오프라인 도구](pilot/standby-start.ko.md) · [측정과 한계](research/standby.ko.md) · [도입 조건](research/standby-adoption.ko.md)

**[같은 공지를 여러 에이전트가 읽는다면](docs/dispatch.ko.html)**　공지 크기에 따른 처리 비용을 비교하고 `node tools/dispatch_demo.cjs`로 마감과 철회를 시험합니다. [개발자 실습](pilot/dispatch.ko.md) · [화면·수요·성능](research/dispatch.ko.md) · [Node-RED 복구](pilot/dispatch-host.ko.md)

**[카트를 한 번만 확인할 수 있다면](docs/patrol.ko.html#rung)**　내 파일에서 예산을 바꾸지 않고, 판매자가 공개하는 금액의 정밀도에 따라 처음 잡는 기회와 배송비 노출을 대조하세요. [실습](pilot/rung.ko.md) · [주요 결과](research/rung.ko.md) · [공개 자료](research/rung-history.ko.md)

**[기기가 꺼진 사이 무료배송이 시작됐다면](docs/patrol.ko.html#return)**　두 시험 매장의 재시작 화면을 비교하고 내 파일에서 접속 공백을 바꿔 보세요. [실습](pilot/stamp.ko.md) · [매장과 화면](research/stamp.ko.md) · [접속 일정 88개](research/stamp-history.ko.md)

**[판매자 파일로 첫 구매 기회 찾기](docs/patrol.ko.html)**　미국 OpenAI 상품 피드 또는 한국 WooCommerce 시계열을 로컬에서 비교합니다. [실습](pilot/patrol.ko.md) · [두 매장](research/patrol.ko.md) · [Amazon 공개 자료의 시간별 분석](research/patrol-hour.ko.md)

**[배송비가 내려간 순간을 놓쳤다면](docs/switch.ko.html)**　40개 행사에서 정정 신호가 도착한 시간과 금액을 확인하세요. [판매자·에이전트 연결](pilot/switch.ko.md) · [비교 결과](research/switch.ko.md) · [실제 공지 변경](research/switch-history.ko.md)

**[우리 지역에서 가장 원하는 상품은?](docs/zone.ko.html)**　관심 상품을 한 개 또는 두 개 확인할 때의 차이를 보고 매장 파일을 직접 점검하세요. [연동 실습](pilot/zone.ko.md) · [세 실험](research/zone.ko.md) · [배송 이력 분석](research/zone-history.ko.md) · [100개 상품과 조회 비용](research/zone-sparse.ko.md)

**[배송비가 바뀌면 어떤 할인을 놓칠까요?](docs/fare.ko.html)**　판매자의 재확인 시점과 기기에서 허용한 배송비 변경을 비교하고 직접 계산하세요. [연동 실습](pilot/fare.ko.md) · [두 실험](research/fare.ko.md) · [실거래 대조](research/fare-history.ko.md)

**[마감 전에 가격이 얼마나 오래 보였을까요?](docs/fold.ko.html)**　같은 할인에서 HTML과 JSON의 길이, 에이전트의 보고 횟수를 바꿔 봅니다. [판매자·에이전트 실습](pilot/fold.ko.md) · [22개 행사와 실제 판촉 문구 비교](research/fold.ko.md)

**[첫 1초에 몇 개를 확인할 수 있을까요?](docs/tray-display.ko.html)**　임시 매장 두 곳의 화면을 재생하고 [통신량과 응답 손실](docs/tray.ko.html)을 비교하세요. [연동과 실습](pilot/tray.ko.md) · [결과와 한계](research/tray.ko.md)

**[장바구니 확인을 놓쳤다면](docs/refill.ko.html)**　첫 확인 실패율과 기기 접속일을 바꿔 보세요. Node.js 24에서 `node tools/refill_demo.cjs --allow-local`로 다섯 상품을 한 번에 확인할 수 있습니다. [매장과 개발자 안내](pilot/refill.ko.md) · [실험 결과](research/refill.ko.md)

**[실습용 매장과 에이전트 연결하기](pilot/rejoin.ko.md)**　Node.js 24에서 `node tools/rejoin_serve.cjs demo 4782 --allow-local`을 실행하고 표시된 주소에서 연결을 끊었다가 다시 열어 보세요. [에이전트 개발자용](pilot/rejoin-agent.ko.md) · [실제 연결과 화면](research/rejoin.ko.md) · [8개월, 접속 일정 110개](research/rejoin-history.ko.md)

**매장 없이 실습하기**　Node.js 24가 있으면 `node tools/meter_demo.cjs`로 시작하세요. 배송비가 바뀐 날을 놓쳤을 때 같은 예산으로 다시 확인할 수 있는지 보여줍니다. [상품과 한도 선택](pilot/meter.ko.md)

**[배송비만 바뀌어도 기회를 찾으려면](docs/aisle.ko.html#bounds)**　매장 서버에서 상품과 배송 설정을 함께 읽고 한 번 놓친 기회를 다시 확인할 수 있습니다. [판매자 설정](pilot/meter.ko.md) · [카트와 화면 실험](research/meter.ko.md) · [8개월 가격 재생](research/meter-history.ko.md)

**[WooCommerce 매장 연결](docs/aisle.ko.html#bounds)**　상품 번호와 배송 조건을 한 번 설정하고 가격 이력을 쌓으세요. [시작과 중지](pilot/bounds.ko.md) · [공개 상품과 카트](research/bounds.ko.md) · [8개월 재생](research/bounds-history.ko.md)

**[상품가와 배송비가 따로 바뀐다면](docs/aisle.ko.html#frontier)**　원하는 상품가와 배송 포함 한도를 기기에 남겨 두고 첫 기회를 확인합니다. [실습](pilot/aisle.ko.md) · [늦은 등록](pilot/frontier-groups.ko.md) · [장바구니와 공개 가격 검증](research/frontier.ko.md)

**[정상가 상품이 섞인 Google 피드라면](docs/aisle.ko.html#mixed)**　CSV·TSV·XML·JSON에서 미래 할인만 확인하고, 같은 예고로 Python과 Node 에이전트의 조회 날짜를 정합니다. [실습](pilot/aisle.ko.md) · [장바구니 비교](research/mixed.ko.md) · [실제 변환기](research/mixed-feed.ko.md) · [날짜가 틀릴 때](research/mixed-calendar.ko.md)

**[알림이 하루 늦는다면](docs/aisle.ko.html#meet)**　판매자가 예고한 할인과 배송비 우대 기간에 맞춰 두 번만 확인합니다. [사용법](pilot/aisle.ko.md) · [카트와 화면](research/meet.ko.md) · [8개월 가격](research/wake-history.ko.md) · [발송 크기](research/wake-cost.ko.md) · [실제 행사 시각](research/wake-early.ko.md)

**[첫 할인 알림을 놓쳤다면](docs/aisle.ko.html#carry)**　다른 상품이 싸지거나 배송비가 바뀔 때 놓친 기회를 다시 확인하세요. [판매자와 에이전트 실습](pilot/aisle.ko.md) · [여섯 차례 매장 검증과 이력 비교](research/carry.ko.md)

**[가격표를 두 번만 읽는다면](docs/aisle.ko.html#when)**　정정을 받는 시점과 예고 철회를 비교하세요. [일정 작성과 정정](pilot/aisle.ko.md) · [최초 일정](research/when.ko.md) · [정정 실험과 비용](research/mend.ko.md)

**[오늘 Shopify CSV 한 장만 있다면](docs/aisle.ko.html)**　공개할 상품과 가격을 검토하고 ZIP으로 저장하세요. [별도 에이전트로 읽기](pilot/aisle.ko.md) · [알림과 전송량 비교](research/aisle.ko.md)

**[어제 배송비가 비싸서 보류했다면](docs/twin.ko.html#since)**　같은 판매가에서 오늘 다시 확인할 조건을 바꿔 보세요. [한 파일로 시작하기](pilot/twin.ko.md) · [카트와 표시 결과](research/since.ko.md) · [HTTP 실측](research/since-range.ko.md)

**[어제 할인을 놓친 에이전트는 오늘도 찾을 수 있을까요?](docs/twin.ko.html#pricewindow)**　확인 날짜를 바꾸거나 Shopify 파일 세 장을 비교하세요. [직접 실습과 연동](pilot/twin.ko.md) · [장바구니와 화면](research/pricewindow.ko.md) · [실측 가격](research/pricewindow-panel.ko.md) · [접속 주기별 재생](research/pricewindow-history.ko.md)

**[원본이 늦어도 알릴 수 있을까요?](docs/twin.ko.html#clearwin)**　배송비, 기기가 깨어난 시각과 원본 도착 시각을 바꿔 보세요. [매장 파일 검사와 재시작 예제](pilot/twin.ko.md) · [실제 만료 전 화면](research/clearwin.ko.md) · [식료품 쿠폰 이력의 한계](research/clearwin-source.ko.md) · [원본 지연 540개 조건](research/clearwin-history.ko.md)

**[배송비가 다르면 어떤 쿠폰이 가장 쌀까요?](docs/twin.ko.html#splitfare)**　배송비를 바꾸고 D와 E를 모두 제외해 보세요. [매장·개인 에이전트 실습](pilot/twin.ko.md) · [실제 카트와 만료 전 화면](research/splitfare.ko.md) · [배송 규칙의 예외](research/splitfare-source.ko.md) · [추가 조회 비용](research/splitfare-history.ko.md)

**[같은 상품에 쿠폰이 여러 장이라면](docs/twin.ko.html#relaytime)**　한 장의 일정에서 각 기기가 얼마에 언제 확인할지 고릅니다. [실습과 에이전트 연결](pilot/twin.ko.md) · [만료 전 화면과 공개 조건 비교](research/relaytime.ko.md) · [식료품 쿠폰 배정](research/relaytime-source.ko.md) · [반복 관심을 보인 상품](research/relaytime-history.ko.md)

**[쿠폰을 쓰면 오히려 비싸질까요?](docs/twin.ko.html#voucher)**　101,000원 상품에 2,000원 쿠폰을 쓰자 배송비 때문에 102,000원이 됐습니다. 1,000원 쿠폰으로 바꾸면 100,000원입니다. 내 상품 CSV에서 손해가 생기는 옵션과 매장 전체 무료 기준을 확인하세요. [매장·에이전트 실습](pilot/twin.ko.md) · [실제 테스트 장바구니와 화면](research/voucher.ko.md) · [반복 점검을 줄이는 조건](research/voucher-events.ko.md)

**[상품가는 그대로인데 무료 배송이 시작됐다면](docs/twin.ko.html#personal)**　‘배송 조건 예시 바로 계산’을 누르세요. 99,500원 이불은 무료배송이지만 99,000원 등은 배송비를 더하면 한도를 넘습니다. 판매자는 [현재 상품 CSV 한 장으로 배송 조건표 만들기](docs/twin.ko.html#seller)를 시험할 수 있습니다. [매장과 에이전트 안내](pilot/twin.ko.md) · [화면과 비용 실험](research/postage.ko.md) · [총액 상한 비교](research/patience.ko.md)

[Shopify 가격표 두 장 비교](docs/twin.ko.html)　같은 SKU라도 용량이 줄거나 할인 표시만 생긴 경우를 걸러냅니다. [Google 상품 파일로 마감 순서](docs/twin.ko.html#deadlines)를 대조하고 [하루 한도](docs/twin.ko.html#budget)를 바꿔 보세요. [마감이 정확하거나 틀렸을 때의 화면 실험](research/windowcap-display.ko.md) · [처음 본 하락 우선](research/windowcap.ko.md) [매장·에이전트 사용법](pilot/twin.ko.md) · [가격 이력 실험과 한계](research/twin.ko.md)

**[카트 확인 뒤에 배송비가 오르면](docs/swift.ko.html#beacon)**　정상 알림을 놓치지 않으면서 이전 가격을 얼마나 빨리 거둘 수 있는지 비교하세요. [화면 200개와 변경 번호가 멈춘 사례](research/beacon.ko.md) · [가격 이력과 대량 조회 비용](research/beacon-history.ko.md)

**[매장에서 저장한 가격은 언제 화면에 뜰까요?](docs/wire.ko.html)**　같은 할인에서 여섯 방식이 실제로 표시한 시간과 놓친 기회를 비교하세요. [시험 매장 진단](pilot/wire.ko.md) · [OpenClaw 통합 실험](research/wire.ko.md) · [가격 이력과 유실 복구](research/wirehistory.ko.md) [장바구니 요청 비교](docs/swift.ko.html)에서는 마감이 임박한 [실험 8건](research/swift.ko.md) 중 순차 요청은 1건, 묶음 요청은 4건에서 제때 표시됐습니다. 각 방식에서 HTML과 API의 결과는 같았습니다. [Swift 실습](pilot/swift.ko.md)

**[관심 상품에 나중에 할인이 생기면](docs/shift.ko.html)**　판매자가 평소처럼 상품을 저장하면 마지막 조회 시각을 다시 정합니다. 같은 행사에서 일곱 방식의 실제 표시와 비용을 비교하고, 우리 매장의 10배 개선 가능성을 계산해 보세요. [로컬 실습](pilot/shift.ko.md) · [실험 결과](research/shift.ko.md)

**[상품 설명이 바뀌어도 다시 조회할까요?](docs/nativewatch.ko.html)**　기존 WooCommerce 웹훅의 선별과 대기열 처리, 실패 뒤 복구를 시험했습니다. [실습 안내](pilot/nativewatch.ko.md) · [실험 결과](research/nativewatch.ko.md) · [OpenClaw 연결 시험](research/nativehost.ko.md)

[English](README.md) · [동작 규약](PROFILE.md) · [제품별 근거](research/agents.md) · [프로토콜 비교](research/standards.md) · [실험 운영표](pilot/README.ko.md) · [공개 계획](ROADMAP.md)

**첫 목표는 사용자가 요청한 할인 알림 한 건을 정확하게 전달하는 것입니다.** 사용자는 퀸 매트리스가 이번 주 안에 배송비까지 70만 원 이하로 내려가면 한 번만 알려 달라고 합니다. 판매자는 상품 정보가 바뀌었다는 사실만 보냅니다. 개인 에이전트가 최신 총액과 재고, 요청의 유효기간을 확인한 뒤 알릴지 결정합니다. 사용자가 관심을 보이거나 구매를 미룬 것만으로 알림 권한을 얻지는 않습니다.

PAO의 첫 연구 질문은 이렇습니다. **상품, 사용자 요청과 조회 예산이 같을 때, 판매자가 정보를 제공하는 방식에 따라 유효한 알림을 제때 받는 비율과 원치 않는 알림 수가 어떻게 달라질까요?** 여기서 유효한 알림은 재고가 있는 정확한 옵션의 실결제액을 사용자가 요청한 범위 안에서, 허용한 횟수만큼, 실제 구매 가능한 시간 안에 받은 경우입니다.

## 포장비가 바뀌는 1초에 무엇을 확인할까요?

[실제 매장과 격리 화면 147건 비교](docs/settle.ko.html) · [시험 매장 설정](pilot/settle.ko.md) · [기기·매장 보완 예제](pilot/settle-device.ko.md) · [실험과 도입 판단](research/settle.ko.md)

새 실험에서는 판매자가 기존 목록에 편집 예상 시간을 담았습니다. 가격 표시 HTML에 정해진 한글로 쓴 경우와 별도 숫자 필드에 담은 경우 모두 11번 중 7번 맞혔습니다. 마지막 카트에서 편집 여부까지 확인하니 잘못된 표시가 3건에서 1건으로 줄었습니다. 기기 마감에 맞춰 기다린 후속 9가지 상황에서는 기기만으로도 6건을 맞혔고 판매자 확인을 더해도 6건이었습니다. 한 매장에서 이 효과를 측정할 때는 기기 대기부터 비교하세요.

## 판매자가 저장 전에 알려 주면 무엇이 달라질까요?

[100개 화면 기록과 알림 비용 계산기](docs/notice.ko.html) · [매장과 기기 연결](pilot/notice.ko.md) · [실험 결과](research/notice.ko.md) · [공개 가격 재생](research/notice-history.ko.md) · [추가 기간 검증](research/notice-summer.ko.md)

준비된 기기가 저장을 기다렸다 배송지를 보내면 포장비 인상 때 이미 고른 상품을 취소하는 대신 다른 상품을 고를 수 있습니다. 짧은 기회에는 대기를 생략하고, 충분한 여유가 있으면 600ms 안에서 저장 확인을 기다렸습니다. 17번의 기회 중 완료 신호만 받으면 13번, 편집 시작도 받으면 12번을 맞혔습니다. 잘못된 표시는 각각 2번과 1번이었습니다. 두 신호를 잃고 저장까지 늦어지면 둘 다 틀렸습니다.

## 알림을 기다리는 동안 가격이 바뀐다면?

[42개 매장·화면 기록과 시간 실험](docs/handoff.ko.html) · [기기 연결 실습](pilot/handoff.ko.md) · [HTML과 구조화 데이터 비교](research/handoff.ko.md) · [품절 후 화면](research/handoff-display.ko.md)

화면이 준비될 때까지 배송지 입력을 미뤄 봤습니다. 매장 요청은 방법마다 총 23번이었습니다. 적격 4건 중 일찍 확인하면 1건, 기다렸다 배송지를 입력하면 4건, 기다렸다 처음부터 조회해도 4건을 맞혔습니다. 최종 확인 직후 포장비가 오르면 세 방법 모두 틀렸습니다. 목록만 먼저 읽고 기다리면 기기가 거절했을 때 빈 카트도 만들지 않습니다. 비교 화면에서 인터넷 없이 실습 ZIP을 받을 수 있습니다.

## 마지막 한 개를 100개 카트에 담았다면?

[5초 마감 실습](docs/scarcity.ko.html) · [매장 관측](research/scarcity-woo.ko.md) · [서비스 간 배분과 한계](research/scarcity.ko.md) · [설치 없는 실습](pilot/scarcity.ko.md)

재고 1개인 임시 매장에서 100개 카트가 모두 10만 원을 확인했지만 예약된 수량은 0개였습니다. 품절된 뒤에도 기존 카트에 이전 총액이 남았습니다. 순차 알림에 따로 동의한 경우에만 매장이 정한 첫 알림 수를 여러 서비스가 공유하는 방식을 시험합니다. 5초 안에 실제로 확인할 수 있는 인원은 한 번에 처리할 수 있는 카트 수에 달렸습니다.

## 매장이 추가 정보를 보내도 일반 고객의 부담을 줄일 수 있을까?

[도입 비율과 전송량 계산](docs/next.ko.html#packing-cost) · [설치 실습](pilot/packing.ko.md) · [31개 화면과 실제 HTTP 통신](research/select.ko.md) · [공개 주문 86,611건과 10배 조건](research/select-scale.ko.md)

포장비를 요청한 에이전트에만 보내는 Select를 추가했습니다. 임시 매장에서 기존 기기는 기능을 끈 때와 같은 50,640바이트를 주고받았습니다. 사용하는 기기에서 전체 공개 대비 HTTP 전송량은 4.95% 줄었고, 최우선 상품을 3번 모두 표시했습니다. 네 상황을 각 한 번씩 확인한 결과입니다. 실제 매장의 채택률과 구매 효과는 미확인입니다. 판본별 측정 범위와 미상 요금 처리 변경은 [연구 기록](research/select.ko.md)에 있습니다.

## 상품을 담는 동안 포장비가 바뀐다면?

[상황별 비교와 실행 파일](docs/next.ko.html#packing) · [설치와 동의](pilot/packing.ko.md) · [화면·전송 비용](research/packing.ko.md) · [배송비 실거래 자료](research/parcel-history-rank.ko.md)

기존에 쓰는 빈 카트의 배송지 응답으로 상품을 고르고, 담은 뒤 다른 후보도 다시 대조합니다. 격리 매장 10개 기회에서 가격 HTML만 읽으면 4회, 목록의 포장비까지 읽으면 7회, 담기 직전 재선택과 마지막 순위 대조로 9회 최우선 상품이 표시됐습니다. 마지막 한 건은 순위가 뒤집힌 경우만 카트 한 번을 더 허용한 추가 실험에서 확인했습니다. 기존 판독기를 그대로 두면 포장비를 공개해도 선택 개선 없이 응답이 커졌습니다.

## 여러 후보 중 하나만 사고 싶다면?

[매장 상황 바꿔 보기](docs/next.ko.html#bouquet) · [후보 목록 만들기](docs/next.ko.html#bouquet-setup) · [로컬 실습](pilot/bouquet.ko.md) · [전체 결과와 한계](research/bouquet.ko.md)

사용자가 적은 선호 순서대로 조건에 맞는 첫 상품을 한 번만 알립니다. 시작 공지가 없어도 같은 매장의 목록을 한 번 읽고 비회원 카트 한 번으로 배송 포함 총액을 대조합니다. 격리 실험에서 최우선 상품을 제때 표시한 횟수는 8건 중 가격만 읽으면 3건, 정상가에서 할인으로 바뀐 시각과 마감까지 읽으면 7건이었습니다. 카트에만 보이는 포장비가 한 건을 막았습니다. [선호 순서와 추가 조회](research/bouquet-policy.ko.md), [매장 부하](research/bouquet-woo.ko.md), [가상 목록](research/bouquet-interest.ko.md), [새 판매자 6곳](research/bouquet-history.ko.md)에서 다른 조건도 확인했습니다.

## 저녁까지 기다려도 되는 할인일까?

[마감과 확인 시각 바꿔 보기](docs/next.ko.html#evening) · [실험 결과](research/evening.ko.md) · [로컬 실습](pilot/evening.ko.md) · [마감 한 번 더 확인하기](pilot/evening-refresh.ko.md)

사용자가 원하는 시각을 먼저 정하고, 일찍 끝나는 행사만 별도로 허용한 범위에서 앞당깁니다. 매장의 수정 신호가 누락된 실험에서 세 기기가 같은 상품 응답을 한 번씩 받았습니다. 원하는 때에 확인하고 배송 포함 10만 원을 표시한 경우는 가격만 썼을 때 5건 중 2건, 가격 옆 마감을 읽거나 API 마감을 읽었을 때 각각 4건이었습니다. 조회 뒤 다시 단축된 행사는 셋 다 놓쳤습니다. 실제 고객 효과는 아직 모릅니다.

## 일정을 앞당겼을 때 마지막 조회를 쓸까?

[12개 변경 일정과 도입 계산기](docs/next.ko.html#retime) · [로컬 실습](pilot/retime.ko.md) · [실측과 해석](research/retime.ko.md) · [매장 저장](research/retime-woo.ko.md) · [공개 이력](research/retime-history.ko.md) · [조회 정책](research/retime-policy.ko.md)

예약이 바뀌면 매장이 원래 시각과 바뀐 시각을 서명해 보냅니다. 기기는 사용자가 허용한 다음 조회를 앞당길 수 있습니다. 한 번 남은 조회는 기본적으로 지킵니다. 2초에 수정한 시험에서는 조회 주기를 4초로 잡아도 적격 6건을 모두 잡았지만, 변경을 늦춘 추가 4건에서는 전부 놓쳤습니다. 한 번만 남겨 둔 조회까지 옮기면 그 4건을 잡았고, 원래 일정으로 돌아온 시험에서는 기회를 잃었습니다.

## 예약한 할인을 놓치지 않으려면

[8개 일정 비교](docs/next.ko.html#agenda) · [Agenda 설치](pilot/agenda.ko.md) · [도입 판단](research/agenda.ko.md) · [매장 작업과 실제 가격](research/agenda-woo.ko.md) · [실제 예고와 가격 이력](research/agenda-history.ko.md) · [브라우저 타이머](research/agenda-timer.ko.md)

매장이 WooCommerce에 입력한 예약에서 다음 확인 시각을 읽습니다. 개인 에이전트는 등록 이후 두 번의 조회를 언제 쓸지 정하고, 실제 할인과 배송 포함 합계를 확인한 뒤 한 번만 알립니다. 시작이 앞당겨지거나 매장 작업이 늦어져도 가능한지 비교해 보세요. 첫 회차 전체를 놓친 경우는 아래 Ledger가 다룹니다.

## 첫 할인을 놓쳤다면 다음에도 알려야 할까요?

[직접 조건 바꾸기](docs/next.ko.html#ledger) · [Ledger 설치](pilot/ledger.ko.md) · [결과와 도입 기준](research/ledger.ko.md) · [실제 가격 이력](research/ledger-history.ko.md) · [개인 요금](research/ledger-woo.ko.md) · [MQTT 비용](research/ledger-broker.ko.md)

기기가 꺼져 있는 동안 10만 원 행사가 끝나고 같은 가격으로 다시 시작했습니다. 사용자가 첫 기회만 원했다면 지금은 조용해야 합니다. 앞선 가격이 100,001원이었다면 처음 10만 원에 든 회차는 지금입니다. 격리 매장 실험 다섯 번에서 최신 행사만 보면 세 번, 직전 한 회차만 보면 한 번 잘못 알렸습니다. 판매자가 종료 이력을 함께 주면 필요한 두 번만 알렸습니다. 첫 기회라는 조건이 없는 감시에는 아래 Next가 더 간단합니다.

## 저장 뒤 새로 시작한 할인만 알려 주려면

[Next 비교 화면](docs/next.ko.html) · [매장과 기기 실습](pilot/next.ko.md) · [검증과 적용 범위](research/next.ko.md) · [판매자 수정](research/next-woo.ko.md) · [실제 가격 이력](research/next-history.ko.md) · [등록 비용](research/next-interest.ko.md)

같은 10만 원 할인 두 번 사이의 정상가 공지가 빠지면 새 할인인지 화면만으로 구분하기 어렵습니다. 네 임시 매장에서 새 행사가 열린 세 번 중 기본 가격 HTML은 한 번, 판매자가 할인 직전의 정상가 확인 시각과 ID를 함께 주면 HTML과 JSON 모두 세 번 정확히 알렸습니다. 첫 후보가 생길 때까지 개인 카트를 만들지 않는 방식입니다. 처음부터 한도 안인지 확인하려는 요청에는 최초 확인이 따로 필요합니다.

## 같은 가격으로 다시 시작한 할인도 구분할 수 있을까?

[행사 연장·취소 비교](docs/stream.ko.html#cutoff) · [Cutoff 실습](pilot/cutoff.ko.md) · [검증과 도입 계획](research/cutoff.ko.md) · [가격 이력](research/cutoff-history.ko.md) · [브라우저](research/cutoff-browser.ko.md) · [카트 조회 중 변경](research/cutoff-woo.ko.md)

격리 매장에서 연장 공지가 늦게 오자 마감만 읽은 기기는 같은 할인에 두 번 알렸습니다. 행사 ID와 시각을 함께 받은 기기는 다음 할인까지 따로 알렸습니다. 두 번까지 허용한 세 시험에서 서로 다른 여섯 기회 중 3초 이상 보인 건수는 총액만 읽으면 2건, 행사 정보까지 읽으면 HTML과 JSON 각각 5건이었습니다. 실제 사용자가 읽거나 구매했는지는 측정하지 않았습니다.

## 6초 안에 배송료까지 다시 확인하려면

[마감과 요청 비용 비교](docs/stream.ko.html#sprint) · [Sprint 실습](pilot/sprint.ko.md) · [화면 실측](research/sprint.ko.md) · [동시 확인](research/sprint-woo.ko.md) · [배송 오류 재현](research/sprint-drift.ko.md) · [가격 이력](research/sprint-history.ko.md)

100명이 동시에 확인하는 시험에서 6초 안에 개인 합계를 확인한 건수는 새 카트 144/400건, 전용 카트에서 배송료를 다시 계산하면 334/400건이었습니다. 첫 준비에 17~18초가 걸렸습니다. 별도 대조에서 기존 카트만 다시 읽으면 70건 중 26건의 가격이 틀렸습니다. 이미 최초 확인에 동의했고 120초 안에 다시 확인할 이유가 있는 짧은 행사부터 시험하세요.

## 같은 변경을 여러 에이전트가 기다린다면

[알림과 비용 직접 비교](docs/stream.ko.html) · [공유 수신함 실습](pilot/stream.ko.md) · [화면과 카트 측정](research/stream.ko.md) · [실제 관심 중첩](research/stream-interest.ko.md) · [동시 확인 한계](research/stream-woo.ko.md) · [100개 MQTT 연결](research/stream-bridge.ko.md)

동일한 변경 시각과 확인 예산으로 시험한 두 매장에서 기존 HTML은 여덟 기회 중 네 번, 배송 포함 합계를 추가한 HTML과 총액 JSON은 각각 여덟 번 표시했습니다. 판매자가 직접 발송하는 횟수를 줄여도 기기까지 중계하면 전체 비용은 늘 수 있습니다. 이미 여러 감시를 맡은 운영자라면 [전달 단가를 바꿔 비교](docs/stream.ko.html#cost)해 보세요.

## 저장 회신을 받았는데도 다음 알림이 빠진다면

[저장·표시·비용 비교](docs/bell.ko.html#ack) · [회신 도구 실습](pilot/ack.ko.md) · [두 매장 실험](research/ack.ko.md) · [WooCommerce 웹훅](research/ack-woo.ko.md) · [Node-RED 중단 시험](research/ack-bridge.ko.md) · [유실 비용](research/ack-history.ko.md)

기기가 할인 종료를 저장한 뒤 읽지 못하면 다음에 같은 가격으로 내려간 사실을 놓칩니다. 저장을 마친 뒤에만 회신하고 재시작하면 수신함을 다시 읽도록 연결하세요. 회신에는 기기의 관심 한도와 알림 결과를 넣지 않습니다. 누락이 없는 경로에서는 한 번만 보내는 방식이 가장 저렴했습니다.

## 네 번 확인해서 두 할인을 모두 알릴 수 있을까

[신호·표시 시각·유실 비용 비교](docs/bell.ko.html) · [기기용 Bell 실습](pilot/bell.ko.md) · [화면 실측](research/bell.ko.md) · [가격 이력 재생](research/bell-history.ko.md) · [재전달 비용](research/bell-recover.ko.md)

시험 매장이 같은 시각에 같은 상품의 변경 사실을 알릴 때 총액 한 필드만 추가했습니다. 첫 매장에서 기기당 카트 네 번으로 변경 사실만 받으면 한 번, 합계를 받으면 두 번 모두 마감 전에 표시했습니다. 7초마다 페이지를 방문해도 두 번 표시됐지만 행동할 시간은 더 짧았습니다. 전송 지연과 누락이 결과를 뒤집는 경우도 직접 비교할 수 있습니다.

## 상품 가격이 그대로일 때 포장비 면제를 알릴 수 있을까

[매장과 기기의 확인 비용 비교](docs/lead.ko.html#counter) · [WooCommerce 시험 도구](pilot/counter.ko.md) · [기기 24개 실측](research/counter.ko.md) · [어떤 상품부터 적용할까](research/counter-history.ko.md) · [배송 규칙이 늦게 바뀐다면](research/counter-expiry.ko.md)

같은 기기가 7초마다 확인할 때 원래 상품 페이지에서는 포장비 면제 두 번을 놓쳤고, 판매자가 변경 직후 게시한 비회원 합계를 읽으면 두 번 모두 표시했습니다. 8~9초짜리 행사를 30초마다 확인하면 모든 방식이 놓쳤습니다. 먼저 배송 규칙과 유효 기간을 공개하고, 계산할 수 없는 추가비는 개인 확인이 많이 겹치는 상품부터 시험하세요.

## 우리 매장은 어느 확인에서 할인을 놓칠까

[우리 매장 금액으로 대조하기](docs/lead.ko.html#audit) · [24개 기기 실험과 도입 순서](research/mismatch.ko.md) · [배송료 변경 검증](research/mismatch-woo.ko.md)

같은 상품을 방문한 순서대로 공개 합계와 실제 카트 합계를 적으면 네 방식이 몇 번째 방문에서 확인하고 알렸을지 기기 안에서 비교합니다. 시험 매장이 게시 지연을 30초에서 7초로 줄이자 기존 방식으로도 두 할인 모두 마감 전 화면에 표시됐습니다. 추가 확인은 매장에 따라 뒤의 기회를 잃을 수 있어 선택 사항으로 남겼습니다.

## 행사 시각을 모르는 에이전트의 자동 확인

[실시간 기기와 지연 비교](docs/lead.ko.html#poll) · [WooCommerce 연결 방법](pilot/store-clock.ko.md) · [실측 근거와 한계](research/unsignalled.ko.md)

같은 장바구니 확인 4회로 일반 HTML은 두 번 중 한 번, 배송료를 담은 JSON-LD와 합계 한 줄은 각각 두 번 표시했습니다. 기존 한국어 배송 규칙을 읽는 기기도 두 번 성공했습니다. 두 번째 시험에서 조회 간격과 게시 지연이 각각 30초가 되자 일반 HTML이 두 번, 한 줄이 한 번으로 뒤집혔습니다. 매장의 갱신 속도와 기존 판독기를 함께 비교하세요.

## 같은 가격으로 돌아온 두 번째 할인

[알림 한 번과 두 번 비교](docs/lead.ko.html#revisit) · [기기용 도구 사용법](pilot/revisit.ko.md) · [실시간 실험과 도입 기준](research/revisit.ko.md) · [비용 비교](research/revisit-scale.ko.md)

같은 시험 매장에서 배송비까지 10만 원이 된 두 번의 할인을 관측했습니다. 에이전트를 매번 다시 시작하고 첫 확인을 23초 늦춰도, 새 HTML과 JSON을 받아 장바구니를 확인하면 둘 다 표시했습니다. 첫 파일만 쓰면 두 번 다 놓쳤습니다. 한 번만 허용한 경우 두 번째에는 조용했습니다. 실제 사용자 반응은 아직 측정하지 않았습니다.

## 실제 기기 화면까지 비교한 결과

[판매자 가격표 만들기](docs/lead.ko.html) · [기기 표시 비교](docs/lead.ko.html#proof) · [설치 없이 실습하기](pilot/lead.ko.md) · [실험 보고서](research/lead.ko.md)

OpenClaw에서 1,536자씩 두 번까지 읽을 때 100종 모두에 같은 한도를 준 경우, 일반 문장 HTML은 60건 중 6건, 배송 포함 합계순은 60건을 마감 전에 한 번 표시했습니다. 관심 상품을 20종으로 제한하고 더 싼 관심 밖 상품을 추가하면 합계순은 40건을 모두 놓쳤습니다. 이때 매장이 관심 목록을 미리 알고 만든 표는 40건을 표시했습니다. 별도 시험에서는 기기가 전체 JSON을 먼저 걸러 40건 모두 표시했습니다. 실제 도구와 격리 화면, 합성 할인 시각을 사용했고 사용자 열람이나 구매는 측정하지 않았습니다.

## 상품 데이터의 순서와 확인 주기를 바꿔 본 결과

[변경 주기별 비교 16가지](docs/pin.ko.html#trail) · [같은 할인에 연결한 브라우저 4개](research/trail.ko.md) · [OpenClaw 대조](research/trail-agent.ko.md) · [공개 이력 검산](research/trail-history.ko.md)

OpenClaw가 1,536자씩 두 번 읽을 수 있을 때, 같은 HTML에서 바뀐 상품을 먼저 배치하자 유효한 72건 중 금액까지 재확인한 후보가 20건에서 60건으로 늘었습니다. 개인 에이전트에는 최근 변경 행을 최대 16개까지 제공할 수 있습니다. 1분 사이에 판본이 두 번 바뀌어도 같은 파일로 이어서 확인합니다. 3분 할인 누락을 줄이는 데에는 매장의 원본 대조 주기도 중요했습니다. 실사용자의 수신과 구매 효과는 아직 확인하지 않았습니다.

## 배송비만 내려도 알림을 받을 수 있을까

[변경 신호 비교 10가지](docs/pin.ko.html#pulse) · [로컬 매장 연결](pilot/pin.ko.md) · [실제 화면과 재생 결과](research/pulse.ko.md) · [조회와 저장 SQL](research/pulse-sql.ko.md)

임시 매장에서 상품가 97,000원을 유지한 채 배송료가 4,000원에서 3,000원으로 내려갔습니다. 재시작한 브라우저가 10만 원 한도에 들어온 상품 한 건을 격리 화면에 표시했습니다. 100명이 한 상품씩 지켜보는 별도 1시간 모형에서 변경 신호를 사용하면 매장 API 호출이 6,102회에서 217회로 줄었습니다. 기기 요청은 202회 늘었습니다. 변경 기록이 빠진 3분 할인은 두 건 다 놓쳤습니다. **직접 확인이 기본입니다.** 변경이 드물고 감시 수요가 겹치는 실험 매장에서만 새 모드를 선택하세요.

## 여러 에이전트가 한 매장을 지켜보면

[매장과 기기의 비용 계산](docs/pin.ko.html#board) · [시험 발행과 확인](pilot/pin.ko.md) · [가격표 실험과 반례](research/board.ko.md) · [공개 행동 자료의 관심 분포 분석](research/board-history.ko.md)

매장 하나가 상품 100개의 배송 포함 예상액을 한꺼번에 제공하고 기기가 알림 후보를 다시 확인하게 했습니다. 100명이 한 상품씩 1시간 지켜보는 모형에서 매장 API 호출은 6,102회에서 564회로 줄었지만, 10초마다 가격표를 만들면 데이터베이스 조회와 기기의 전송량이 늘었습니다. 직접 확인이 기본값입니다. [OpenClaw에 전달한 시험 가격표](research/board-read.ko.md)는 4,096자 설정에서 짧은 HTML과 일반 텍스트로 100개를 한 번에 전달했습니다.

## 배송료까지 합해 목표가에 들어왔는지 확인하려면

[1원 차이 직접 비교](docs/pin.ko.html#delivery) · [판매자와 구매자 실습](pilot/pin.ko.md) · [실험과 한계](research/parcel.ko.md)

임시 매장에서 97,000원짜리 상품을 1원 내리자 무료 배송 조건이 깨져 합계가 100,999원이 됐습니다. 배송 포함 예상액을 선택한 Chromium 확장은 두 차례에 걸쳐 상품 6개를 알렸습니다. 상세 화면의 금액은 별도의 비회원 장바구니와 일치했습니다. 판매자용 확장은 로컬 매장에서만 동작하며, 판매자가 공개하지 않은 포장비나 주소별 예외는 놓칠 수 있습니다. 기본 상품가 감시는 판매자의 추가 설치 없이 쓸 수 있습니다.

## 상품 주소만 있을 때 다음 가격 인하를 확인하려면

[한 매장 전용 확장 만들기](docs/pin.ko.html) · [설치와 삭제](pilot/pin.ko.md) · [실제 화면과 요청 수](research/pin.ko.md) · [주소를 잘못 읽은 사례](research/url-woo.ko.md) · [OpenClaw 응답 잘림](research/url-agent.ko.md) · [가격 이력 분석](research/url-history.ko.md)

공개 상품 주소를 입력하고 개인 한도를 승인하면 매장 탭을 닫아도 비회원 상품가를 확인합니다. 임시 매장의 100개 상품 등록과 첫 재확인에서 하나씩 읽을 때와 같은 77개를 380회에서 4회로 줄여 조회했습니다. 전송한 응답 본문은 거의 같았습니다. 별도 Chromium 프로필용 실험이며, 실제 배송 포함 금액과 구매 가능 여부는 확인해야 합니다.

## 내 매장에 저장한 할인 공지부터 확인하기

[에이전트용 조회 계획 만들기](docs/activation.ko.html) · [실제 할인 시작과 기기 표시 비교](research/activation.ko.md) · [상품 목록이 늦어지는 구간](research/activation-woo.ko.md) · [이전 가격이 다시 나타나는 경우](research/activation-agent.ko.md) · [시작일을 미리 확인할 수 있었던 매장](research/activation-history.ko.md)

임시 매장과 격리한 Linux 화면에서 할인 시작에만 확인하면 6건 중 1건, 중간과 마지막 기회에 다시 확인하면 5건이 정확히 표시됐습니다. 장바구니에서 현재 행사 번호까지 확인한 방식은 설명에 옛 가격이 남은 마지막 한 건도 잡았습니다. 시작을 미리 알 수 없다면 관심 상품 ID를 묶어 현재 가격부터 읽으세요.

[공지 만들고 다시 검사하기](docs/return.ko.html) · [복사하거나 파일로 실습하기](pilot/return.ko.md) · [발행 권한과 판독기 비교](research/return-card.ko.md) · [OpenClaw 재시작](research/return-agent.ko.md) · [대기 알림 취소](research/return-native.ko.md) · [타 판매자 4곳의 이력](research/return-history.ko.md) · [다음 기간 대조](research/return-more.ko.md)

[새 매장 문구 60개](research/unseen.ko.md) 중 후속 28개를 평가했습니다. 재방문 때 정확한 후보는 일반 HTML 148/224, 첫 가격을 아는 경우 206/224, 필드 속성과 행사 번호 앞 `#` 방식이 각각 224/224였습니다. [임시 WooCommerce에 저장한 글](research/unseen-store.ko.md)에서는 기호 한 글자도 유지됐습니다. [상품 설명의 위치](research/placement.ko.md)와 [저장 후의 실제 판매가와 마감](research/store-return.ko.md)을 함께 확인하세요. [예약 할인 공지의 판독](research/unseen-agent.ko.md)이 성공한 시점에 실제로 할인 중인 상품은 없었습니다.

같은 내용을 표시하는 다섯 가지 공지를 실제 WordPress에 저장하고 에이전트를 다시 시작했습니다. 기본 문장만 아는 경우, 글쓴이 계정에서 일반 HTML과 JSON-LD를 추가한 글은 유효한 기회 12건 중 각각 3건, 전용 속성이 남은 글은 12건 모두 화면에 표시됐습니다. 네 문장 양식을 모두 아는 경우 다섯 형식 모두 12건을 찾았습니다. 매장과 에이전트 사이에서 어떤 정보가 사라지는지 먼저 확인하세요. 합성 견적과 격리된 화면으로 실험했습니다.

## 연장된 할인과 새 행사를 어떻게 구분할까요?

[같은 가격으로 두 경우 비교하기](docs/window.ko.html) · [매장과 에이전트 실습](pilot/window.ko.md) · [실제 할인 이력](research/change-history.ko.md) · [변경분 복구와 비용](research/end-patch.ko.md) · [모델과 규칙 비교](research/change-agent.ko.md) · [매장·에이전트 도입 계획](research/change-adoption.ko.md)

사용자가 이번 행사에만 동의했다면 판매자가 기한을 늘려도 사용자의 알림 승인 기간은 그대로입니다. WooCommerce의 [기본 상품 정보](research/change-end-woo.ko.md)에서 최신 할인 마감을 얻고, 최종 배송비를 확인할 때 같은 행사인지 다시 확인합니다. [두 임시 매장의 44개 판정](research/cart-window.ko.md)에서 최신 공개 시각과 장바구니로 유효한 10건을 찾았으나 다른 행사도 8건 허용했습니다. 행사 번호를 함께 검사하면 유효한 10건만 남았습니다. 실제 알림 도달은 별도로 확인해야 합니다.

## 알림을 받고도 구매할 시간이 남을까요?

[마지막 조회 시각 계산하기](docs/mobile.ko.html) · [에이전트와 Android 실습](pilot/mobile.ko.md) · [과거 가격 비교](research/mobile-timing.ko.md) · [기기 실험](research/mobile.ko.md)

[같은 공지에 JSON을 붙인 실험](research/mobile-notice.ko.md)에서 정해진 HTML 문구를 정확히 읽으면 23,040쌍의 판단이 같았습니다. 공지와 최신 판 번호가 함께 늦었을 때는 두 방식 모두 가격을 틀렸습니다. 실제 [식료품점 쿠폰을 활용한 재생](research/mobile-retail.ko.md)과 [행사별 공유 비용](research/mobile-retail-share.ko.md)으로 사용자에게 필요한 시간과 기존 캐시가 결과에 미치는 영향을 확인하세요.

## 브라우저를 닫은 동안에는 누가 확인할까요?

[설치 없이 두 실험 비교](docs/closed.ko.html) · [직접 검산](pilot/closed.ko.md) · [세 실험의 조건과 결과](research/closed.ko.md) · [재방문 이력](research/closed-history.ko.md) · [푸시 알림 기록](research/closed-messages.ko.md) · [도입 전략](research/closed-adoption.ko.md)

브라우저에서 한 번 맡긴 요청을 기기의 별도 에이전트가 처리했습니다. 격리된 실험에서 구매 가능한 9가지 상황 중 브라우저만 사용하면 2건, 별도 에이전트는 6건이 제때 표시됐습니다. 개인 견적은 3회와 8회였습니다. 상품 가격이 같아도 무료 배송을 판정하는 시점이 바뀌면 결제액은 달라집니다. 배송 공지를 아예 놓쳤을 때와 운영체제가 표시를 미룬 경우도 함께 비교합니다.

## 브라우저를 다시 열어도 할인 한 건을 받을 수 있을까요?

[설치 없이 두 실행 비교](docs/browser.ko.html) · [오프라인 확장 실습](pilot/browser.ko.md) · [가상 화면 기록](research/floor-browser.ko.md) · [판매자가 보장할 수 있는 금액](research/floor-seller.ko.md) · [개인 확인이 밀릴 때](research/floor-history.ko.md) · [기존 플랫폼 도입 조사](research/floor-adoption.ko.md)

모의 할인을 한 번 승인하고 확장 창을 닫아 보세요. 브라우저가 다시 열리면 남은 기회에 배송비와 쿠폰을 확인합니다. 처음 확인한 금액이 비싸더라도 마지막 기회가 남을 수 있습니다. 화면에서 공지와 배송표가 같이 뒤처진 경우와 새 판에 틀린 금액이 실린 경우를 비교할 수 있습니다.

## 개인 견적을 생략해도 될 때를 어떻게 알까요?

[네 가지 배송 상황을 직접 비교](docs/mqtt.ko.html#private) · [세 임시 매장 실측](research/quote-wire.ko.md) · [기본 UCP](research/quote-ucp.ko.md) · [장바구니 갱신](research/quote-reuse.ko.md) · [과거 가격과 가상 쿠폰](research/quote-filter.ko.md) · [매장 연동 방법](research/quote-adoption.ko.md)

판매자가 보장한 최저 결제액도 사용자 한도를 넘을 때만 개인 조회를 생략합니다. 모의 후보 128건 중 82건이 조건에 맞았고 모두 확인했습니다. 실험용 견적과 선별을 함께 쓰면 개인 HTTP 전송량이 58,056바이트였습니다. 기본 장바구니 묶음으로 전원을 확인하면 10.66배, 기본 UCP로 전원을 확인하면 4.55배, 같은 선별을 UCP에도 적용하면 2.91배였습니다. 이전 배송표를 그대로 믿는 오류 사례는 30건을 놓쳤습니다. 실제 표시율과 매출은 별도 검증이 필요합니다.

## 공지 한 건을 받아 여러 에이전트가 각자 확인한다면

[전송량 계산기와 실습 ZIP](docs/mqtt.ko.html) · [WooCommerce에서 개인 화면까지](research/mqtt.ko.md) · [Node-RED 실습](pilot/mqtt.ko.md) · [판매자 복구](research/mqtt-origin.ko.md) · [도입 조건](research/mqtt-adoption.ko.md)

128개 감시가 같은 조명을 볼 때 한 수신기에서 분배하면 같은 후보 64명을 고르면서 공개 MQTT 전송량은 27,959바이트에서 400바이트로 줄었습니다. 개인 견적마다 1KiB를 넣으면 차이는 1.42배입니다. 별도 임시 매장에서 Node-RED와 개인 장바구니를 연결해 두 행사에서 95,000원 화면을 확인했습니다. 승인 취소 뒤에는 개인 견적을 요청하지 않았습니다.

## 처음 방문한 매장의 다음 할인도 찾을 수 있을까요?

[구독 실험과 실행 ZIP](docs/subscribe.ko.html) · [판매자와 에이전트 실습](pilot/subscribe.ko.md) · [화면 256건 분석](research/subscription.ko.md) · [WordPress 연동](research/sub-native.ko.md) · [전송량 비교](research/sub-cost.ko.md) · [복귀 조건 282가지](research/sub-return.ko.md)

늦게 시작한 모의 할인 12건에서 마지막 조회 후 감시를 끝내면 4건, 마감 직전까지 새 공지를 기다리면 11건이 화면에 나타났습니다. 두 방식 모두 공개 요청은 64회였고, 후자는 개인 장바구니를 7회 더 확인했습니다. 마지막 조회가 끝난 뒤 시작하고 공지까지 누락된 한 건은 두 방식 모두 놓쳤습니다.

## 기존 쿠폰을 다시 입력하지 않고 쓸 수 있을까요?

[배송 조건 변경 재생](docs/promotions.ko.html) · [설치 없는 실습](pilot/promotions.ko.md) · [두 번의 대조 실험](research/promotions.ko.md) · [효과가 사라지는 예산](research/promo-budget.ko.md)

초기 공지와 정정을 한 통씩 받고 한 번만 조회할 때, 최대 할인 쿠폰은 12건 중 1건, 배송 조건까지 반영한 HTML은 12건 모두 화면에서 확인했습니다. 합성 행사마다 12장 중 딱 한 장만 통과하도록 만들었습니다. 두 실험을 합쳐 HTML과 같은 내용에 JSON을 추가한 방식은 각각 24건 중 23건이 확인됐습니다.

## 가격이 그대로인데 쿠폰이 생겼다면

[쿠폰과 배송비 비교](docs/perks.ko.html) · [공개 조건 발행과 개인 선별](pilot/perks.ko.md) · [행사 32회와 후속 12회](research/perk.ko.md) · [기본 웹훅의 한계](research/perk-native.ko.md) · [도입 기준](research/adoption.ko.md)

11만 원짜리 조명에 2만 원 쿠폰을 쓰면 배송비가 붙어 105,000원, 1만 원 쿠폰을 쓰면 무료 배송으로 10만 원입니다. 임시 매장 기본 행사 24회에서 최대 할인 한 장만 확인하면 6회, 배송비까지 계산한 HTML과 같은 내용에 JSON을 더한 방식은 각각 23회 제때 표시가 확인됐습니다. 두 방식에서 각각 한 화면은 관측이 불충분했습니다. 승인 범위와 한도는 기기에만 남깁니다.

## 공지를 보냈는데 쿠폰이 바뀌었다면

[전달 순서와 지연 비교](docs/perks.ko.html#resume) · [정정 공지 실습](pilot/resend.ko.md) · [발송 후 28회와 후속 15회](research/resend.ko.md) · [OpenClaw 재시작](research/resend-openclaw.ko.md)

회의 중에 쿠폰이 바뀌면 가장 늦게 온 메일이 예전 가격을 보여 줄 수 있습니다. 기본 20회 중 알림 대상 15건에서 도착 순 HTML은 9건, 메일과 페이지 중 최신판은 12건을 가상 화면에서 확인했습니다. 두 곳 모두 늦을 때는 다음 조회 시각이 중요했습니다.

## 잠든 사이 재입고 공지를 놓쳤다면

[누락과 비용 비교](docs/catchup.ko.html) · [기존 매장 응답으로 실습](pilot/option-updates.ko.md) · [32회 매장 실험](research/fresh.ko.md) · [공개 가격 127만여 행](research/fresh-history.ko.md)

크기 24개에 각각 승인 한 건을 둔 실험에서 가장 안정적이었던 방식은 소식을 받을 때마다 최신 공개 목록을 한 번 읽고, 대상만 장바구니에서 확인하는 것이었습니다. 일반 조건 24회에서 모든 승인 직접 확인은 견적 576회, 최신 목록 선별은 24회로 같은 24건을 제때 표시했습니다. 전체 HTML도 24건을 표시했지만 공지 직후 다시 가격이 바뀐 두 예외에서는 모두 놓쳤습니다. 임시 매장과 가상 화면을 사용했습니다.

## 퀸이나 킹 중 조건에 맞는 하나만 알려 달라면

[옵션과 결제액 비교](docs/variants.ko.html) · [한 번만 알리기 실습](pilot/variants.ko.md) · [매장 실험 40회](research/variant.ko.md) · [공개 상품 분석](research/variant-supply.ko.md) · [도입 기준](research/adoption.ko.md)

현재 배송 조건을 알면 상품가가 더 비싼 킹이 배송비까지 11,000원 더 싸다는 사실을 확인할 수 있습니다. 일반 조건에서 장바구니를 최대 한 번 확인할 때 제때 표시된 알림은 상품가 순 14/22회, 같은 문구에 JSON-LD 추가 14/22회, 배송 조건을 반영한 결제액 순 22/22회였습니다. 예외 상황에서는 결제액 순 2/5회, 승인 옵션을 모두 확인하면 5/5회였습니다. 가상 화면에서 관찰한 결과입니다.

## 관심 상품이 메일 맨 뒤에 있다면

[가격표 길이 검사기](docs/digest.ko.html) · [판매자와 에이전트 실습](pilot/digest.ko.md) · [매장 실험 40회](research/digest.ko.md) · [실제 판독 경로](research/digest-reader.ko.md) · [공개 기록 5개월](research/digest-demand.ko.md)

상품 384개와 본문 20,000바이트 한도에서 기한 내 정확한 화면 표시는 일반 HTML 14/16회, 문장마다 JSON-LD 추가 3/16회, 공통 마감과 표 16/16회였습니다. 상품 48개 또는 본문 전체를 읽은 조건에서는 다섯 형식 모두 각각 4/4회였습니다. 기기에서 원문을 받을 수 있으면 관심 상품부터 고르고, 그렇지 않으면 매장이 보낸 본문이 어디서 잘리는지 확인합니다.

## 여러 상품의 배송비가 한꺼번에 바뀐다면

[공지 비교와 비용 계산기](docs/rules.ko.html) · [판매자 실습](pilot/rule-notice.ko.md) · [개인 확인 후보](pilot/rule-watch.ko.md) · [관측 결과와 한계](research/rule-mail.ko.md)

재측정에서 배송 규칙만 바뀐 20회는 일반 HTML 묶음과 누락 복구가 있는 변경 공지가 모두 제때 표시됐습니다. 상품 192개의 변경 공지 크기는 HTML 묶음의 1/48.3이지만 첫 가격표를 포함하면 1/3.94입니다. 예외 실험에서 예전 가격을 그대로 쓰면 적격 인하 4건을 모두 놓쳤습니다. [공개 상품 46,445개](research/rule-catalog.ko.md)를 확인한 결과도 반영해 매장이 같은 조건을 명시한 상품만 묶습니다.

## 가격은 그대로인데 무료 배송이 시작된다면

[예비 조회를 남긴 후속 실험](docs/inbox.ko.html#guard) · [배송 변경 28회와 후속 16회](research/change.ko.md) · [판매자와 에이전트 실습](pilot/shipping-update.ko.md) · [매장 설정 경로](research/adoption-shipping.ko.md) · [연속 장애 후 복구](research/reconnect-history.ko.md)

매장에서는 상품가, 배송비, 무료 배송 기준과 쿠폰 적용 순서를 공지합니다. 에이전트는 개인 한도로 후보를 고른 후 현재 결제액을 다시 확인합니다. 무관한 변경이 먼저 온 8건에서 매번 확인하면 두 번의 조회를 미리 써서 모두 놓쳤습니다. 후보 선별은 8건을 전부 잡았습니다. 반대로 지연·누락이 섞인 예외 10건에서는 변경 공지만 기다리면 4건, 기존 예고와 예비 조회는 8건을 표시했습니다. 모두 임시 매장과 가상 화면 결과입니다.

## 시작을 몰랐던 할인에서도 제때 알릴까요?

[두 번의 견적을 어디에 쓸지 비교](docs/inbox.ko.html) · [불시 할인 32회와 순서 대조 8회](research/surprise.ko.md) · [메일 양식 검사](docs/offer-line.ko.html) · [조회 계획](pilot/surprise-plan.ko.md) · [공통 가격 공지의 범위](research/surprise-bands.ko.md)

임시 매장의 무료 배송 시점이 예고와 맞았던 24건에서, 고정 조회 두 번은 8건, 메일 직후와 2초 뒤 조회는 12건, 메일 속 배송 확인 시각과 예비 조회를 조합하면 24건 모두 기한 안에 한 번 표시됐습니다. 예고 오류와 발송 누락 등이 있는 8건 중 적격 6건에서는 고정 조회가 4건, 결합이 3건이었습니다. 문장에 같은 값을 time 요소로 더한 두 경로는 같은 초에 같은 결제액을 확인했습니다.

## 가격 메일이 도착했는데 왜 놓쳤을까요?

[메일부터 화면까지 직접 비교](docs/inbox.ko.html) · [24회 매장 실험](research/inbox.ko.md) · [실습](pilot/inbox.ko.md) · [메일 판독 실험](research/inbox-reader.ko.md)

‘매장 실험 24쌍’을 누르면 같은 메일이 에이전트에 도달한 뒤의 차이를 볼 수 있습니다. 임시 매장과 가상 화면에서 적격 20건 중 수신함 한 번 조회는 6건, 접속 직후 누락분 확인과 새 메일 대기는 15건에 미확인 1건이었습니다. 상품과 기한을 이미 아는 경우 기본 HTML과 JSON-LD 추가 모두 16건을 저장했습니다. 일정을 아는 에이전트가 메일 없이 3.9초에 결제액을 확인해도 20건 전부 제때 표시됐습니다.

판매자는 [상품 공지 생성기](docs/offer-line.ko.html)의 한 줄을 격리된 시험 메일의 일반 텍스트 첫 줄에 넣고 판독 결과를 대조할 수 있습니다. 실제 이용자, 외부 메일과 주문은 사용하지 않았습니다.

## 우리 매장의 기존 가격 알림으로 충분할까요?

[두 행사 비교표](docs/compare.ko.html) · [실습](pilot/compare.ko.md) · [상품가 구간 계산](pilot/price-bands.ko.md) · [플러그인 실험](research/mail.ko.md) · [공개 가격 재생](research/mail-history.ko.md)

임시 매장에서 기존 가격 메일이 만들어진 시점에 개인 에이전트를 깨우면 배송비 포함 조건에 맞는 15건 중 7건이 제때 표시됐습니다. 첫 확인에 실패한 뒤 한 번 더 확인하면 11건, 메일과 독립적으로 두 구간을 확인하면 15건이었습니다. 실제 메일 전송은 차단했고 가상 화면에서 측정했습니다. [배송 약관의 적용 시점을 모를 때](research/mail-bands.ko.md) 확인할 가격 구간도 계산할 수 있습니다.

## 같은 사용자가 다음 할인에서도 밀릴까요?

[반복 행사 점검 도구](docs/turns.ko.html) · [다음 견적 배정](pilot/turns-queue.ko.md) · [실측과 가정](research/turns.ko.md) · [4개월의 관심 기록](research/turns-interest.ko.md) · [요청 비용](research/turns-batch.ko.md)

임시 매장에서 여섯 번씩 할인했을 때 적격 감시 84건 중 일반 HTML과 같은 가격을 담은 JSON-LD 추가는 각각 48건이 제때 표시됐습니다. 쿠폰 적용 전후의 지역별 무료 배송 기준으로 견적 순서를 정하면 75건, 발행 번호가 다를 때 공개 정보를 두 번 더 확인하면 78건이었습니다. 실제 기기에서 확인한 성과는 아직 없습니다.

## 10만 개의 감시가 같은 할인을 발견하면

[공동 조회 계산기](docs/pool.ko.html) · [판매자용 실습](pilot/pool.ko.md) · [35회 예약 할인과 화면 280개](research/pool.ko.md) · [관심 상품이 겹치는 범위](research/pool-interest.ko.md) · [NGINX 실험](research/pool-cache.ko.md)

같은 상품을 100명이 동시에 조회한 로컬 시험에서 공개 원본 요청은 300회에서 3회로 줄었지만 개인 견적을 포함하면 400회에서 103회였습니다. 가상 감시 10만 건에 견적 8건씩을 허용한 네 행사에서 일반 HTML과 같은 가격 JSON-LD 추가는 각각 11건, 지역별 배송 안내는 24건, 별도 표본으로 점검하면 28건이 기한 안에 표시됐습니다. 32개 확인 기회 중의 결과입니다. 안내가 정확한 세 행사에서는 문구만 쓰는 편이 매회 한 건씩 더 표시했습니다.

## 쿠폰을 쓰면 오히려 더 비싸질까요?

10만 원 상품에 1만 원 쿠폰을 쓰면 무료 배송을 잃어 10만 5천 원이 될 수 있습니다. [쿠폰 비교기](docs/basket.ko.html)에서 기준을 바꿔 보고 [판매자와 에이전트 실습](pilot/basket.ko.md)으로 네 가지 견적을 확인하세요.

[임시 매장 비교](research/basket.ko.md)에서 같은 가격을 JSON-LD에 추가해도 제때 나타난 알림은 19/21건으로 같았습니다. 별도 장바구니에서 쿠폰을 적용하고 필요하면 제거해 최저액을 확인한 표시는 첫 실행 18건, 반복 21건이었습니다. [장바구니 조회의 영향](research/basket-drift.ko.md) · [OpenClaw 본문 144건](research/basket-clients.ko.md) · [두 달의 가격 이력](research/basket-history.ko.md)

## 세 번만 요청할 수 있다면

[구독과 직접 확인 비교](docs/relay.ko.html) · [판매자와 에이전트 실습](pilot/relay.ko.md) · [화면 168개와 후속 88개](research/relay.ko.md) · [WooCommerce 변경 감지](research/relay-hooks.ko.md) · [재접속 실험](research/relay-browser.ko.md) · [가전·식료품 비용](research/relay-cost.ko.md)

두 번의 공개 페이지 확인 뒤 후보일 때 결제액을 확인하면 18건 중 9건이 제때 표시됐습니다. JSON-LD를 더해도 9건이었습니다. 가격과 배송 변경을 한 연결에서 받고 공개가가 한도에 들어올 수 있을 때만 장바구니를 확인하면 16건이었습니다. 매장 쪽에서 변경을 알아내는 비용과 연결을 유지하는 비용도 함께 따져 보세요.

## 에이전트가 다시 열어도 예전 가격이 나온다면

[재조회 시각 계산기](docs/wake.ko.html) · [판매자와 에이전트 실습](pilot/wake.ko.md) · [가상 화면 160개](research/wake.ko.md) · [OpenClaw 판독](research/boundary-reader.ko.md) · [브라우저 정정 실험](research/boundary-chromium.ko.md) · [실제 가격 이력](research/boundary-history.ko.md)

정상 일정 9건을 두 번씩 더 확인할 수 있을 때 고정 조회는 6건을 제때 표시했습니다. 같은 HTML의 캐시 수명을 다음 가격 변경까지로 줄이면 수신함에는 9건이 저장됐고 화면에서는 8건을 확인했습니다. 하나는 픽셀 판독이 불확실했습니다. JSON-LD만 덧붙여도 저장 건수는 같았습니다. 일정이 바뀔 수 있으므로 정기 조회를 유지하고 원본 가격과 실제 결제액을 다시 확인하세요.

## 짧은 할인을 놓쳤다면 어디부터 확인할까요?

[판매자용 사이트맵 진단](docs/sitemap.ko.html) · [3분 실습](pilot/directory.ko.md) · [288개 화면과 대조](research/sitemap.ko.md) · [여러 판매처의 가격 변동](research/directory-transfer.ko.md) · [관심 상품 5~500개](research/directory-small.ko.md)

상품 100개 중 4개만 읽을 시간에 한 상품의 가격을 내려 봤습니다. 25회 중 순환 조회는 1회, 사이트맵의 수정 시각으로 순서를 바꾸면 24회가 정확히 한 번 표시됐고 각각 한 화면은 판독이 불확실했습니다. 이미 묶음 HTML이나 Store API가 있다면 먼저 쓰세요. 두 방법 모두 25회를 확인했고 조회도 적었습니다. 예약 할인은 시작 시각에 수정 기록이 그대로일 수 있습니다.

## 처음 보는 상품 페이지에서도 기한이 읽힐까요?

[판매자용 상품 공지 만들기](docs/offer-line.ko.html) · [224개 가상 화면과 원본 대조](docs/holdout.ko.html) · [실습](pilot/holdout.ko.md) · [근거와 한계](research/holdout.ko.md) · [수집 도구별 차이](research/holdout-adoption.ko.md)

새 매장 양식 8개에서 원본 HTML을 읽으면 3건, 같은 화면에 JSON-LD를 더하면 8건의 정확한 알림이 제때 표시됐습니다. OpenClaw가 추출한 본문에서는 양쪽 모두 2건이었고, 사전 합의한 요약문을 더하면 6건이었습니다. 고객 에이전트가 무엇을 받는지 확인한 뒤, 기한과 상품 코드가 누락되는 매장에서만 필요한 변경을 시험하세요.

## 수신함에 저장한 뒤 화면에 뜨기 전에 멈춘다면

[가상 화면 128건과 재시도 비용 비교](docs/resume.ko.html) · [3분 실습](pilot/resume.ko.md) · [측정 방법과 원본](research/resume.ko.md) · [브라우저 실험](research/resume-owner.ko.md)

두 번째 확인까지 유효했던 12건 중 새로 저장할 때만 알리면 4건, 표시 직전에 한 번만 시도권을 기록하면 9건이 제때 한 번 표시됐습니다. 후자는 2건을 놓쳤고 1건은 판독 불가였습니다. 재검사 후 완료 기록이 없을 때 재시도하면 10건이 성공했지만 2건은 두 번 표시됐습니다. JSON-LD를 추가한 쪽만 성공한 쌍은 확인되지 않았습니다. 실제 고객의 기기 수신은 검증 전입니다.

## 수신함에 저장하기 전에 에이전트가 재시작된다면

[가상 화면 128개 비교와 스킬 다운로드](docs/agent.ko.html#recovery) · [수신기 실습](pilot/agent.ko.md) · [근거와 실패 사례](research/receipts.ko.md) · [판매자 도입 비교](research/receipt-market.ko.md)

초기 출력이 유실되거나 인계가 중단된 6건은 재확인과 수신함 중복 방지를 함께 적용해 복구했습니다. 재시도 기회가 있던 12건을 모두 잡았고 첫 기회만 있던 3건은 놓쳤습니다. 같은 HTML에 JSON-LD를 추가했을 때도 결과는 같았습니다. 이 실험은 기기에서 독립적으로 관찰한 가상 알림을 채점합니다. 실제 고객의 수신은 확인하지 않았습니다.

## 에이전트 스킬로 배송비가 바뀐 순간 확인하기

[스킬 ZIP 받기와 48개 조건 비교](docs/agent.ko.html) · [직접 설치하고 실습하기](pilot/agent.ko.md) · [실험 결과](research/skill.ko.md) · [과거 가격 이력](research/skill-history.ko.md)

가상 매장에 등록한 48건 중 조건을 충족한 20건을 각각 한 번 기록했습니다. 이 중 4건은 공개 상품가가 그대로일 때 새 개인 견적을 읽어야 확인할 수 있었습니다. OpenClaw와 Hermes에서 지정한 실행 도구로 데모를 돌렸고, Codex에서는 스킬 목록을 확인한 뒤 별도로 실행했습니다. 100초 실습에서 명령 실행은 100회에서 한 번으로 줄었습니다. 실제 알림 수신이나 비용을 측정한 결과는 없습니다.

## 짧은 할인 하나를 100개 상품에서 찾기

[20회 실험과 묶음 크기 계산기](docs/sweep-report.ko.html) · [4분 실습](pilot/sweep.ko.md) · [비교와 한계](research/sweep.ko.md) · [HTTP/2 전송 실측](research/h2-choice.ko.md)

한 차례에 10건까지 조회한 가상 매장 실험에서 한 상품씩 읽으면 정상 행사 10건 중 2건, 100개를 묶은 HTML과 기존 Store API는 각각 10건을 잡았습니다. JSON-LD를 추가해도 두 HTML 방식의 성공 수는 같았습니다. 묶음 HTML을 이미 읽을 수 있다면 우선 현 방식을 활용하세요. 별도 시험에서는 공개 가격이 그대로여도 배송료가 바뀌면 새 개인 견적을 따로 판단해야 했습니다.

## 같은 할인에도 사람마다 결제액이 다를 때

[16명의 알림과 비용 비교](docs/personal-report.ko.html) · [3분 실습](pilot/personal.ko.md) · [매장별 요청 수 계산](pilot/read-cost.ko.md) · [관측 결과](research/personal.ko.md)

한 상품의 배송 기준이 바뀌자 사전 공지로 확인 대상을 고른 방식은 8건 중 3건을 놓쳤습니다. 행사 시작 때 한 번 더 읽으면 8건 모두 가상 화면에 정확히 표시됐습니다. 두 방식 모두 같은 HTML에 구조화 정보를 더해도 성공 수는 같았습니다. 세 조건을 합쳐 개별 조회와 비교하면 재확인 후 선별한 방식은 등록 뒤 공개 조회 96회를 9회로, 개인 확인 45회를 19회로 줄이면서 적격 16건을 모두 표시했습니다. [과거 클릭 분포와 압축 전송량](research/page-cost.ko.md)에서는 어느 조건에서 여러 상품을 묶는 것이 유리한지 확인할 수 있습니다.

## 매장이 일정을 정정했을 때

[184개 화면과 에이전트 채점 실습](docs/recheck-report.ko.html) · [개발자용 실습 안내](pilot/recheck.ko.md) · [관측과 한계](research/recheck.ko.md) · [동시 조회 비용](research/recheck-load.ko.md)

매장이 최초 공지를 고친 적격 행사 11건에서 그 공지를 그대로 두면 가상 화면의 엄격 통과는 5건이었습니다. 정해진 시각에 두 번 다시 읽거나 변경을 두 번 기다리면 각각 10건이었습니다. 같은 HTML에 Offer를 붙여도 동일했습니다. 매장이 일정을 여러 번 바꿀 때와 매우 이른 행사에는 실패 방식이 달랐습니다. 별도 64개 감시 시험에서는 공개 공지만 공유해 추가 요청을 128회에서 2회로 줄였습니다. 실제 매장과 기기의 채택 효과는 확인 전입니다.

## 에이전트가 실제로 읽은 공지

[가상 화면 112건 비교와 공지 파일 받기](docs/announcement-report.ko.html) · [매장 한 상품으로 점검](pilot/announcement.ko.md) · [실험 방법과 한계](research/announcements.ko.md)

OpenClaw가 본문을 추출한 뒤에는 같은 한국어 문구에 time이나 JSON-LD를 붙인 세 방식의 조회 시각이 같았습니다. 예고와 일치한 10개 행사에서 짧은 단일 상품 HTML과 Markdown은 각각 9건이 엄격한 화면 검사를 통과했고 1건은 미상입니다. 예고가 바뀐 2건은 두 방식 모두 놓쳤습니다. 아래 원본 HTML 실험과 판독 경로가 다릅니다.

## 할인 시간을 알려 주면 더 잘 전달될까

[판매자용 시작 문구 만들기](docs/start-card.ko.html) · [가상 행사 24건 직접 비교](docs/start-report.ko.html) · [전체 결과와 한계](research/start.ko.md) · [옵션별 대조 절차](pilot/sale-times.ko.md)

시작 시각을 미리 공개한 행사에서 같은 문구에 예정 시각 JSON-LD를 붙이면 가상 화면의 엄격 통과 수가 8건 중 6건에서 8건으로 늘었습니다. HTML time 또는 한국어 문구를 해석하는 판독기도 8건이었습니다. 기본 JSON-LD에는 시작 시각이 미리 들어 있지 않아 기본 HTML과 같은 4건이었습니다. 예고가 달라진 5건에서 처음 공지의 JSON-LD만 믿으면 2건에 그쳤습니다.

## 매장과 에이전트가 함께 확인할 첫 행사

[화면 520장으로 실습하기](docs/frames.ko.html) · [매장 저장값 대조](pilot/merchant-join.ko.md) · [검사와 재사용 측정](pilot/merchant-reuse.ko.md) · [실험 운영자 안내](pilot/START.ko.md)

가상 매장 5곳에서 1,500개 상품을 대조했습니다. 저장된 일정만 다시 읽으면 [원본과 다른 270건과 빠진 상품 30건](research/merchant-rehearsal.ko.md)을 모두 놓쳤습니다. 원래 계획을 보존한 뒤 초 단위로 비교하면 270건을 구별할 수 있습니다. 누락은 권한과 원본을 별도로 확인합니다.

[같은 일정으로 조회를 재생](research/watch-budget.ko.md)했을 때 시작 시각이 정확하면 상품별 요청이 600,576회에서 2,940회로 줄었습니다. 98개씩 묶을 수 있다면 11,446회에서 1,395회로 줄었습니다. 비용이 줄어든 이유는 에이전트가 할인 시작 시각을 미리 알았기 때문입니다. 실제 기기 수신과 판매자의 다음 행사 재사용은 아직 검증하지 않았습니다.

## 재할인 소식이 새 글로 읽힐까

[공개 피드 두 개 비교 및 예시 저장](docs/updates-report.ko.html) · [실험 결과](research/updates.ko.md) · [첫 매장 실습](pilot/feed-check.ko.md)

같은 상품 주소에 JSON-LD를 추가한 것만으로는 Blogwatcher가 가격 인하를 새 글로 인식하지 못했습니다. 변경마다 별도 공지 주소를 주면 RSS, Atom과 HTML 링크 모두 가상 행사 8건 중 5건에서 제때 화면에 표시됐습니다. 일반 HTML의 본문을 비교한 별도 대조도 5건이었습니다. 매장이 실제 적용을 확인하고 전용 피드를 직접 지정한 후속 실험에서는 유효한 11건 중 10건을 잡았고 같은 검증을 거친 본문 비교는 9건이었습니다. 실제 구매자의 기기와 매장 재사용은 미확인입니다.

## 100명이 동시에 확인하면 더 빨리 알 수 있을까

[매장 수치로 계산하기](docs/cohort-report.ko.html) · [100명 실측](research/cohort.ko.md) · [1,500건 HTTP 실험](research/public-burst.ko.md) · [구매 기록 분석](research/catalog-overlap.ko.md)

같은 100개 상품과 배송 조건을 매번 한 번만 읽고 개인 예산으로 확인할 대상을 고르자, 두 가상 매장에서 SQL이 352,314회에서 26,648회로 줄었습니다. 그러나 100명 모두가 대상이면 3초 전에 보관함에 기록한 수가 48명에서 36명으로 줄었습니다. 후속 실험에서 10명만 대상이면 두 번 모두 선별한 쪽이 1초 안에 10명을 확인했습니다. 실제 기기 표시와 매장의 자발적 재사용은 아직 확인하지 못했습니다.

## 쿠폰이 배송비보다 작으면 어떻게 될까

[배송비와 할인 알림 점검](docs/zone-report.ko.html) · [두 지역과 가상 화면 실험](research/zone-delivery.ko.md) · [매장 시험 안내](pilot/zone-check.ko.md)

상품가 10만 원에서 1만 원 쿠폰을 쓰면 무료 배송을 잃어 오히려 5천 원 더 들 수 있습니다. 계산기에서 쿠폰 사용이 필수인지 선택하고, 무료 배송 최소액과 배송료를 입력해 보세요. [두 지역 장바구니 비교](research/zone-coupon.ko.md)와 [에이전트의 확인 순서](tools/zone_quote.py)를 검증했습니다. 이 도구는 설치 없이 로컬에서 동작하며 실제 매장을 변경하지 않습니다.

OpenClaw로 읽은 본문에서는 숨은 JSON이 사라졌습니다. 유효한 가상 행사 6건에서 지역 문구 감지기는 일반 페이지와 JSON 추가 페이지 모두 1건을 제때 표시했습니다. 표시한 요약과 설명을 함께 대조한 경로는 4건, 매장 전용 해석기는 5건, 장바구니를 매번 확인한 경로는 6건이었습니다. 뒤 세 경로는 판단 방식 또는 비용도 달랐습니다.

## 상품 가격이 그대로인데도 알림이 필요한 때

1만 원 쿠폰을 반드시 쓰는 조건으로 가상 WooCommerce 매장에서 무료 배송 기준을 바꾸자 같은 상품의 결제 총액이 105,000원에서 90,000원으로 떨어졌습니다. 상품가만 보면 이 기회를 놓쳤습니다. 배송 조건 변경도 알려 주자 두 실험을 합쳐 등록 뒤 장바구니 확인을 48회에서 4회로 줄이면서 매번 확인한 경우와 같은 시점에 한 번 기록했습니다. 신호를 한 번 놓쳐도 현재 배송 조건 번호를 계속 제공하자 다음 관측에서 복구했습니다. 판매자가 설정을 읽은 56회와 실기기 전달 여부는 따로 봐야 합니다.

[첫 다운로드와 신호 누락을 바꿔 보기](docs/refresh-report.ko.html) · [가격표와 배송 조건 실험](research/price-refresh.ko.md) · [로컬 변경분 도구](tools/woo_delta.py)

## 같은 가격표를 여러 에이전트가 읽는다면

[한도별 비교 화면](docs/price-report.ko.html) · [가격표 플러그인 설치와 검증](research/woo-prices.ko.md) · [시간별 가상 화면 기록](results/woo-price-trial.json)

격리된 로컬 WooCommerce에서 판매자가 SKU를 한 번 고르면 30분 동안 요청 시점의 가격표를 제공합니다. OpenClaw의 출력을 4,096자로 제한하자 짧은 상품 코드에서 기존 API는 7개, 가격표 JSON은 62개, 같은 가격표를 텍스트로 받으면 시험 상한인 100개를 끝까지 읽었습니다. 긴 SKU에서는 41개까지 줄었습니다. 14초 할인 두 건은 텍스트 가격표와 단일 상품 HTML 모두 제때 알렸습니다. 가상 매장과 화면을 썼으며 실제 도입률은 아직 측정하지 않았습니다.

## 할인 전 가격이 계속 보이는 이유

[한국어 실험 보고서](docs/fresh-report.ko.html) · [판매자 가격표 생성과 개인 장바구니 후보 선별](research/woo-list.ko.md) · [실험 방법과 기록](research/freshness.md)

에이전트가 가격을 저장한 다음 실제 시험 매장에 14초 할인을 만들었습니다. 상품 편집 시각만 검사하면 예약 작업이 늦은 행사 전체를 놓쳤습니다. 현재 본문이 달라질 때만 다시 받는 방식은 적격 행사 두 건 모두 제때 알렸습니다. 첫 장바구니 확인까지 매번 새로 받는 방식보다 전송 본문이 3.48~5.49배 작았습니다. JSON-LD만 바꾼 12쌍은 화면 판정이 모두 같았습니다.

공개 가격표는 원화 상품 240개에서 기존 일괄 조회와 같은 후보 89개를 찾았습니다. 압축 전에는 약 17배, gzip을 적용하면 약 2.3배 작았습니다. 아래 명령은 예시 가격표가 유효한 가상 시각에 장바구니 확인 대상을 고릅니다.

```sh
python3 -B -m tools.woo_list review examples/woo-watch.json examples/woo-list.json --market lab-kr --at 1907557290 --max-age 60
```

## 에이전트가 실제로 읽은 행사 문구 확인하기

[알림 비교 보고서](docs/slot-report.ko.html) · [행사 안내 생성기와 본문 대조](docs/sale-note.ko.html) · [매장 적용 방법](research/woo-note.ko.md) · [실험 설계와 원자료](research/slots.md)

같은 할인 안내 32건을 각각 다섯 가지 HTML로 작성했습니다. OpenClaw의 본문 추출기를 거치면 JSON-LD를 추가한 페이지와 일반 페이지의 결과가 32건 모두 같았습니다. 화면에서 똑같아 보이는 행사 요약도 일반 문단은 32건 모두 남았고 보조 영역은 모두 빠졌습니다. 생성기에 실제 에이전트가 읽은 텍스트를 붙여 넣으면 해당 SKU의 행사 문구가 사라졌거나 달라졌는지 확인할 수 있습니다.

재시작 후 가격을 한 번 확인하는 실험에서 Qwen3 1.7B가 행사 종료 전에 알린 횟수는 일반 HTML 16/24건, JSON-LD 추가 15/24건, 상품별 24시간제 요약 추가 24/24건이었습니다. 같은 요약을 본 0.6B 모델은 전부 판독을 보류했고 고정 예약 덕분에 8/24건이 표시됐습니다. 측정에는 가상 상품과 격리된 리눅스 화면을 사용했습니다.

## 매장에 저장된 행사 일정 확인하기

[테스트 매장 설치와 사용법](research/woo-preflight.ko.md) · [UTC 변환기](docs/woo.ko.html) · [두 행사 도입 실험](pilot/merchant-reuse.ko.md)

WooCommerce → OfferWatch에서 원래 계획과 저장된 시작·종료 시각을 100개씩 대조합니다. 임시 매장 5곳의 합성 사례 500건에서 시각이 어긋난 333건을 모두 찾았고 167건에는 날짜 오경보가 없었습니다. 이 중 계획과 저장 구간이 전혀 겹치지 않은 21건을 우선 표시합니다. 직접 상품을 고치거나 고객에게 알림을 보내는 기능은 없습니다.

## 미리 알리지 않은 할인 찾기

[한국어 사용법과 예제](research/discovery.ko.md) · [24개 가상 화면 실험](research/discovery.md) · [240개 상품 조회 비용](research/woo-batch.md)

에이전트가 구독을 저장하고 종료한 뒤 판매자가 할인 시각을 정했습니다. 예약 작업이 종료 뒤에 실행된 매장에서도 상품 ID를 묶어 현재가를 읽으면 행사 중에 9만 원을 발견했습니다. 할인 목록과 가격 필터는 이 기회를 놓쳤습니다. 일반 HTML과 같은 페이지에 기본 JSON-LD를 추가한 경우에는 모두 성공했습니다.

[OpenClaw와 WooCommerce 연결 실험](research/woo-live.md)에서는 가격이 10만 원으로 유지되는 동안 무료 배송 기준만 바꿨습니다. 별도 게이트웨이가 총액 14만 원, 10만 5천 원, 9만 원을 읽고 마지막 한 번만 로컬 모형 서버를 호출했습니다. 실제 사용자 전송은 껐습니다.

관심 상품 240개 조회를 3회로 묶으면 두 시험 매장에서 각각 후보 89개를 모두 찾았습니다. 처리 시간은 1.77~2.14배 빨라졌습니다. 아래 명령은 외부 연결 없이 예시 응답에서 장바구니 재확인 대상을 고릅니다.

```bash
python3 -B -m tools.woo_watch review examples/woo-watch.json examples/woo-response.json
```

## WooCommerce 행사 시작 전에 잘못된 알림 줄이기

[할인 시각 검사기 열기](docs/woo.ko.html) · [한국어 사용법](research/woo.ko.md) · [실험과 재현 방법](research/woo.md)

서울 매장에 오전 10시 할인을 입력했는데 오전 1시로 저장됐습니다. 종료도 9시간 빨라져 행사 길이만 보면 알 수 없었습니다. WordPress 7.2와 WooCommerce 11.4.1을 설치한 임시 매장 5곳에서 의도한 두 시각과 일치한 경우가 원본 60/110건, UTC 보정본 110/110건이었습니다. 여러 형식을 의도적으로 고른 시험입니다.

10만 원 상품에 1원 쿠폰을 적용하면 무료 배송이 사라져 114,999원이 되기도 했습니다. 40개 장바구니 조건에 배송 안내 두 문구를 적용했습니다. 문구 한 개만 읽는 판독기는 판매자가 같은 조건을 구조화해서 추가하면 정확한 후보가 15건에서 30건으로 늘었습니다. 두 문구를 읽는 판독기는 양쪽 모두 30건이었습니다. [실시간 1분 행사](results/woo-window.json)를 반복해 [가상 화면 8개](results/woo-screens.json) 중 7개에 정확한 9만 원이 종료 전에 한 번씩 표시된 것을 확인했습니다. 고객의 기기나 주문은 사용하지 않았습니다.

## ‘지금보다 20% 더 내려가면’ 직접 확인하기

[한글 가격 검사기 열기](docs/discount.ko.html) · [판매자와 개발자용 실행 방법](research/drop.ko.md) · [공개 가격 630만 행의 분석](research/store-prices.md)

정가가 10만 원이고 현재 가격이 8만 원이면 요청한 알림 기준은 64,000원입니다. 공개된 세 행사에서 등록 가격과 행사 중 가격을 비교할 수 있던 738,712쌍 중 할인 표시만 따르면 82,358건이 이 요청과 맞지 않았습니다. 이미 가격이 내려간 것까지 확인해도 1,921건이 남았습니다. 새 기능은 등록 당시 배송비 포함 금액으로 상한을 한 번만 정해 둡니다.

판매자 공지와 공개 가격을 대조한 [일본 사례](research/publisher.md)에서는 행사 중 66건이 모두 일치했고, 종료 후에도 22건 중 14건이 같은 할인가였습니다. [식료품점 쿠폰 실험](research/coupons.md)에서는 전체 상품 연결과 발표 당일의 선택이 이후 쿠폰 사용과 얼마나 겹치는지 분석했습니다. 실제 알림이 구매를 늘렸는지는 아직 알 수 없습니다.

## 알림이 실제로 화면에 나타난 시각 확인하기

[한국어 실험 보고서 열기](docs/native.ko.html) · [측정 방법과 원자료](research/native.md) · [내 관측 기록 비교하기](research/native-evidence.md)

매장 탭과 최초 에이전트를 종료하고 저장한 예약을 복원했습니다. 격리한 Linux 화면의 재측정 40건에서 ‘할인 시간’이라는 문구를 모르는 판독기는 HTML만 읽을 때 10건 중 6건, JSON-LD를 추가하면 8건을 제때 표시했습니다. 문구를 읽는 판독기는 양쪽 모두 8건이었습니다. 가격 반영이 늦어지면 정확한 예약도 행사 시작을 놓칠 수 있습니다.

**12배가 나온 조건도 확인했습니다.** 2초짜리 행사에 대해 32초 중 한 번 확인하는 시각을 1초씩 바꿨습니다. 같은 조회 예산으로 문구를 놓친 판독기는 2/32에서 24/32로, 문구를 읽는 판독기는 24/32에서 24/32로 바뀌었습니다. 두 판독기가 절반씩이면 1.85배로 계산됩니다. 실제 분포는 아직 모릅니다. [원본 기록](results/native-phase-calendar.json)

알림을 미리 맡겨 두면 만료, 철회, 가격 인상 뒤에 이전 가격이 표시된 경우가 15건 중 15건이었습니다. 표시가 가능해진 시점에 다시 확인하면 0건이었습니다. 실제 고객의 기기 수신, 열람과 구매는 아직 측정하지 않았습니다.

## 2분짜리 행사에서 일정 정보가 도움이 되는 조건

[한국어로 조회 시각 바꿔 보기](docs/timing.html?lang=ko) · [A/B 실험 방법](research/opening.md) · [초 단위 검증](research/opening-stress.md)

판매자가 화면에 적은 행사 기간은 그대로 두고 같은 시각을 JSON-LD에 추가했습니다. 두 에이전트 모두 행사 안내문 한 번과 현재 가격 최대 네 번을 읽을 수 있습니다. 화면의 일정을 해석하지 못하는 에이전트는 행사 시작에 맞춰 한 번을 옮길 수 있었습니다. 제때 시작하는 모의 행사 720건에서 유효한 표시가 4건에서 720건으로 늘었습니다. 두 가지 화면 문구를 이미 읽는 에이전트는 양쪽 모두 720건이었습니다.

1. **가격 반영 지연을 30초로** 설정하면 같은 조회가 너무 일러 360개 시작 시각을 모두 놓칩니다. **시작 후 조회까지**를 30초로 바꾸면 결과가 달라집니다.
2. 초기화하고 **표시 가격과 결제액 불일치**를 선택하세요. 같은 페이지 재조회와 독립 결제 확인을 비교합니다. 결제 정보가 정확해도 확인 직후 철회된 가격은 틀릴 수 있습니다.
3. 실제 상품의 일정은 아래 입력란에서 별도로 검사합니다. [일정 판독기](research/window.md)는 시작과 종료 시각만 돌려줍니다. [예약 조회](research/schedule.md)는 명시적으로 허용한 구독에 한 번만 배정됩니다. [로컬 MCP 연동](research/opening-bridge.md)은 재시작 뒤 행사 전에 확인된 가격과 상한 초과 가격을 걸러냈습니다.

## 실제 가격 이력으로 비교한 조회 비용

| 관찰 자료 | 실험에서 확인한 결과 |
| --- | --- |
| [온라인 가전·말레이시아 생필품](research/grocery.md) | 가전 가격 재확인 16,629회로 6시간 뒤 10% 이상 반등한 653건 중 판매처 이력만 쓰면 192건, 급락도 고려하면 253건을 찾아냈습니다. 400건을 놓쳤습니다. |
| [프랑스 주유소](research/station-history.md) | 주유소별 일주일 관측 50,995건에서 변경 금액을 개인 에이전트가 걸러내자 주 7회 한도에서 현재 가격 조회가 308,231회에서 14,455회로 줄었습니다. 따로 생성한 변경 신호 123,732건은 별도 비용입니다. |
| [신호 누락과 지연](research/station-stress.md) | 15분 내 표시가 많도록 정기 조회 시각을 학습시키면 1,936건, 온전한 금액 신호를 사용하면 14,425건이었습니다. 신호에 오류가 섞이면 금액을 걸러내는 방식은 7,249건으로 줄어 모든 변경을 확인한 9,189건보다 낮았습니다. |

원본에 있는 가격과 변경 시각을 사용했습니다. 알림과 사용자 요청은 모의실험입니다. 실제 결제와 기기 수신은 별도로 관찰해야 합니다.

## 개발 중 · 행사 전에 OfferWatch Replay로 점검하기

[내 상품 페이지 검사하기](docs/replay.html?lang=ko#offer) · [입력 기준과 자동 검사](research/offer.md)

**저장한 HTML이나 JSON-LD 한 건으로 시작할 수 있습니다.** `python3 -B tools/pack_replay.py`를 실행한 뒤 `artifacts/OfferWatch-Check.ko.html`을 열면 한글 검사 양식이 바로 보입니다. 인터넷 연결이나 계정이 필요 없습니다.

1. ‘내 자료로 시작하기’를 누르고 개인정보를 제거한 페이지 소스, 옵션 코드, 조회 시각을 입력합니다. 정적 Product 정보만 읽습니다. 한국 원화 또는 미국 달러를 선택하세요. 해당 국가 안에서 배송비가 고정되고 세금과 필수 비용이 모두 반영된 경우에만 사용합니다.
2. ‘현재 정보 검사’로 상품 가격과 배송비를 분리해 확인합니다. ‘현재 값으로 수정안 채우기’를 누른 뒤 계획한 금액과 재고, 종료 시각을 수정합니다.
3. 별도로 확인한 결제 조건과 대조합니다. 여러 번 가격이 바뀌면 아래 재생기의 시간대별 기록을 사용하세요. 근거가 부족하면 미확인으로 둡니다. 시험용 JSON-LD에는 상한과 결제 기록이 들어가지 않습니다.

[공개 문서 상품 예시](research/offer-corpus.md)에 [가상 원화 조건](research/variant-transfer.md)을 적용한 다음 [원래 달러 가격](research/us-transfer.md)으로 다시 시험했습니다. 달러 예시 6건에 종료 시각만 넣자 6건 모두 총액을 읽었습니다. 구매 가능한 4건의 알림은 가상 결제액이 맞을 때 모두 정확했고 결제액이 1센트 높아지자 모두 틀렸습니다.

## 판매자 목록에서 에이전트 알림함까지

[과거 공개 웹 표본](research/market-sample.md)에서 상품 코드·가격·통화·재고가 있는 연결 87,827건 중 동일한 배송 조건에서 국가와 요금을 찾고 기한도 확인한 경우는 1건이었습니다. 사이트의 별도 정책은 빠질 수 있습니다. [날짜 해석 실험](research/market-dates.md)에서 판매자가 마지막 날의 의미와 시간대를 확정한다고 가정하면 해석 가능한 기한 수는 2,946건에서 59,594건으로 늘었습니다. 가장 큰 호스트를 제외하면 증가 폭은 20.23배에서 7.09배로 줄어듭니다. 기한 형식만 비교한 결과입니다.

- **판매자**는 [목록 진단](research/catalog-audit.md)에서 누락·충돌·정책 적용 전후를 확인한 뒤 [변환기](research/prepare-catalog.md)로 확정한 배송비와 종료 기준을 적용할 수 있습니다. 배송비가 없다고 무료로 처리하지 않습니다.
- **에이전트 개발자**는 [로컬 MCP 도구](research/catalog-stdio.md)에 옵션 코드와 통화만 보내 현재 총액을 읽을 수 있습니다. [Python과 Node 연동 실험](research/catalog-bridge.md)에서 재조회하지 않은 대조군은 철회된 가격을 기록했습니다. 정정을 확인한 쪽은 재시작 후에도 다음 유효한 가격만 한 번 기록했습니다. 휴대전화 수신은 측정하지 않았습니다.
- **연동 비용**은 [같은 가격을 읽을 때 필요한 데이터 크기](research/catalog-context.md)로 비교했습니다. 상품 500개의 전체 그래프는 107,734바이트, 도구를 이미 등록한 뒤의 요청과 결과는 500바이트였습니다. 매장이 한 상품만 제공하면 410바이트로 더 작았습니다.

아래 명령으로 [가상 매트리스 5종](examples/catalog-policy.json)을 점검할 수 있습니다. Python 3.10 이상과 Node.js 20 이상, 시스템 시간대 자료가 필요합니다.

~~~sh
python3 -B tools/catalog_audit.py examples/catalog-policy.json --observed-at 2030-01-01T09:00:00+09:00 --scope KRW-KR-all-in --through-zone Asia/Seoul --price-instant --fixed-shipping 20000
~~~

판매자가 한국 시각으로 마지막 날 전체를 인정하고, 시각까지 적은 값은 종료 순간이며, 일괄 배송비가 2만 원이라고 확인한 예시입니다. 해석 가능한 옵션은 2개에서 5개로 늘고, 조회 시점에 재고가 있고 유효한 옵션은 1개에서 3개로 늘어납니다. 품절 1개와 이미 종료된 1개는 제외합니다. 실제 상품에는 판매자가 확정한 조건만 적용하세요.

## 알림이 제때 표시됐는지 비교하기

[한글로 재생하기](docs/replay.html?lang=ko) · [판매자와 에이전트의 도입 계획](research/adoption.ko.md) · [Adobe 등 기존 서비스와 비교](research/positioning.md)

**판매자는 피드 수정으로 어떤 할인을 더 알릴 수 있는지, 에이전트 개발자는 어떤 잘못된 알림을 막아야 하는지 같은 예시로 확인할 수 있습니다.** 짧은 행사 예시에서 표시 지연을 24초에서 25초로 늘려 보세요. 조회 시점에 맞던 가격이 화면에 뜰 때 철회됩니다. 다섯 예시와 직접 불러온 자료는 브라우저 안에서 처리합니다.

| 직접 시험할 질문 | 확인한 결과와 한계 |
| --- | --- |
| [같은 HTML에 JSON-LD만 추가하면 도움이 될까?](research/markup.md) | 합성 이력에서 기회 324건 중 기존 문구만 읽던 판독기의 유효 알림은 78→111건, 두 문구를 읽던 판독기는 117→111건이었습니다. 후자는 잘못된 알림이 96건 늘었습니다. |
| [매장 탭을 닫고 나서 어떤 가격이 화면에 뜰까?](research/markup-browser.md) | Chromium에서 72건을 비교했습니다. 기존 문구가 보이면 먼저 쓰고 필요할 때만 구조화 정보를 읽자 7번의 기회에서 유효 표시가 3→4건이 됐습니다. 8건을 추가로 시험하니 같은 페이지를 재조회해도 두 출처가 함께 틀린 가격은 막지 못했습니다. |
| [모델이 배송비를 계산할 수 있을까?](research/markup-model.md) | 두 Qwen3 모델이 총 144번 판독했습니다. 일관된 예시에서 총액 등을 추가로 표시하자 두 모델 모두 기회 8건을 모두 찾았지만, 각각 잘못된 제안 3건이 남았습니다. |
| [마지막 가격 확인은 언제 해야 할까?](research/scale.md) | 새 합성 이력 100,800건에서 비용 공개·최신 견적·표시 1초 전 최종 확인을 함께 적용해 오알림이 143→10건으로 줄었습니다. 마지막 간격이 15초면 148건이었습니다. 재입고는 별도 43,200건에서 다시 시험했습니다. |
| [표시 시각을 그대로 두고 오알림을 줄일 수 있을까?](research/delivery.md) | 추가 72,000건에서 예정대로 표시될 때 마지막 조회를 14초 늦추자 오알림은 101→6건, 제때 도착한 유효 알림은 15,151건으로 같았습니다. 예정보다 더 늦어질 때 한 번만 재확인하는 정책도 별도 43,200건에서 시험했습니다. |
| [요청 100회를 한 번으로 줄일 수 있을까?](research/recovery-batch.md) | 같은 매장 상품 100개의 개별 승인된 복구 요청을 한 번에 보냈습니다. 상품 확인은 여전히 100건입니다. 일반 구독을 [공유할 때의 효과](research/fanout.md)는 상품이 얼마나 겹치는지에 따라 달라집니다. [공개 소매 주문 분석](research/retail.md)에는 실제 구독 기록이 없습니다. |

단일 HTML 파일을 만들거나 [매장 TSV 예시](research/catalog.md)로 배포 전 검사를 실행할 수 있습니다. 마지막 명령은 [일반 HTML과 구조화 정보의 현장 비교](pilot/paired.md)를 연습용 관찰표로 계산합니다. 상용 기기 수신과 매장 재사용 여부는 미확인입니다.

~~~sh
python3 -B tools/pack_replay.py
python3 -B tools/catalog.py examples/catalog --start 2030-01-01T00:00Z --end 2030-01-01T01:00Z --ceiling 700000 --checks 0 600 2400 | node tools/replay.cjs --require-clean -
python3 -B -m pilot.paired --contrast AB pilot/sample-ab.csv
~~~

[재생 입력 규격과 판정 기준](research/replay.md) · [두 상품의 행사 재생](docs/replay.html?lang=ko&sample=catalog) · [HTML 비교 11건](docs/replay.html?lang=ko&sample=markup)

## 0.4.1 · 매장 이벤트를 동료 에이전트에게 전달하기

[가격 변동 네 건을 차례로 보기](docs/bindings.html?lang=ko#sdk) · [연동 실험과 한계](research/webhook-a2a.md) · [A2A 개별 시험 15건](research/a2a.md)

- 매장 서버가 서명한 변경 신호를 공식 MCP SDK가 받았습니다. 중계 에이전트가 A2A로 전달하자 개인 에이전트가 최신 견적을 확인했습니다. 65만 원 행사는 확인 전에 철회됐고 68만 원 할인만 한 번 수신함에 남았습니다. 이벤트 폴링은 0회, 가격 조회는 등록 2회와 이후 확인 2회였습니다.
- 매장이 첫 해지에 503을 반환하자 수신은 중단됐지만 매장에 구독 1건이 남았습니다. 같은 구독의 해지를 한 번 더 요청한 뒤 활성 구독, 발송 대기와 저장한 서명 키가 모두 0건이었습니다. 개인 측의 60초 기한은 이 SDK가 매장에 전달하지 않습니다. 매장 구독 기한은 별도입니다.
- 두 역할은 한 Node 프로세스에서 실제 HTTP를 이용했습니다. 합성 자료와 내부 수신함을 사용했습니다. 기기 도착과 상용 서비스 연동은 미확인입니다.

저장소 루트에서 `sh tools/check-sdks.sh --install`을 실행하세요. Python 3.10 이상, Node.js 24, npm과 POSIX 셸이 필요합니다. 첫 설치는 npm에 접속합니다. 이후 `sh tools/check-sdks.sh`로 다시 검증할 수 있습니다.

## 0.4 · 내 매장의 견적 진단하기

[매장 진단 도구](docs/audit.html)를 열어 예시를 실행한 뒤 같은 상품의 결제 기준값과 수정 전후 데이터를 대조하세요. 브라우저 안에서만 처리합니다. SKU는 임시 코드로 바꾸고 고객 한도 대신 시험 금액을 씁니다. 잘못된 가격으로 알릴 뻔한 사례, 새로 놓친 기회, 판정 근거가 비어 있는 사례를 분리해 보여줍니다.

| 이번에 검증한 항목 | 현장에서 적용할 수 있는 판단 |
| --- | --- |
| [견적 대조](research/audit-bridge.md)에서 공개 GET 24회와 MCP 조회 24회가 전부 일치했지만, 독립적인 결제 기준과 대조하자 기존 견적에서 오알림 가능성 4건이 드러났습니다. | 같은 원장을 쓰는 API끼리의 일치만으로 판정하지 않습니다. 변경안은 오알림을 없앴지만 재고 오류로 기존 성공 1건을 잃었습니다. |
| [판매자 탭 종료 실험](research/browser-watch.md) 10건에서 가격 상한 도달과 재입고만 화면에 표시했습니다. 대기 중 철회·정정·만료 3건은 수신함 기록 후에도 차단했습니다. | WebMCP는 감시 제안에 쓰고 개인 에이전트에서 승인과 철회를 처리합니다. 격리된 Chromium에서 자동으로 확인한 화면이며 상용 기기 수신은 미확인입니다. |
| [OpenClaw와 로컬 모델 재시험](research/agent-experiments.md)에서 두 모델이 각각 10개 상황을 처리했습니다. 실행·억제 결과는 이전과 일치했지만 1.7B 모델의 자유 응답에 정확한 총액 숫자가 포함된 횟수는 4건 중 3건에서 1건으로 줄었습니다. | 사용자에게 보여줄 금액과 통화는 검증된 견적에서 직접 채웁니다. 이번 시험에서는 외부 전송을 껐습니다. |
| [좌석 실험](research/seats.md)에서 좌석 배치 4,096개와 요금표 2개를 조합했습니다. 유효한 인접 좌석이 있는 5,967건 중 최저가 두 장을 고르는 방식은 1,791건만 맞혔습니다. | 공연·회차·구역과 실제 이웃 좌석 정보를 확인합니다. 매진이라도 최신 버전을 기억해 이전 좌석 알림을 차단합니다. |
| [가격과 구독 경계](research/handoff-fixes.md) 및 [언어별 판정 차이](research/conformance-delta.md)를 재현했습니다. | 폐기된 할인 버전, 등록 지연으로 길어진 권한, 소수 가격 반올림을 각각 검사합니다. |

### 매장 개발자의 첫 실행

1. [완전한 입력 예시](examples/audit-clean.json)를 받아 지역·배송·쿠폰 조건을 고정합니다. 한 행마다 같은 관측 시각의 결제 기준값, 기존 응답, 개선 응답을 넣습니다. 필수 비용을 모르면 총액에 null을, 읽기 실패로 근거가 없으면 견적 전체에 null을 넣습니다.
2. UTF-8 JSON 파일을 진단 화면에 열거나 아래 명령으로 검사합니다. 입력에 실제 고객 정보, 주소와 비밀 키를 담지 마세요. 내려받는 진단 보고서에서 행 번호와 원인을 확인합니다.
3. 오알림, 신규 누락, 근거 부족을 먼저 해결합니다. 엄격 모드는 양성과 음성 대조군이 모두 있고 누락된 자료 없이 개선 견적이 결제 기준값과 일치할 때만 성공합니다. 이 검사는 사용자 동의나 기기 전달을 보증하지 않습니다.

~~~sh
node tools/audit.cjs --sample | node tools/audit.cjs -
node tools/audit.cjs --require-clean examples/audit-clean.json
python3 -B -m experiments.seats --check
~~~

[입력 형식과 결과 해석](research/audit.md) · [에이전트의 한영 요청 판정](docs/intent.html) · [13개 상황 비교](docs/bench.html)

## 0.3 실험에서 바뀐 결정

**매장에는 배송비와 수수료가 포함된 확정 총액 제공을 먼저 권합니다.** 같은 합성 이력 43,200건에서 이 정보만 추가하자 유효 알림이 747건 늘었고 오알림은 55건으로 같았습니다. 가격 반영 지연까지 없애면 유효 알림은 더 늘었지만 오알림도 62건으로 늘었습니다. 실제 운영 중인 상점의 개선폭은 아직 모릅니다.

[실험 결과와 도입 순서](research/validation.ko.md) · [13가지 상황 비교](docs/bench.html) · [실제 모델의 판정 살펴보기](docs/intent.html) · [OpenClaw와 로컬 모델 재현](research/agent-experiments.md)

## 바로 확인하기

[웹 데모](docs/index.html)를 브라우저에서 열면 언어를 바꾸고, 대기 중인 신호를 철회하고, 시간 조건별 전략과 비용을 비교할 수 있습니다. [연동 데모](docs/bindings.html)에서는 다른 에이전트를 거쳐 온 신호를 확인합니다. 설치된 Python 3.10 이상과 Node.js 20 이상으로 저장소 루트에서 다음 순서로 실행합니다.

~~~sh
python3 -B -m pao.demo
python3 -B -m experiments.week
python3 -B -m pao.conformance
python3 -B verify.py
~~~

첫 명령은 로컬 상점과 수신 서버를 열고 구독합니다. 기준가 조회와 등록 직후 대조를 마치면 상품을 반복 조회하지 않습니다. 할인 시점에 서버가 서명한 신호를 보내면 한 번 다시 읽고 받은 편지함에 남깁니다. 두 번째 명령은 가상 시계로 7일을 진행합니다. 실제 기기와 상용 서비스를 쓰는 시험은 별도입니다. 서버를 외부에 노출하지 마세요.

## 0.2.1에서 실제로 연결한 범위

[OpenClaw 게이트웨이 시험](research/openclaw.md)에서는 판매자가 새 가격을 전송한 뒤 MCP 도구로 총액과 재고를 다시 읽었습니다. 상한이 70만 원인 감시는 65만 원의 제안을 받았고, 상한이 60만 원인 감시는 조용했습니다. 동일한 요청을 두 번 보내도 게이트웨이는 한 번만 실행했습니다. 로컬 모의 모델을 썼고, 외부 알림과 구매 기능은 껐습니다. 기존 개인 게이트웨이와 분리한 선택 시험은 `python3 -B -m optional.openclaw`로 재현합니다.

[공식 MCP 클라이언트](research/mcp-client.md)에서 실제 로컬 HTTP로 최신 견적을 확인했습니다. 별도의 [MCP 푸시 실험](research/stream.md)은 공식 서버와 클라이언트를 메모리에서 한 번 연결하고, 이벤트 폴링 0회와 견적 조회 2회로 끝났습니다. 65만 원으로 내렸다가 철회한 첫 할인은 건너뛰고 뒤에 68만 원으로 내려간 상품만 알렸습니다. 상시 실행 중인 에이전트는 연결형 푸시를 쓸 수 있습니다. 연결이 끊긴 동안에도 신호를 받아야 하는 경우에는 별도 수신 서버가 필요합니다.

[공식 SDK 검증](research/interop.md)에서 CloudEvents의 소수점 이하 0 세 자리 표기 때문에 거부되던 시각을 수정했습니다. [Go 판정기](optional/go/README.md)와 Python, JavaScript는 정답을 가린 21개 조건에서 알림 수와 실제 상품 버전까지 일치했습니다. 별도 코딩 에이전트의 구현이므로 외부 개발자 재현은 여전히 필요합니다.

## 어디까지 독창적인가

[Alexa의 세일 예고](https://www.aboutamazon.com/news/devices/try-these-new-convenient-ways-to-shop-with-alexa), [UCP의 상품 조회](https://ucp.dev/), [Poppy의 알림 제안](https://github.com/personal-agent-protocol/personal-agent-protocol/issues/22)에는 직접 겹치는 사례가 있습니다. [Personal Agent Optimization](https://promptingcompany.com/blog/personal-agents)도 PAO라는 약자를 씁니다. 외부에서는 **Proactive Agent Optimization**을 풀어 쓰고, 첫 기술 제안에는 **Offer Watch 0.2**, 평가 도구에는 **OfferWatch Bench**라는 이름을 씁니다. 최초 발명이나 업계 표준이라는 표현은 근거가 부족합니다.

이 프로젝트가 축적할 기여는 사업자가 바꿀 수 있는 요소와 개인 에이전트의 책임을 분리해 재현하는 방법입니다. 같은 사건을 서로 다른 기술로 전달해도 동일한 조건에서 알리거나 침묵하는지, 확인 비용과 실제 수신 근거가 얼마나 다른지 공개합니다. 향후 인용에는 저자, 버전, 커밋, 공개일, 합성·실측 구분을 남깁니다.

## 실험에서 내린 결정

| 확인한 현상 | 지금의 권고 |
| --- | --- |
| [로컬 7일 시험](experiments/week.py)에서 36개 구독 중 24건이 대기한 채 재시작했습니다. 할인 12건과 재입고 6건이 각각 한 번 기록됐습니다. 철회·미변경·만료 시점 할인은 각 6건 모두 조용했습니다. | 상품 변경과 발송 대기열을 함께 저장하고 수신 직전 권한을 다시 확인합니다. 실험은 수동으로 대기열을 처리하므로 실제 지연은 별도로 재야 합니다. |
| [조회 시각 시험](research/experiments.md)에서 같은 43,200개 조건을 다섯 방식으로 평가했습니다. 행사 종료 전까지는 신호와 일정의 조합이 19,152건으로 가장 많았습니다. 15분 미만 기준은 일정 두 번이 12,480건으로 혼합보다 48건 앞섰습니다. | 정기 순회 없이 변경 신호로 시작합니다. 유실이 잦고 일정이 확실할 때만 이용자가 허용한 일회성 예비 조회를 비교합니다. 시간 목표에 따라 승자가 달라집니다. |
| 유실이 없고 30분 이내 도착한 16,200개 조건에서 두 번씩 조회하면 신호 방식은 9,600건, 혼합은 8,040건, 일정은 5,760건을 잡았습니다. | 빠른 신호가 보장된 일부 조건의 결과입니다. 실서비스의 도착률과 웹훅 비용을 측정한 뒤 채택합니다. 실험의 신호 허용 시간은 30분이며 로컬 규약은 5분 미만입니다. |
| [실제 로컬 HTTP 페이지 시험](research/storefront.md) 90건에서 구조화 정보까지 대조하면 오알림은 6건에서 4건, 유효 수신은 9건에서 7건으로 줄었습니다. | 판매 원장과 독립적인 최종 견적을 대조합니다. 신호와 화면이 같은 오래된 가격을 가리키면 화면 재조회도 틀릴 수 있습니다. |
| 가상 능력 5종 × 제공 방식 5종 × 요청 3종 × 상황 5종에서 양성 100건 중 75건, 15분 미만 28건을 잡았습니다. | 상용 제품 순위를 매길 수 없습니다. 음성 275건에서 침묵은 코드가 강제한 조건입니다. |

**경제성 가설.** 조회 한 번의 비용을 1로 두면 전체 합성 조건에서 일정 방식은 86,400, 신호 방식은 58,320 + 38,880 × 콜백 단가입니다. 콜백 한 건이 조회의 약 72%보다 저렴해야 신호 방식이 이 비용 기준에서 유리합니다. 혼합 방식의 경계는 약 36%입니다. 계약 비용, 키 관리, 재시도, 모델 실행, 전달 비용과 잘못된 알림의 손실은 별도로 셉니다.

## 채택 순서

1. **상점이 읽기 기능부터 추가합니다.** 정확한 옵션, 총액, 통화, 재고, 버전과 만료를 한 응답에 담습니다. WebMCP로 페이지를 연 동안 조회와 감시 제안을 제공합니다. Poppy 발견 문서는 같은 출처의 상품 조회 경로를 찾는 예시입니다.
2. **개인 에이전트가 권한을 보관합니다.** 가격 한도와 대화 기록은 상점에 보내지 않습니다. 상점이 구독 상품과 조회 패턴을 알 수 있다는 점은 설명합니다. 만료, 철회, 중복, 취소를 처리하고 구매는 승인하지 않습니다.
3. **변경만 전달합니다.** 첫 외부 후보는 [OpenAI MCP Events](https://developers.openai.com/plugins/build/mcp-events)를 사용할 수 있는 테스트 환경입니다. WebMCP의 페이지 수명과 장기 구독 수명을 분리합니다. A2A는 동료 간 구조화된 전달에, CloudEvents는 기존 이벤트 시스템에 연결합니다. Poppy의 푸시는 제안 단계입니다. 제품별 지원을 따로 확인합니다.
4. **두 번째 구현자가 반례를 냅니다.** Python과 Node 예제는 같은 프로젝트에서 만들었습니다. 외부 개발자에게 [18개 공통 사례](examples/vectors.json)를 자기 구현으로 실행하고 빠진 반례 한 건을 제안해 달라고 요청합니다. 기술별 어댑터보다 판정 규칙이 독립적으로 재현되는지가 먼저입니다.

OpenAI dots에서는 구독과 일정, Claude Duet에서는 루틴과 기억 공유, Meta Muse에서는 가격 조건과 알림 설정, Pickle에서는 재입고와 다른 에이전트에 대한 위임을 분리해 봅니다. Instinct는 [공개 약관](https://instinct.com/terms)상 벤치마크 제한이 있어 별도 허용 전까지 실제 시험에서 제외합니다. [제품별 조사](research/agents.md)에서 근거와 미확인 기능을 구분했습니다.

## 첫 실매장 시험

**사전 준비.** 허용된 상점 한 곳과 계정 한 개에서 장기간 할인, 미변경, 철회 후 할인을 시험합니다. 기기 수신을 확인할 수 없으면 미상으로 남기고 비교를 미룹니다. [배정 도구](pilot/plan.md)는 실험 순서만 생성합니다. 상품을 사거나 참여자를 등록하지 않습니다.

~~~sh
python3 -B pilot/plan.py --stage pilot --seed 20261225
python3 -B pilot/plan.py --stage expanded --seed 20261225
python3 -B -m pilot.paired pilot/sample-pairs.csv
~~~

**0~7일.** [운영표](pilot/README.ko.md)의 A 일반 페이지, B 구조화 정보, C 할인 예고를 추천·관심·명시 요청과 조합한 9건부터 시작합니다. 0일에 등록과 기준가를 확인하고 1일에 실제로 30%를 내립니다. 7일에 추가 질문 없이 받은 알림과 원장을 대조하고 등록을 해제합니다. 공유 기억을 분리할 수 없으면 계정 하나의 사례로만 남깁니다.

**2주 차.** [관찰표](pilot/observations.csv)를 [가져온 뒤](pilot/import.md) 명시적 감시에서 [C와 B를 짝지어 비교](pilot/paired.md)합니다. 마감 전 유효 수신을 주 지표로 하고 15분 미만 수신, 오탐, 중복, 철회 후 수신, 미상과 비용을 함께 냅니다. 약속하지 않은 수신이 하나라도 나타나면 그 경로를 중단합니다. 연동 가능한 곳에 한해 피드 D와 구독 E를 추가합니다. 최대 375건의 예비 배정은 셀당 5건이어서 한 건으로 20%p가 바뀝니다. 짝 간 불일치, 계정별 상관과 최소 개선폭을 먼저 파악한 뒤 별도 표본으로 검증합니다.

**3주 차.** [공개 준비 목록](ROADMAP.md)을 따릅니다. 외부 재현 1건, 실제 실패 사례와 수정 전후, 라이선스와 저자명, 공개 범위를 확인합니다. GitHub Pages에는 정적 체험만 둡니다. GeekNews에서는 배송비·옵션 사례를 중심으로 질문을 받고, Show HN에서는 본인이 직접 실험하고 개선한 과정을 본인의 글로 설명합니다. 커뮤니티별 규칙과 홍보 허용 범위를 먼저 확인합니다.

**4주 차.** 운영자 5명에게 최근 행사 오류가 어디에서 발견됐는지, 채널별 반영 시차는 얼마였는지, 놓친 주문을 어떻게 추정했는지, 어떤 원장을 제공할 수 있는지, 오류를 고친 뒤 재검사에 비용을 지불할지를 묻습니다. 허가한 두 상점에서 내부 수신함으로 같은 오류를 고칩니다. 한 곳에서 발견한 개선이 다른 곳에서도 재현되고 재검사 수요가 있어야 유료 진단을 시험합니다.

첫 유료 제안은 **상품 변경 전달 진단과 수정 후 재검사**입니다. 오류가 난 상품과 시각, 원인, 수정 방법과 재측정 결과를 매장에 전달합니다. 전환 효과는 별도 시험이 필요합니다. 이미 약속한 알림은 모두 지키고, 동의한 참여자에게 정보 제공 방식만 무작위로 배정합니다. 배정된 전체에서 정해진 기간의 순구매, 취소, 수신 거부를 비교합니다. 일반 가격 추적기보다 나은 점도 재검사 수요도 확인되지 않으면 유료 사업을 보류합니다.

## 표준 제안으로 넓힐 조건

첫 범위는 가격과 재입고입니다. 다음 후보는 취소표와 예약 가능 시간입니다. 두 분야에서 같은 의미로 재현되는 권한, 변경 버전, 재검증, 한 번 전달, 철회와 증거만 공통 규칙으로 남깁니다. 좌석 등급과 시간대, 구매 권한은 분야별로 분리합니다. 다른 조직의 구현 두 개와 반례가 모이면 기존 표준 커뮤니티에 최소 수정안을 제안합니다. 성과는 별 개수와 함께 독립 구현 수, 실제로 수정된 오류 수, 사용자 요청이 제때 이행된 비율과 원치 않는 알림을 기준으로 봅니다.
