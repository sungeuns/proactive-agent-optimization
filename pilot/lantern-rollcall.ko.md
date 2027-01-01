# 지점별 할인 확인 실습

[화면 비교와 CSV 실습](../docs/lantern-rollcall.ko.html)을 열면 네트워크나 설치 없이 시작할 수 있습니다. 한 상품을 지점별로 별도 판매하는 매장을 가정합니다. 아래 명령은 Python 3.10 이상에서 실습 묶음 또는 저장소의 최상위 폴더에서 실행합니다.

## 기존 WooCommerce 매장이라면 먼저 살펴볼 것

[WooCommerce 상품 목록](https://developer.woocommerce.com/docs/apis/store-api/resources-endpoints/products/)에 [WordPress 필드 선택](https://developer.wordpress.org/rest-api/using-the-rest-api/global-parameters/)을 적용한 경로는 `/wp-json/wc/store/v1/products?on_sale=true&per_page=100&_fields=sku,on_sale`입니다. 상품별 할인 여부만 있고 배송지별 할인가와 마감 정보는 없습니다. 옵션과 지점이 SKU에 정확히 연결되며 한 페이지로 충분한지 먼저 확인하세요.

```sh
python3 -I -B tools/lantern_rollcall_woo.py
```

[저장 예시](../examples/lantern/rollcall-sale.json)에서 조회를 허용한 LOC01과 LOC03 중 현재 목록에 있는 LOC01 한 곳만 다시 확인합니다. 자체 파일은 파일명 뒤에 예를 들어 `--total 2 --pages 1 --watch LOC01 LOC03`을 붙입니다. 전체 수와 쪽수는 동일 응답의 X-WP-Total과 X-WP-TotalPages로 확인해야 합니다. 2쪽 이상, 항목 수 불일치, 빈 코드, 중복, 할인 여부가 참이 아닌 행은 중단합니다. 이 실습은 단일 페이지에 한합니다. 실서비스에서 명령행에 개인 관심 상품을 남기지 마세요.

## 지점마다 따로 자료를 받는 판매자

[예시 CSV](../examples/lantern/rollcall-seller.csv)를 실습 화면에서 바꾸면 결과가 즉시 갱신됩니다. 외부 전송은 없습니다. 상품이나 고객에 대한 행을 넣지 마세요.

```sh
python3 -I -B tools/lantern_rollcall_seller.py --format counts
python3 -I -B tools/lantern_rollcall_seller.py
python3 -I -B tools/lantern_rollcall_seller.py --format html
```

- UTF-8, 한 매장과 한 회차, 중복 없는 최대 256개 지점입니다. 따옴표가 없는 예시 형식만 읽습니다. 매장과 지점은 영문·숫자로 시작하고 이후 밑줄과 하이픈도 가능합니다. 최대 40자이며 대소문자를 유지합니다.
- slot은 매장과 에이전트가 별도로 합의한 증가하는 회차 번호입니다. complete는 수집이 끝났을 때 1입니다. 이때 valid_rows에 검사한 유효 행 수를 적고 미완료일 때는 ?를 적습니다. 매장과 회차 자체의 공개도 허용한 자료에서 승인 지점만 approved를 1로 표시합니다.
- 완전한 수집과 승인, 양수인 유효 행 수를 모두 만족하는 LOC01과 LOC05만 공개합니다. LOC02는 유효 행이 없고 LOC03은 수집 중이며 LOC04는 미승인입니다. 빈 목록과 누락은 품절, 행사 종료 또는 개인 알림의 근거가 될 수 없습니다.

## 개인 에이전트의 재시작과 동의 철회

```sh
python3 -I -B examples/lantern/rollcall.py
```

예시는 같은 임시 SQLite 파일을 세 번 다시 엽니다. 조회 후보는 LOC01, 없음, LOC03 순서입니다. 중복 회차와 철회한 LOC02는 조회하지 않습니다. 사용자·판매자·행사마다 별도 상태를 둡니다. 이 예시는 예약 때 조회 한도를 차감하므로 중단되면 기회를 잃을 수 있습니다. 명령 종료 후 임시 상태를 지웁니다.

실제 연동에서는 호스트가 응답 출처와 현재 회차를 독립 확인하고 관심 등록과 철회를 매번 다시 검사해야 합니다. 지점 목록은 공개되므로 지점별 조회 기록이 어떤 정보를 드러낼지도 검토하세요. 기한이 지나거나 현재 상품·수량·재고·배송비 포함 금액·사용자 허용 여부를 재확인하지 못하면 알림을 보류합니다. 이 예시들은 장바구니 조작, 알림 발송, 결제를 하지 않습니다.
