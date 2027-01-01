# 가격표에서 펜이 빠져도 책의 가격 하락을 확인하는 방법

한 사람이 배송비를 포함해 10만 원 이하로 책과 펜을 사고 싶어 합니다. 판매자의 가격표 한 장에서 펜이 빠진 사이 책이 12만 원에서 9만 9천 원으로 내려갑니다. 비서는 책을 검토 대상으로 남기고, 펜은 다시 관측될 때까지 판단을 멈춥니다. 펜이 돌아온 날에는 가격이 싸도 검토 요청을 만들지 않습니다.

## 1. 한 번에 재생하기

Linux와 Python 3.11 이상에서 실행합니다. `OfferWatch-Trail-Partial.zip`을 본인만 접근할 수 있는 새 폴더에 풀고 `START.ko.md`가 있는 폴더에서 아래 명령을 실행하세요. 별도 설치나 네트워크 연결이 필요 없습니다.

```sh
python3 -I -B -S demo.py
```

```json
{"visits":6,"reviews":[["book",1700000300],["pen",1700000700]],"missing":2,"resumed":1,"sent":false}
```

비서는 임시 데이터베이스에서 공개 가격표 6개를 읽습니다. 첫 등록 뒤에는 같은 입력을 두 번씩 처리해 중복을 검사합니다. 펜이 누락된 방문은 두 번이고 복귀는 한 번입니다. 검토 후보 두 건 모두 배송비 포함 99,000원입니다. 이 실습은 가상 상품을 사용합니다. 화면 표시, 예약, 발송, 주문은 모두 수행하지 않습니다.

## 2. 판매자 원본과 공개 자료 비교하기

`seller`의 CSV에는 상품가, 배송비 3,000원, 재고 상태와 원래 관측 시각(`observed_at`, UTC)이 있습니다. 인접한 두 파일에서 모두 확인된 상품만 `public`의 해당 JSON에 들어갑니다. 예를 들어 `seller/2.csv` 한 장에서 펜이 빠지면 1·2번과 2·3번을 짝지은 두 공개 자료에서 펜이 빠집니다. 누락만으로 품절이나 가격 변화를 판단할 수 없습니다.

| CSV | 관측 시각(Unix 초) | 책 총액(원) | 펜 총액(원) | 공개 파일 | 처음 처리한 결과 |
|---|---:|---:|---:|---|---|
| 0 | 1700000100 | 99,000 | 99,000 | 없음 | 등록 전 기록 |
| 1 | 1700000200 | 120,000 | 120,000 | 1.json | 두 상품 등록 후 별칭 gone 철회 |
| 2 | 1700000300 | 99,000 | 누락 | 2.json | 책 검토, 펜 보류 |
| 3 | 1700000400 | 99,000 | 99,000 | 3.json | 펜 계속 보류 |
| 4 | 1700000500 | 99,000 | 99,000 | 4.json | 펜의 새 기준 확정 |
| 5 | 1700000600 | 99,000 | 101,000 | 5.json | 펜 한도 초과 |
| 6 | 1700000700 | 99,000 | 99,000 | 6.json | 펜 검토 |

## 3. 명령을 하나씩 실행하기

`private/watches.json`은 사용자 한 명의 설정입니다. `book`은 BOOK, `pen`과 `gone`은 같은 PEN을 가리킵니다. 판매 조건 코드(`series`)는 Trial이며 한도(`cap`)는 100000원, 동의 종료 시각(`stop`)은 1700080000입니다. `gone`만 철회해 같은 상품에 대한 다른 등록과 구별합니다.

두 숫자는 순서대로 **공개 자료의 마지막 관측 시각**과 **현재 기기 시각**입니다. 모두 Unix 초입니다. 실습에서는 원래 관측 당시로 돌아가 두 값을 같게 두었습니다. 실제 사용 시 신뢰할 수 있는 최신 관측 시각과 기기 시각을 각각 확인하세요.

다음 명령을 위에서부터 실행합니다. `demo.py`와 별개로 `private/demo.db`가 남습니다. `init`은 기존 파일을 덮어쓰지 않으므로 처음부터 다시 해보려면 새 폴더에 압축을 푸세요.

```sh
python3 -I -B -S partial.py init private/demo.db private/watches.json 1700000200 1700000200 < public/1.json
python3 -I -B -S partial.py withdraw private/demo.db gone
python3 -I -B -S partial.py sync private/demo.db 1700000300 1700000300 < public/2.json
python3 -I -B -S partial.py take private/demo.db 1700000300 1700000300
python3 -I -B -S partial.py sync private/demo.db 1700000400 1700000400 < public/3.json
python3 -I -B -S partial.py take private/demo.db 1700000400 1700000400
python3 -I -B -S partial.py sync private/demo.db 1700000500 1700000500 < public/4.json
python3 -I -B -S partial.py take private/demo.db 1700000500 1700000500
python3 -I -B -S partial.py sync private/demo.db 1700000600 1700000600 < public/5.json
python3 -I -B -S partial.py take private/demo.db 1700000600 1700000600
python3 -I -B -S partial.py sync private/demo.db 1700000700 1700000700 < public/6.json
python3 -I -B -S partial.py take private/demo.db 1700000700 1700000700
python3 -I -B -S partial.py sync private/demo.db 1700000700 1700000700 < public/6.json
python3 -I -B -S partial.py take private/demo.db 1700000700 1700000700
```

## 4. 결과 읽기

- `started`는 등록, `advanced`는 새 자료 처리, `replay`는 동일한 자료 재처리입니다. `through`는 처리한 자료의 마지막 시각입니다.
- `missing`이면 해당 상품의 대기 후보를 지웁니다. 이때 `through`는 누락된 상품의 가격을 확인한 시각으로 쓸 수 없습니다. `resumed`에서는 새 기준만 저장합니다. 누락 구간의 가격 하락은 놓칠 수 있습니다.
- `pending:true`이면 `take`로 후보를 한 번 꺼낼 수 있습니다. `review`에서 `over_at`은 마지막 한도 초과 시각, `observed`는 최신 관측 시각, `total`은 총액입니다. 마지막 재시도에서는 책과 펜 모두 `empty`입니다. 꺼낸 뒤 비서가 멈추면 후보를 잃을 수 있습니다.
- `withdrawn`은 동의 철회, `expired`는 동의 만료입니다. `gap`은 가격표의 시간 범위가 직전 기록과 이어지지 않아 감시를 종료한 상태입니다. 재등록하려면 새 동의와 새 별칭이 필요합니다.
- 오류로 `hold`가 나오면 처리를 멈추고 시간 순서, 판매 조건, 겹치는 기록과 원문을 확인하세요. JSON 끝에 줄바꿈을 붙여도 검증에 실패합니다. 이전 결과로 알림을 만들지 마세요.

## 5. 처음부터 펜이 없는 경우에 등록을 기다리기

사용자가 **지정한 상품이 나중에 가격표에 나타나면 감시를 시작해도 된다고 미리 동의한 경우**에만 `wait.py`를 사용하세요. 이 예제에서는 같은 설정으로 `public/2.json`부터 시작합니다. 앞 실습과 별개로 `private/wait.db`를 만듭니다.

```sh
python3 -I -B -S wait.py init private/wait.db private/watches.json 1700000300 1700000300 < public/2.json
python3 -I -B -S wait.py withdraw private/wait.db gone
python3 -I -B -S wait.py sync private/wait.db 1700000400 1700000400 < public/3.json
python3 -I -B -S wait.py sync private/wait.db 1700000500 1700000500 < public/4.json
python3 -I -B -S wait.py sync private/wait.db 1700000600 1700000600 < public/5.json
python3 -I -B -S wait.py sync private/wait.db 1700000700 1700000700 < public/6.json
python3 -I -B -S wait.py take private/wait.db 1700000700 1700000700
python3 -I -B -S wait.py take private/wait.db 1700000700 1700000700
```

- `2.json`에서 책은 바로 등록됩니다. 등록 전에 일어난 책의 가격 하락은 검토하지 않습니다. `pen`과 `gone`은 `waiting`입니다. 대기 중인 `gone`만 철회합니다.
- `3.json`에서도 `pen`은 대기합니다. `4.json`에서 처음 확인한 펜의 총액 99,000원이 기준이 됩니다. `started`와 `pending:false`가 함께 나옵니다.
- `5.json`에서 펜이 101,000원으로 올랐다가 `6.json`에서 99,000원으로 내려갑니다. 첫 `take`에서 `pen`만 `review`가 됩니다. 두 번째에는 `book`과 `pen` 모두 `empty`입니다. `gone`은 계속 `withdrawn`입니다.

## 6. 직접 연결하기 전에

`partial.py`는 처음 등록할 때 선택한 상품이 모두 가격표에 있어야 합니다. `wait.py`의 등록 대기에는 사용자 동의가 필요합니다. 두 예제는 데이터베이스를 따로 사용하세요. 한 데이터베이스는 한 사람과 신뢰할 수 있는 한 판매 조건에만 쓰세요. 예전 Batch 데이터베이스와 호환되지 않습니다. `private` 폴더, 데이터베이스와 실행 결과는 기기 안에 보관하고 판매자에게 보내지 마세요. 같은 계정에서 파일을 변조하는 프로그램까지 차단하지는 않습니다.

대기 중인 후보는 마지막 한도 초과 관측에서 3시간을 넘기거나 다시 한도를 넘으면 사라집니다. 이 3시간은 구매 가능 기간을 보장하지 않습니다. 검토 시점에 동의, 현재 장바구니 총액, 배송 조건, 재고와 행사 마감을 별도로 확인해야 합니다. 이 실습으로 실제 알림 도달률이나 구매 전환율을 알 수 없습니다.
