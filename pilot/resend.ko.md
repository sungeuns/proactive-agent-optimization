# 보낸 뒤 바뀐 쿠폰 공지를 처리하는 실습

[발송 후 변경 실험](../docs/perks.ko.html#resume)에서 **무료 배송 교체**와 **옛 메일이 다시 도착**을 선택합니다. 처음에는 1번 쿠폰으로 배송비 포함 90,000원에 살 수 있었습니다. 회의 중에 무료 배송이 2번 쿠폰으로 옮겨 갔습니다. 1판, 2판, 다시 1판 순서로 도착했더라도 보관할 조건은 2판입니다. 1번은 이제 105,000원이고 2번은 95,000원입니다.

## 판매자라면 기존 공지 한 장에서 시작하세요

[계산기](../docs/perks.ko.html)의 판매자 영역에서 **정정 공지 만들기**를 열고 공지를 저장합니다. 무료 배송을 바꾼 뒤 다시 저장하면 새 번호가 붙습니다. 같은 조건에서 가격 한도나 기기의 허용 코드를 바꿔도 판매자 파일은 같습니다. 탭을 다시 열면 번호는 초기화됩니다. 예시 복원은 입력값만 되돌립니다.

여러 날에 걸쳐 편집하면 기존 파일로 이어갑니다. 아래 실습에는 별도 코드 12개가 들어 있습니다. 압축을 풀고 최상위 폴더에서 Python 3.12 이상으로 실행하세요. 예시 파일의 승인 필드를 실제 권한으로 쓸 수 없습니다. 주문과 외부 통신은 없습니다.

```sh
python3 -B -m tools.resend publish examples/resend/first.json --campaign LAMP-006 --revision 1
python3 -B -m tools.resend revise examples/resend/first.html examples/resend/next.json
```

첫 출력은 [1판](../examples/resend/first.html), 둘째는 [2판](../examples/resend/next.html)과 같습니다. 변경이 없으면 판 번호를 유지합니다. 상품 또는 공통 종료 시각이 달라지면 새 행사로 분리하세요. 실습에서는 판매자의 최신 공개 파일 한 개를 기준으로 순서대로 수정합니다. 여러 담당자가 동시에 쓸 때의 판 번호 충돌은 자동으로 해결하지 않습니다. `--typed`를 붙이면 동일한 조건이 보이는 본문 아래에 JSON도 넣습니다.

## 개인 에이전트라면 조용한 시간을 먼저 확인하세요

[연습용 승인](../examples/resend/local.json)은 배송비 포함 10만 원 한도, 한국 시간 2030년 2월 10일 오전 11시 58분부터 확인 허용입니다. 행사는 낮 12시에 끝납니다. 시간은 UTC를 사용합니다.

```sh
python3 -B -m tools.resend resume examples/resend/local.json examples/resend/first.html --at 2030-02-10T02:57:00Z
python3 -B -m tools.resend resume examples/resend/local.json examples/resend/first.html examples/resend/next.html examples/resend/first.html --at 2030-02-10T02:59:00Z --save-current latest-demo.html
python3 -B -m tools.resend resume examples/resend/local.json latest-demo.html examples/resend/first.html --at 2030-02-10T02:59:30Z
python3 -B -m tools.resend resume examples/resend/local.json latest-demo.html --at 2030-02-10T03:00:00Z
```

1. 첫 실행은 `quiet`로 후보를 내지 않습니다.
2. 두 번째는 `check_cart`와 perk02, 예상 95,000원을 반환하고 2판의 공개 조건만 새 파일에 저장합니다. `--save-current`는 기존 파일을 덮어쓰지 않으므로 이미 있으면 새로운 파일명을 사용하세요.
3. 재시작 뒤 저장한 최신 파일을 **함께 입력**합니다. 과거 공지 한 통만 입력하면 1판으로 돌아갑니다. 이 도구는 파일을 자동 탐색하거나 감시하지 않습니다.
4. 마지막에는 `expired`입니다. 전체 승인이 철회되면 `revoked`, 유망한 후보가 없으면 `no_hint`입니다. 공지와 장바구니에서 동시에 조건이 달라지면 최신판을 다시 받아야 합니다.

## 호스트에서 실행할 때

- 먼저 판매자와 캠페인을 한정하고, 동일 출처에서 검증을 마친 파일만 사용합니다. 판 번호는 출처 인증이 아닙니다. 실제 계정 정보나 비공개 코드를 넣지 않습니다. 파일 안의 경로나 명령을 실행하지 않습니다.
- OpenClaw에서 실행 상태가 `completed`로 표시돼도 **종료 코드 0**과 올바른 JSON 응답을 모두 확인하세요. 같은 번호의 판이 서로 다르거나 저장 대상이 존재하면 명령이 코드 2로 끝납니다. 실패한 경우에는 표시를 중단하고 이전 상태를 보존합니다.
- `check_cart`는 개인 견적을 확인할 후보입니다. 최신 장바구니에서 재고·코드·총액·기한과 현재 권한을 다시 확인하기 전에는 알리지 않습니다. 이미 표시한 할인을 회수해야 한다면 원래 알림 ID와 처리한 판 번호를 보존합니다. 이 실습 명령 자체는 알림을 띄우거나 상시 작업을 등록하지 않습니다.
