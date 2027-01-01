# OfferWatch · 행사가 다시 열리면 한 번만 확인하기

이 ZIP은 로컬 실험용이다. Python 3.11 이상에서 별도 패키지 없이 실행한다. 계정 연결, 인터넷 요청, 사용자 알림과 주문 기능은 없다. 카페24 입력은 공식 문서 형태로 만든 예제이고, 우커머스 입력은 격리된 시험 매장에서 관측한 상품이다.

## 먼저 한 줄로 실행하기

ZIP이 있는 폴더에서 실행한다. 파일을 풀지 않아도 된다.

```sh
python3 -I -B OfferWatch-Episode.zip demo
```

카페24 예제를 읽고 가상의 두 번째 회차로 바꾼다. 로컬 기기 상태를 다시 열며 이미 검토한 행사, 새 행사, 동일 응답의 재시도와 동의 철회를 거친다. `local_card`는 로컬 표시 후보를 뜻한다. `sent`와 `orders`는 모두 거짓이다.

## 두 공개 가격표 비교

아래 명령은 ZIP을 풀었을 때 들어 있는 `before.json`과 `after.json`을 쓴다. 압축 파일을 별도 폴더에 복사하고, 기존 파일이 없는 위치에서 실행한다.

```sh
python3 -I -B -m zipfile -e OfferWatch-Episode.zip example
python3 -I -B OfferWatch-Episode.zip compare example/before.json example/after.json P1 100000 0 yes
python3 -I -B OfferWatch-Episode.zip validate < example/woo.json
```

- 순서대로 이전·현재 가격표, 한 상품의 코드, 기기 한도, 예상 배송료, 재고 가정 `yes` 또는 `no`를 준다. 개인 주소·이름·주문 정보는 쓰지 않는다. 실험용 숫자는 로컬 명령 이력에 남을 수 있다.
- `price`는 가격, `start`는 시작일, `window`는 기간, `terms`는 금액과 기간이 달라졌는지 비교한다. `episode`는 판매자가 유지하는 회차가 바뀌었을 때 검사한다. `cart`는 매번 장바구니를 확인한 뒤 회차를 비교한다고 가정하고, `once`는 현재 실행에서 처음 통과한 상품을 한 번 고른다.
- 각 방식에서 `check`는 검산 요청 여부와 그 사유다. `result`는 지금 가격표가 옳다는 가정에서 가상 응답을 적용한 결과다. A→B 두 판으로 임의의 실시간 가격 변경을 검증할 수는 없다. `bytes`는 형식별 압축 전 본문 크기다.

## 기기 재시작과 철회

이전 단계처럼 ZIP을 푼 상태에서 실행한다. `local.db`는 이 예제 전용 새 파일이어야 한다. 같은 등록에서 상태를 재사용해야 중복을 걸러낸다.

```sh
python3 -I -B OfferWatch-Episode.zip arm local.db example/before.json P1 100000
python3 -I -B OfferWatch-Episode.zip inspect local.db example/after.json
python3 -I -B OfferWatch-Episode.zip confirm local.db < example/quote.json
python3 -I -B OfferWatch-Episode.zip confirm local.db < example/quote.json
python3 -I -B OfferWatch-Episode.zip inspect local.db example/later.json
python3 -I -B OfferWatch-Episode.zip cancel local.db
python3 -I -B OfferWatch-Episode.zip inspect local.db example/later.json
```

기대 순서는 `watching → check → local_card → spent → repeat → withdrawn → withdrawn`이다. `after.json`은 가격과 두 날짜를 그대로 둔 채 P1의 회차만 바꿨다. 다른 상품에 같은 회차 이름이 있어도 서로 영향을 주지 않는다. 예제는 다시 시작한 같은 회차에서 이미 검토한 금액보다 더 내려갔을 때도 한 번만 처리한다.

`inspect`는 저장된 가격표의 시각에서 20ms 뒤를 가상 확인 시각으로 쓴다. `confirm`은 같은 기기에서 받은 검산 응답이라는 가정이다. `ticket`은 최신 확인에 붙인 기기 내부 순번이며 인증 수단으로 쓰지 않는다. 기기 한도와 과거 회차를 담은 DB는 개인 영역에만 둔다. 매장 파일만으로 동의 여부를 정하지 않는다. 검산과 상태 저장 사이의 실패는 다시 확인할 수 있지만, 상태 저장 뒤 실제 표시 전에 실패하는 경우까지 복구하지 않는다.

## 매장 데이터 연결

```sh
python3 -I -B OfferWatch-Episode.zip cafe demo
python3 -I -B OfferWatch-Episode.zip cafe template
python3 -I -B OfferWatch-Episode.zip cafe sample > input.json
python3 -I -B OfferWatch-Episode.zip cafe convert input.json > public.json
python3 -I -B OfferWatch-Episode.zip pack html episode < public.json
python3 -I -B OfferWatch-Episode.zip pack json episode < public.json
```

카페24는 함께 들어 있는 `CAFE24.ko.md`의 지원 범위와 확인 항목을 따른다. 관리자 원문은 기기에 넘기지 않는다. 같은 판매자·채널·상품·통화 안에서만 비교한다. `at`, `start`, `end`는 UTC 기준 초, 장바구니 검산 시각과 기기 시각은 밀리초다. 종료 시각은 포함하지 않는다. 판매자 코드는 공개용 가명을 권장한다. 회원 전용, 중복 할인과 시간대 미확정은 이 도구의 적용 대상 밖이다.

새 행사를 여는 경우에만 판매자가 새 회차를 발급한다. 단순 날짜 변경·재개는 같은 값으로 유지한다. 잘못된 회차를 판매자와 장바구니가 동시에 반환하면 두 출처가 일치해도 오류가 난다. 전문 쇼핑 비서에 연결하기 전, 허가된 매장·기기에서 실제 동의와 재고·총액·진행 여부를 확인하고 실험 중에 발송을 끈 상태에서 결과부터 대조한다.
