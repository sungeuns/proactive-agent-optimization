# 내 매장 자료로 비서의 복귀 알림을 점검하기

[네 방식 비교](../docs/renew-lotwake.ko.html)는 계산 예시다. 먼저 주문이 막혔던 이유와 기기 준비 시점을 바꿔 본다. 아래는 실습 ZIP을 푼 폴더 안에서 실행한다. Python 3.12·3.14, Linux에서 검증했다. 네트워크 연결이나 계정은 필요 없다.

## 1. 고객에게 보내지 않고 비교한다

```sh
python3 -I -B -S shadow.py profiles.json < episodes.jsonl
```

동봉한 12개 장면의 2+1 주문 중 7개가 다시 가능했다. 일반 상품 폼으로 1개, 마지막 수량 불가 기록으로 5개, 가격과 양방향 카트 근거까지 적용해 7개를 찾는다. 확인용 추가 카트는 8개다. 화면 시간과 전환은 측정하지 않는다.

**매장 파일로 바꿔 보기**. profiles.json에는 두 옵션과 기기 소유자가 동의한 단일 구독을 넣는다. 매장 코드·SKU 순서·수량·배송비·예산이 모든 행에 동일해야 한다. 적합성 점검 전용 계열 이름은 local1이다. profiles.json은 비서 쪽 파일이다. 이름·이메일·세션·쿠키·고객 번호는 넣지 않는다.

episodes.jsonl에서 한 줄은 세 시점이 있는 한 사례다. 같은 주문을 같은 배송 조건에서 검증한다. 예시를 복사해 다음 세 필드의 값을 교체한다.

| 필드 | 넣을 값 |
|---|---|
| observations | 시간 순서대로 판매자 관측 세 개. 처음·중간·현재가 모두 있어야 한다. 각 원소의 observed는 같은 기준의 정수 밀리초이며 증가해야 한다. local은 동봉한 두 옵션 판매자 자료 형식이다. probes는 보통 null이다. |
| html | 일반 상품 폼에서 추정한 처음과 현재의 배송 포함 주문 금액 두 개. 주문 불가는 "blocked", 판독 실패는 "unknown"이다. |
| checks | 독립적인 채점용 최종 카트의 처음·중간·현재 금액 세 개. 거절과 미상 표기는 위와 같다. 이 카트를 판매자 근거에 재사용하지 않는다. |

세 checks 중 하나라도 미상이면 unknown에만 더하고 점수에서 제외한다. hit는 알릴 근거와 현재 금액이 모두 맞은 수다. 잘못된 금액은 false로 세며 실제 기회가 있었다면 miss에도 포함한다. historyWrongTotal은 이력 방식의 금액 불일치다. checks 출력은 판매자 보조 카트 수다. 개인별 입력값이나 로그를 출력하지 않는다. 한 줄 65,536바이트, 최대 100,000줄이다.

매장 규칙을 지원하지 않으면 product를 null로 둔다. 외부 오류만 보고 임의로 blocked를 채우지 않는다. 보조 검산은 매장·SKU·계열·시각이 같은 격리 매장에서 신뢰한 수량 검증기를 갖춘 경우에만 쓴다. sample.json의 foreign을 참고한다. 네 수량 조합을 각각 두 순서로 담고 두 줄의 상품·개수·상품액, 같은 수량 거절이 일치할 때만 해당 조합에 0을 남긴다. 모르는 오류, 시간 초과, 회원별 조건이면 probes를 null로 둔다. 예시의 오류 코드는 이 실험 매장에만 해당한다.

## 2. 판매자와 비서를 따로 재시작한다

```sh
python3 -I -B -S start.py demo priceGap
python3 -I -B -S start.py demo foreign
python3 -I -B -S start.py demo otherPair
```

첫 예는 단가가 잠시 올랐고, 둘째는 알 수 없는 규칙을 두 순서로 확인했다. 셋째에서는 다른 조합만 제한됐다. 첫 두 예에서 display의 첫 항목에 292000원이 있고 잠시 뒤 visible이 빈 객체로 바뀐다. 셋째는 처음부터 비어 있다. 공통으로 재확인의 retryChanged는 빈 목록이다. 각 실행은 임시 SQLite 파일을 쓰고 정리한다. 실습을 위해 세 번째 기록 후 1.5초를 예정 기한으로 둔다. 느린 기기에서는 남은 시간이 부족해 보류할 수 있다.

## 3. 로컬 MCP와 준비 신호를 연결한다

아래는 실습용 시계를 사용하는 별도 예다. 비공개 폴더에 판매자와 비서 SQLite 파일을 남긴다. 새 폴더에서 한 번만 초기화한다.

```sh
python3 -I -B -S LotWake.pyz new-seller seller.db shop OW-Q OW-S local1
python3 -I -B -S LotWake.pyz new-reader agent.db local1 0 < profiles.json
python3 -I -B -S start.py emit seller.db open.json
python3 -I -B -S LotWake.pyz wait seller.db agent.db shop OW-Q OW-S local1 0 </dev/null
python3 -I -B -S start.py emit seller.db high.json
python3 -I -B -S start.py emit seller.db open.json
printf R | python3 -I -B -S LotWake.pyz wait seller.db agent.db shop OW-Q OW-S local1 850
```

마지막 호출은 자료가 준비됐다는 로컬 신호 R과 850ms 타이머 중 빠른 쪽에서 한 번 읽는다. R이 없거나 잘못된 첫 바이트가 오면 타이머로 돌아간다. 이 예에서 open.json은 가격이 예산에 맞는 상태다. emit은 실행 시점에 그 상태를 확인했다고 가정한다. 실제 연동에는 판매자에서 확인한 시각을 그대로 넘긴다. 오래된 파일에 현재 시각을 붙이지 않는다. 동의 시작 시각 0은 실습에만 쓴다.

- 판매자 갱신은 LotWake.pyz seller seller.db의 표준 입력에 관측 객체 하나를 넣는다. 실제 매장에서는 원본을 신뢰하고 연속해서 기록할 수 있어야 한다. 공개 이력은 최대 16개 변경이다. 그보다 앞선 가격 변화는 사라질 수 있다. 각 조합의 마지막으로 확인된 일반 수량 불가 순번은 별도로 유지한다.
- MCP 서버를 직접 띄우려면 LotWake.pyz serve 뒤에 판매자 DB의 절대 경로와 shop OW-Q OW-S local1을 붙인다. 로컬 리소스 주소는 offerwatch://local/board다. 비서는 구독 후 최신 자료를 읽는다. wait는 서버를 새로 열고 그 과정을 한 번 수행한다.
- wait와 같은 인자에 예정 종료의 Unix 밀리초를 한 개 더 붙여 watch로 실행하면 visible과 close를 출력한다. 기한은 판매자의 예정 종료와 자료의 3초 유효 기간 중 먼저 오는 시각이다. 종료 40ms 전에 닫고, 그때까지 540ms 미만이면 보류한다. 실행 중인 명령은 닫을 때 빈 visible을 출력한다. 화면 쪽에서도 기한과 철회를 직접 지킨다. 현재 문구를 반복해서 받으면 같은 항목을 덮어쓴다.
- 동의 철회는 LotWake.pyz reader agent.db에 now, packet, cancel 필드를 보낸다. now는 정수 밀리초, packet은 null, cancel은 구독 ID 목록이다. ID가 다시 살아나지 않는다. watch가 대기 중이면 호스트가 즉시 출력을 중단하고 화면을 비운다. 예기치 않은 가격 변경 또는 매진은 마감 예약만으로 처리할 수 없다.
- 파일 권한과 로컬 입력을 신뢰하는 실험이다. 실습은 외부 매장 인증, 기기 간 시계 보정, 모바일 운영체제 기상, 실제 푸시나 결제를 제공하지 않는다. 전송 실패나 잘못된 입력으로 hold가 나오면 화면을 보류하고 원본을 확인한다. 계열이나 매장이 바뀌면 기록과 동의를 섞지 않는다.
