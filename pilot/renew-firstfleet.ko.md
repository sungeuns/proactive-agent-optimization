# 여러 상품의 할인을 함께 확인하기

[브라우저 실습](../docs/renew-firstfleet.ko.html)을 열고 가격표와 관심 분포를 바꿔 보세요. 파일은 기기 안에서 처리합니다. 예시 256명이 상품 144개를 지켜보는 조건에서 19번 조회해 145개 상품을 읽는 계획이 나옵니다. 요청 한 번의 부담과 상품 한 줄의 부담을 각각 300과 145로 놓은 계산입니다. 실제 매장 비용을 확인한 뒤 값을 정하세요.

## 1. 내 매장에서 어떤 크기가 유리한가

Python 3.12 또는 3.14와 OfferWatch-FirstFleet.zip을 준비하세요. 압축을 푼 폴더에서는 ZIP 경로 대신 `.`을 쓸 수 있습니다. 예시는 새 폴더에서 실행하세요. 이미 있는 출력 파일은 덮어씁니다.

```sh
python3 -I -B -S OfferWatch-FirstFleet.zip
python3 -I -B -S OfferWatch-FirstFleet.zip --emit csv > test.csv
python3 -I -B -S OfferWatch-FirstFleet.zip --csv test.csv --pattern spread --count 256 --sku ITEM-003 --limit 100000
python3 -I -B -S OfferWatch-FirstFleet.zip --csv test.csv --pattern mixed --overhead 4300
```

- `focus`는 한 상품, `near`는 인접 16개까지, `spread`는 등간격 16개까지, `all`은 앞에서부터 신청 수까지 봅니다. `mixed`는 앞쪽 절반과 나머지 구간에서 최대 16개를 고릅니다. 실제 개인별 관심을 넣지 않습니다.
- `plan`의 각 항목은 묶음 크기와 0부터 시작하는 페이지 번호입니다. `gets`는 첫 공개 요청 수, `extra`는 관심 밖 상품 수입니다. 별도 `example`은 지정 상품 하나의 한도를 적용한 결과입니다. `wouldCheckPrivateCart`가 참이면 최신 개인 카트 확인이 필요합니다. 이 단계에서 알림은 보내지 않습니다.
- `--delay 109`를 넣으면 예시의 마지막 판을 읽는 순간 마감에 닿아 후보에서 빠집니다. `--limit 100001`도 시험해 보세요. 이번에는 배송비가 올라도 한도를 넘은 적이 없습니다.

## 2. 판매자가 같은 내용을 두 형태로 준비하기

```sh
python3 -I -B -S OfferWatch-FirstFleet.zip --csv test.csv --emit html --shop trial --size 100 --page 0 > catalog.html
python3 -I -B -S OfferWatch-FirstFleet.zip --csv test.csv --emit json --shop trial --size 100 --page 0 > catalog.json
```

`--emit price`는 이력 없는 현재가 HTML입니다. 묶음 크기별로 동일한 ASCII 순서와 고정 명단을 사용합니다. 페이지가 바뀌면 같은 크기 안에서 판매자·배송 조건·상품 명단·판 번호를 확인합니다. 정적 파일로 나눠 제공할 때는 서로 다른 크기와 표현에 별도 경로를 배정하세요.

```csv
seq,at,sku,price,shipping,until
1,1900000000,MUG,95000,5000,1900003600
2,1900000010,MUG,95000,5001,1900003600
3,1900000011,MUG,95000,5000,1900003600
```

같은 매장·배송지 조건에서 주문 수량 1개의 원화 합계를 사용합니다. 열은 판, 발표 시각, 상품 코드, 상품가, 배송비, 마감 시각입니다. 시각은 유닉스 초 1~4,102,444,800이며 마감은 발표보다 늦어야 합니다. 한 판의 발표 시각은 모두 같고 다음 판은 앞 판과 같거나 늦어야 합니다. 매 판에 모든 상품을 한 번씩 넣으세요. 판은 1부터 연속, 상품은 영문·숫자·밑줄·붙임표 1~48자입니다. 상품가는 1~999,999,999원, 배송비는 0~999,999,999원입니다. 따옴표와 숫자 앞 0을 빼세요. UTF-8, 최대 4 MiB, 5만 행, 1,000개 상품, 500판을 지원합니다. 고객 정보나 카트 원문은 넣지 마세요.

## 3. 비서가 자리를 비웠다면

```sh
python3 -I -B -S OfferWatch-FirstFleet.zip sync --csv test.csv
python3 -I -B -S OfferWatch-FirstFleet.zip sync --csv long.csv --extra 7
python3 -I -B -S OfferWatch-FirstFleet.zip sync --csv long.csv --extra 8
```

ZIP의 long.csv는 행사 기간을 1시간으로 늘린 예시입니다. 압축을 풀어 long.csv를 실행 폴더에 두세요. 첫 판에 등록하고 마지막 판 이후 첫 5분 경계에 복귀합니다. `--extra`는 추가로 쉬는 5분 구간 수입니다. 첫 판 이후 첫 가격 변경은 등록 시각보다 늦게 두세요. 합계 변동만 남기며 총 41,760구간까지 지원합니다.

기본 예시에서는 120초에 행사가 끝나 300초 뒤 256건이 모두 만료됩니다. 긴 예시에서는 8구간까지 256건의 초과 이력을 되찾습니다. 9구간째부터 전체 목록을 다시 받고 `missingHistory`를 켭니다. 과거 근거가 사라지면 후보를 보류합니다. `pages`와 `bodyBytes`는 로컬에서 만든 페이지 수와 본문 크기입니다. 개인 카트, 전송 헤더, 실제 도착 여부는 포함하지 않습니다.

## 4. 비서와 판매자 파일을 연결할 때

- `tools/offerwatch_renew_firstfleet_stream.py`의 `Mirror.sync`는 매장·순번·목록 수·페이지 번호·본문 해시를 확인한 뒤에만 한 판을 적용합니다. 재시작을 견디려면 마지막 성공 판과 상태를 함께 저장해야 합니다. 이 메모리 예제는 신뢰하는 한 공급자 전용입니다. 해시는 발행자 인증을 대신할 수 없습니다.
- `tools/offerwatch_renew_firstfleet.py`의 `start`, `register`, `tick`, `cancel`은 별도의 단일 작성자 SQLite 실험입니다. `tick`은 공개 페이지를 묶음별로 읽고 후보마다 비서가 직접 카트를 검사합니다. 공개판은 고정 크기로 읽습니다. 계획 도구의 가변 크기와 변경분 복구기는 별도 실험입니다. 고정 배송지 KR 04524, 단순 상품 한 개, 원화, 상품가 11만 원 미만, 쿠폰·세금 없는 테스트에 한정합니다.
- `fetch(style, group, etag)`는 `status, media, etag, body`를 돌려줍니다. `ask(op, key, data)`는 등록별로 분리합니다. cart에서는 인증된 원본 바이트와 수신 밀리초를, show와 lookup에서는 확인한 ticket·seq·total·shown_ms를 반환합니다. 표시처는 같은 ticket을 한 번만 처리하고 나중에도 조회할 수 있어야 합니다. 키와 장바구니 원문은 공개 경로에 보내지 마세요.
- 실습 ZIP은 기기 알림, 주문, 운영 서버 설치를 실행하지 않습니다. 실제 도입 전에는 동의 철회, 배송 조건별 분리, 가격 오류 시 보류, 실기기 전달 시각과 비용을 먼저 확인하세요.
