# 개인 기기에서 새 행사와 추가 인하를 구분하기

Linux 또는 macOS와 Python 3.11 이상이 필요하다. 묶음을 풀고 `offerwatch_catch_ledger_watch.py`가 있는 폴더에서 실행한다. 별도 패키지나 계정은 필요 없다.

```sh
python3 -I -B offerwatch_catch_ledger_watch.py demo
```

두 개를 살 때 배송비를 합쳐 20만 원까지 허용한 경우다. 첫 행사 194,000원, 같은 행사의 정정 194,000원, 별개 행사 194,000원, 그 행사의 추가 인하 192,000원 순으로 진행한다.

| 기기에 맡긴 일 | 첫 행사 | 정정 | 새 행사 | 추가 인하 |
| --- | --- | --- | --- | --- |
| campaign · 새 행사마다 한 번 | confirmed | repeat | confirmed | repeat |
| saving · 직전 표시보다 2천 원 이상 저렴 | confirmed | insufficient | insufficient | confirmed |

첫 표시 시도는 실패로 처리해 `failure`가 failed다. 새 검산으로 다시 시도한 `retry`는 confirmed, 같은 표시 증거를 다시 제출한 `duplicate`는 spent다. 마지막 별도 사례에서는 동의를 철회한 뒤 결과가 도착해 `withdrawn`이 cancelled다. 임시 SQLite를 사용하고 검산과 표시 기록, 시계는 모의 값이다. 실제 화면 표시·메시지 전송·주문은 없다.

## 기기에 연결할 때

이 파일은 신뢰한 로컬 장바구니 어댑터와 표시 프로그램 사이에서 동작한다. 외부 서버를 열거나 판매자에게 관심 목록과 예산을 보내지 않는다. 감시 한 건마다 소유자만 접근하는 전용 폴더와 새 SQLite 파일 하나를 쓴다. 예를 들어 `umask 077` 후 `mkdir -m 700 watch`로 새 폴더를 만든다. DB는 600 권한의 일반 파일이고 암호화되어 있지 않다. 감시 번호, 카드와 검산 자료는 기기 안에 둔다.

아래 명령 앞에 `python3 -I -B offerwatch_catch_ledger_watch.py`를 붙인다. 파일 대신 `-`를 주면 표준 입력의 UTF-8 JSON 한 개를 읽는다. 모든 시각은 Unix 밀리초, 한도와 금액은 원화 정수다. 기한은 해당 순간을 제외한다. 입력은 16KiB 이내이며 추가 필드와 중복 키는 허용하지 않는다. 예시 시각은 형식 설명용이다. 실제 값에는 기기 시계와 확인한 기한을 쓴다.

1. 사용자가 직접 허용한 경우에 `start watch/one.db policy.json`으로 등록한다. 다음 예시는 두 개의 **총액**이 마지막 표시보다 2,000원 이상 낮을 때를 뜻한다. 새 행사마다 한 번을 원하면 intent를 campaign, step을 0으로 둔다. 첫 적격 건은 두 방식 모두 대상이다. 출력의 watch 값을 로컬 어댑터가 보관한다.

```json
{"store":"demo","channel":"web","currency":"KRW","sku":"P1","qty":2,"cap":200000,"intent":"saving","step":2000,"consent":true,"until_ms":1800000300000}
```

2. `check watch/one.db quote.json`으로 확인한 장바구니 결과를 넣는다. 매장, 채널, 통화, 옵션까지 식별하는 SKU, 수량은 정책과 일치해야 한다. total은 배송비와 모든 비용을 포함하며 applied는 혜택의 실제 적용 여부다. campaign은 판매자 기획표의 회차다. 코드 정정이나 단순 재발행은 원래 회차를 유지한다.

```json
{"store":"demo","channel":"web","currency":"KRW","sku":"P1","qty":2,"watch":"등록할 때 받은 값","revision":1,"checked_ms":1800000000000,"end_ms":1800000060000,"campaign":"R1","active":true,"stock":true,"applied":true,"total":194000}
```

검산 뒤 5초 안에 표시를 시작해야 한다. 회차, 가격, 기한, 재고나 적용 여부가 바뀌면 어댑터가 revision을 올린다. 철회나 품절도 더 높은 판으로 즉시 전달한다. 판 번호와 검산 시각은 재시작 후에도 거꾸로 가지 않게 한다. 같은 판에서 내용이 서로 다르면 보류한다. 출력에 retire_ticket이 있으면 이전 카드 표시를 중단한다.

3. candidate는 표시 후보다. **출력 안의 card 객체만** 그대로 `begin watch/one.db card.json`에 넣고 ready가 한 번 나올 때만 표시한다. start_before_ms 전에 시작하고 finish_before_ms 전에 숨기고 결과 제출까지 마쳐야 한다. 이 기한은 행사 종료, 동의 만료, 검산 후 10초 중 가장 빠른 시각이다. 카드의 ticket은 기기 제어용이며 사용자 화면에 노출하지 않는다.
4. `receipt watch/one.db receipt.json`에 표시 프로그램이 확인한 결과를 제출한다. card에는 원래 객체를 그대로 넣고, outcome이 shown일 때는 실제로 보인 start_ms와 사라진 stop_ms를 함께 보낸다. 3초 이상 연속 표시되고 종료 후 1초 이내에 제출된 유효한 기록만 confirmed로 처리해 회차나 가격을 기억한다. 사용자가 직접 읽었는지는 알 수 없다.
5. 표시되지 않은 것이 확실하면 card와 `"outcome":"failed"` 두 필드만 제출한다. 실패를 기록한 시각보다 나중에 다시 검산해 새 후보를 요청한다. 표시 여부를 모르면 성공이나 실패를 추정하지 않는다. 표시 권한을 받은 뒤 증거 없이 만료되면 같은 판에서 다시 표시하지 않는다.
6. `status watch/one.db`는 확인 횟수와 대기 여부를 보여 준다. `resume watch/one.db`로 재시작 뒤 아직 시작하지 않은 유효 후보를 같은 번호로 복구한다. 이미 권한을 내준 경우에는 awaiting_receipt가 나오므로 다시 띄우지 않는다. `cancel watch/one.db`는 동의를 철회하고 저장한 관심 조건과 표시 이력을 지운다. 취소한 파일은 재등록에 쓰지 않는다.

이 도구는 표시 프로그램의 관측값과 매장 어댑터가 전달한 최신 상태를 신뢰한다. 실제 표시를 감시하거나 실행 중인 화면을 직접 닫는 기능은 없다. 동의 철회 시 표시 프로그램에도 중단을 전달해야 한다. 원천 갱신 지연이나 표시 직후 기기 고장으로 증거가 사라지면 실제 화면에서 한 번만 보였다고 보장할 수 없다.
