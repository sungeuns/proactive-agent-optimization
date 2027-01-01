# 우리 매장이 같은 할인을 다시 열었을 때 비서는 알아볼까

[연동 실습 ZIP](../docs/lantern-latch-pulse-gap-window-recheck.ko.html#exchange) · [한국어 실행 안내](../examples/resume/START.ko.md) · [가격표 규격](../examples/resume/CONTRACT.md) · [입출력 예제](../examples/resume/vectors.json)

**도입을 권할 첫 대상은 짧은 시간에 같은 상품을 여러 번 재가격하는 매장과 모든 변동을 기록하지 못하는 비서 조합이다.** 먼저 배송비 포함 합계가 예산을 넘었다가 다시 들어온 사례가 얼마나 되는지 확인한다. 사용자가 가격을 직접 살펴볼 때마다 새 알림이 필요한지도 별도로 확인한다. 하루에 한 번 바뀌는 가격, 한 번만 내리는 정기 할인, 모든 가격을 이미 자체 저장하는 비서라면 추가 이득이 작다.

## 제공할 기능의 범위

[Adobe의 발표](https://news.adobe.com/news/2026/12/adobe-unveils-new-tools)는 개인 에이전트 트래픽 분석과 동의에 기반한 가격·프로모션 제안을 다룬다. 이 발표와 [AEM 릴리스 노트](https://experienceleague.adobe.com/en/docs/experience-manager-sites-optimizer/content/documentation/release-notes)만으로는 오프라인을 거친 재할인 기회를 얼마나 정확하게 복구했는지 알 수 없다. [Google Merchant API](https://developers.google.com/merchant/api/reference/rest/products_v1/ProductAttributes)의 할인가·적용 기간을 이용할 수 있는 매장은 그 정보로 예정 할인부터 처리한다. 관심 한도를 넘겼다 복귀한 시각과 현재 장바구니 합계를 그 두 필드만으로 확정할 수는 없다.

[UCP의 구현 검증 사례](https://github.com/Universal-Commerce-Protocol/conformance)는 다른 언어로 작성된 매장도 공통 데이터와 설정으로 시험할 수 있게 한다. 이 방식을 참고해 여기서는 매장과 비서가 각자 구현을 바꿔 끼울 수 있도록 로컬 입력 사례를 분리했다. 이 실험은 UCP 인증이나 Adobe와의 성능 비교를 제공하지 않는다.

[앞선 WooCommerce 실험](lantern-latch-pulse-gap-window-recheck.ko.md)에서 적시 표시는 현재가만 제공한 HTML과 JSON이 각각 2/8, 중간 변동 이력을 담은 두 형식이 각각 6/8이었다. 작은 설계 사례에서 같은 정보를 주면 형식만 바꾼 효과를 찾지 못했다. 이번 시험의 질문은 가격 이력 중 **비서가 자신만 아는 한도로 새 할인을 판정하는 데 필요한 부분**을 다른 언어에서도 정확히 읽을 수 있는가다. 실사용자에게 알림을 보내지 않았다.

## 설명서만 보고 구현하기

기존 Resume ZIP을 처음 본 작업자는 안내서의 셸 예제 7개를 실행했다. 예제 CSV 자체의 해시는 `9ea090…`이었고 가격표 안의 값은 `bd7b73…`였다. 입력이 전체 상품 배열의 순서와 한도 범위라는 설명이 없었다. 여러 시각에 걸친 진입 구간의 양 끝을 포함하는지, 현재가가 다시 오르면 이전 진입을 언제 무효화할지도 명시되지 않았다.

규칙과 예시 하나를 먼저 작성했다. 서로 다른 새 맥락에서 두 AI 작업자가 기존 소스와 상대 구현을 읽지 않고 [Go 판매자](../examples/resume/seller.go)와 [Node.js 비서](../examples/resume/agent.cjs)를 만들었다. 비서 구현자가 장부로 표현할 수 없는 경우에 관해 질문해 기준 판독기는 기존의 명시적 구간 검사까지만 적용하도록 답했다. 외부 개발자 사용성 시험이나 완전한 무질문 구현으로 세지 않는다. 작업자 자체 검사 뒤 처음 교차 실행한 버전의 해시는 [결과의 inputs](../results/measured/lantern-latch-pulse-gap-window-exchange.json)에 있다.

- [사전 계획](lantern-latch-pulse-gap-window-exchange-plan.ko.md)과 [재현 코드](../optional/lantern_latch_pulse_gap_window_exchange.py)를 사용했다. 판매자 18건과 비서 40건이 모두 기대값에 맞았다. 비서의 결과는 후보 6건, 해당 없음 4건, 기한 부족 3건, 거부 27건이다. 중복 키와 다른 상품의 구간 오류는 잘못된 바이트에 해시까지 다시 맞춰 시험했다.
- 난수로 생성한 공개 입력 1,000건의 273,263행을 Go와 Python에 넣었다. 1,000개 응답이 바이트 단위로 같았다. 반환된 상품 17,935행에 한도 9개씩 총 161,415개를 적용한 결과가 시간순 원장과 일치했다. 별도로 Node.js에 이전 상태와 도착 시각을 달리한 5,000건을 넣어 후보 856건, 기한 부족 643건, 해당 없음 3,501건을 확인했다.
- 형식만 보면 **최대 가격보다 높은 곳에서 내려왔다는 진술**도 허용됐다. 비서가 사용할 [추가 검사](../examples/resume/check.cjs)는 이 모순과 최초 가격을 포함하면 장부 한도인 15만 행을 넘는 경우를 거절한다. 추가 검사를 거친 난수 5,000건과 아래 28,814건의 판정도 같았다. 여전히 판매자 장부의 진실성, 누락과 출처는 별도 검증이 필요하다.
- [다섯 가지 호스트 검사](../tests/test_lantern_latch_pulse_gap_window_exchange_host.py)에서 Go 응답을 독립 고정값과 비교하고 추가 검사를 거친 판정과 Python SQLite 상태가 일치할 때만 모의 장바구니를 사용했다. 가격·재고 불일치, 거부·철회, 더 최신 가격표, 시간 부족 및 중복 시도를 막았다. 같은 10만 원으로 재진입했을 때는 새 진입 시각을 확인하고 모의 제출을 한 번 허용했다.

기존 소스를 볼 수 없는 다른 AI 작업자가 새 ZIP과 안내서로 판매자 18건과 비서 40건을 다시 통과했다. 양쪽 응답의 세 번째 줄을 각각 빈 객체로 바꾸자 줄 번호와 사례 이름이 표시됐다. 별도로 만든 차 상품이 6,000원 → 4,100원 → 4,500원 → 4,300원일 때 4,500원 시점에 등록한 두 한도 중 4,300원만 새 후보가 됐다. 이 과정에서 기본 40건이 추가 검사를 구별하지 못하는 것을 확인해 별도 `guard` 3건을 추가했다. 불가능한 입력 두 건을 거절하고 최초가 한 행과 149,999개 구간을 담을 수 있는 한계 사례는 통과해야 한다.

## 실제 공시 가격 변화로 확인한 한계

[표본과 일정](lantern-latch-pulse-gap-window-exchange-panel-plan.ko.md) · [재현 코드](../optional/lantern_latch_pulse_gap_window_exchange_panel.py) · [주별 집계](../results/measured/lantern-latch-pulse-gap-window-exchange-panel.json)

프랑스 경제부 [연료 공시 자료](https://www.prix-carburants.gouv.fr/rubrique/opendata/)를 [Licence Ouverte](https://www.etalab.gouv.fr/licence-ouverte-open-licence/)에 따라 가공했다. 2024년과 2025년 각각 선별된 경유 가격의 첫 100개 시계열을 20주간 사용했다. 실제 6,684번의 가격 변화를 가상 한 매장에 적용했다. 천분의 일 유로 정수를 같은 숫자의 시험 금액으로 옮겼다. 한국 쇼핑몰 거래 자료가 아니다. 앞선 실험과 표본이 일부 겹친다.

| 첫 관측 조건 | 발행·판정 일치 | 후보 | 현재가 | 3시간 이력 | 기존 구간 | 이력보다 큰 구간 |
|---|---:|---:|---:|---:|---:|---:|
| 묶음 내 변경 시 | 6,414/6,414 | 211 | 1,649,237 B | 1,767,872 B | 1,684,367 B | 177 |
| 3시간마다 | 22,400/22,400 | 23 | 5,716,208 B | 5,876,577 B | 5,803,534 B | 146 |

한 관측은 독립된 첫 조회다. 각 일정에서 선택한 상품도 달라 후보 수 차이로 효과를 비교할 수 없다. 가격표별 gzip 6단계 합계다. 시각과 금액을 절대값으로 담은 최근 이력 대비 기존 구간은 4.72%와 1.24% 작았다. 현재가만 쓰면 두 조건 모두 더 작지만 중간 재진입을 놓칠 수 있다. 이 시험에는 아래의 새 저장 방식을 적용하지 않았다.

## 어느 경우에 100배가 나오는가

가격이 한 방향으로 내려가면 기존 구간이 길어졌다. [후속 탐색 계획](lantern-latch-pulse-gap-window-exchange-pack-plan.ko.md)에 따라 [저장 실험](../examples/resume/experiment.cjs)에서 연속된 구간의 첫 금액, 각 폭과 진입 시각 차이만 표현한 뒤 압축했다. 원본 압축본과 비교해 작은 쪽과 표시 1바이트를 남긴다. 복원한 원본 가격표가 한 바이트라도 달라지거나 판정이 다르면 실패다. 원본 가격표는 복원할 수 있지만 요약 전에 사라진 모든 과거 가격은 복원할 수 없다. 큰 작업량에서 공간을 아끼는 대신 두 번 압축해야 한다.

[첫 탐색](../results/measured/lantern-latch-pulse-gap-window-exchange-pack.json)에서 1,000개 난수 가격표가 총 343,749 B에서 327,605 B로 줄었다. 1원씩 149,999번 내리는 극단적인 입력은 1,085,373 B에서 1,344 B로 줄었다. 금액과 시각 간격이 똑같아 압축에 특히 유리한 조건이다. 불규칙한 변동 1만 번을 한 시드에서 비교한 뒤 [24개 시드의 후속 계획](lantern-latch-pulse-gap-window-exchange-sweep-plan.ko.md)을 고정했다. [실행 코드](../optional/lantern_latch_pulse_gap_window_exchange_sweep.cjs)와 [288건의 결과](../results/measured/lantern-latch-pulse-gap-window-exchange-sweep.json)를 첨부한다.

아래 숫자는 **최근 3시간의 모든 변경을 무손실로 저장하는 이진 이력 바이트 합계 ÷ 복원 가능한 구간 저장 바이트 합계**다. 같은 메타데이터와 gzip 6단계를 적용했다. 이진 이력은 시간 차와 부호 있는 금액 차를 가변 길이 정수로 기록한 뒤 원장까지 복원해 확인했다. 1보다 작으면 구간 쪽이 더 크다. 각 셀은 24건이고 길이 간에 같은 경로를 공유한다.

| 한 상품의 변화 | 10회 | 100회 | 1,000회 | 10,000회 | 1만 회 중 100배 이상 |
|---|---:|---:|---:|---:|---:|
| 기준가 위아래로 반복 등락 | 1.22 | 2.72 | 15.41 | **133.52** | 24/24 |
| 직전 가격에서 무작위 증감 | 1.13 | 2.03 | 7.65 | 36.78 | 1/24 |
| 폭이 다른 연속 하락 | 1.03 | 1.02 | 0.92 | **0.93** | 0/24 |

- 1만 회 반복 등락의 이진 이력은 817,657 B, 구간 저장은 6,124 B였다. **기존 압축 구간 대비 새 저장법의 차이는 같은 조건에서 1.18배**다. 전체 이력과 판정용 요약이 보존하는 정보가 다르다. 중간 가격을 모두 감사해야 하는 판매자는 원장을 따로 보관해야 한다.
- 1만 회 연속 하락은 이진 이력 649,742 B, 구간 저장 697,871 B로 구간이 7.4% 컸다. 이 경우 기존 압축 구간 대비 새 저장법의 차이는 3.41배다. 288건 모두 복원 전후 판정이 시간순 원장과 일치했다. 244건은 장바구니 확인 후보이고 44건은 조건을 만족하지 않았다.
- 1~1,000ms마다 가격을 바꾼 합성 부하이며 사용자의 실제 구매 환경이나 상품 빈도를 추정하지 않는다. 이 배수는 적시 표시, 판매, 참여율, 네트워크 비용이나 전체 프로젝트의 개선 배수가 아니다. 모든 가격을 관측하고 보관한 비서는 자체 계산이 가능하다.
- [로컬 시간 측정](../optional/lantern_latch_pulse_gap_window_exchange_pack.py)은 컴파일한 Go 판매자 시작부터 Python 연결과 기준 Node.js 비서 프로세스 종료까지 6조건을 각 7번 쟀다. 1만 회 변동 네 조건 중앙값은 47.8~63.3ms, 149,999회 두 조건의 최댓값은 327.3ms였다. 5초 가격 보장과 3,630ms 여유를 전제로 하면 1,370ms 미만에 끝내야 한다. 실험에는 별도 저장 변환과 추가 검사, 실환경 인증, 실제 장바구니와 화면이 빠져 있으므로 운영 지연을 보장하지 않는다.

## 채택 여부를 결정할 다음 시험

| 참여자 | 첫 작업 | 계속할 근거 | 중단하거나 더 단순하게 할 조건 |
|---|---|---|---|
| 매장 개발자 | 합성 사례 18건을 통과하고 자사 장부를 로컬에서 비교 | 끊긴 동안 같은 값으로 재할인된 사례가 반복되고 배송비·재고와 짧은 가격 보장도 유지 가능 | 변동이 드물거나 연속 하락뿐이면 기존 가격·기간과 변경 기록을 우선 |
| 비서 개발자 | 판정 40건을 통과하고 관심·예산을 로컬에 둔 채 기존 방식과 모의 병행 | 동일 기회에서 적시 후보가 늘고 동의·가격·중복 위반이 없으며 추가 비용을 감당 | 모든 변경을 이미 수신하거나 장바구니 검증에 시간이 부족 |
| 사용성 검증자 | 초행 개발자가 독립 구현에 걸린 시간, 실패한 첫 사례와 재실행 여부 기록 | 별도 지원 없이 판매자와 비서 양쪽에서 재현하고 두 번째 연동 때 다시 사용 | 도구를 열어 보거나 한 번 내려받은 수만으로 채택을 주장하지 않음 |

초기 실험은 발송을 끈 채 같은 상품, 예산, 행사, 복귀 시각을 나눠 현재가, 전체 변경과 구간 복원을 비교한다. 실제 알림 시험에는 매장 승인과 사용자 동의를 얻고, 종료 전 정확한 표시 수를 모든 유효 기회 수로 나눈 비율과 잘못된 표시·철회·중복·무응답을 함께 기록한다. 연동을 완료한 외부 개발자 수와 반복 사용은 아직 확인하지 않았다. 공개 라이선스는 소유자가 결정할 사항으로 남아 있다.

## 재현

저장소에서 다음을 실행한다. 기본 검증은 저장된 결과와 예제의 일치를 확인한다.

```sh
node examples/resume/check.cjs
python3 -B -m optional.lantern_latch_pulse_gap_window_exchange
python3 -B -m optional.lantern_latch_pulse_gap_window_exchange_panel
python3 -B -m optional.lantern_latch_pulse_gap_window_exchange_pack
node optional/lantern_latch_pulse_gap_window_exchange_sweep.cjs
python3 -B -m optional.lantern_latch_pulse_gap_window_exchange_kit --build
```

추가로 데이터를 생성하고 대조하는 명령이다. Linux, Python 3.14.6, Node.js 24.19.0, Go 1.26.8을 썼다. gzip은 Python zlib 1.3.2, Node.js 1.3.2.1-motley-3246f1b에서 측정했으며 구현별로 압축 길이가 다를 수 있다. 저장 실험 재현은 소요 시간을 동일성 비교에서 제외한다. 마지막 두 명령은 [2024년](https://donnees.roulez-eco.fr/opendata/annee/2024)과 [2025년](https://donnees.roulez-eco.fr/opendata/annee/2025) 원본을 각각 `artifacts/station-prices/2024.zip`, `artifacts/station-prices/2025.zip`에 둔 환경용이다. 원본 가격 공시는 이 배포본에 포함하지 않는다.

```sh
python3 -B -m optional.lantern_latch_pulse_gap_window_exchange --replay
python3 -B -m optional.lantern_latch_pulse_gap_window_exchange_pack --replay
node optional/lantern_latch_pulse_gap_window_exchange_sweep.cjs --replay
python3 -B -m unittest tests.test_lantern_latch_pulse_gap_window_exchange_host
python3 -B -m optional.lantern_latch_pulse_gap_window_exchange_panel --replay
python3 -B -m optional.lantern_latch_pulse_gap_window_exchange_kit --screen-replay
```
