# 관심 상품의 할인을 마감 전에 발견하려면 언제 다시 확인할까

2026년 12월 31일 UTC · [8초 예약](../docs/renew-firstwake.ko.html) · [매장과 비서 연결](../pilot/renew-firstwake.ko.md) · [상품가 자체를 바꾼 후속 시험](catch-renew-firstwake-price.ko.md)

**판매자 일정과 변경 신호를 함께 받은 비서가 독립된 장바구니 43회로 14번의 할인을 모두 제때 화면에 표시했다.** 1초마다 장바구니를 읽으면 216회, 3초마다는 72회로 같은 결과였다. 일정만 받은 일반 HTML과 JSON은 각각 8건이었다. 신호만 받으면 10건이었다. 일정과 신호를 함께 읽는 데는 별도 연결과 공개 파일이 필요했다.

[Adobe의 발표](https://news.adobe.com/news/2026/12/adobe-unveils-new-tools)와 [AEM 안내](https://experienceleague.adobe.com/en/docs/experience-manager-sites-optimizer/content/documentation/release-notes)에서는 개인 비서의 방문, 행동과 업무 수행을 분석하는 기능을 설명한다. 여기서 판매자와 개인 비서가 함께 검증할 질문은 **떠난 고객이 허용한 관심 조건이 나중에 충족됐을 때, 비용을 합친 정확한 금액을 시간 안에 얼마나 자주 보여 줄 수 있는가**다. Adobe 기능과의 성능 비교는 하지 않았다.

## 첫 시험에서 바뀐 점

[사전 계획](catch-renew-firstwake-plan.ko.md) · [실측](../results/measured/catch-renew-firstwake.json) · [전체 집계](../results/catch-renew-firstwake.json) · [검산기](../optional/catch_renew_firstwake.py)

[이전 일정 시험](catch-renew-firstplan.ko.md)에서는 변경 시점에 비서가 이미 실행 중이었다. 이번에는 매장이 실제 변경 시간표를 따로 들고, 각 비서는 독립 프로세스에서 공개 정보와 자신의 시계로 확인 시점을 잡았다. 전체 실습 시작과 종료는 알고 있었다. 한 매장의 여덟 비서는 동시에 같은 상품을 추적했다. 각각의 비회원 장바구니가 따로 있었다.

- WordPress 7.2와 WooCommerce 11.4.1의 임시 매장 두 곳을 UTC와 서울로 설정했다. 매장별로 108초 동안 아홉 장면을 서로 다른 순서로 진행했다. 상품가 100,000원에 배송비 5,000원, 사용자 한도 100,000원이다. 무료배송 기준이 110,000원에서 99,000원으로 내려가면 한도에 들어온다. 별도 쿠폰은 쓰지 않았다.
- 매장이 변경을 저장한 뒤부터 복원 작업에 들어가기 직전까지를 인정했다. 창은 약 1.16~2.88초였다. 새 비회원 카트를 매번 별도로 구성해 정답을 확인했다. 실제 카트의 단품·수량·배송지·재고·금액·통화·오류를 검산하고, 직전 한도 초과에서 한도 이내로 들어올 때만 검토했다. 표시에는 조회 완료 후 최대 1.1초의 기한을 뒀다. 이 기한으로 매장의 실제 마감은 알 수 없다.
- Chromium 153의 보이는 문서에서 두 프레임 뒤 가림과 SKU·합계를 검산했다. 조회 시작부터 표시까지 203~442ms였다. 가장 촉박한 성공은 마감 328ms 전이었다. 취소와 배송비 1원이 남는 경우의 오표시, 중복, 늦은 표시와 주문은 모두 0건이었다. 보이기 시작한 뒤 카드를 계속 보고 있었는지는 측정하지 않았다.

| 방식 | 제때 표시 /14 | 카트 | 일정 파일 | 스트림 연결 | 받은 신호 |
|---|---:|---:|---:|---:|---:|
| 1초마다 | 14 | 216 | 0 | 0 | 0 |
| 3초마다 | 14 | 72 | 0 | 0 | 0 |
| 6초마다 | 6 | 36 | 0 | 0 | 0 |
| 일반 HTML 일정 | 8 | 32 | 2 | 0 | 0 |
| 같은 내용의 JSON 일정 | 8 | 32 | 2 | 0 | 0 |
| 변경 순번만 | 10 | 28 | 0 | 2 | 28 |
| 일정과 순번 | **14** | **43** | 2 | 2 | 28 |
| 일정과 순번에 추가 확인 | 14 | 62 | 2 | 2 | 28 |

매장 두 곳에서 초기 등록은 방식당 Store API 총 6회다. 실험 정답용 54회, 매장 설정과 공개 검산은 제외했다. 카트는 WooCommerce 내부 REST 요청이다. 일정과 순번 조합은 카트 응답 본문 123,482바이트에 일정 2,726바이트와 이벤트 1,468바이트가 들었다. 1초 주기 카트의 620,118바이트와 비교할 수 있다. 헤더·연결 유지·무선 전력과 상품 조회당 매장 부하는 포함하지 않았다.

[HTML 이벤트 스트림 형식](https://html.spec.whatwg.org/multipage/server-sent-events.html)으로 시각·매장·변경 순번을 단방향 전송했다. 파이썬이 로컬 HTTP로 읽어 시간표와 합친다. 이 실험에서는 끊긴 연결의 자동 복원까지 구현하지 않았다. 한도와 관심사는 이벤트에 담지 않는다. 카트를 읽기 시작한 뒤에 새 변경이 생기면 다시 읽는다. 가까운 알람이나 이미 읽은 변경은 850ms 내에 합친다.

### 무엇을 놓쳤나

- 공지만 읽은 두 비서는 일찍 열린 행사와 무예고 행사를 모두 놓쳤다. 시작이 늦은 행사는 **예정 종료 시점**에도 다시 확인해서 잡았다. 예정 종료를 실제 종료로 단정하지 않았다.
- 두 매장 모두 신호까지 누락된 지연 행사 뒤에 짧은 행사가 왔다. 공지 비서는 두 행사에서 100,000원을 읽었지만 중간에 105,000원으로 돌아온 사실을 관측하지 못했다. 같은 행사로 보고 두 번째 알림을 내지 않았다. 순서가 다른 두 매장이 이 부분에서는 같은 조건이었다. 종료 신호가 왜 중요한지 [상품 가격 시험](catch-renew-firstwake-price.ko.md)에서 다시 살폈다.
- 신호만 본 경우에는 미리 정해 둔 시작 신호 유실 네 건을 모두 놓쳤다. 공지까지 함께 보면 이 네 건을 되찾았다. 이때 17번은 겹친 확인을 생략했다. 추가 확인은 실측에서 카트 19회를 더 쓰고도 성과가 같았다.

## 좋은 시각을 우연히 골랐을까

[민감도 계획](catch-renew-firstwake-phase-plan.ko.md) · [재생 계산](../optional/catch_renew_firstwake_phase.py) · [전체 분포](../results/catch-renew-firstwake-phase.json)

위 88회 표시에서 측정한 조회와 렌더링 지연을 고정하고 두 매장의 같은 창을 재생했다. 조회 시작 때의 가격을 읽는다고 두었고, 그 사이 마감을 넘기면 늦은 표시로 분류했다. 실제 카트에서는 조회 도중 가격이 바뀔 수도 있다. 아래는 90백분위인 339ms를 쓴 **모의 결과**다.

| 주기 | 시작점 0.1초 간격의 성공 / 기회 | 7개 전부 성공한 시작점 / 매장별 시작점 합 | 마감 뒤 표시 |
|---|---:|---:|---:|
| 1초 | 136/140 | 16/20 | 4 |
| 3초 | 316/420 | 16/60 | 44 |
| 6초 | 316/840 | 0/120 | 44 |

3초 주기에 7개를 전부 잡은 경우는 60개 중 16개였다. 중앙 지연 256ms를 쓰면 18개, 최장 442ms를 쓰면 14개였다. 14/14 실측만 보고 3초 주기를 기본값으로 고르는 것은 위험하다.

시작과 복원 신호 16개 중 2개가 빠지는 경우 120가지를 매장마다 전부 계산했다. 고정 지연 339ms에 신호 도착 자체는 즉시라고 가정했다. 신호만 쓰면 1,340/1,680건, 일정과 신호는 1,562건, 추가 확인까지 하면 1,606건이었다. 마지막 44건을 위해 2,265회 더 조회했다. 누락 조합은 균등 열거한 것이며 현장 발생 확률은 알 수 없다.

## 도입할 때 먼저 바꿀 것

1. **판매자**는 같은 상품의 할인 시작과 원상 복구를 모두 같은 조건 단위로 발행한다. 매장 전체 홍보 일정을 상품 참여로 해석하지 않는다. [식료품 예고 147건과 Steam 가격표 206판](catch-renew-firstwake-history.ko.md)에서 당일 속도와 기간 내 발견, 시즌별 차이를 따로 확인했다.
2. **비서**는 일정의 교체와 취소를 지원하고, 실행할 때 동의·SKU·재고·최종 합계·남은 시간을 다시 확인한다. [OpenClaw 실험](catch-renew-firstwake-field.ko.md)에서 예약 22건을 복구했다. 같은 시각 64개를 묶으면 마지막 반환 시간은 매번 Python을 시작할 때 49~55배, 상주 처리기에서는 7.8~8.7배 짧아졌다. 상주 조건에서는 개별 예약도 유효 후보 96건을 모두 잡았다. 합성 견적과 로컬 예약의 결과다.
3. **사용자**는 [8초 실습](../docs/renew-firstwake.ko.html)으로 자신의 확인 시각과 한도를 먼저 살핀다. [화면 검증](catch-renew-firstwake-ux.ko.md)에서는 실제 탭 타이머를 썼다. 브라우저가 숨겨지면 [백그라운드 타이머 제한](https://developer.mozilla.org/en-US/docs/Web/API/Page_Visibility_API)이 있고 [Chrome의 확장 알람](https://developer.chrome.com/docs/extensions/reference/api/alarms)도 절전 중 기기를 깨우지 않는다.

실제 매장에서는 동의한 참여자가 등록한 상품별로 예고의 도착, 확인 시도, 비용을 포함한 기회, 표시, 기기 수신, 해제와 오표시를 분리해 측정해야 한다. 상품과 기간 단위로 조건을 번갈아 배정하고 같은 조회 예산에서도 비교한다. 판매자에게는 개인 예산이나 카트를 내보내지 않고, 개인 비서는 취소와 반복 수신 차단을 처리한다. 이 결과만으로 채택률이나 읽음률의 10배 향상을 주장할 근거는 없다.

## 오프라인 검산

```sh
python3 -B -S -m optional.catch_renew_firstwake
python3 -B -S -m optional.catch_renew_firstwake_phase
python3 -B -S -m optional.catch_renew_firstwake_price
python3 -B -S -m optional.catch_renew_firstwake_deadline
python3 -B -S -m optional.catch_renew_firstwake_field --demo
python3 -B -S -m optional.catch_renew_firstwake_field_resident --demo
python3 -B -S -m optional.catch_renew_firstwake_history
python3 -B -S -m optional.catch_renew_firstwake_kit
python3 -B -S -m unittest discover -s tests -p 'test_catch_renew_firstwake*.py'
node tests/renew-firstwake-browser.cjs --data-only
```

보존된 자료로 재검사한다. [실측 수집기](../optional/catch_renew_firstwake_capture.py)는 별도로 준비한 격리 WooCommerce 실행 환경과 Playwright가 필요하다. 다시 실험할 때는 기존 실측과 구분해 다른 경로에 보관한다.
