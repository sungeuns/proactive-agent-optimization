# 처음 가격을 기다릴 때와 중간 가격을 기록할 때의 차이

배송비를 포함한 책 한 권의 예산이 10만 원입니다. 비서가 두 번 연속 확인한 총액은 99,000원입니다. 그사이 총액이 101,000원까지 올랐다면 두 번째 99,000원은 다시 예산 안에 들어온 가격입니다. 이 실습에서 판매자가 남긴 가격 기록과 사용자가 허용한 등록 대기가 각각 어떤 차이를 만드는지 확인하세요.

## 1. 네 사례를 한 번에 재생하기

Linux에서 `OfferWatch-Run.zip`을 본인만 접근할 수 있는 새 폴더에 풀고 `START.ko.md`가 있는 폴더에서 실행합니다. Python 3.11 이상과 기본 SQLite 모듈을 사용합니다. 네트워크, 계정, 추가 패키지는 필요 없습니다.

```sh
python3 -I -B -S demo.py
```

```json
{"cases":4,"reviews":{"html":{"opening":1,"wait":2},"json":{"opening":1,"wait":2},"run":{"opening":2,"wait":4}},"duplicates":0,"withdrawn":6,"sent":false}
```

| 판매자가 공개한 내용 | 시작할 때만 등록 | 첫 가격까지 대기 허용 |
|---|---:|---:|
| 현재 총액 HTML | 1/4 | 2/4 |
| 현재 총액 JSON | 1/4 | 2/4 |
| 최근 연속 관측 이력이 있는 JSON | 2/4 | 4/4 |

각 칸은 같은 네 사례 중 검토 후보를 한 번 얻은 사례 수입니다. 데모는 기기의 임시 데이터베이스를 사용합니다. 조건별로 마지막 가격표를 다시 읽어 중복 후보가 없는지 확인합니다. 별도로 대기 중 철회 3건과 등록 후 철회 3건도 재생합니다. 어떤 실습도 알림을 표시하거나 보내지 않으며 물건을 주문하지 않습니다. 미리 구성한 네 경로만으로 실제 매장의 효과를 추정할 수 없습니다.

## 2. 판매자와 비서가 각각 본 가격 비교하기

비서는 1번, 2번, 4번에만 확인합니다. 3번의 총액은 판매자가 관측했습니다. 단위는 원입니다. 아래의 ‘없음’은 책의 가격을 확인할 수 없었다는 뜻입니다. 다른 상품인 펜은 계속 88,000원입니다.

| 폴더 | 1번 | 2번 | 3번 · 비서 부재 | 4번 | 검토 후보를 얻는 데 필요한 조건 |
|---|---:|---:|---:|---:|---|
| `open-direct` | 99,000 | 120,000 | 101,000 | 99,000 | 현재 총액만으로 가능 |
| `open-hidden` | 99,000 | 99,000 | 101,000 | 99,000 | 중간 가격 기록 |
| `late-direct` | 없음 | 120,000 | 101,000 | 99,000 | 등록 대기 |
| `late-hidden` | 없음 | 99,000 | 101,000 | 99,000 | 등록 대기와 중간 가격 기록 모두 |

`seller`에는 판매자만 사용하는 시점별 원본이 있습니다. `public`에는 같은 원본을 세 가지 방식으로 내보낸 파일이 있습니다. `private`에는 비서의 예산과 대기 여부 등 사용자 설정이 들어갑니다. 이 예시에서 거래 조건은 `Trial`, 상품 코드는 `BOOK`, 동의 종료 시각은 Unix 초로 1700080000입니다.

## 3. 판매자 쪽에서 가격표 만들기

`seller/late-hidden/4.json`을 열어 시각과 상품별 총액을 확인하세요. 시각은 Unix 초이며 오래된 순으로 적습니다. 각 관측에는 동일한 거래 조건으로 확인한 상품의 배송 포함 총액만 넣습니다. 실습에서는 최대 8개 시점까지 받습니다.

각 시각에 책만 확인할 수 없었다면 그 시각의 목록에서 `BOOK`을 빼세요. 모든 상품을 확인할 수 없었다면 시각은 남기고 상품 목록을 빈 객체로 적습니다. 예컨대 `[1700000300,{}]`입니다. 중간 시점을 건너뛰거나 확인할 수 없는 가격을 이전 값으로 채우면 거짓 가격 이력이 생길 수 있습니다. 이력 파일에는 상품마다 마지막으로 끊긴 뒤부터 현재까지 확인한 총액만 남습니다.

```sh
python3 -I -B -S run.py publish html Trial < seller/late-hidden/4.json > public/rebuilt.html
python3 -I -B -S run.py publish json Trial < seller/late-hidden/4.json > public/rebuilt.json
python3 -I -B -S run.py publish run Trial < seller/late-hidden/4.json > public/rebuilt.run.json
```

위 명령은 `public/rebuilt`로 시작하는 세 파일을 쓰며, 다시 실행하면 그 세 파일을 교체합니다. 각각 `public/late-hidden`의 `4.html`, `4.json`, `4.run.json`과 같은 내용입니다. 3번 시각의 한도 초과를 확인할 수 있는 파일은 마지막 파일입니다. 판매자 쪽에 비서의 개인 설정은 필요 없습니다.

## 4. 비서 쪽에서 첫 가격을 기다린 뒤 확인하기

사용자가 첫 가격까지 기다리도록 미리 동의했다면 `wait` 설정을 사용합니다. 두 시각 인수는 순서대로 **판매자의 최신 관측 시각**과 **현재 기기 시각**입니다. 과거 기록을 재현하기 위해 두 시각을 같게 두었습니다. 실제 감시에서는 각 시각을 별도로 확인하고 과거 가격을 지금 확인한 가격으로 다시 적지 마세요.

```sh
python3 -I -B -S run.py init private/watch.db private/run-wait.json 1700000100 1700000100 < public/late-hidden/1.run.json
python3 -I -B -S run.py sync private/watch.db 1700000200 1700000200 < public/late-hidden/2.run.json
python3 -I -B -S run.py sync private/watch.db 1700000400 1700000400 < public/late-hidden/4.run.json
python3 -I -B -S run.py sync private/watch.db 1700000400 1700000400 < public/late-hidden/4.run.json
```

1. `waiting`이면 아직 책의 가격을 확인하지 못했습니다.
2. `started`이면 책의 가격을 처음 확인했습니다. 예산 이내여도 첫 가격은 비교 기준으로만 씁니다.
3. `review`이면 1700000300초에 한도를 넘었다가 1700000400초에 99,000원으로 내려왔음을 확인한 것입니다.
4. 같은 자료를 한 번 더 주면 `replay`입니다. 이미 반환된 검토 후보를 다시 내지 않습니다.

비교를 위해 아래 명령으로 현재 총액만 읽는 비서도 실행해 보세요. 마지막 결과는 `empty`입니다. 확인 시점에 본 두 가격이 모두 99,000원이므로 중간의 한도 초과를 알 수 없습니다.

```sh
python3 -I -B -S run.py init private/current.db private/json-wait.json 1700000100 1700000100 < public/late-hidden/1.json
python3 -I -B -S run.py sync private/current.db 1700000200 1700000200 < public/late-hidden/2.json
python3 -I -B -S run.py sync private/current.db 1700000400 1700000400 < public/late-hidden/4.json
```

## 5. 대기 중에 마음이 바뀌었다면

```sh
python3 -I -B -S run.py init private/stopped.db private/run-wait.json 1700000100 1700000100 < public/late-hidden/1.run.json
python3 -I -B -S run.py withdraw private/stopped.db
python3 -I -B -S run.py sync private/stopped.db 1700000200 1700000200 < public/late-hidden/2.run.json
python3 -I -B -S run.py sync private/stopped.db 1700000400 1700000400 < public/late-hidden/4.run.json
```

두 번째 명령부터 계속 `withdrawn`이어야 합니다. 대기를 허용하지 않는 `opening` 설정에서는 첫 가격표에 책이 없으면 `missed`로 종료됩니다. 동의 기한이 지나면 `expired`입니다. 철회·만료한 요청을 다시 시작하려면 사용자의 새 동의가 필요합니다.

## 6. 실제 연동 전에 확인할 점

- 비서는 신뢰할 수 있는 출처의 공개 파일과 사용자가 동의한 거래 조건을 대조해야 합니다. 같은 관측 시각의 원문이 바뀌거나 `hold` 오류가 나면 근거부터 다시 확인하세요. 공개 파일의 공백이나 줄바꿈도 그대로 유지합니다.
- 시작한 뒤 가격표에 책이 없으면 `missing`, 다음 방문에 책이 보이면 `resumed`로 새 기준을 잡습니다. 이력 파일에서 직전 방문 시각과 겹치는 부분이 사라졌을 때도 새 기준을 잡습니다. 현재 총액만 받는 비서는 방문 사이에 누락된 관측이 있었는지 확인할 수 없습니다.
- 한도 초과 시각은 마지막 방문과 감시 시작보다 이르지 않아야 하며, 기기 시각으로부터 3시간 안에 있어야 합니다. 이 조건이 가격 유효 기간을 보장하지는 않습니다.
- `review`는 장바구니 총액, 배송비, 재고, 행사 종료 시각과 현재 동의를 다시 확인하라는 요청입니다. 후보 반환과 함께 처리가 끝나므로 그 직후 비서가 중단되면 후보를 잃을 수 있습니다.
- 수동 명령으로 만든 데이터베이스는 그대로 남습니다. 기기의 `private` 폴더와 명령 실행 결과는 공개하지 마세요. `init`은 기존 파일을 덮어쓰지 않습니다. 처음부터 다시 실습할 때는 새 폴더에 압축을 푸세요.
