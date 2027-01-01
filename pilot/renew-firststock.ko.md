# 다시 살 수 있을 때, 어떤 알림을 원하나요?

[알림 실습](../docs/renew-firststock.ko.html)에서 재입고와 재할인 중 원하는 항목을 고르세요. ITEM-0은 1원 올랐다가 내려왔고, ITEM-1은 같은 금액으로 판매를 재개했습니다. ITEM-2는 중간에 상태를 확인할 수 없었습니다. ITEM-3은 두 이유가 모두 있습니다. 10만 원 한도에서 둘 중 하나라도 원하면 3개가 후보입니다. 예시와 내 CSV는 기기 안에서 처리합니다.

## 판매자 · 가격표 한 장부터

Python 3.12 또는 3.14와 OfferWatch-FirstStock.zip을 준비하세요. 압축을 풀지 않고 실행합니다. 예시는 빈 폴더에서 실행하세요. 출력 파일과 같은 이름의 기존 파일은 덮어씁니다.

```sh
python3 -I -B -S OfferWatch-FirstStock.zip --emit csv > shop.csv
python3 -I -B -S OfferWatch-FirstStock.zip --csv shop.csv --intent restock --limit 100000
python3 -I -B -S OfferWatch-FirstStock.zip --csv shop.csv --emit html > history.html
python3 -I -B -S OfferWatch-FirstStock.zip --csv shop.csv --emit json > history.json
python3 -I -B -S OfferWatch-FirstStock.zip --csv shop.csv --emit proof > board.json
```

- `seq,at,sku,price,shipping,until,stock` 순서입니다. UTF-8, 따옴표 없는 7열, 최대 4 MiB·5만 행·상품 1,000개·128판입니다. 각 판은 1부터 연속입니다. 매번 같은 상품을 한 번씩 넣습니다. 상품은 영문·숫자·붙임표·밑줄 1~48자입니다.
- 한 매장, 한 배송 조건의 원화 단품 한 개가 기준입니다. 판매 중이면 `in`과 1~999,999,999원 상품가, 0~999,999,999원 배송비를 씁니다. 확인한 판매 불가는 `out`, 알 수 없으면 `unknown`입니다. 이 두 상태의 금액 열은 모두 비웁니다. 주문 대기, 선주문, 누락된 상품을 자동으로 품절로 바꾸지 마세요.
- 발표와 마감은 유닉스 초 1~4,102,444,800입니다. 발표 시각은 한 판 안에서 같고 다음 판은 이전보다 빠를 수 없습니다. 마감은 발표보다 늦어야 합니다. 업로드할 때 이름·계정·주소·장바구니·개인 예산은 빼세요.
- `--enroll 1`은 첫 판에서 관심을 등록합니다. `--delay 90`은 예시 마감과 같아져 후보를 보류합니다. `--intent`에는 discount, restock, either를 씁니다. 가격 비교에는 판매 중인 상품의 배송비 포함 합계만 사용합니다. 초과한 적이 있는지, 실제 판매 불가였는지는 별도로 판단합니다.
- `--emit price`는 현재 상태 HTML, html과 json은 전체 이력, proof는 모든 등록 시점과 한도에 쓸 수 있는 요약입니다. `--through 2`로 2판까지 발행할 수 있습니다. 실제 파일은 같은 디렉터리의 새 파일에 완전히 쓴 뒤 교체하세요.

## 비서 · MCP 공개 자료 구독

Linux의 로컬 표준 입출력에서 다음 명령으로 서버를 시작합니다. MCP를 지원하는 호스트의 실행 파일에는 python3, 인수에는 아래 옵션과 두 절대 경로를 순서대로 지정하세요.

```sh
python3 -I -B -S /absolute/OfferWatch-FirstStock.zip mcp /absolute/board.json
```

공개 자료 주소는 `offerwatch://local/board` 하나입니다. 호스트는 구독 직후와 변경 알림을 받았을 때 읽고, 돌아왔을 때 한 번 더 읽습니다. 영수증과 개인 한도는 비서에만 둡니다. 구독 파일에는 위 명령으로 생성한 정규 proof JSON만 넣으세요. 파일은 관리하는 디렉터리의 단일 일반 파일이어야 하며 16 KiB 이하여야 합니다. 매장과 상품 명단을 유지합니다. 구독 자체에는 기기 알림·카트 읽기·결제 기능이 없습니다.

개인이 등록할 때의 공개 자료를 enrolled.json에 두고 최신 proof의 원문을 표준 입력으로 전달하면 카트를 확인할 이유만 반환합니다.

```sh
python3 -I -B -S OfferWatch-FirstStock.zip --saved enrolled.json --sku ITEM-3 --intent either --limit 100000 < board.json
```

이 명령은 실제 시계를 사용합니다. 예시 파일에는 고정된 모의 시각이 있으므로 오프라인 실습에는 첫 절의 비교 명령을 쓰세요. `check_cart`가 오면 상품, 배송지, 시한, 재고, 사용자 동의와 최종 금액을 직접 확인하세요. 저장한 자료와 최신판은 같은 신뢰된 단일 판매자의 연속 발행이어야 합니다. 취소와 중복 방지는 호스트의 책임입니다. 실험용 SQLite 처리 예는 `tools/offerwatch_renew_firststock.py`에 있습니다. 이 연결은 KR 04524 원화 단품, 상품가 11만 원 미만, 세금과 쿠폰 없는 임시 매장에서 테스트했습니다.

## 여러 비서가 같은 변경분을 읽을 때

상품과 마감이 같은 묶음에서 첫 전체 이력과 이후의 변경만 주고받습니다. 여기서는 각 판의 모든 상품이 마감을 공유해야 합니다. 압축을 풀고 그 폴더에서 다음 명령을 실행하세요.

```sh
python3 -B -S changes_demo.py
```

예제는 1판에서 판매 중인 관심을 등록합니다. 2판을 반영한 뒤 3판을 건너뛰고 4판 변경만 주면 거부합니다. 4판의 전체 이력을 받으면 기존 가격과 상태 변화가 일치하는지 검증하고 복구합니다. ITEM-3은 `both`가 됩니다. 동일한 변경을 직접 만들려면 ZIP에 `--csv shop.csv --emit changes --through 4`를 지정하세요. 첫 판과 복구에는 `--emit json`을 씁니다. 파일 하나를 매번 바꾸는 MCP 구독과 순차 변경분 예제는 독립된 방식입니다.

등록 키는 같은 읽기 세션에서만 쓰세요. 변경분 자체는 판매할 수 없는 두 상태를 하나로 나타내고 실제 판매 재개 때 근거를 보냅니다. 지금 품절인지 알아야 하면 상태가 표시된 요약이나 전체 자료를 사용하세요. 이력 식별값은 자료가 잘못 섞이는 것을 검사합니다. 발행자 신원이나 판매자 기록 자체의 진실성을 입증하지 않습니다. 새 매장, 128판 초과, 다른 배송 조건은 자동 승계하지 않습니다.
