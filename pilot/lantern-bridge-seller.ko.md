# 판매자가 공개할 옵션과 에이전트가 읽는 값을 한 번에 만들기

한 상품의 크기별 **SKU, 크기, 원화 단가, 판매 상태**만 담은 CSV로 고객용 HTML과 같은 정보의 ProductGroup JSON-LD를 함께 만든다. [실습 CSV](../examples/lantern/bridge-seller.csv)와 [변환 도구](../tools/lantern_bridge_seller.py)를 쓴다. Python 3.10 이상에서 별도 설치, 로그인, 네트워크 연결 없이 동작한다.

## 1. 예시 화면 열기

압축을 푼 최상위 폴더에서 아래 명령을 실행한다. `preview.html`은 새 파일 이름을 골라 쓴다. 셸의 `>`는 원래 있던 파일도 먼저 비우므로 운영 페이지를 직접 지정하지 않는다.

```sh
python3 -B -I tools/lantern_bridge_seller.py > preview.html
```

브라우저에서 파일을 열면 상품 코드별 단가와 판매 상태가 나온다. 소스 보기에서 `application/ld+json`을 검색한다. `hasVariant` 안의 상품별 `sku`, `size`, `offers.price`, `offers.priceCurrency`, `offers.availability`를 화면과 대조한다. 이 예시에서는 B가 가장 싸지만 품절이다.

## 2. 공개를 승인한 한 상품으로 바꾸기

첫 줄을 그대로 쓰고 한 줄에 옵션 하나를 넣는다. 이 도구는 값이 실제 공개 가능한지를 판단할 수 없다. 사용자 이름, 계정, 내부 재고표, 회원 전용 조건, 쿠폰, 개인별 예산을 넣지 않는다. 상품 코드 자체가 공개용인지도 확인한다.

```csv
sku,size,price_krw,availability
A,Large,9900,InStock
B,Small,9500,OutOfStock
C,Medium,10200,PreOrder
```

| 열 | 허용하는 값 |
|---|---|
| `sku` | 영문·숫자로 시작하는 1~40자. 영문·숫자와 마침표, 밑줄, 하이픈을 쓴다. 대소문자만 다른 중복도 거절한다. |
| `size` | 한글 완성형, 영문, 숫자로 시작하는 1~32자. 중간에 공백, 마침표, 슬래시, 밑줄, 앰퍼샌드, 소괄호, 하이픈을 쓸 수 있다. |
| `price_krw` | 1~99,999,999원 정수. 선행 0, 소수점, 원화 기호와 자릿수 구분을 뺀다. |
| `availability` | `InStock` 판매 중, `OutOfStock` 품절, `PreOrder` 예약 판매 중 하나를 정확히 입력한다. 모르는 상태를 판매 중으로 채우면 안 된다. |

UTF-8의 쉼표 구분 텍스트로 1~100개 옵션, 64KiB 이내다. 따옴표와 빈 줄을 쓰지 않는다. 입력이 잘못되면 종료 코드 2로 멈추고 HTML을 출력하지 않는다. 별도 CSV가 준비되면 다음처럼 실행한다.

```sh
python3 -B -I tools/lantern_bridge_seller.py my-public-options.csv > check-options.html
```

## 3. 실제 파서로 확인한 예시

2026년 12월 28일 한국 시각에 위 첫 명령의 HTML을 PriceBuddy v1.1.7의 원본 VariantExtractor와 VariantMatcher에 전달했다. PHP 8.5.4에서 매번 SKU 하나만 ID로 지정하고 한국어·원화 설정으로 읽었다. JSON-LD 자동 추출과 같은 페이지의 CSS 선택자 방식을 각각 한 번씩 시험했다.

| 지정 ID | JSON-LD에서 고른 옵션 | JSON-LD 재고 | CSS에서 고른 옵션 | CSS 재고 |
|---|---|---|---|---|
| A | Large 9,900원 | 판매 중 | Large 9,900원 | 판매 중 |
| B | Small 9,500원 | 품절 | Small 9,500원 | 품절 |
| C | Medium 10,200원 | 예약 판매 | Medium 10,200원 | 품절 |

CSS 대조는 `section.variant` 안의 `.sku`, `.size`, `.amount`를 읽고 `.blocked`가 있으면 즉시 구매 불가로 처리했다. 이 설정에서는 예약과 품절을 구분하지 못한다. JSON-LD는 세 상태를 모두 구별했다. 시험한 기본 출력의 SHA-256은 `b1ecaea68fc7d9f9d57dceaa0dfeb7e8dfe831de22a486f7d98b5cc69510a1a1`이다. 가격 저장, 알림 예약과 고객 기기 수신은 이 시험에서 확인하지 않았다.

## 적용 전에

- 이 화면은 단일 상품의 크기 구분을 보여 주는 독립된 미리보기다. 기존 페이지 전체를 덮어쓰거나 여러 상품을 한 그룹으로 합치지 않는다. 중복된 ProductGroup이나 오래된 가격이 먼저 읽히지 않게 기존 마크업을 확인한다.
- 고객에게 보이는 가격·재고와 구조화 정보가 같은 매장 원본에서 같은 시점에 바뀌도록 한다. 재고가 사라지거나 가격이 바뀔 때마다 다시 생성하고 검토한다. 이 파일에는 자동 갱신, 만료 예약, 배포 기능이 없다.
- 실제 옵션을 바꿔 보며 해당 SKU와 즉시 구매 가능 여부를 매장 원장과 대조한다. 기본 단가 외에 수량 할인·배송비·세금·자격에 따라 결제액이 달라지면 별도로 카트에서 확인한다. 값이 일치하더라도 재고 확보나 구매가 보장되지는 않는다.
