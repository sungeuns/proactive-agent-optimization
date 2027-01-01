# 같은 가격으로 돌아온 할인을 한 번 더 보여 줘야 할 때

[매장 실측 12가지 비교](../docs/lantern-latch-pulse-gap-window-priority.ko.html#checkout) · [내 비서로 24문항 풀기](../pilot/lantern-latch-pulse-gap-window-overlap-shop.ko.md) · [사전 계획](lantern-latch-pulse-gap-window-overlap-shop-plan.ko.md) · [추가 실험 계획](lantern-latch-pulse-gap-window-overlap-shop-terms-plan.ko.md)

**첫 할인 12번은 다섯 방식이 모두 제때 보여 줬다. 새로 알릴 수 있는 재할인 세 번은 현재가로 0번, 최고액과 시각으로 1번, 직전 확인 뒤의 고점까지 읽으면 3번 보여 줬다.** 같은 이력을 담은 HTML과 JSON은 같은 결과였다. 반복 할인에서 판매자가 공개하는 정보에 따라 결과가 달라지는 상황을 재현했다. 12개 경로를 의도적으로 고른 가상 화면 시험이므로 실제 고객에게 10배 향상되었다는 근거로 사용할 수 없다.

## 어느 정보가 차이를 만들었나

[Adobe의 Personal Agent Optimization 발표](https://news.adobe.com/news/2026/12/adobe-unveils-new-tools)는 기업이 개인 에이전트의 유입과 작업 목적을 파악하고 사이트에서의 작업을 지원하는 방법을 설명한다. 이 연구의 단위는 **사용자가 요청한 조건이 다시 성립한 한 번의 기회**다. 사용자가 이미 첫 할인 알림을 받았다면 다음에 같은 가격을 보는 것만으로 다시 알릴 이유가 생기지 않는다. Adobe 제품과 직접 대조하거나 기능 부재를 검증하지 않았다.

상품 한 개의 배송비 포함 한도는 100,000원이다. 첫 120,000원에서 99,000원으로 떨어질 때 알리고, 비서가 쉬는 사이 한 차례의 관측을 놓치게 했다. 다음 방문 때는 99,000원으로 돌아와 있다. 최고액만 비교할 때는 동률 중 마지막 시각을 고르고 직전 확인 총액도 이용한다.

| 보지 못한 관측 | 최고액과 시각으로 재검토 | 추가 고점으로 재검토 | 이유 |
| --- | --- | --- | --- |
| 99,000원 유지 또는 100,000원까지 상승 | 없음 | 없음 | 한도를 넘지 않음 |
| 둘째 상품만 120,000원으로 상승 | 없음 | 없음 | 감시 대상이 다름 |
| 101,000원 또는 110,000원 | 없음 | 있음 | 첫 120,000원보다 낮아도 한도는 넘었음 |
| 120,000원 | 있음 | 있음 | 최고액의 최근 시각이 바뀜 |

## 실제 화면에서 확인한 결과

[측정 기록](../results/measured/lantern-latch-pulse-gap-window-overlap-shop.json)은 같은 임시 매장 관측을 다섯 방식에 제공하고 그 순서와 화면 위치를 바꿔 측정했다. 각 방식은 같은 24회 판단을 거친다. 첫 진입 12건과 정상 재진입 3건이 주 지표다. 재진입이 없는 3건 및 검토 이후 표시를 막아야 하는 6건도 별도로 추적했다.

| 비서가 읽은 정보 | 검토 후보 | 첫 표시 | 재표시 | 표시 가능 15건 중 적시 성공 | 가격표 진입 21건 중 적시 성공 | 금지 9건 중 오표시 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 현재가 HTML | 12 | 12/12 | 0/3 | 12/15 | 12/21 | 0 |
| 현재가 JSON | 12 | 12/12 | 0/3 | 12/15 | 12/21 | 0 |
| 최고액·시각 JSON | 13 | 12/12 | 1/3 | 13/15 | 13/21 | 0 |
| 여러 고점 HTML | 21 | 12/12 | 3/3 | 15/15 | 15/21 | 0 |
| 여러 고점 JSON을 MCP로 읽음 | 21 | 12/12 | 3/3 | 15/15 | 15/21 | 0 |

- **제출과 표시를 분리했다.** [실행기](../optional/lantern_latch_pulse_gap_window_overlap_shop_run.py)가 격리된 Xvfb와 Dunst 화면에 SKU와 배송 포함 합계를 표시했다. [검산기](../optional/lantern_latch_pulse_gap_window_overlap_shop.py)는 화면의 픽셀을 미리 측정한 판독 표본과 대조한 라벨 78,000개를 확인했다. 최대 판독 간격 38ms, 판독 불명 0개였다. 다섯 방식 합계 67회의 실제 가상 화면 표시가 각 3,470~3,496ms 연속 관측됐고, 확인된 소거 시점부터 가격 유지 기한까지 최소 1,475ms가 남았다. 잘못된 상품·가격과 중복 표시는 없었다. 사용자 열람이나 실기기 전달은 측정하지 않았다.
- **비교에서 바꾼 것.** 현재가 표와 JSON은 직전과 최신 관측을 비교한다. 이력 HTML 표는 같은 판매자 JSON에 담긴 고점과 시각을 보이게 렌더링한 뒤 본문만 다시 읽었다. 두 방식은 같은 기기 코드를 별도 DB로 실행했다. 표의 파서는 이 레이아웃 전용이다. 전송 지연과 파서 성능, 웹 전반에서의 효과는 비교하지 않았다. 최고액 시각을 아예 무시할 경우 대조군에서 검토 세 건이 더 생긴다는 계산도 했지만 화면에 제출하지 않았다.
- **비서와 표시 권한.** 공식 TypeScript 클라이언트 2.6.0으로 표준 입출력 MCP에서 48회 공개 자료를 읽었다. [클라이언트](../optional/lantern_latch_pulse_gap_window_overlap_shop.cjs)가 전송한 각 읽기 요청의 매개변수는 공통 자원 주소 하나다. 두 이력 방식의 로컬 명령 384회에서 재동기화 144회, 두 번째 꺼내기 72회 모두 새 검토가 없었다. 검토 자체에는 상품을 인증하는 서명이나 표시 권한이 없다. 실험 호스트가 감시 하나와 상품 하나의 연결을 관리하고 [별도 검증](../optional/lantern_latch_pulse_gap_window_overlap_shop_gate.py)을 거쳐 가상 화면에만 표시했다. 여러 기기의 동시 전달과 매장 인증은 검증하지 않았다.
- **표시 전 재조회.** [WooCommerce 장바구니 API](https://developer.woocommerce.com/docs/apis/store-api/resources-endpoints/cart/)를 로컬 WordPress 내부에서 호출했다. 각 편집과 두 판단 및 마지막 인상에서 두 상품을 각각 확인한 비회원 장바구니가 216건이다. 이 중 한 건은 품절로 담기가 거절됐다. 주문은 0건이었다. 검산용 장바구니를 방식끼리 공유했다. 실험 호스트는 검산이 끝난 뒤 5초와 행사 마감 중 이른 시각까지 가격을 유지했다. 단일 배송지, 무세금, 쿠폰 없는 조건이다. 독립적인 판매자가 이 조건을 지킬 것이라고 추정할 수 없다.

## 검토 후 표시를 막은 여섯 건

배송료가 4,000원에서 6,000원으로 오르면서 합계가 101,000원이 된 경우, 오히려 98,000원으로 더 싸진 경우, 품절, 동의 철회, 견적 나이 1,610ms, 마감까지 3,183ms만 남은 경우다. 마지막 두 시간은 MCP 측 판단 때의 값이다. 상품이 더 싸지면 새 금액으로 다시 확인할 여지가 있다. 이번 시험은 기존 99,000원으로 알리지 않는지 확인했다.

**처음의 두 가격 변경에서 종료 시각도 1초 늦어졌다.** [후속 기록](../results/measured/lantern-latch-pulse-gap-window-overlap-shop-terms.json)에서는 상품 단가 2개, 배송비 3개, 기한 2개를 조합해 정순과 역순으로 24번 확인했다. 매번 변경 전후에 두 상품을 각각 담아 장바구니 96건을 추가했다. [검산 결과](../optional/lantern_latch_pulse_gap_window_overlap_shop_terms.py)는 다음과 같다. 고정 검토 입력을 사용했고 화면은 추가로 띄우지 않았다.

| 기준 99,000원과 비교 | 횟수 | 검증 통과 |
| --- | ---: | ---: |
| 개별 금액과 기한 유지 | 2 | 2 |
| 단가 1,000원 하락과 배송비 1,000원 상승이 상쇄되고 기한 유지 | 2 | 2 |
| 총액만 달라짐 | 8 | 0 |
| 총액이 같은데 기한 변경 | 4 | 0 |
| 총액과 기한 모두 변경 | 8 | 0 |

표시 문구에서 약속한 것은 **배송비 포함 총액**이다. 배송료 자체나 특정 할인율까지 안내하려면 검토 때 단가와 배송비를 각각 보관하고 대조해야 한다. [Google Merchant Center의 할인 적용 기간](https://support.google.com/merchants/answer/6324460?hl=en)을 쓰는 매장은 시작·종료 시각과 시간대를 명시한 뒤 실제 장바구니의 기한과 대조할 수 있다. 이번 WooCommerce 실험은 Google에 자료를 제출하지 않았다.

## 도입 우선순위

1. 비서 개발자는 [오프라인 비교 도구](../pilot/lantern-latch-pulse-gap-window-overlap-shop.ko.md)에서 공개 응답과 별도 장바구니 입력을 읽고 자신의 결과 파일을 비교한다. 예시에서는 동의 철회와 같은 가격표 재사용까지 채점한다. 이 공개된 문항의 통과는 새로운 매장의 효과를 보증하지 않는다.
2. 판매자는 [가격표 실습](../docs/lantern-latch-pulse-gap-window-priority.ko.html#trail)에서 같은 배송 조건의 상품과 시간대만 비교한다. 첫 단계는 이전 확인가·최고액·최고액 시각이다. [과거 소매 자료](lantern-latch-pulse-gap-window-overlap.ko.md)의 매시간 5% 조건에서 여러 고점으로 더 찾은 엄격 후보는 22건이었다. 첫 고점보다 낮은 재상승이 많고 실제로 더 회복할 기회가 있는 상품군에 여러 고점을 먼저 시험한다.
3. 실매장에서는 동의를 받은 감시를 대상으로 발송 없이 같은 시간에 두 방법을 실행한다. 새 진입마다 추가로 찾은 횟수와 잘못된 가격·품절·중복·마감 누락을 분리하고 장바구니 재조회 비용까지 기록한다. 실제 수신과 사용자의 유용성 평가는 별도 실험이다.

## 재현

아래 명령은 저장된 결과와 판독기만 사용한다. Python과 Node.js가 필요하다. 매장 재설치나 화면 전송은 실행하지 않는다.

```sh
python3 -B -m optional.lantern_latch_pulse_gap_window_overlap_shop
python3 -B -m optional.lantern_latch_pulse_gap_window_overlap_shop_terms
python3 -B -m optional.lantern_latch_pulse_gap_window_overlap_shop_kit --build
python3 -B -m unittest discover -s tests -p 'test_lantern_latch_pulse_gap_window_overlap_shop*.py'
```

새 실측은 결과 파일이 없는 별도 작업 복사본에서만 가능하다. [WooCommerce 도구](../optional/woo/runtime.py)와 WP-CLI, D-Bus를 지원하는 시스템 Python, Xvfb, Dunst, [MCP 클라이언트](mcp-client.md)가 필요하다. 의존성이 준비된 Linux 실험 환경에서 결과를 새로 만들면 시각과 원본 지문이 달라진다. 검산 모듈의 `grade` 함수에 새로 읽은 JSON을 전달하면 원본의 지문을 변경하지 않고도 검증할 수 있다.

```sh
TMPDIR="$PWD/artifacts" /usr/bin/python3 -B -m optional.lantern_latch_pulse_gap_window_overlap_shop_run --measure
TMPDIR="$PWD/artifacts" /usr/bin/python3 -B -m optional.lantern_latch_pulse_gap_window_overlap_shop_terms_run --measure
```
