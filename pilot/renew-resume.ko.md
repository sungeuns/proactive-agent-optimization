# 재입고와 재할인을 구분하는 비서 실습

실습.html에서 가상 상품 한 개의 가격을 바꾸거나 직접 기록한 예시를 열 수 있습니다. 실습 도구 ZIP을 받은 경우 아래 파일을 한 폴더에 풀어 사용하세요. 오프라인 예제는 Python 3.12 또는 3.14의 표준 라이브러리만 사용합니다. 개인 계정, 외부 발송, 결제는 없습니다.

## 먼저 확인할 두 가지 결과

```sh
python3 -I -B -S demo.py
python3 -I -B -S resume.py compare example.csv --join 1 --cap 100000
```

첫 명령은 임시 매장에서 WP-CLI로 읽은 r1.csv부터 r4.csv까지를 사용합니다. 명령마다 별도 프로세스를 시작하고 개인 저장소는 종료할 때 삭제합니다.

- 첫 판에서 배송비 포함 101,000원인 A·C·G에 동의하고 G를 철회합니다. 기기가 꺼진 동안 A와 C가 100,000원이 되지만 C의 마지막 재고가 선점됩니다. 세 번째 판에서 C의 선점이 풀립니다.
- continuous는 마지막 재고 중단보다 뒤에 관측된 초과 가격만 인정하므로 A만 남습니다. skip은 선점되기 전에 관측한 초과 가격도 인정해 A와 C가 남습니다. 두 방식 모두 구매할 수 없던 판의 금액은 인상 근거로 쓰지 않습니다.
- 세 번째 판 A를 단품 장바구니에서 다시 읽은 금액과 대조해 한 번만 승인합니다. 다음 승인과 판번호 되돌리기는 거절합니다. 네 번째 판에서는 배송비가 1원 올라 남은 후보가 사라집니다. 출력의 accepted는 로컬 확인이고 sent는 0입니다.

둘째 명령의 example.csv는 실습 화면과 같은 단일 상품 여섯 판입니다. 최종 가격이 한도 이내여도 품절 전 인상만 있었다면 continuous는 false가 됩니다. 비교 전용 CSV는 한 상품, r1부터 연속 2~64행, 64KiB 이내입니다. 등록은 구매 가능 판부터 마지막 직전까지 허용합니다. witness는 마지막 유효 초과 판입니다.

## 판매자 파일과 비서 파일을 분리하세요

한 판매자와 배송 구역, KRW 단품 한 개에 한정합니다. WooCommerce.ko.md의 내보내기 예시는 로컬 복제본에서만 사용하세요. 판매자가 보관할 자료는 한 판에 1~128개 상품을 담은 표입니다. UTF-8 CSV의 열은 shop,zone,revision,sku,unit,shipping,fee,stock,held입니다. 마지막 다섯 값은 단가·배송비·필수 수수료·총재고·선점량입니다. 구역은 다섯 자리 숫자입니다. 한 판 전체에 같은 판번호를 줍니다.

```sh
python3 -I -B -S resume.py publish r1.csv --issued-ms "$FIRST" --until-ms "$END1" > first.json
python3 -I -B -S resume.py head first.json > head1.json
python3 -I -B -S device.py local.db join first.json head1.json continuous.json --consent
python3 -I -B -S device.py local.db revoke OW-G
python3 -I -B -S resume.py publish r2.csv --previous first.json --issued-ms "$SECOND" --until-ms "$END2" > second.json
python3 -I -B -S resume.py publish r3.csv --previous second.json --issued-ms "$THIRD" --until-ms "$END3" > packet.json
python3 -I -B -S resume.py head packet.json > head.json
python3 -I -B -S resume.py verify packet.json head.json
python3 -I -B -S device.py local.db check packet.json head.json
python3 -I -B -S device.py local.db accept packet.json head.json OW-A quote3.csv
```

위 명령은 매장 적용 순서입니다. FIRST·SECOND·THIRD와 END1·END2·END3은 실제 발행·만료 Unix 밀리초입니다. 등록 시각 뒤에 발행된 새 판만 적용하세요. 각 명령이 성공할 때만 다음 단계로 가세요. 셸이 기존 파일을 비울 수 있으므로 입력과 출력은 분리하고 각 판에 새 파일명을 사용하세요. 첫 자동 예제는 고정 상품의 재생을 위해 실행 시각을 사용합니다. 실데이터의 발행 시간을 다시 찍지 마세요.

- **판매자**는 신뢰 가능한 관측이 있을 때에만 판을 하나씩 올립니다. 판을 건너뛰면 직전 원본을 복원하세요. 판매 불가와 관측 누락은 구분합니다. 상품 구성·구역이 바뀌거나 이전 게시물을 복구할 수 없다면 새 자료로 다시 등록하세요. 시간 간격이 긴 두 판 사이에 보지 못한 가격·선점은 판정할 수 없습니다.
- **비서**는 직접 확인한 최신 판 정보와 묶음 파일을 대조합니다. 이전에 승인한 판보다 낮거나 같은 번호에 다른 내용이면 보류합니다. 예제는 같은 폴더에서 모든 파일을 만듭니다. 실제 도입에서 판 정보는 별도로 신뢰할 수 있는 최신 출처가 필요합니다. 내용 지문은 발행자 인증이나 중간 판의 진실성, 판매자 쪽에서 누락된 기록을 보장하지 않습니다. 오래된 두 파일을 함께 받으면 기기가 더 새 판을 본 적이 없는 경우 알아채지 못합니다.
- **기기 전용** 파일에는 예산, 선호 방식, 동의, 기기 장부가 있습니다. continuous.json과 skip.json이 예시입니다. 두 파일을 매장에 보내지 마세요. 공개 후보의 검토용 읽기 전용 연결은 MCP.ko.md를 참고하세요. 최신 판을 먼저 check로 확인합니다. 철회는 판이 없어도 가능합니다.
- **승인** 직전에는 같은 상품·판·구역의 결제액과 재고를 독립적으로 다시 확인하세요. quote3.csv는 예제의 A 전용입니다. 실제로 최신 견적인지는 호출자가 확인해야 합니다. 승인한 관심은 한 번만 처리하고 삭제합니다. 같은 상품을 다시 등록하려면 새 동의가 필요합니다. 외부 메시지와 연결되지 않습니다.

상품별 최고점은 짧게 유지될 수도 있지만 가격이 계속 떨어지면 매번 과거 행이 남습니다. 게시물 2MiB 한도를 넘으면 보류합니다. 전 상품 재고·가격 이력을 공개할 권한과 공개에 따른 영향을 별도로 검토하세요.

## 여러 후보를 함께 확인하기

같은 판에 후보가 많으면 위 절차의 마지막 accept 한 줄 대신 아래 명령을 사용합니다. 먼저 device.py check로 동일 판을 확인하고, 직접 승인할 상품만 기기 내부의 requested.json에 문자열 배열로 적으세요. 예시에는 OW-A와 OW-C가 있습니다. quotes3.csv는 두 상품의 매장 검산 결과를 사용합니다. 결제 금액은 별도 장바구니에서 가져왔고 총재고와 선점 수량은 내보낸 표에서 가져왔습니다.

```sh
python3 -I -B -S batch.py local.db packet.json head.json quotes3.csv requested.json
```

판과 구역이 정확히 맞아야 합니다. 요청 목록에 있는 각 상품의 별도 견적이 필요합니다. 가격표와 견적이 다르거나, 철회했거나, 이미 승인했거나, 조건을 충족하지 않으면 그 상품은 처리하지 않습니다. 나머지 일치한 후보들은 한꺼번에 장부에서 제거합니다. 이력과 동의는 저장 중 한 번 다시 검사합니다. 한 건씩 점검하는 경로와 철회가 끼어들 수 있는 시점이 다릅니다. 승인 뒤 실제 메시지 전송은 없고, 저장 직후 프로세스가 종료되면 화면에 보였는지 알 수 없습니다.
