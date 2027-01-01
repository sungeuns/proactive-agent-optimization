# 일주일 가격을 확인하고 할인 알림 고르기

**먼저 ‘실습.html’을 연다.** 실제 사이트 접속과 주문, 알림 발송은 없다. 화면에서 ‘어제만 올랐다가 원래 가격으로 돌아온 경우’와 ‘조금씩 싸지는 경우’를 골라 그래프와 결과를 비교한다. 배송비를 포함한 단품 한 개를 가정한다.

## 내 가격을 넣을 때

- 같은 매장과 지역, 상품·옵션·수량·배송 방법, 회원 조건으로 비교한다. 매일 같은 UTC 시각의 확인 기록을 쓴다. 일주일 내내 싸거나 비쌌다는 뜻은 아니다.
- `week.csv`와 `return.csv`를 실습 화면 또는 명령줄에서 연다. UTF-8, 헤더 `day,total_krw`, 7일 전부터 오늘까지 순서대로 8행이다. 원 단위 1~999,999,999의 정수이며 지난 날짜를 모르면 금액만 비워 둔다. 품절을 0원으로 입력하지 않는다. 이름, 실제 주소, 구매 기록 식별자를 넣지 않는다.
- 전날 예산을 초과했다가 오늘 이내로 들어온 상품 중, 지난 일곱 번 중 다섯 번 이상이 오늘보다 최소 인하액 이상 비쌌을 때를 찾는다. 두 값이 같으면 그 날짜도 센다. 예산과 최소 인하액은 사용자가 정한다. 5일 조건은 실험 예시다.

## 개발자용 재생

압축을 푼 폴더에서 Linux와 Python 3.12 또는 3.14로 실행한다. 입력은 가상 상품 RP-01이다.

```sh
python3 -B -S offerwatch_renew_usual_pilot.py --self-test
python3 -B -S offerwatch_renew_usual_pilot.py compare return.csv --cap 100000 --minimum 5000
python3 -B -S offerwatch_renew_usual_pilot.py compare week.csv --cap 100000 --minimum 5000
python3 -B -S offerwatch_renew_usual_pilot.py hourly hours.csv
```

`previous`는 어제와 오늘의 차액, `median`은 중앙값, `week`는 일주일 전체, `third`는 세 번째로 낮은 총액으로 판단한다. `candidate`는 다음 검산 대상, `skip`은 제외, `hold`는 근거 부족이다. 누락이 있으면 그날 금액을 허용 범위 양 끝으로 각각 가정한 결과가 `bounds`다. 양쪽 결론이 다르면 보류한다.

`hours.csv`는 매일 정오만 109,000원이고 나머지 시간에는 10만 원이다. `hourly`는 하루에 24번 자료가 있을 때 13번 이상 비쌌던 날을 세는 별도 방법이다. 각 날짜의 열두 번째 낮은 금액을 구한 뒤 그 일곱 값의 세 번째를 고른다. 예제는 두 경계가 모두 10만 원이다. 자료가 없는 시간은 빈칸으로 둔다. 이 명령은 과거 비교액만 구하며 일 1회용 공지에 섞지 않는다.

## 판매자 공지와 비서의 대조

```sh
python3 -B -S offerwatch_renew_usual_pilot.py publish week.csv --terms terms.csv --format html
python3 -B -S offerwatch_renew_usual_pilot.py publish week.csv --terms terms.csv --format json
python3 -B -S offerwatch_renew_usual_pilot.py hint week.csv
python3 -B -S offerwatch_renew_usual_pilot.py check notice.json --format json --watch watch.csv --receipts receipts.csv --cart cart.csv --replay-ms 1800000001000
python3 -B -S offerwatch_renew_usual_pilot.py check notice.html --format html --watch watch.csv --receipts receipts.csv --cart cart.csv --replay-ms 1800000001000 --hint 115 --limit 4
```

1. 판매자는 `terms.csv`에 같은 대상의 전날과 오늘 검산된 단가, 배송료, 판 번호와 관측·종료 시각을 넣는다. 시간은 유닉스 밀리초다. `publish`는 일주일 자료의 끝 두 합계와 대조한 뒤 고정 형식 본문을 표준 출력으로 쓴다. HTML과 JSON에 같은 값이 들어간다. 예제 결과가 `notice.html`, `notice.json`이다. 실제 웹페이지를 자동 해석하지 않는다.
2. `hint`는 높은 다섯 날짜를 가리키는 정수다. 7일 전부터 차례로 1, 2, 4, 8, 16, 32, 64를 부여해 고른 값만 더한다. 115는 7일 전·6일 전·3일 전·2일 전·어제다. 개인 예산을 몰라도 계산한다. 이 값은 선택 사항이다.
3. 기기의 `watch.csv`에는 사용자 예산·최소 인하액·이미 처리한 판·명시적 동의가 있다. `receipts.csv`에는 비서가 다른 경로로 보관한 같은 상품의 과거 카트 합계를 넣는다. 판매자 이력에서 복사하면 독립 검증 효과가 사라진다. 매일의 시각이 오늘 관측 시각에서 정확히 24시간 단위로 떨어져야 한다. 새로 검산한 `cart.csv`는 오늘 판과 상품, 가격 구성, 구역 및 재고까지 일치해야 한다.
4. `check`는 예제에서 판 9를 후보로 반환한다. `--hint`와 `--limit`을 함께 주면 어제를 제외한 과거 날짜를 4~6건까지 대조한다. 예제는 CSV 전체를 한 번 읽은 뒤 판정에 쓸 항목 수만 제한한다. 어제 기록을 지우거나 이미 처리한 판을 9로 바꾸거나 동의 값을 0으로 바꿔 결과를 확인한다. 독립 기록으로 조건을 증명할 수 없거나 판매자의 주장과 충돌하면 알리지 않는다.

이 파일은 시험용 입력이다. 실제 운영에서는 같은 값이 담긴 파일 두 개를 만드는 것만으로 출처가 입증되지 않는다. 공개 공지와 기기 기록의 출처, 재고와 최종 가격, 철회, 중복 차단과 기한을 확인해야 한다. 명령은 지정 시각으로 재생하며 상태를 변경하지 않는다. 호스트가 발송 뒤 판을 저장하고 사용자별 빈도를 제한해야 한다.

같이 쓰는 보조 도구의 `python3 -B -S offerwatch_renew_reprice_pilot.py --self-test`는 기존 두 시점 자료로 기기 내 MCP 구독과 재시작, 철회를 확인한다. 임시 장부를 쓰고 종료하면 삭제한다. 일주일 조건은 위의 비서용 검산에서 별도로 확인한다.
